"""REST API endpoints."""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, HTTPException

from . import auth, categorize
from .config import settings
from .models import (
    ActionResult,
    CategoryGroup,
    IdsRequest,
    ScanResult,
    SenderGroup,
    Status,
)
from .providers.gmail import GmailProvider

router = APIRouter(prefix="/api")


def _provider() -> GmailProvider:
    creds = auth.load_cached_credentials()
    if creds is None:
        raise HTTPException(status_code=401, detail="Not authenticated. POST /api/auth/login first.")
    return GmailProvider(creds)


def _current_email(provider: GmailProvider) -> Optional[str]:
    try:
        profile = provider.service.users().getProfile(userId="me").execute()
        return profile.get("emailAddress")
    except Exception:
        return None


@router.get("/status", response_model=Status)
def status() -> Status:
    creds = auth.load_cached_credentials()
    email = None
    if creds is not None:
        email = _current_email(GmailProvider(creds))
    return Status(
        authenticated=creds is not None,
        email=email,
        older_than_months=settings.older_than_months,
    )


@router.post("/auth/login", response_model=Status)
def login() -> Status:
    # Blocking interactive flow; fine for a locally-run desktop tool.
    auth.run_login_flow()
    provider = _provider()
    return Status(
        authenticated=True,
        email=_current_email(provider),
        older_than_months=settings.older_than_months,
    )


@router.post("/auth/logout", response_model=Status)
def logout() -> Status:
    auth.logout()
    return Status(authenticated=False, older_than_months=settings.older_than_months)


@router.get("/scan", response_model=ScanResult)
def scan(months: Optional[int] = None) -> ScanResult:
    provider = _provider()
    months = months if months is not None else settings.older_than_months

    query = provider.older_than_query(months)
    ids = provider.search_message_ids(query)
    messages = provider.fetch_metadata(ids)
    groups = categorize.summarize(messages)

    categories: List[CategoryGroup] = []
    total_count = 0
    total_size = 0
    for cat in categorize.CATEGORY_ORDER:
        if cat not in groups:
            continue
        senders_raw = groups[cat]["senders"]
        senders = [
            SenderGroup(
                email=s["email"],
                name=s["name"],
                count=s["count"],
                size_bytes=s["size_bytes"],
                ids=s["ids"],
            )
            for s in senders_raw.values()
        ]
        senders.sort(key=lambda s: s.size_bytes, reverse=True)
        cat_count = sum(s.count for s in senders)
        cat_size = sum(s.size_bytes for s in senders)
        total_count += cat_count
        total_size += cat_size
        categories.append(
            CategoryGroup(
                category=cat,
                count=cat_count,
                size_bytes=cat_size,
                deletable=cat in categorize.DELETABLE_CATEGORIES,
                is_people=cat in categorize.PEOPLE_CATEGORIES,
                senders=senders,
            )
        )

    return ScanResult(
        older_than_months=months,
        total_messages=total_count,
        total_size_bytes=total_size,
        categories=categories,
    )


@router.post("/trash", response_model=ActionResult)
def trash(req: IdsRequest) -> ActionResult:
    if not req.ids:
        return ActionResult(affected=0)
    provider = _provider()
    return ActionResult(affected=provider.trash(req.ids))


@router.post("/archive-people", response_model=ActionResult)
def archive_people(req: IdsRequest) -> ActionResult:
    if not req.ids:
        return ActionResult(affected=0)
    provider = _provider()
    return ActionResult(affected=provider.archive_people(req.ids))
