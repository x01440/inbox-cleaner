# Scan progress via Server-Sent Events (SSE)

The inbox scan can take a while on large mailboxes. To show a **real percentage
progress bar** (not just a spinner), the backend streams progress over SSE while
it fetches message metadata, then sends the final result as a stream event.

The old `GET /api/scan` (single blocking response) is kept as a fallback; the
streaming variant is `GET /api/scan/stream`.

## Flow

```
Client opens EventSource -> GET /api/scan/stream
  server: event: phase     data: {"phase":"searching"}         # total unknown yet
  server: event: phase     data: {"phase":"fetching","total":N}# denominator known
  server: event: progress  data: {"done":50,"total":N}
  server: event: progress  data: {"done":100,"total":N}
  ...
  server: event: result    data: {<full ScanResult JSON>}
  server: (stream ends; client MUST call es.close())
```

## Event protocol

| `event:` | `data:` payload | Meaning | UI effect |
|---|---|---|---|
| `phase` | `{"phase":"searching"}` | Collecting message IDs | Indeterminate "Finding messages…" |
| `phase` | `{"phase":"fetching","total":N}` | Total known, metadata starting | Switch to determinate `0 / N` |
| `progress` | `{"done":X,"total":N}` | A metadata batch finished | Update bar to `X/N` (%) |
| `result` | `{...ScanResult}` | Done | Render results, close EventSource |
| `error` | `{"detail":"..."}` | App-level failure mid-scan | Show error banner, close |

Each frame is written as `event: <name>\ndata: <json>\n\n`.

## Backend

- **`providers/base.py`** — new abstract `iter_metadata(ids) -> Iterator[List[MessageMeta]]`
  that yields one batch of metadata at a time. `fetch_metadata` becomes a concrete
  default that flattens `iter_metadata`, so non-streaming callers are unchanged.
- **`providers/gmail.py`** — the existing 50-per-batch metadata loop is moved into
  `iter_metadata`, yielding each batch as it completes. No new Gmail API calls.
- **`routes.py`**
  - `_build_scan_result(months, messages)` — shared aggregation used by both endpoints.
  - `GET /api/scan/stream` — returns a `StreamingResponse(media_type="text/event-stream")`
    driven by a sync generator (`_scan_events`) that runs in FastAPI's threadpool, so
    the blocking Google calls are safe. Emits `phase` → `progress*` → `result`, and any
    exception is emitted as an `error` event (not a dead socket).
  - Anti-buffering headers: `Cache-Control: no-cache`, `X-Accel-Buffering: no`.

## Frontend

- **`api.ts`** — `scanStream(handlers)` wraps `EventSource("/api/scan/stream")`,
  dispatches `phase`/`progress`/`result`/`error`, and returns a `cancel()` that closes
  the connection. It **closes on `result` and `error`** so EventSource doesn't
  auto-reconnect and re-run the whole scan.
- **`App.tsx`** — `progress` state `{phase, done, total}`; `doScan` opens the stream,
  updates the bar per event, calls `setScan` on `result`, and stores `cancel()` for
  cleanup (unmount / Disconnect / new scan).
- **`components/ProgressBar.tsx`** — determinate `<progress>` with `X / N (pct%)`,
  indeterminate variant during `searching`, plus a Cancel button.

## Auth & errors

- `EventSource` is GET-only and can't send headers, and it surfaces non-200 responses
  only as an opaque `onerror`. So the client only opens the stream when
  `status.authenticated` is true (precheck). Mid-scan Gmail failures are caught and
  emitted as an `error` event. Scanning is read-only, so retry/restart is always safe.

## Edge cases

- **Empty result (`total = 0`):** skip the loop, emit `result` immediately.
- **Searching phase** has no denominator → indeterminate bar, then switch.
- **StrictMode double-mount (dev):** `useEffect` cleanup calls `cancel()` to avoid a
  duplicate stream.
- **Very large mailbox:** long-lived request; if proxy timeouts ever bite, the
  fallback design is background-job + polling (out of scope here).

## Testing

- Backend: `curl -N http://localhost:8000/api/scan/stream` to eyeball raw frames;
  unit-test `_scan_events` with a fake provider yielding N/50 batches and assert the
  event order and that `done` reaches `total`.
- Frontend: mock `EventSource`; assert the bar reaches 100% and `close()` is called
  once on `result`.
