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
    metadata_workers: int = 3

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


settings = Settings()
