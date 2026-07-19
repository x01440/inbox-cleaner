import { useState } from "react";
import type { CategoryGroup, SenderGroup } from "../types";
import { formatBytes, formatCount } from "../format";

interface Props {
  group: CategoryGroup;
  busy: boolean;
  onTrashSenders: (senders: SenderGroup[], label: string) => void;
  onArchiveSenders: (senders: SenderGroup[], label: string) => void;
}

export function CategoryCard({ group, busy, onTrashSenders, onArchiveSenders }: Props) {
  const [open, setOpen] = useState(false);

  const actionForAll = () => {
    if (group.is_people) {
      onArchiveSenders(group.senders, `all ${group.category} mail`);
    } else if (group.deletable) {
      onTrashSenders(group.senders, `all ${group.category} mail`);
    }
  };

  return (
    <div className="card">
      <div className="card-head" onClick={() => setOpen((o) => !o)}>
        <div className="card-title">
          <span className="chevron">{open ? "▾" : "▸"}</span>
          <span className="cat-name">{group.category}</span>
          <span className="badge">{formatCount(group.count)} msgs</span>
          <span className="badge">{formatBytes(group.size_bytes)}</span>
        </div>
        <div className="card-actions" onClick={(e) => e.stopPropagation()}>
          {group.deletable && (
            <button className="danger" disabled={busy} onClick={actionForAll}>
              Trash all
            </button>
          )}
          {group.is_people && (
            <button className="primary" disabled={busy} onClick={actionForAll}>
              Archive all → people-archive
            </button>
          )}
        </div>
      </div>

      {open && (
        <table className="senders">
          <thead>
            <tr>
              <th>Sender</th>
              <th className="num">Messages</th>
              <th className="num">Size</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {group.senders.map((s) => (
              <tr key={s.email || s.name}>
                <td>
                  <div className="sender-name">{s.name || s.email || "(unknown)"}</div>
                  <div className="sender-email">{s.email}</div>
                </td>
                <td className="num">{formatCount(s.count)}</td>
                <td className="num">{formatBytes(s.size_bytes)}</td>
                <td className="num">
                  {group.deletable && (
                    <button
                      className="danger small"
                      disabled={busy}
                      onClick={() => onTrashSenders([s], s.email || s.name)}
                    >
                      Trash
                    </button>
                  )}
                  {group.is_people && (
                    <button
                      className="primary small"
                      disabled={busy}
                      onClick={() => onArchiveSenders([s], s.email || s.name)}
                    >
                      Archive
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
