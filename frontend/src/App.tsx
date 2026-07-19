import { useEffect, useState } from "react";
import { api } from "./api";
import type { ScanResult, SenderGroup, Status } from "./types";
import { formatBytes, formatCount } from "./format";
import { CategoryCard } from "./components/CategoryCard";

export function App() {
  const [status, setStatus] = useState<Status | null>(null);
  const [scan, setScan] = useState<ScanResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    api.status().then(setStatus).catch((e) => setError(String(e)));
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

  const connect = () => run(async () => setStatus(await api.login()));
  const disconnect = () =>
    run(async () => {
      setStatus(await api.logout());
      setScan(null);
    });

  const doScan = () =>
    run(async () => {
      setNotice("Scanning your inbox… this can take a bit for large mailboxes.");
      const result = await api.scan();
      setScan(result);
      setNotice(null);
    });

  const collectIds = (senders: SenderGroup[]) => senders.flatMap((s) => s.ids);

  const trashSenders = async (senders: SenderGroup[], label: string) => {
    const ids = collectIds(senders);
    if (!confirm(`Move ${formatCount(ids.length)} message(s) from ${label} to Trash?\n\nThey stay recoverable in Gmail Trash for 30 days.`))
      return;
    await run(async () => {
      const res = await api.trash(ids);
      setNotice(`Moved ${formatCount(res.affected)} message(s) to Trash.`);
      setScan(await api.scan());
    });
  };

  const archiveSenders = async (senders: SenderGroup[], label: string) => {
    const ids = collectIds(senders);
    if (!confirm(`Archive ${formatCount(ids.length)} message(s) from ${label}?\n\nThey leave the inbox and get the people-archive label.`))
      return;
    await run(async () => {
      const res = await api.archivePeople(ids);
      setNotice(`Archived ${formatCount(res.affected)} message(s) to people-archive.`);
      setScan(await api.scan());
    });
  };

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
          <p>
            Scanning messages <strong>{status.older_than_months} months or older</strong>. Commercial
            groups can be trashed; mail from people can be archived.
          </p>
          <button className="primary" disabled={busy} onClick={doScan}>
            {busy ? "Working…" : scan ? "Rescan" : "Scan inbox"}
          </button>
        </section>
      )}

      {scan && (
        <section className="results">
          <div className="totals">
            <div>
              <div className="big">{formatCount(scan.total_messages)}</div>
              <div className="small-label">messages ≥ {scan.older_than_months} months old</div>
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
