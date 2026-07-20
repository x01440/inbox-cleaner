"""ORM models for persisted scan data.

Two tables:

- `batches`   — one row per scanned time window per account, keyed by
                `{provider}-{account}-{after}-{before}` (the natural key you
                described as "{mail provider}-{date range}"). One batch per
                window keeps each batch small.
- `messages`  — one row per downloaded message, assigned to a batch. When mail
                is archived or trashed these rows are HARD-deleted (see
                store.delete_messages) so batches stay small.
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class Batch(Base):
    __tablename__ = "batches"
    __table_args__ = (UniqueConstraint("batch_key", name="uq_batches_batch_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # Natural key: "{provider}-{account}-{after}-{before}".
    batch_key: Mapped[str] = mapped_column(String(512), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    account_email: Mapped[str] = mapped_column(String(320), nullable=False)
    # Window bounds as 'YYYY/MM/DD' strings; `after` is null for the open-ended
    # oldest window.
    after: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    before: Mapped[str] = mapped_column(String(10), nullable=False)

    message_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )

    messages: Mapped[List["Message"]] = relationship(
        back_populates="batch", cascade="all, delete-orphan", passive_deletes=True
    )


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("batch_id", "provider_msg_id", name="uq_messages_batch_msg"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[int] = mapped_column(
        ForeignKey("batches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Provider-native message id (Gmail message id). Indexed so hard-deletes on
    # archive/trash are cheap.
    provider_msg_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    thread_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    from_name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    from_email: Mapped[str] = mapped_column(String(320), nullable=False, default="", index=True)
    subject: Mapped[str] = mapped_column(Text, nullable=False, default="")
    date_raw: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    # Header map and label ids stored as JSON (drive categorization on reload).
    headers: Mapped[Dict[str, str]] = mapped_column(JSON, nullable=False, default=dict)
    label_ids: Mapped[List[str]] = mapped_column(JSON, nullable=False, default=list)

    batch: Mapped[Batch] = relationship(back_populates="messages")
