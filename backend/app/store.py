"""Repository for persisted batches/messages.

Bridges the app's provider-agnostic `MessageMeta` and the ORM rows. Callers use
these functions only when `settings.db_enabled`; the scan/route code guards on
that flag so the in-memory path never touches Postgres.
"""
from __future__ import annotations

from typing import List, Optional

from sqlalchemy import delete, select

from .db import get_session
from .dbmodels import Batch, Message
from .logging_setup import logger
from .providers.base import MessageMeta


def batch_key(provider: str, account: str, after: Optional[str], before: str) -> str:
    """The '{provider}-{date range}' natural key, scoped by account."""
    return f"{provider}-{account}-{after or 'start'}-{before}"


def _to_meta(row: Message) -> MessageMeta:
    return MessageMeta(
        id=row.provider_msg_id,
        thread_id=row.thread_id,
        size_bytes=row.size_bytes,
        from_name=row.from_name,
        from_email=row.from_email,
        subject=row.subject,
        date=row.date_raw,
        headers=dict(row.headers or {}),
        label_ids=list(row.label_ids or []),
    )


def load_batch(
    provider: str, account: str, after: Optional[str], before: str
) -> Optional[List[MessageMeta]]:
    """Return the cached messages for a window, or None if not stored yet."""
    key = batch_key(provider, account, after, before)
    with get_session() as session:
        batch = session.scalar(select(Batch).where(Batch.batch_key == key))
        if batch is None:
            return None
        return [_to_meta(m) for m in batch.messages]


def save_batch(
    provider: str,
    account: str,
    after: Optional[str],
    before: str,
    messages: List[MessageMeta],
) -> None:
    """Persist a fully-scanned window. Replaces any existing batch for the key."""
    key = batch_key(provider, account, after, before)
    with get_session() as session:
        existing = session.scalar(select(Batch).where(Batch.batch_key == key))
        if existing is not None:
            session.delete(existing)  # replace wholesale (cascades to messages)
            session.flush()

        batch = Batch(
            batch_key=key,
            provider=provider,
            account_email=account,
            after=after,
            before=before,
            message_count=len(messages),
            size_bytes=sum(m.size_bytes for m in messages),
        )
        batch.messages = [
            Message(
                provider_msg_id=m.id,
                thread_id=m.thread_id,
                size_bytes=m.size_bytes,
                from_name=m.from_name,
                from_email=m.from_email,
                subject=m.subject,
                date_raw=m.date,
                headers=m.headers,
                label_ids=m.label_ids,
            )
            for m in messages
        ]
        session.add(batch)
        session.commit()
    logger.info("Persisted batch %s (%d messages)", key, len(messages))


def delete_messages(account: str, provider_msg_ids: List[str]) -> int:
    """Hard-delete messages (by provider id) after archive/trash.

    Empty batches are removed too, so the stored set mirrors what's still in the
    inbox. Returns the number of message rows deleted.
    """
    if not provider_msg_ids:
        return 0
    with get_session() as session:
        rows = session.scalars(
            select(Message)
            .join(Batch, Message.batch_id == Batch.id)
            .where(
                Batch.account_email == account,
                Message.provider_msg_id.in_(provider_msg_ids),
            )
        ).all()
        if not rows:
            return 0

        affected_batches = {r.batch_id for r in rows}
        for row in rows:
            session.delete(row)
        session.flush()

        # Recompute affected batches; drop any now empty, refresh counts on the rest.
        removed = len(rows)
        for batch in session.scalars(
            select(Batch).where(Batch.id.in_(affected_batches))
        ).all():
            remaining = batch.messages
            if not remaining:
                session.delete(batch)
            else:
                batch.message_count = len(remaining)
                batch.size_bytes = sum(m.size_bytes for m in remaining)
        session.commit()
    logger.info("Hard-deleted %d persisted messages for %s", removed, account)
    return removed
