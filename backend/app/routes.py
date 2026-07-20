"""REST API endpoints."""
from __future__ import annotations

import json
from typing import Iterator, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from . import auth, scanjobs
from .config import settings
from .logging_setup import logger
from .models import ActionResult, IdsRequest, ScanResult, ScanStartRequest, Status
from .providers.gmail import GmailProvider

router = APIRouter(prefix="/api")


def _provider() -> GmailProvider:
    creds = auth.load_cached_credentials()
    if creds is None:
        raise HTTPException(status_code=401, detail="Not authenticated. POST /api/auth/login first.")
    return GmailProvider(creds)


def _current_email(provider: GmailProvider) -> Optional[str]:
    return provider.account_email()


def _forget_persisted(provider: GmailProvider, ids: list[str]) -> None:
    """Hard-delete archived/trashed messages from the DB, if persistence is on."""
    if not settings.db_enabled:
        return
    account = provider.account_email()
    if not account:
        return
    try:
        from . import store

        store.delete_messages(account, ids)
    except Exception:  # never fail the mail action because bookkeeping failed
        logger.exception("Failed to hard-delete %d persisted messages", len(ids))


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
    """Blocking, single-window scan (fallback / simple callers)."""
    provider = _provider()
    months = months if months is not None else settings.older_than_months
    query = provider.older_than_query(months)
    ids = provider.search_message_ids(query)
    messages = provider.fetch_metadata(ids)
    return scanjobs.aggregate(months, messages)


def _sse(event: str, data: dict) -> str:
    """Format one Server-Sent Event frame."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _job_or_404(job_id: str) -> scanjobs.ScanJob:
    job = scanjobs.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Unknown or expired scan job.")
    return job


@router.post("/scan/start")
def scan_start(req: ScanStartRequest) -> dict:
    """Create a windowed scan job and return its window plan."""
    _provider()  # ensure authenticated before creating a job
    months = req.months if req.months is not None else settings.older_than_months
    depth = req.depth_months if req.depth_months is not None else settings.scan_default_depth_months
    job = scanjobs.create_job(months=months, depth_months=depth, window_months=req.window_months)
    return scanjobs.snapshot(job)


@router.get("/scan/stream")
def scan_stream(job_id: str) -> StreamingResponse:
    # Resolve the provider up front so an unauthenticated request returns a
    # clean 401 before the stream (200) starts.
    provider = _provider()
    job = _job_or_404(job_id)

    def gen() -> Iterator[str]:
        for name, data in scanjobs.process(job, provider):
            yield _sse(name, data)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/scan/pause")
def scan_pause(job_id: str) -> dict:
    job = _job_or_404(job_id)
    scanjobs.request_pause(job)
    return {"job_id": job.id, "paused_requested": True}


@router.post("/scan/cancel")
def scan_cancel(job_id: str) -> dict:
    job = _job_or_404(job_id)
    scanjobs.request_cancel(job)
    return {"job_id": job.id, "canceled_requested": True}


@router.get("/scan/snapshot")
def scan_snapshot(job_id: str) -> dict:
    """Current partial (or final) results for a job — usable at any time."""
    return scanjobs.snapshot(_job_or_404(job_id))


@router.post("/trash", response_model=ActionResult)
def trash(req: IdsRequest) -> ActionResult:
    if not req.ids:
        return ActionResult(affected=0)
    provider = _provider()
    affected = provider.trash(req.ids)
    _forget_persisted(provider, req.ids)
    return ActionResult(affected=affected)


@router.post("/archive-people", response_model=ActionResult)
def archive_people(req: IdsRequest) -> ActionResult:
    if not req.ids:
        return ActionResult(affected=0)
    provider = _provider()
    affected = provider.archive_people(req.ids)
    _forget_persisted(provider, req.ids)
    return ActionResult(affected=affected)
