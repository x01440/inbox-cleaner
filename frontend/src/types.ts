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

export interface ScanProgress {
  phase: "searching" | "fetching";
  done: number;
  total: number;
}
