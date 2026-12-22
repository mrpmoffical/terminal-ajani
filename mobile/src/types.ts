export type Role = "user" | "agent" | "remote" | "notice";

export interface ChatMessage {
  id: string;
  role: Role;
  text: string;
  ts: number;
  pending?: boolean;
  steps?: { label: string; ok?: boolean }[];
  image?: string;
  voice?: boolean;
  source?: string;
}

export interface ApprovalRequest {
  id: string;
  tool: string;
  category: string;
  category_label: string;
  summary: string;
  scope: string;
  risk: "low" | "medium" | "high" | "critical";
  risk_label: string;
  details: string;
  agent: string;
  timeout: number;
  receivedAt: number;
}

export interface TerminalInfo {
  id: string;
  name: string;
  shell: string;
  cwd: string;
  busy_with: string | null;
  lines: string[];
}

export interface Policy { category: string; label: string; policy: "ask" | "allow" | "deny" }
export interface Grant { category: string; scope: string }

export interface Hardware {
  cpu_pct: number;
  ram_pct: number;
  ram_used_gb: number;
  ram_total_gb: number;
  gpu: null | {
    name?: string; gpu_util_pct?: number | string; vram_total_gb?: number; vram_used_gb?: number;
    temp_c?: number | string; power_w?: number; power_limit_w?: number; driver?: string;
  };
  battery: null | { percent: number; plugged_in: boolean; minutes_left: number | null };
}

export type Conn = "connecting" | "online" | "offline";
