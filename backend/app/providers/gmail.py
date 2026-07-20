"""Gmail implementation of the MailProvider interface.

Uses the Gmail REST API via google-api-python-client. Scans are metadata-only
(headers + sizeEstimate) so we never download message bodies, which keeps things
fast and within a modest quota.
"""
from __future__ import annotations

import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, Iterable, Iterator, List, Optional

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from ..config import settings
from ..logging_setup import logger
from .base import MailProvider, MessageMeta, RateLimitError

# Headers we ask Gmail to return with each message. These drive categorization.
_METADATA_HEADERS = [
    "From",
    "Subject",
    "Date",
    "List-Unsubscribe",
    "List-Id",
    "Precedence",
    "Auto-Submitted",
]

# Gmail caps batchModify at 1000 ids per call.
_MODIFY_CHUNK = 1000
# metadata.get batches: keep well under limits to stay reliable.
_METADATA_CHUNK = 50


def _parse_from(raw: str) -> tuple:
    """Split a From header like 'Jane Doe <jane@x.com>' into (name, email)."""
    raw = (raw or "").strip()
    if "<" in raw and ">" in raw:
        name = raw[: raw.index("<")].strip().strip('"')
        email = raw[raw.index("<") + 1 : raw.index(">")].strip()
    else:
        name, email = "", raw
    return name, email.lower()


# Transient server errors auto-recover, so we briefly back off + retry them.
_TRANSIENT_STATUSES = {500, 502, 503, 504}


def _status_of(exc: HttpError):
    return getattr(getattr(exc, "resp", None), "status", None)


def _is_rate_limit(exc: HttpError) -> bool:
    """True for Gmail rate-limit / quota errors (429, or 403 rateLimit/quota variants)."""
    status = _status_of(exc)
    if status == 429:
        return True
    if status == 403:
        try:
            body = exc.content.decode() if isinstance(exc.content, bytes) else str(exc.content)
        except Exception:
            body = str(exc)
        body = body.lower()
        return any(
            token in body
            for token in ("ratelimitexceeded", "userratelimitexceeded", "quotaexceeded", "quota exceeded")
        )
    return False


def _is_transient(exc: HttpError) -> bool:
    return _status_of(exc) in _TRANSIENT_STATUSES


def _backoff_sleep(attempt: int) -> None:
    """Exponential backoff with jitter: ~1, 2, 4, 8, 16s, capped at ~32s."""
    time.sleep(min(2 ** attempt, 32) + random.uniform(0, 1))


