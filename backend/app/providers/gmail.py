"""Gmail implementation of the MailProvider interface.

Uses the Gmail REST API via google-api-python-client. Scans are metadata-only
(headers + sizeEstimate) so we never download message bodies, which keeps things
fast and within a modest quota.
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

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


class GmailProvider(MailProvider):
    def __init__(self, credentials):
        # cache_discovery=False avoids a noisy warning and file cache on disk.
        self.service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
        self._people_label_id: Optional[str] = None

    # ---- reads -------------------------------------------------------------

    def older_than_query(self, months: int) -> str:
        # Gmail supports `older_than:Nm`. `in:anywhere` includes archived mail
        # but Trash/Spam are excluded by default.
        return f"older_than:{months}m in:anywhere -in:trash -in:spam"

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

    def fetch_metadata(self, message_ids: Iterable[str]) -> List[MessageMeta]:
        ids = list(message_ids)
        results: List[MessageMeta] = []

        for chunk in _chunks(ids, _METADATA_CHUNK):
            batch = self.service.new_batch_http_request()
            collected: Dict[str, dict] = {}

            def _cb(request_id, response, exception, _store=collected):
                if exception is None and response is not None:
                    _store[request_id] = response

            for mid in chunk:
                batch.add(
                    self.service.users().messages().get(
                        userId="me",
                        id=mid,
                        format="metadata",
                        metadataHeaders=_METADATA_HEADERS,
                    ),
                    request_id=mid,
                    callback=_cb,
                )
            batch.execute()

            for mid, msg in collected.items():
                results.append(_to_meta(mid, msg))

        return results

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
