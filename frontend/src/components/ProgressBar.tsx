import type { ScanProgress } from "../types";
import { formatCount } from "../format";

interface Props {
  progress: ScanProgress;
  onCancel: () => void;
}

export function ProgressBar({ progress, onCancel }: Props) {
  const { phase, done, total } = progress;
  const searching = phase === "searching";
  const pct = total > 0 ? Math.round((done / total) * 100) : 0;

  return (
    <div className="progress-wrap">
      <div className="progress-row">
        <span className="progress-label">
          {searching
            ? "Finding messages…"
            : `Scanning ${formatCount(done)} / ${formatCount(total)} (${pct}%)`}
        </span>
        <button className="ghost small" onClick={onCancel}>
          Cancel
        </button>
      </div>
      {searching ? (
        <div className="bar indeterminate">
          <div className="bar-indet-fill" />
        </div>
      ) : (
        <progress className="bar" value={done} max={total || 1} />
      )}
    </div>
  );
}
