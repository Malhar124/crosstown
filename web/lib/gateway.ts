import type { UIMessage } from "ai";

/** The browser uses the address of the web app, which forwards to the gateway. See `next.config.ts`. */
export const GATEWAY =
  typeof window === "undefined" ? (process.env.GATEWAY_URL ?? "http://127.0.0.1:8000") : "/api";
const GRAFANA = process.env.NEXT_PUBLIC_GRAFANA_URL ?? "http://localhost:3001";

export type Target = "local" | "small" | "medium" | "large";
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
  chats: { id: string; title: string; updated_at: number; questions: number; district: string }[];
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
  /** null if the answer is not in its chat now: a newer answer replaced it, or the chat is deleted. */
  question_id: string | null;
  asked_at: number | null;
};
export type Month = {
  total: number;
  answered: Partial<Record<Target, number>>;
  /** A different model than the selected one gave the answer. */
  changed: number;
  unfinished: number;
  cost_usd: number;
};
export type Status = {
  dev: boolean;
  traces: boolean;
  /** Only in public mode. */
  public: {
    max_question: number;
    /** With a login. */
    keep_days: number;
    /** Without a login. */
    guest_days: number;
    /** A login is set up on this site. */
    login: boolean;
    signed_in: boolean;
  } | null;
  connected: boolean;
  /** The models that are set up. */
  models: Partial<Record<Target, string>>;
  available: Partial<Record<Target, boolean>>;
  /** Seconds until the next call is permitted. */
  retry_s: Partial<Record<Target, number>>;
};
export type Profile = {
  /** null without a login. */
  email: string | null;
  /** In the last 24 hours. */
  questions: number;
  /** null if this is not public mode. */
  limit: number | null;
  chats: number;
};
export type Costs = {
  /** The largest model, for the comparison. */
  target: Target;
  model: string;
  price: { version: string; input_usd: number; output_usd: number } | null;
  days: { day: string; requests: number; cost_usd: number; largest_usd: number }[];
};

export async function get<T>(path: string, headers?: HeadersInit): Promise<T> {
  const response = await fetch(GATEWAY + path, { cache: "no-store", headers });
  if (!response.ok) throw new Error(`The gateway gave status ${response.status} for ${path}`);
  return response.json();
}

/** The smallest model is first. */
export const SIZES: Target[] = ["local", "small", "medium", "large"];
export const LABEL: Record<Target, string> = { local: "Local", small: "Small", medium: "Medium", large: "Large" };

/** `failed`: models that failed during the present answer, before the gateway gives a new status. */
export function modelState(status: Status, failed: Target[] = []) {
  const ready = SIZES.filter((target) => status.models[target]);
  const cloud = ready.filter((target) => target !== "local");
  const closed = cloud.filter((t) => !status.connected || !status.available[t] || failed.includes(t));
  return {
    ready,
    closed,
    /** No cloud model can answer. */
    lost: closed.length === cloud.length,
    retry: cloud.length ? Math.min(...cloud.map((target) => status.retry_s[target] ?? 0)) : 0,
    /** The next larger model that can answer. */
    larger: (than: Target) => cloud.find((t) => SIZES.indexOf(t) > SIZES.indexOf(than) && !closed.includes(t)),
  };
}

/** The wait and the answer of each model, in percent of the longest request. So all rows have one scale. */
export function timeline(attempts: Attempt[], longestMs: number) {
  const percent = (ms: number) => (Math.max(0, ms) / longestMs) * 100;
  let last = 0;
  return attempts.map(({ target, outcome, first_token_ms, end_ms }) => {
    const first = first_token_ms ?? end_ms;
    const part = { target, cut: outcome !== "ok", wait: percent(first - last), answer: percent(end_ms - first) };
    last = end_ms;
    return part;
  });
}

/** The space before a unit does not break at the end of a line. */
export const seconds = (ms: number) => `${(ms / 1000).toFixed(1)}\u00a0s`;

export function dollars(usd: number): string {
  if (usd === 0) return "Free";
  if (usd < 0.00001) return "<\u00a0$0.00001";
  return `$${usd.toFixed(usd < 0.1 ? 5 : 2)}`;
}

/** Full percent below the cost with the largest model only. 0 if the router saves nothing. */
export const savedPercent = (cost: number, largest: number) =>
  largest > cost ? Math.floor((1 - cost / largest) * 100) : 0;

/** "groq/openai/gpt-oss-120b" is "gpt-oss-120b" in the UI. */
export const shortModel = (model: string) => model.split("/").at(-1)!.replace(/:free$/, "");
const PROVIDERS: Record<string, string> = { gemini: "Google", groq: "Groq", openrouter: "OpenRouter" };
/** The company that gets the question. A local model and a fake model have none. */
export const provider = (model: string) => PROVIDERS[model.split("/")[0]!];

/** The companies that get the questions, for the notice in public mode. */
export function providers({ models }: Status): string {
  const names = SIZES.flatMap((size) => provider(models[size] ?? "") ?? []);
  return new Intl.ListFormat("en").format(new Set(names));
}

export const days = (count: number) => (count === 1 ? "one day" : `${count} days`);
/** How long a chat of this visitor stays after its last question. Undefined if nothing deletes it. */
export const chatLife = ({ public: open }: Status) =>
  open ? days(open.signed_in ? open.keep_days : open.guest_days) : undefined;
export const canSignIn = ({ public: open }: Status) => Boolean(open?.login && !open.signed_in);

/** The gateway puts the result of a login that failed in the address of the Profile page. */
export function signInProblem(result: string | string[] | undefined): string | undefined {
  if (result === "failed") return "The sign-in did not work. Try it again.";
  if (result === "no-cookie") {
    return "The sign-in did not work, because your browser did not keep a cookie. Try it again. If it does not help, permit cookies for this site, or use a different browser.";
  }
}

/** The reason if the gateway refused the question, for example because of a limit. */
export function refusal(error: Error | undefined): string | undefined {
  try {
    const { detail } = JSON.parse(error?.message ?? "");
    return typeof detail === "string" ? detail : undefined;
  } catch {
    return undefined; // the gateway did not answer
  }
}

export function traceUrl(traceId: string): string {
  const tempo = { type: "tempo", uid: "tempo" };
  const pane = {
    datasource: "tempo",
    queries: [{ refId: "A", datasource: tempo, queryType: "traceql", query: traceId }],
    range: { from: "now-24h", to: "now" },
  };
  return `${GRAFANA}/explore?schemaVersion=1&orgId=1&panes=${encodeURIComponent(JSON.stringify({ t: pane }))}`;
}
