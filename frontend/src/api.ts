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
