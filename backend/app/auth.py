"""Google OAuth for a local desktop app.

Uses the installed-app loopback flow: the backend opens a browser, the user
consents, and the resulting token is cached to disk (`token.json`) so subsequent
runs don't prompt again. Refresh is automatic while the refresh token is valid.
"""
from __future__ import annotations

from typing import Optional

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from .config import settings


def load_cached_credentials() -> Optional[Credentials]:
    """Return valid cached credentials, refreshing if needed, else None."""
    if not settings.token_file.exists():
        return None
    creds = Credentials.from_authorized_user_file(str(settings.token_file), list(settings.scopes))
    if creds.valid:
        return creds
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        _save(creds)
        return creds
    return None


def run_login_flow() -> Credentials:
    """Interactive consent flow. Blocks until the user finishes in the browser.

    Suitable for a locally-run desktop tool. Requires a Desktop-app OAuth client
    secret saved as `credentials.json` (see README).
    """
    if not settings.credentials_file.exists():
        raise FileNotFoundError(
            f"Missing OAuth client secret at {settings.credentials_file}. "
            "Create a Desktop-app OAuth client in Google Cloud Console and save it there."
        )
    flow = InstalledAppFlow.from_client_secrets_file(
        str(settings.credentials_file), list(settings.scopes)
    )
    # port=0 picks a free loopback port; opens the system browser.
    creds = flow.run_local_server(port=0, prompt="consent")
    _save(creds)
    return creds


def logout() -> None:
    if settings.token_file.exists():
        settings.token_file.unlink()


def _save(creds: Credentials) -> None:
    settings.token_file.write_text(creds.to_json())
