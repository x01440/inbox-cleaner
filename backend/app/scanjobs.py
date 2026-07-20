"""In-memory scan jobs: time-window slicing with stop/resume.

A scan is split into date windows walked newest -> oldest. Each window is
enumerated, metadata-fetched, and aggregated, then checkpointed. A job can be
paused (stops at the next safe point) and resumed (re-enters at the current
window; already-seen message ids are skipped, so no work is duplicated).

State lives in process memory, so stop/resume works within a running backend.
Surviving a backend restart would require persistence (see docs) — out of scope
for this variant.
"""
from __future__ import annotations

import calendar
import threading
import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, Iterator, List, Optional, Set, Tuple

from . import categorize
from .config import settings
from .logging_setup import logger
from .models import CategoryGroup, ScanResult, SenderGroup
from .providers.base import MailProvider, MessageMeta, RateLimitError

# Job status values.
CREATED = "created"
RUNNING = "running"
PAUSED = "paused"
RATE_LIMITED = "rate_limited"
DONE = "done"
CANCELED = "canceled"
ERROR = "error"


@dataclass
class Window:
    after: Optional[str]  # 'YYYY/MM/DD' or None (open-ended, oldest window)
    before: str           # 'YYYY/MM/DD'
    status: str = "pending"  # pending | done
    count: int = 0
    size_bytes: int = 0


@dataclass
class ScanJob:
    id: str
    months: int
    windows: List[Window]
    cursor: int = 0          # index of the window to process next
    status: str = CREATED
    error: Optional[str] = None
    paused: bool = False
    canceled: bool = False
    messages: List[MessageMeta] = field(default_factory=list)
    seen_ids: Set[str] = field(default_factory=set)


_JOBS: Dict[str, ScanJob] = {}
_LOCK = threading.Lock()


# ---- window math ------------------------------------------------------------

def _shift_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    y = d.year + m // 12
    m = m % 12 + 1
    day = min(d.day, calendar.monthrange(y, m)[1])
    return date(y, m, day)


def _fmt(d: date) -> str:
    return d.strftime("%Y/%m/%d")


def build_windows(today: date, months: int, depth_months: int, window_months: int) -> List[Window]:
    """Windows covering [end - depth, end), newest first, where end = today - months."""
    end = _shift_months(today, -months)
    floor = _shift_months(end, -depth_months)
    windows: List[Window] = []
    cur = end
    while cur > floor:
        prev = _shift_months(cur, -window_months)
        if prev < floor:
            prev = floor
        windows.append(Window(after=_fmt(prev), before=_fmt(cur)))
        cur = prev
    return windows


# ---- job lifecycle ----------------------------------------------------------

def create_job(months: int, depth_months: int, window_months: Optional[int] = None) -> ScanJob:
    window_months = window_months or settings.scan_window_months
    windows = build_windows(date.today(), months, depth_months, window_months)
    job = ScanJob(id=uuid.uuid4().hex[:12], months=months, windows=windows)
    with _LOCK:
        _JOBS[job.id] = job
    return job


def get_job(job_id: str) -> Optional[ScanJob]:
    return _JOBS.get(job_id)


def remove_job(job_id: str) -> None:
    with _LOCK:
        _JOBS.pop(job_id, None)


def request_pause(job: ScanJob) -> None:
    job.paused = True


def request_cancel(job: ScanJob) -> None:
    job.canceled = True


# ---- aggregation ------------------------------------------------------------

def aggregate(months: int, messages: List[MessageMeta]) -> ScanResult:
    groups = categorize.summarize(messages)
    categories: List[CategoryGroup] = []
    total_count = 0
    total_size = 0
    for cat in categorize.CATEGORY_ORDER:
        if cat not in groups:
            continue
        senders = [
            SenderGroup(
                email=s["email"], name=s["name"], count=s["count"],
                size_bytes=s["size_bytes"], ids=s["ids"],
            )
            for s in groups[cat]["senders"].values()
        ]
        senders.sort(key=lambda s: s.size_bytes, reverse=True)
        cat_count = sum(s.count for s in senders)
        cat_size = sum(s.size_bytes for s in senders)
        total_count += cat_count
        total_size += cat_size
        categories.append(
            CategoryGroup(
                category=cat, count=cat_count, size_bytes=cat_size,
                deletable=cat in categorize.DELETABLE_CATEGORIES,
                is_people=cat in categorize.PEOPLE_CATEGORIES,
                senders=senders,
            )
        )
    return ScanResult(
        older_than_months=months, total_messages=total_count,
        total_size_bytes=total_size, categories=categories,
    )


