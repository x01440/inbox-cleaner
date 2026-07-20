"""SQLAlchemy engine/session plumbing for the optional PostgreSQL backend.

Everything here is lazy: nothing connects to Postgres unless `settings.db_enabled`
is true and a caller actually asks for a session or runs `init_db()`. This keeps
the default (in-memory) mode free of any database dependency at runtime.
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings
from .logging_setup import logger


class Base(DeclarativeBase):
    """Declarative base for all ORM models (see dbmodels.py)."""


_engine: Optional[Engine] = None
_Session: Optional[sessionmaker] = None


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        # pool_pre_ping recovers gracefully if Postgres drops idle connections.
        _engine = create_engine(settings.database_url, pool_pre_ping=True, future=True)
    return _engine


def get_session() -> Session:
    global _Session
    if _Session is None:
        _Session = sessionmaker(bind=get_engine(), future=True, expire_on_commit=False)
    return _Session()


def init_db() -> None:
    """Create tables if they don't exist. Safe to call on every startup."""
    from . import dbmodels  # noqa: F401  (import registers the models on Base)

    Base.metadata.create_all(get_engine())
    logger.info("Database ready: %s@%s:%s/%s",
                settings.db_user, settings.db_host, settings.db_port, settings.db_name)
