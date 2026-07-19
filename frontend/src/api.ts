import type { ActionResult, JobSnapshot, ScanParams, ScanResult, Status } from "./types";

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(`${res.status}: ${detail}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  status: () => fetch("/api/status").then(json<Status>),

  login: () => fetch("/api/auth/login", { method: "POST" }).then(json<Status>),

  logout: () => fetch("/api/auth/logout", { method: "POST" }).then(json<Status>),

  // Blocking single-window scan (kept as a fallback; UI uses the job flow).
  scan: (months?: number) => {
    const q = months != null ? `?months=${months}` : "";
    return fetch(`/api/scan${q}`).then(json<ScanResult>);
  },

  startScan: (params: ScanParams) =>
    fetch("/api/scan/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(params),
    }).then(json<JobSnapshot>),

  pauseScan: (jobId: string) =>
    fetch(`/api/scan/pause?job_id=${jobId}`, { method: "POST" }).then(json),

  cancelScan: (jobId: string) =>
    fetch(`/api/scan/cancel?job_id=${jobId}`, { method: "POST" }).then(json),

  snapshot: (jobId: string) =>
    fetch(`/api/scan/snapshot?job_id=${jobId}`).then(json<JobSnapshot>),

  trash: (ids: string[]) =>
    fetch("/api/trash", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids }),
    }).then(json<ActionResult>),

  archivePeople: (ids: string[]) =>
    fetch("/api/archive-people", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids }),
    }).then(json<ActionResult>),
};

interface WindowEvent {
  index: number;
  total_windows: number;
  after: string | null;
  before: string;
  phase: string;
  window_total?: number;
}

interface ProgressEvent {
  window_index: number;
  total_windows: number;
  window_done: number;
  window_total: number;
  overall_messages: number;
}

interface StreamHandlers {
  onWindow: (d: WindowEvent) => void;
  onProgress: (d: ProgressEvent) => void;
  onPartial: (s: JobSnapshot) => void;
  onResult: (s: JobSnapshot) => void;
  onPaused: (s: JobSnapshot) => void;
  onRateLimited: (s: JobSnapshot) => void;
  onCanceled: (s: JobSnapshot) => void;
  onError: (msg: string) => void;
}

/**
 * Open an SSE connection to a scan job and dispatch its events. Returns a
 * cancel() that closes the connection. The stream is closed automatically on
 * every terminal event (result/paused/canceled/error) so EventSource does not
 * auto-reconnect and restart processing.
 */
export function scanJobStream(jobId: string, handlers: StreamHandlers): () => void {
  const es = new EventSource(`/api/scan/stream?job_id=${jobId}`);
  const close = () => es.close();
  const parse = (e: Event) => JSON.parse((e as MessageEvent).data);

  es.addEventListener("window", (e) => handlers.onWindow(parse(e)));
  es.addEventListener("progress", (e) => handlers.onProgress(parse(e)));
  es.addEventListener("partial", (e) => handlers.onPartial(parse(e)));
  es.addEventListener("result", (e) => {
    handlers.onResult(parse(e));
    close();
  });
  es.addEventListener("paused", (e) => {
    handlers.onPaused(parse(e));
    close();
  });
  es.addEventListener("rate_limited", (e) => {
    handlers.onRateLimited(parse(e));
    close();
  });
  es.addEventListener("canceled", (e) => {
    handlers.onCanceled(parse(e));
    close();
  });
  es.addEventListener("error", (e) => {
    const data = (e as MessageEvent).data;
    if (data) {
      try {
        handlers.onError(JSON.parse(data).detail ?? String(data));
      } catch {
        handlers.onError(String(data));
      }
    } else {
      handlers.onError("Scan connection failed. Is the backend running and are you connected?");
    }
    close();
  });

  return close;
}
