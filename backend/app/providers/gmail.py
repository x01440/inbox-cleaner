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
from .base import MailProvider, MessageMeta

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


# HTTP statuses worth retrying: rate limits + transient server errors.
_TRANSIENT_STATUSES = {429, 500, 502, 503, 504}


def _should_retry(exc: HttpError) -> bool:
    """True for rate-limit / transient errors; False for real failures (e.g. 403 permission)."""
    status = getattr(getattr(exc, "resp", None), "status", None)
    if status in _TRANSIENT_STATUSES:
        return True
    if status == 403:
        # 403 is overloaded: retry only rate-limit variants, not auth/permission.
        try:
            body = exc.content.decode() if isinstance(exc.content, bytes) else str(exc.content)
        except Exception:
            body = str(exc)
        body = body.lower()
        return "ratelimitexceeded" in body or "userratelimitexceeded" in body
    return False


def _backoff_sleep(attempt: int) -> None:
    """Exponential backoff with jitter: ~1, 2, 4, 8, 16s, capped at ~32s."""
    time.sleep(min(2 ** attempt, 32) + random.uniform(0, 1))


class GmailProvider(MailProvider):
    def __init__(self, credentials):
        self.credentials = credentials
        # cache_discovery=False avoids a noisy warning and file cache on disk.
        self.service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
        self._people_label_id: Optional[str] = None
        # Per-thread service objects for the parallel metadata fetch (the
        # underlying http transport is not safe to share across threads).
        self._tl = threading.local()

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

    def _fetch_chunk(self, chunk: List[str]) -> List[MessageMeta]:
        """Fetch metadata for a chunk of ids, retrying rate-limited/transient failures.

        Only the sub-requests that actually failed are retried, with exponential
        backoff. A non-retryable error (e.g. a 403 permission problem) is raised
        rather than silently dropping messages from the results.
        """
        svc = self._worker_service()
        results: Dict[str, dict] = {}
        remaining = list(chunk)
        attempt = 0

        while remaining:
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
                # Whole-batch failure (e.g. a 429 on the batch endpoint itself).
                if _should_retry(exc) and attempt < settings.metadata_max_retries:
                    logger.warning(
                        "Gmail batch error (%s); backing off, attempt %d/%d",
                        getattr(getattr(exc, "resp", None), "status", "?"),
                        attempt + 1, settings.metadata_max_retries,
                    )
                    _backoff_sleep(attempt)
                    attempt += 1
                    continue
                logger.error("Gmail batch failed non-retryably: %s", exc)
                raise

            results.update(collected)

            # A sub-request that failed for a non-retryable reason is fatal.
            fatal = [exc for _, exc in failures if not isinstance(exc, HttpError) or not _should_retry(exc)]
            if fatal:
                raise fatal[0]

            # Retry ids that failed transiently, plus any unexpectedly missing.
            failed_ids = [rid for rid, _ in failures]
            missing = [mid for mid in remaining if mid not in collected and mid not in failed_ids]
            remaining = failed_ids + missing

            if remaining:
                if attempt >= settings.metadata_max_retries:
                    logger.error(
                        "Gmail rate limit: %d messages still failing after %d retries",
                        len(remaining), settings.metadata_max_retries,
                    )
                    raise RuntimeError(
                        f"Gmail rate limit: {len(remaining)} messages still failing after "
                        f"{settings.metadata_max_retries} retries. Lower INBOX_METADATA_WORKERS."
                    )
                logger.warning(
                    "Rate-limited on %d messages; backing off, attempt %d/%d",
                    len(remaining), attempt + 1, settings.metadata_max_retries,
                )
                _backoff_sleep(attempt)
                attempt += 1

        return [_to_meta(mid, msg) for mid, msg in results.items()]

    def iter_metadata(self, message_ids: Iterable[str]) -> Iterator[List[MessageMeta]]:
        chunks = list(_chunks(list(message_ids), _METADATA_CHUNK))
        workers = max(1, settings.metadata_workers)

        if workers == 1 or len(chunks) <= 1:
            for chunk in chunks:
                yield self._fetch_chunk(chunk)
            return

        # Run several batches concurrently; yield each as it finishes. Order is
        # irrelevant because callers aggregate by sender.
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(self._fetch_chunk, chunk) for chunk in chunks]
            for future in as_completed(futures):
                yield future.result()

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
