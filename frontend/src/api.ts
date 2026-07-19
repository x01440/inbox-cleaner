import type { ActionResult, ScanResult, Status } from "./types";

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

  scan: (months?: number) => {
    const q = months != null ? `?months=${months}` : "";
    return fetch(`/api/scan${q}`).then(json<ScanResult>);
  },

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

interface StreamHandlers {
  onPhase: (p: { phase: string; total?: number }) => void;
  onProgress: (p: { done: number; total: number }) => void;
  onResult: (r: ScanResult) => void;
  onError: (msg: string) => void;
}

/**
 * Open an SSE connection to /api/scan/stream. Returns a cancel() that closes it.
 * The connection is closed automatically on `result` and on `error` so the
 * browser's EventSource does not auto-reconnect and re-run the whole scan.
 */
export function scanStream(handlers: StreamHandlers): () => void {
  const es = new EventSource("/api/scan/stream");
  const close = () => es.close();

  es.addEventListener("phase", (e) => handlers.onPhase(JSON.parse((e as MessageEvent).data)));
  es.addEventListener("progress", (e) =>
    handlers.onProgress(JSON.parse((e as MessageEvent).data)),
  );
  es.addEventListener("result", (e) => {
    handlers.onResult(JSON.parse((e as MessageEvent).data));
    close();
  });
  // Fires for BOTH our server-sent `error` event (has .data) and native
  // transport failures (no .data). Distinguish by whether data is present.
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
