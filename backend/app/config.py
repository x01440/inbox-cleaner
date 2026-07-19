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

    # OAuth client secret downloaded from Google Cloud Console (Desktop app).
    credentials_file: Path = BASE_DIR / "credentials.json"
    # Where the user's OAuth token is cached after the first login.
    token_file: Path = BASE_DIR / "token.json"

    # Gmail label used to archive mail from real people.
    people_archive_label: str = "people-archive"

    # Frontend origin allowed by CORS (Vite dev server default).
    frontend_origin: str = "http://localhost:5173"

    # gmail.modify allows trashing + relabeling but NOT permanent deletion,
    # which matches the "Trash, not permanent" choice.
    scopes: tuple[str, ...] = ("https://www.googleapis.com/auth/gmail.modify",)


settings = Settings()
