"""Application settings.

The age threshold for what counts as "old" mail lives here as a single setting
(`older_than_months`) so it can be changed in one place or via environment
variable / .env file.
"""
from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent  # the backend/ directory


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="INBOX_", env_file=".env", extra="ignore")

    # Only messages at least this many months old are considered by the scan.
    older_than_months: int = 3

    # Scanning is split into time windows walked newest -> oldest so it can be
    # paused/resumed and scoped to a shorter period.
    scan_window_months: int = 1          # size of each window
    scan_default_depth_months: int = 12  # how far back the UI scans by default

    # Concurrency for the metadata fetch (the slow part). Each worker sends one
    # batch of ~50 messages.get calls (= ~250 quota units). Gmail's per-user
    # budget is ~250 units/sec, so keep this small. Override with
    # INBOX_METADATA_WORKERS. On repeated rate-limit errors, lower it.
    metadata_workers: int = 2

    # Max retry attempts (with short exponential backoff) for a *transient* (5xx)
    # Gmail error before giving up. Override with INBOX_METADATA_MAX_RETRIES.
    metadata_max_retries: int = 5

    # Rate-limit (429/quota) handling. Uses the same short-to-long exponential
    # backoff as transient errors (~1, 2, 4, 8, 16, 32s), so a quick per-second
    # burst recovers fast. Only after `rate_limit_max_retries` waits (default 6,
    # i.e. up to a ~32s backoff, ~63s total) do we stop the scan for a manual
    # Continue. Override with INBOX_RATE_LIMIT_MAX_RETRIES.
    rate_limit_max_retries: int = 6

    # OAuth client secret downloaded from Google Cloud Console (Desktop app).
    credentials_file: Path = BASE_DIR / "credentials.json"
    # Where the user's OAuth token is cached after the first login.
    token_file: Path = BASE_DIR / "token.json"

    # Gmail label used to archive mail from real people.
    people_archive_label: str = "people-archive"

    # Frontend origin allowed by CORS (Vite dev server default).
    frontend_origin: str = "http://localhost:5173"

    # Error/activity log. Written in addition to stderr so failures (e.g. Gmail
    # quota errors) can be retrieved later. Override with INBOX_LOG_FILE / INBOX_LOG_LEVEL.
    log_file: Path = BASE_DIR / "logs" / "inbox-cleaner.log"
    log_level: str = "INFO"

    # gmail.modify allows trashing + relabeling but NOT permanent deletion,
    # which matches the "Trash, not permanent" choice.
    scopes: tuple[str, ...] = ("https://www.googleapis.com/auth/gmail.modify",)

    # ---- persistent storage (PostgreSQL) -----------------------------------
    # On by default: each scanned window is persisted as a "batch" of messages
    # in PostgreSQL, and already-stored windows are served from the DB instead
    # of re-hitting Gmail. start_app.sh reads this same flag to decide whether to
    # bring up the Docker database. Set INBOX_DB_ENABLED=false to fall back to
    # the pure in-memory mode (no database needed).
    db_enabled: bool = True
    db_host: str = "127.0.0.1"
    db_port: int = 5432
    db_name: str = "inbox_cleaner"
    db_user: str = "inbox"
    db_password: str = "inbox"

    @property
    def database_url(self) -> str:
        """SQLAlchemy URL for the PostgreSQL instance (psycopg 3 driver)."""
        return (
            f"postgresql+psycopg://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )


settings = Settings()
