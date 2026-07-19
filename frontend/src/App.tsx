import { useEffect, useRef, useState } from "react";
import { api, scanJobStream } from "./api";
import type {
  JobSnapshot,
  JobStatus,
  JobWindow,
  ScanProgress,
  ScanResult,
  SenderGroup,
  Status,
} from "./types";
import { formatBytes, formatCount } from "./format";
import { CategoryCard } from "./components/CategoryCard";
import { ProgressBar } from "./components/ProgressBar";
import { WindowList } from "./components/WindowList";

interface JobState {
  id: string;
  status: JobStatus;
  cursor: number;
  totalWindows: number;
  windows: JobWindow[];
}

const DEPTH_OPTIONS = [
  { label: "3 months", value: 3 },
  { label: "6 months", value: 6 },
  { label: "1 year", value: 12 },
  { label: "2 years", value: 24 },
  { label: "Everything", value: 240 },
];

/** Drop the given message ids from a scan result, recomputing tallies. */
function removeIds(scan: ScanResult, ids: string[]): ScanResult {
  const gone = new Set(ids);
  const categories = scan.categories
    .map((c) => {
      const senders = c.senders
        .map((s) => {
          const keptIds = s.ids.filter((id) => !gone.has(id));
          const kept = keptIds.length;
          return {
            ...s,
            ids: keptIds,
            count: s.count - (s.ids.length - kept),
            size_bytes: s.ids.length ? Math.round((s.size_bytes * kept) / s.ids.length) : 0,
          };
        })
        .filter((s) => s.ids.length > 0);
      const count = senders.reduce((a, s) => a + s.count, 0);
      const size_bytes = senders.reduce((a, s) => a + s.size_bytes, 0);
      return { ...c, senders, count, size_bytes };
    })
    .filter((c) => c.count > 0);
  return {
    ...scan,
    categories,
    total_messages: categories.reduce((a, c) => a + c.count, 0),
    total_size_bytes: categories.reduce((a, c) => a + c.size_bytes, 0),
  };
}

