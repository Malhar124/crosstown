import type { UIMessage } from "ai";

export const GATEWAY = process.env.NEXT_PUBLIC_GATEWAY_URL ?? "http://127.0.0.1:8000";
const GRAFANA = process.env.NEXT_PUBLIC_GRAFANA_URL ?? "http://localhost:3001";

export type Target = "local" | "api";
export type Mode = "auto" | Target;

/** `district` is null until the local model finds it. `words` are the reason for the selection. */
export type Place = { district: string | null; building: string; words: string[] };
/** A message from before the districts has no place. */
export type RouteData = { target: Target; model: string; score: number; reason: string; place?: Place };
export type NoticeData = {
  target: Target;
  kind: "failed" | "skipped" | "interrupted";
  tokens: number;
  text: string;
};
export type UsageData = {
  requestId: string;
  outcome: "ok" | "stopped" | "failed";
  costUsd: number;
  firstTokenMs: number | null;
  totalMs: number;
  outputTokens: number;
  score: number;
  cut: boolean;
  traceId: string;
};
export type ChatMessage = UIMessage<unknown, { route: RouteData; notice: NoticeData; usage: UsageData }>;

export type ChatList = {
  chats: { id: string; title: string; updated_at: number; questions: number }[];
  more: boolean;
};

export type Attempt = {
  target: Target;
  outcome: "ok" | "stopped" | NoticeData["kind"];
  start_ms: number;
  first_token_ms: number | null;
  end_ms: number;
  output_tokens: number;
};
export type RequestRow = {
  id: string;
  chat_id: string;
  created_at: number;
  query: string;
  selected: Target;
  answered: Target | null;
  outcome: UsageData["outcome"];
  total_ms: number;
  cost_usd: number;
  attempts: Attempt[];
  /** null for a deleted chat, or until the local model finds the district. */
  district: string | null;
  building: string | null;
};
export type Month = {
  total: number;
  local: number;
  api: number;
  api_local: number;
  local_api: number;
  unfinished: number;
  cost_usd: number;
};
export type Status = {
  dev: boolean;
  traces: boolean;
  connected: boolean;
  available: Record<Target, boolean>;
  /** Seconds until the next call is permitted. */
  retry_s: Record<Target, number>;
};
export type Costs = {
  model: string;
  price: { version: string; input_usd: number; output_usd: number } | null;
  days: { day: string; requests: number; cost_usd: number; api_only_usd: number }[];
};

export async function get<T>(path: string): Promise<T> {
  const response = await fetch(GATEWAY + path, { cache: "no-store" });
  if (!response.ok) throw new Error(`The gateway gave status ${response.status} for ${path}`);
  return response.json();
}

export const NAME: Record<Target, string> = { local: "Local model", api: "Cloud model" };

export const seconds = (ms: number) => `${(ms / 1000).toFixed(1)} s`;

export function dollars(usd: number): string {
  if (usd === 0) return "Free";
  if (usd < 0.00001) return "< $0.00001";
  return `$${usd.toFixed(usd < 0.1 ? 5 : 2)}`;
}

/** "groq/openai/gpt-oss-120b" is "gpt-oss-120b" in the UI. */
export const shortModel = (model: string) => model.split("/").at(-1) ?? model;

export function traceUrl(traceId: string): string {
  const tempo = { type: "tempo", uid: "tempo" };
  const pane = {
    datasource: "tempo",
    queries: [{ refId: "A", datasource: tempo, queryType: "traceql", query: traceId }],
    range: { from: "now-24h", to: "now" },
  };
  return `${GRAFANA}/explore?schemaVersion=1&orgId=1&panes=${encodeURIComponent(JSON.stringify({ t: pane }))}`;
}