class GmailProvider(MailProvider):
    name = "gmail"

    def __init__(self, credentials):
        self.credentials = credentials
        # cache_discovery=False avoids a noisy warning and file cache on disk.
        self.service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
        self._people_label_id: Optional[str] = None
        self._account_email: Optional[str] = None
        # Per-thread service objects for the parallel metadata fetch (the
        # underlying http transport is not safe to share across threads).
        self._tl = threading.local()

    def account_email(self) -> Optional[str]:
        if self._account_email is None:
            try:
                profile = self.service.users().getProfile(userId="me").execute()
                self._account_email = profile.get("emailAddress")
            except Exception:
                return None
        return self._account_email

    def _worker_service(self):
        svc = getattr(self._tl, "service", None)
        if svc is None:
            svc = build("gmail", "v1", credentials=self.credentials, cache_discovery=False)
            self._tl.service = svc
        return svc

    # ---- reads -------------------------------------------------------------

    def older_than_query(self, months: int) -> str:
        # Gmail supports `older_than:Nm`. `in:anywhere` includes archived mail
        # but Trash/Spam are excluded by default.
        return f"older_than:{months}m in:anywhere -in:trash -in:spam"

    def range_query(self, after: Optional[str], before: Optional[str]) -> str:
        parts = ["in:anywhere", "-in:trash", "-in:spam"]
        if after:
            parts.append(f"after:{after}")
        if before:
            parts.append(f"before:{before}")
        return " ".join(parts)

    def search_message_ids(self, query: str) -> List[str]:
        ids: List[str] = []
        page_token: Optional[str] = None
        while True:
            resp = (
                self.service.users()
                .messages()
                .list(userId="me", q=query, maxResults=500, pageToken=page_token)
                .execute()
            )
            ids.extend(m["id"] for m in resp.get("messages", []))
            page_token = resp.get("nextPageToken")
            if not page_token:
                break
        return ids

    def _fetch_chunk(self, chunk: List[str], stop: threading.Event) -> List[MessageMeta]:
        """Fetch metadata for a chunk of ids.

        - Rate-limit (429/quota) errors get a *long* backoff (15s+, growing) since
          Gmail's quota is a rolling per-minute window; only after
          `rate_limit_max_retries` such waits do we set the shared `stop` flag and
          raise RateLimitError (stopping the scan for a manual Continue).
        - Transient (5xx) errors get a short exponential backoff.
        - Non-retryable errors (e.g. 403 permission) are raised, never dropped.
        """
        if stop.is_set():
            raise RateLimitError()

        svc = self._worker_service()
        results: Dict[str, dict] = {}
        remaining = list(chunk)
        rl_attempt = 0  # rate-limit retries (long backoff)
        tr_attempt = 0  # transient 5xx retries (short backoff)

        while remaining:
            if stop.is_set():
                raise RateLimitError()

            collected: Dict[str, dict] = {}
            failures: List = []

            def _cb(request_id, response, exception, _c=collected, _f=failures):
                if exception is None and response is not None:
                    _c[request_id] = response
                else:
                    _f.append((request_id, exception))

            batch = svc.new_batch_http_request()
            for mid in remaining:
                batch.add(
                    svc.users().messages().get(
                        userId="me", id=mid, format="metadata",
                        metadataHeaders=_METADATA_HEADERS,
                    ),
                    request_id=mid,
                    callback=_cb,
                )

            try:
                batch.execute()
            except HttpError as exc:
                # Whole-batch failure: the entire chunk needs to be retried.
                if _is_rate_limit(exc):
                    rl_attempt = self._on_rate_limit(remaining, rl_attempt, stop, str(exc))
                    continue
                if _is_transient(exc):
                    tr_attempt = self._on_transient(remaining, tr_attempt)
                    continue
                logger.error("Gmail batch failed non-retryably: %s", exc)
                raise

            results.update(collected)

            # Classify sub-request failures.
            fatal = [
                e
                for _, e in failures
                if not (isinstance(e, HttpError) and (_is_rate_limit(e) or _is_transient(e)))
            ]
            if fatal:
                logger.error("Non-retryable Gmail error: %s", fatal[0])
                raise fatal[0]

            # Retry the failed ids (and any unexpectedly missing ones).
            failed_ids = [rid for rid, _ in failures]
            missing = [mid for mid in remaining if mid not in collected and mid not in failed_ids]
            remaining = failed_ids + missing

            if remaining:
                if any(isinstance(e, HttpError) and _is_rate_limit(e) for _, e in failures):
                    rl_attempt = self._on_rate_limit(remaining, rl_attempt, stop, "sub-request")
                else:
                    tr_attempt = self._on_transient(remaining, tr_attempt)

        return [_to_meta(mid, msg) for mid, msg in results.items()]

    def _on_rate_limit(self, remaining, attempt: int, stop: threading.Event, detail: str) -> int:
        """Short-to-long exponential backoff for a rate-limit error.

        Starts at ~1s (so per-second bursts recover fast) and grows to ~16s. Only
        after `rate_limit_max_retries` waits do we stop the scan for a manual
        Continue.
        """
        if attempt >= settings.rate_limit_max_retries:
            stop.set()
            logger.warning(
                "Gmail rate limit persists after %d backoffs; stopping for manual continue",
                settings.rate_limit_max_retries,
            )
            raise RateLimitError(detail)
        logger.warning(
            "Gmail rate limit on %d messages; backing off, retry %d/%d",
            len(remaining), attempt + 1, settings.rate_limit_max_retries,
        )
        _backoff_sleep(attempt)
        return attempt + 1

    def _on_transient(self, remaining, attempt: int) -> int:
        """Short exponential backoff for a transient 5xx error, or give up if exhausted."""
        if attempt >= settings.metadata_max_retries:
            logger.error("Transient Gmail errors persist on %d messages", len(remaining))
            raise RuntimeError(
                f"{len(remaining)} messages still failing after "
                f"{settings.metadata_max_retries} retries."
            )
        logger.warning(
            "Transient Gmail error on %d messages; backing off, attempt %d/%d",
            len(remaining), attempt + 1, settings.metadata_max_retries,
        )
        _backoff_sleep(attempt)
        return attempt + 1

    def iter_metadata(self, message_ids: Iterable[str]) -> Iterator[List[MessageMeta]]:
        chunks = list(_chunks(list(message_ids), _METADATA_CHUNK))
        workers = max(1, settings.metadata_workers)
        stop = threading.Event()

        if workers == 1 or len(chunks) <= 1:
            for chunk in chunks:
                yield self._fetch_chunk(chunk, stop)
            return

        # Run several batches concurrently; yield each as it finishes. On a
        # rate-limit error, cancel the not-yet-started batches so we stop quickly.
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(self._fetch_chunk, chunk, stop) for chunk in chunks]
            try:
                for future in as_completed(futures):
                    yield future.result()
            except RateLimitError:
                stop.set()
                pool.shutdown(wait=False, cancel_futures=True)
                raise

    # ---- writes ------------------------------------------------------------

    def trash(self, message_ids: Iterable[str]) -> int:
        """Move messages to Trash by adding the TRASH label (recoverable)."""
        ids = list(message_ids)
        count = 0
        for chunk in _chunks(ids, _MODIFY_CHUNK):
            self.service.users().messages().batchModify(
                userId="me",
                body={"ids": chunk, "addLabelIds": ["TRASH"], "removeLabelIds": ["INBOX"]},
            ).execute()
            count += len(chunk)
        return count

    def archive_people(self, message_ids: Iterable[str]) -> int:
        label_id = self._ensure_people_label()
        ids = list(message_ids)
        count = 0
        for chunk in _chunks(ids, _MODIFY_CHUNK):
            self.service.users().messages().batchModify(
                userId="me",
                body={"ids": chunk, "addLabelIds": [label_id], "removeLabelIds": ["INBOX"]},
            ).execute()
            count += len(chunk)
        return count

    # ---- helpers -----------------------------------------------------------

    def _ensure_people_label(self) -> str:
        from ..config import settings

        if self._people_label_id:
            return self._people_label_id

        existing = self.service.users().labels().list(userId="me").execute().get("labels", [])
        for lbl in existing:
            if lbl["name"].lower() == settings.people_archive_label.lower():
                self._people_label_id = lbl["id"]
                return lbl["id"]

        created = (
            self.service.users()
            .labels()
            .create(
                userId="me",
                body={
                    "name": settings.people_archive_label,
                    "labelListVisibility": "labelShow",
                    "messageListVisibility": "show",
                },
            )
            .execute()
        )
        self._people_label_id = created["id"]
        return created["id"]


def _to_meta(mid: str, msg: dict) -> MessageMeta:
    headers_raw = msg.get("payload", {}).get("headers", [])
    headers = {h["name"].lower(): h.get("value", "") for h in headers_raw}
    name, email = _parse_from(headers.get("from", ""))
    return MessageMeta(
        id=mid,
        thread_id=msg.get("threadId", ""),
        size_bytes=int(msg.get("sizeEstimate", 0)),
        from_name=name,
        from_email=email,
        subject=headers.get("subject", ""),
        date=headers.get("date", ""),
        headers=headers,
        label_ids=msg.get("labelIds", []),
    )


def _chunks(seq: List, size: int):
    for i in range(0, len(seq), size):
        yield seq[i : i + size]