export function App() {
  const [status, setStatus] = useState<Status | null>(null);
  const [scan, setScan] = useState<ScanResult | null>(null);
  const [job, setJob] = useState<JobState | null>(null);
  const [progress, setProgress] = useState<ScanProgress | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [months, setMonths] = useState(3);
  const [depthMonths, setDepthMonths] = useState(12);
  const cancelRef = useRef<null | (() => void)>(null);

  useEffect(() => {
    api
      .status()
      .then((s) => {
        setStatus(s);
        setMonths(s.older_than_months);
      })
      .catch((e) => setError(String(e)));
    return () => cancelRef.current?.();
  }, []);

  const run = async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError(String(e));
      return undefined;
    } finally {
      setBusy(false);
    }
  };

  const applySnapshot = (s: JobSnapshot) => {
    setJob({
      id: s.job_id,
      status: s.status,
      cursor: s.cursor,
      totalWindows: s.total_windows,
      windows: s.windows,
    });
    setScan(s.scan);
  };

  const openStream = (jobId: string) => {
    cancelRef.current = scanJobStream(jobId, {
      onWindow: (d) =>
        setProgress((cur) => ({
          phase: d.phase === "fetching" ? "fetching" : "searching",
          windowIndex: d.index,
          totalWindows: d.total_windows,
          windowDone: 0,
          windowTotal: d.window_total ?? 0,
          overallMessages: cur?.overallMessages ?? 0,
        })),
      onProgress: (d) =>
        setProgress({
          phase: "fetching",
          windowIndex: d.window_index,
          totalWindows: d.total_windows,
          windowDone: d.window_done,
          windowTotal: d.window_total,
          overallMessages: d.overall_messages,
        }),
      onPartial: (s) => applySnapshot(s),
      onResult: (s) => {
        applySnapshot(s);
        setProgress(null);
        setBusy(false);
        cancelRef.current = null;
        setNotice("Scan complete.");
      },
      onPaused: (s) => {
        applySnapshot(s);
        setBusy(false);
        cancelRef.current = null;
      },
      onRateLimited: (s) => {
        applySnapshot(s);
        setBusy(false);
        cancelRef.current = null;
        setError(
          "Gmail rate limit reached — scan stopped to avoid exceeding your quota. " +
            "Wait a minute for the quota to reset, then click Continue. " +
            "Partial results so far are shown below.",
        );
      },
      onCanceled: (s) => {
        applySnapshot(s);
        setProgress(null);
        setBusy(false);
        cancelRef.current = null;
        setNotice("Scan canceled.");
      },
      onError: (msg) => {
        setError(msg);
        setProgress(null);
        setBusy(false);
        cancelRef.current = null;
      },
    });
  };

  const connect = () => run(async () => setStatus(await api.login()));
  const disconnect = () =>
    run(async () => {
      cancelRef.current?.();
      cancelRef.current = null;
      setProgress(null);
      setJob(null);
      setScan(null);
      setStatus(await api.logout());
    });

  const startScan = async () => {
    setError(null);
    setNotice(null);
    setBusy(true);
    setScan(null);
    setProgress({
      phase: "searching",
      windowIndex: 0,
      totalWindows: 0,
      windowDone: 0,
      windowTotal: 0,
      overallMessages: 0,
    });
    try {
      const snap = await api.startScan({ months, depth_months: depthMonths });
      applySnapshot(snap);
      setProgress((cur) => (cur ? { ...cur, totalWindows: snap.total_windows } : cur));
      openStream(snap.job_id);
    } catch (e) {
      setError(String(e));
      setBusy(false);
      setProgress(null);
    }
  };

  const pause = async () => {
    if (!job) return;
    await run(() => api.pauseScan(job.id));
    // The open stream emits `paused` and updates state.
  };

  const resume = () => {
    if (!job) return;
    setBusy(true);
    setError(null);
    setProgress({
      phase: "searching",
      windowIndex: job.cursor,
      totalWindows: job.totalWindows,
      windowDone: 0,
      windowTotal: 0,
      overallMessages: scan?.total_messages ?? 0,
    });
    openStream(job.id);
  };

  const cancel = async () => {
    if (!job) return;
    const streamOpen = cancelRef.current != null;
    await api.cancelScan(job.id).catch(() => undefined);
    if (!streamOpen) {
      // Paused (no open stream) — clear locally.
      setJob(null);
      setProgress(null);
      setBusy(false);
      setNotice("Scan canceled.");
    }
  };

  const collectIds = (senders: SenderGroup[]) => senders.flatMap((s) => s.ids);

  const trashSenders = async (senders: SenderGroup[], label: string) => {
    const ids = collectIds(senders);
    if (
      !confirm(
        `Move ${formatCount(ids.length)} message(s) from ${label} to Trash?\n\nThey stay recoverable in Gmail Trash for 30 days.`,
      )
    )
      return;
    await run(async () => {
      const res = await api.trash(ids);
      setScan((cur) => (cur ? removeIds(cur, ids) : cur));
      setNotice(`Moved ${formatCount(res.affected)} message(s) to Trash.`);
    });
  };

  const archiveSenders = async (senders: SenderGroup[], label: string) => {
    const ids = collectIds(senders);
    if (
      !confirm(
        `Archive ${formatCount(ids.length)} message(s) from ${label}?\n\nThey leave the inbox and get the people-archive label.`,
      )
    )
      return;
    await run(async () => {
      const res = await api.archivePeople(ids);
      setScan((cur) => (cur ? removeIds(cur, ids) : cur));
      setNotice(`Archived ${formatCount(res.affected)} message(s) to people-archive.`);
    });
  };

  const running = job?.status === "running";
  const paused = job?.status === "paused";
  const rateLimited = job?.status === "rate_limited";
  const stopped = paused || rateLimited; // stopped but continuable
  const active = running || stopped;

  return (
    <div className="app">
      <header className="topbar">
        <h1>📬 Inbox Cleaner</h1>
        <div className="auth">
          {status?.authenticated ? (
            <>
              <span className="email">{status.email}</span>
              <button className="ghost" disabled={busy} onClick={disconnect}>
                Disconnect
              </button>
            </>
          ) : (
            <button className="primary" disabled={busy} onClick={connect}>
              Connect Gmail
            </button>
          )}
        </div>
      </header>

      {error && <div className="banner error">{error}</div>}
      {notice && <div className="banner notice">{notice}</div>}

      {status?.authenticated && (
        <section className="controls">
          {!active && (
            <div className="scan-form">
              <label>
                Older than{" "}
                <input
                  type="number"
                  min={0}
                  value={months}
                  onChange={(e) => setMonths(Number(e.target.value))}
                />{" "}
                months
              </label>
              <label>
                Go back{" "}
                <select value={depthMonths} onChange={(e) => setDepthMonths(Number(e.target.value))}>
                  {DEPTH_OPTIONS.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              </label>
              <button className="primary" disabled={busy} onClick={startScan}>
                {busy ? "Working…" : scan ? "New scan" : "Scan inbox"}
              </button>
            </div>
          )}

          {progress && (
            <ProgressBar
              progress={progress}
              paused={stopped}
              resumeLabel={rateLimited ? "Continue" : "Resume"}
              onPause={pause}
              onResume={resume}
              onCancel={cancel}
            />
          )}

          {job && (
            <WindowList windows={job.windows} cursor={job.cursor} status={job.status} />
          )}
        </section>
      )}

      {scan && (
        <section className="results">
          <div className="totals">
            <div>
              <div className="big">{formatCount(scan.total_messages)}</div>
              <div className="small-label">
                messages {active ? "found so far" : `≥ ${scan.older_than_months} months old`}
              </div>
            </div>
            <div>
              <div className="big">{formatBytes(scan.total_size_bytes)}</div>
              <div className="small-label">total space</div>
            </div>
          </div>

          {scan.categories.map((g) => (
            <CategoryCard
              key={g.category}
              group={g}
              busy={busy}
              onTrashSenders={trashSenders}
              onArchiveSenders={archiveSenders}
            />
          ))}
        </section>
      )}

      {!status && <div className="banner notice">Loading…</div>}
    </div>
  );
}
