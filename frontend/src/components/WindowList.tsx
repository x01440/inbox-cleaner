import type { JobWindow } from "../types";
import { formatBytes, formatCount } from "../format";

interface Props {
  windows: JobWindow[];
  cursor: number;
  status: string;
}

/** Compact checklist of scan windows (newest first) with per-window results. */
export function WindowList({ windows, cursor, status }: Props) {
  return (
    <details className="windows" open={status === "running" || status === "paused"}>
      <summary>
        Windows ({windows.filter((w) => w.status === "done").length}/{windows.length} done)
      </summary>
      <ul>
        {windows.map((w, i) => {
          const current = i === cursor && (status === "running" || status === "paused");
          const cls = w.status === "done" ? "done" : current ? "current" : "pending";
          return (
            <li key={`${w.after}-${w.before}`} className={`window ${cls}`}>
              <span className="win-mark">{w.status === "done" ? "✓" : current ? "▸" : "•"}</span>
              <span className="win-range">
                {w.after ?? "—"} → {w.before}
              </span>
              <span className="win-stat">
                {w.status === "done"
                  ? `${formatCount(w.count)} · ${formatBytes(w.size_bytes)}`
                  : current
                  ? "scanning…"
                  : "pending"}
              </span>
            </li>
          );
        })}
      </ul>
    </details>
  );
}
