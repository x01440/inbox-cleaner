# Windowed scan with live progress (SSE)

Scanning a large mailbox is slow because every message needs a
`messages.get(format=metadata)` call to read its `sizeEstimate`. To make this
fast, scoped, and interruptible, the scan is:

1. **Split into time windows** (newest → oldest), each independently processed
   and checkpointed.
2. **Fetched in parallel** (several metadata batches at once).
3. **Streamed over SSE** so the UI shows a real progress bar and partial results.
4. **Pausable / resumable / cancelable**, and **scopeable** to a shorter period.

State lives in process memory (an in-memory job store), so stop/resume works
within a running backend. Surviving a backend restart would need persistence
(e.g. SQLite) — a deliberate follow-up, not implemented here.

## Job lifecycle

```
POST /api/scan/start {months, depth_months}  -> {job_id, windows[], total_windows}
GET  /api/scan/stream?job_id=...             -> SSE: window/progress/partial/result
POST /api/scan/pause?job_id=...              -> stops at the next safe point
GET  /api/scan/stream?job_id=... (again)     -> resumes from the current window
POST /api/scan/cancel?job_id=...             -> abandons the job
GET  /api/scan/snapshot?job_id=...           -> current partial/final results anytime
```

`months` = "older than N months" (newest boundary). `depth_months` = how far
back to scan from there. Windows are `scan_window_months` wide (default 1).

## Event protocol (SSE)

| `event:` | `data:` | Meaning |
|---|---|---|
| `window` | `{index,total_windows,after,before,phase,[window_total]}` | Starting a window (phase `searching` then `fetching`) |
| `progress` | `{window_index,total_windows,window_done,window_total,overall_messages}` | A metadata batch within the current window finished |
| `partial` | `<JobSnapshot>` | A window completed; snapshot has results so far |
| `result` | `<JobSnapshot>` | All windows done |
| `paused` | `<JobSnapshot>` | Stopped after a pause request |
| `rate_limited` | `<JobSnapshot>` | Stopped on a Gmail rate-limit/quota error; resume to continue |
| `canceled` | `<JobSnapshot>` | Stopped after a cancel request |
| `error` | `{detail}` | Failure surfaced as an event, not a dead socket |

`JobSnapshot = {job_id, status, cursor, total_windows, windows[], scan}` where
`scan` is the usual `ScanResult` aggregated over everything fetched so far.

## Pause / resume correctness

Pause, cancel, and a rate-limit stop are all handled the same way: the job halts
without advancing `job.cursor`, and resuming re-opens the stream to continue.
Pause and cancel are checked both between windows and inside the per-window
metadata loop, so they take effect quickly. Resume simply re-opens the stream:
`process()` re-enters at `job.cursor` (the un-finished window), re-runs its search
query, and **skips ids already in `job.seen_ids`** — so an interrupted window is
safely re-entered with no duplicated work and no double-counting.

## Backend pieces

- **`providers/base.py`** — `range_query(after, before)` (date-window query) and
  `iter_metadata()` (yields metadata per batch).
- **`providers/gmail.py`** — `range_query` builds `after:/before:` queries;
  `iter_metadata` runs `settings.metadata_workers` batches concurrently via a
  `ThreadPoolExecutor` with a per-thread Gmail service (the transport isn't
  thread-safe to share). Error handling in `_fetch_chunk`:
  - **Rate-limit/quota (429, 403 rateLimit/quota)** → **short-to-long**
    exponential backoff (~1, 2, 4, 8, 16, 32s) so a per-second burst recovers
    fast. Only after `rate_limit_max_retries` (default 6, up to a ~32s wait) do we
    set a shared stop flag, cancel not-yet-started batches, and raise
    `RateLimitError` — stopping the scan for a manual **Continue**. Resume
    re-runs the current window and skips already-seen ids.
  - **Transient (5xx)** → brief exponential backoff + jitter, retrying only the
    sub-requests that failed.
  - **Anything else (e.g. 403 permission)** → raised, never silently dropped.
- **`scanjobs.py`** — window math (`build_windows`), the in-memory job store,
  `process()` (the generator that drives the stream), `aggregate()` /
  `snapshot()`.
- **`routes.py`** — `start` / `stream` / `pause` / `cancel` / `snapshot`
  endpoints. `stream` resolves the provider first so an unauthenticated request
  gets a clean 401 before the 200 stream starts. The old blocking `/api/scan`
  remains as a fallback.

## Frontend pieces

- **`api.ts`** — `startScan`, `scanJobStream` (auto-closes on every terminal
  event so EventSource doesn't reconnect/restart), `pauseScan`, `cancelScan`,
  `snapshot`.
- **`App.tsx`** — a scan form (older-than months + go-back depth), job lifecycle
  (start/pause/resume/cancel), live partial results, and **optimistic removal**
  of trashed/archived ids from the displayed result (no rescan needed).
- **`components/ProgressBar.tsx`** — window `k / N` + within-window bar, with
  Pause/Resume/Cancel.
- **`components/WindowList.tsx`** — per-window checklist with counts + size.

## Settings

| Setting | Env var | Default |
|---|---|---|
| Window size (months) | `INBOX_SCAN_WINDOW_MONTHS` | `1` |
| Default go-back depth (months) | `INBOX_SCAN_DEFAULT_DEPTH_MONTHS` | `12` |
| Parallel metadata workers | `INBOX_METADATA_WORKERS` | `3` |
| Max retries (transient 5xx) | `INBOX_METADATA_MAX_RETRIES` | `5` |
| Rate-limit backoffs before stopping (exp ~1→32s) | `INBOX_RATE_LIMIT_MAX_RETRIES` | `6` |

## Testing

- `scanjobs.build_windows` — boundary/count assertions.
- `scanjobs.process` with a fake provider — event order, a pause→resume cycle,
  dedup, and final totals.
- HTTP: `POST /scan/start` → `GET /scan/stream` → `GET /scan/snapshot` with a
  fake provider asserts the event stream and final job state.

## Possible follow-ups

- **Persistence (SQLite)** so stop/resume survives a backend restart.
- **"Stop after N windows/messages"** as an explicit scope cap (pause already
  covers this manually).
- Adaptive concurrency (auto-lower workers when rate limits are seen).
