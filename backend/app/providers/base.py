"""Provider-agnostic interface for a mail account.

The rest of the app (categorizer, API routes, frontend) only speaks in terms of
`MessageMeta` and the `MailProvider` interface. Adding Outlook (Microsoft Graph)
or Yahoo/IMAP later means writing another `MailProvider` implementation without
touching categorization or the UI.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from itertools import chain
from typing import Dict, Iterable, Iterator, List, Optional


class RateLimitError(Exception):
    """Raised when the provider hits a rate-limit/quota error.

    Signals the scan should stop and wait for the user to continue manually
    (rather than retrying, which is futile against a per-minute quota cap).
    """


@dataclass
class MessageMeta:
    """Lightweight metadata for one message (no body downloaded)."""

    id: str
    thread_id: str
    size_bytes: int
    from_name: str
    from_email: str
    subject: str
    date: str  # raw RFC 2822 date header
    # Lower-cased header names we care about -> raw value. Presence of
    # "list-unsubscribe" / "list-id" is a strong "bulk mail" signal.
    headers: Dict[str, str] = field(default_factory=dict)
    label_ids: List[str] = field(default_factory=list)

    @property
    def sender_key(self) -> str:
        """Stable key used to group messages by source (the sender address)."""
        return self.from_email.lower().strip()


class MailProvider(ABC):
    """Common operations every mail backend must support."""

    # Short, stable provider identifier used in persisted batch keys
    # (e.g. "gmail"). Subclasses override.
    name: str = "provider"

    def account_email(self) -> Optional[str]:
        """The signed-in account address, used to scope persisted batches."""
        return None

    @abstractmethod
    def search_message_ids(self, query: str) -> List[str]:
        """Return all message ids matching a provider-native search query."""

    @abstractmethod
    def iter_metadata(self, message_ids: Iterable[str]) -> Iterator[List[MessageMeta]]:
        """Yield metadata one batch at a time, in order.

        Streaming callers (SSE progress) consume this to report incremental
        progress. `len(batch)` per yield tells them how many were just fetched.
        """

    def fetch_metadata(self, message_ids: Iterable[str]) -> List[MessageMeta]:
        """Fetch metadata (headers + size) for all ids at once (flattens batches)."""
        return list(chain.from_iterable(self.iter_metadata(message_ids)))

    @abstractmethod
    def trash(self, message_ids: Iterable[str]) -> int:
        """Move messages to Trash (recoverable). Returns count affected."""

    @abstractmethod
    def archive_people(self, message_ids: Iterable[str]) -> int:
        """Remove from Inbox and apply the people-archive label."""

    @abstractmethod
    def older_than_query(self, months: int) -> str:
        """Build the provider-native query for 'at least `months` months old'."""

    @abstractmethod
    def range_query(self, after: Optional[str], before: Optional[str]) -> str:
        """Build a provider-native query for a date window.

        `after`/`before` are 'YYYY/MM/DD' strings (or None for open-ended). The
        window is [after, before): messages on/after `after` and before `before`.
        """
