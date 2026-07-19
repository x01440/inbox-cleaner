"""REST API endpoints."""
from __future__ import annotations

import json
from typing import Iterator, List, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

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
from .providers.base import MessageMeta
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


def _build_scan_result(months: int, messages: List[MessageMeta]) -> ScanResult:
    """Categorize + aggregate metadata into the API's ScanResult shape.

    Shared by both the blocking `/scan` and the streaming `/scan/stream`.
    """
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


@router.get("/scan", response_model=ScanResult)
def scan(months: Optional[int] = None) -> ScanResult:
    provider = _provider()
    months = months if months is not None else settings.older_than_months

    query = provider.older_than_query(months)
    ids = provider.search_message_ids(query)
    messages = provider.fetch_metadata(ids)
    return _build_scan_result(months, messages)


def _sse(event: str, data: dict) -> str:
    """Format one Server-Sent Event frame."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _scan_events(provider: GmailProvider, months: int) -> Iterator[str]:
    """Generator yielding SSE frames: phase -> progress* -> result (or error)."""
    try:
        yield _sse("phase", {"phase": "searching"})

        query = provider.older_than_query(months)
        ids = provider.search_message_ids(query)
        total = len(ids)
        yield _sse("phase", {"phase": "fetching", "total": total})

        messages: List[MessageMeta] = []
        done = 0
        for batch in provider.iter_metadata(ids):
            messages.extend(batch)
            done += len(batch)
            yield _sse("progress", {"done": done, "total": total})

        result = _build_scan_result(months, messages)
        yield _sse("result", result.model_dump())
    except Exception as exc:  # surface failures to the client as an event
        yield _sse("error", {"detail": str(exc)})


@router.get("/scan/stream")
def scan_stream(months: Optional[int] = None) -> StreamingResponse:
    # Resolve the provider up front so an unauthenticated request returns a
    # clean 401 before the stream (200) starts.
    provider = _provider()
    months = months if months is not None else settings.older_than_months
    return StreamingResponse(
        _scan_events(provider, months),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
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