def snapshot(job: ScanJob) -> dict:
    """Full job state + current (partial or final) aggregation, for the client."""
    return {
        "job_id": job.id,
        "status": job.status,
        "cursor": job.cursor,
        "total_windows": len(job.windows),
        "windows": [
            {"after": w.after, "before": w.before, "status": w.status,
             "count": w.count, "size_bytes": w.size_bytes}
            for w in job.windows
        ],
        "scan": aggregate(job.months, job.messages).model_dump(),
    }


# ---- processing (drives the SSE stream) -------------------------------------

def process(job: ScanJob, provider: MailProvider) -> Iterator[Tuple[str, dict]]:
    """Yield (event_name, data) tuples. Resumes from job.cursor."""
    job.status = RUNNING
    job.paused = False
    job.canceled = False

    # Optional Postgres persistence (opt-in). When on, each fully-scanned window is
    # saved as a batch and already-stored windows are served from the DB instead
    # of re-hitting Gmail. Imported lazily so memory-only mode never loads it.
    db_on = settings.db_enabled
    store = None
    provider_name = getattr(provider, "name", "provider")
    account = provider.account_email() if db_on else None
    if db_on and account:
        from . import store  # lazy import: keeps DB deps out of memory-only mode
    elif db_on:
        logger.warning("DB enabled but account email unavailable; scan will not be persisted")
        db_on = False

    try:
        while job.cursor < len(job.windows):
            if job.canceled:
                job.status = CANCELED
                yield "canceled", snapshot(job)
                return
            if job.paused:
                job.status = PAUSED
                yield "paused", snapshot(job)
                return

            w = job.windows[job.cursor]

            # Reuse a previously-persisted batch for this exact window (cache hit).
            if db_on:
                cached = store.load_batch(provider_name, account, w.after, w.before)
                if cached is not None:
                    for m in cached:
                        if m.id in job.seen_ids:
                            continue
                        job.seen_ids.add(m.id)
                        job.messages.append(m)
                        w.count += 1
                        w.size_bytes += m.size_bytes
                    w.status = "done"
                    job.cursor += 1
                    yield "window", {
                        "index": job.cursor - 1, "total_windows": len(job.windows),
                        "after": w.after, "before": w.before, "phase": "cached",
                        "window_total": w.count,
                    }
                    yield "partial", snapshot(job)
                    continue

            yield "window", {
                "index": job.cursor, "total_windows": len(job.windows),
                "after": w.after, "before": w.before, "phase": "searching",
            }

            query = provider.range_query(w.after, w.before)
            ids = [i for i in provider.search_message_ids(query) if i not in job.seen_ids]
            total = len(ids)
            yield "window", {
                "index": job.cursor, "total_windows": len(job.windows),
                "after": w.after, "before": w.before, "phase": "fetching",
                "window_total": total,
            }

            done = 0
            interrupted = False
            window_messages: List[MessageMeta] = []
            for batch in provider.iter_metadata(ids):
                for m in batch:
                    if m.id in job.seen_ids:
                        continue
                    job.seen_ids.add(m.id)
                    job.messages.append(m)
                    window_messages.append(m)
                    w.count += 1
                    w.size_bytes += m.size_bytes
                done += len(batch)
                yield "progress", {
                    "window_index": job.cursor, "total_windows": len(job.windows),
                    "window_done": done, "window_total": total,
                    "overall_messages": len(job.messages),
                }
                # Pause/cancel mid-window: safe to stop because resume re-runs the
                # same window and skips already-seen ids.
                if job.canceled or job.paused:
                    interrupted = True
                    break

            if interrupted:
                # Don't persist a partial window: a stored batch always means a
                # fully-scanned window, so resume simply re-fetches it.
                if job.canceled:
                    job.status = CANCELED
                    yield "canceled", snapshot(job)
                else:
                    job.status = PAUSED
                    yield "paused", snapshot(job)
                return

            w.status = "done"
            job.cursor += 1
            if db_on:
                store.save_batch(provider_name, account, w.after, w.before, window_messages)
            yield "partial", snapshot(job)

        job.status = DONE
        yield "result", snapshot(job)
    except RateLimitError:
        # Stop and wait for the user to continue manually. cursor is NOT advanced,
        # so resuming re-runs the current window and skips already-seen ids.
        job.status = RATE_LIMITED
        logger.warning(
            "Scan job %s rate-limited at window %d/%d; awaiting manual continue "
            "(%d messages so far)",
            job.id, job.cursor + 1, len(job.windows), len(job.messages),
        )
        yield "rate_limited", snapshot(job)
    except Exception as exc:  # surface to the client as an event, not a dead socket
        job.status = ERROR
        job.error = str(exc)
        logger.exception(
            "Scan job %s failed at window %d/%d: %s",
            job.id, job.cursor + 1, len(job.windows), exc,
        )
        yield "error", {"detail": str(exc)}
