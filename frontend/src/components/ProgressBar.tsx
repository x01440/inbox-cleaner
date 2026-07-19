import type { ScanProgress } from "../types";
import { formatCount } from "../format";

interface Props {
  progress: ScanProgress;
  paused: boolean;
  resumeLabel?: string;
  onPause: () => void;
  onResume: () => void;
  onCancel: () => void;
}

export function ProgressBar({
  progress,
  paused,
  resumeLabel = "Resume",
  onPause,
  onResume,
  onCancel,
}: Props) {
  const { phase, windowIndex, totalWindows, windowDone, windowTotal, overallMessages } = progress;
  const searching = phase === "searching";
  const pct = windowTotal > 0 ? Math.round((windowDone / windowTotal) * 100) : 0;

  return (
    <div className="progress-wrap">
      <div className="progress-row">
        <span className="progress-label">
          {paused ? (resumeLabel === "Continue" ? "Rate-limited — " : "Paused — ") : ""}
          Window {Math.min(windowIndex + 1, totalWindows)} of {totalWindows}
          {searching
            ? " · finding messages…"
            : ` · ${formatCount(windowDone)} / ${formatCount(windowTotal)} (${pct}%)`}
          {" · "}
          {formatCount(overallMessages)} scanned so far
        </span>
        <span className="progress-actions">
          {paused ? (
            <button className="primary small" onClick={onResume}>
              {resumeLabel}
            </button>
          ) : (
            <button className="ghost small" onClick={onPause}>
              Pause
            </button>
          )}
          <button className="ghost small" onClick={onCancel}>
            Cancel
          </button>
        </span>
      </div>
      {searching && !paused ? (
        <div className="bar indeterminate">
          <div className="bar-indet-fill" />
        </div>
      ) : (
        <progress className="bar" value={windowDone} max={windowTotal || 1} />
      )}
    </div>
  );
}
