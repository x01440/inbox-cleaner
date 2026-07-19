export interface Status {
  authenticated: boolean;
  email: string | null;
  older_than_months: number;
}

export interface SenderGroup {
  email: string;
  name: string;
  count: number;
  size_bytes: number;
  ids: string[];
}

export interface CategoryGroup {
  category: string;
  count: number;
  size_bytes: number;
  deletable: boolean;
  is_people: boolean;
  senders: SenderGroup[];
}

export interface ScanResult {
  older_than_months: number;
  total_messages: number;
  total_size_bytes: number;
  categories: CategoryGroup[];
}

export interface ActionResult {
  affected: number;
}

export type JobStatus =
  | "created"
  | "running"
  | "paused"
  | "rate_limited"
  | "done"
  | "canceled"
  | "error";

export interface JobWindow {
  after: string | null;
  before: string;
  status: "pending" | "done";
  count: number;
  size_bytes: number;
}

export interface JobSnapshot {
  job_id: string;
  status: JobStatus;
  cursor: number;
  total_windows: number;
  windows: JobWindow[];
  scan: ScanResult;
}

export interface ScanProgress {
  phase: "searching" | "fetching";
  windowIndex: number;
  totalWindows: number;
  windowDone: number;
  windowTotal: number;
  overallMessages: number;
}

export interface ScanParams {
  months?: number;
  depth_months?: number;
  window_months?: number;
}
