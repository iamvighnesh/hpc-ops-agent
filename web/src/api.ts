// Types and fetchers for the hpc-ops HTTP API (agent/src/hpc_ops/api.py).

import { readEvents } from "./sse";

export type Health = "attention" | "warning" | "ok" | "unknown";
export type Severity = "high" | "medium";

export interface ClusterCard {
  name: string;
  backend: string | null;
  simulated: boolean;
  health: Health;
  // null when the tool that provides the number failed or is not available.
  pendingWorkloads: number | null;
  gpusAllocated: number | null;
  gpusTotal: number | null;
  // The data time the tools report; scenarios have a fixed clock.
  dataAsOf: string | null;
  notCovered: string[];
  failed: string[];
}

export interface AttentionItem {
  id: string;
  cluster: string;
  severity: Severity;
  rule: string;
  title: string;
  detail: string;
  question: string;
}

export interface Fleet {
  asOf: string;
  durationMs: number;
  intervalSeconds: number;
  lastError: string | null;
  clusters: ClusterCard[];
  attention: AttentionItem[];
}

/** One cluster as GET /api/clusters (the list_clusters tool) reports it. */
export interface ClusterInfo {
  name: string;
  backend: string;
  provider?: string;
  region?: string;
  simulated: boolean;
  unavailableTools?: string[];
}

export async function fetchClusters(signal?: AbortSignal): Promise<ClusterInfo[]> {
  const response = await fetch("/api/clusters", { signal, headers: { Accept: "application/json" } });
  if (!response.ok) throw new Error(`The API answered ${response.status}: ${await errorDetail(response)}`);
  return ((await response.json()) as { clusters: ClusterInfo[] }).clusters;
}

export type FleetResult =
  | { kind: "ok"; fleet: Fleet }
  // The first sweep has not finished; try again after retryAfterSeconds.
  | { kind: "warming"; retryAfterSeconds: number; detail: string }
  // The server runs with --no-sweep.
  | { kind: "off" }
  | { kind: "error"; message: string };

export async function fetchFleet(signal?: AbortSignal): Promise<FleetResult> {
  let response: Response;
  try {
    response = await fetch("/api/fleet", { signal, headers: { Accept: "application/json" } });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    return { kind: "error", message: "The HPCOps API is not reachable." };
  }
  if (response.ok) {
    return { kind: "ok", fleet: (await response.json()) as Fleet };
  }
  if (response.status === 404) {
    return { kind: "off" };
  }
  if (response.status === 503) {
    const retry = Number(response.headers.get("Retry-After") ?? "5");
    return {
      kind: "warming",
      retryAfterSeconds: Number.isFinite(retry) && retry > 0 ? retry : 5,
      detail: await errorDetail(response),
    };
  }
  return { kind: "error", message: `The API answered ${response.status}: ${await errorDetail(response)}` };
}

async function errorDetail(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail)) {
      return body.detail.map((d: { msg?: unknown }) => String(d.msg ?? "invalid request")).join("; ");
    }
    return response.statusText;
  } catch {
    return response.statusText;
  }
}

// POST /api/ask streams these events; see agent/src/hpc_ops/api.py.

export type Mode = "single" | "multi";

export interface AskRequest {
  question: string;
  mode?: Mode;
  // Omitted means every cluster the server serves.
  clusters?: string[];
}

export interface RunStarted {
  runId: string;
  mode: Mode;
  model: string;
  backend: string;
  clusters: string[] | null;
}

export interface ToolEvent {
  agent: string;
  name: string;
  arguments: Record<string, unknown>;
  isError: boolean;
}

export interface Answer {
  runId: string;
  outcome: string;
  answer: string;
  turns: number;
  usage: { inputTokens: number; outputTokens: number };
  recorded: boolean;
}

export type AskEvent =
  | { type: "run"; data: RunStarted }
  | { type: "tool"; data: ToolEvent }
  | { type: "answer"; data: Answer }
  | { type: "error"; data: { message: string } };

const ASK_EVENTS = new Set(["run", "tool", "answer", "error"]);

/** Starts a run and yields its events. Errors before the stream become an error event. */
export async function* streamAsk(request: AskRequest, signal: AbortSignal): AsyncGenerator<AskEvent> {
  let response: Response;
  try {
    response = await fetch("/api/ask", {
      method: "POST",
      signal,
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify(request),
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    yield { type: "error", data: { message: "The HPCOps API is not reachable." } };
    return;
  }
  if (!response.ok || !response.body) {
    yield { type: "error", data: { message: `The API answered ${response.status}: ${await errorDetail(response)}` } };
    return;
  }
  for await (const event of readEvents(response.body)) {
    if (!ASK_EVENTS.has(event.event)) continue;
    yield { type: event.event, data: JSON.parse(event.data) } as AskEvent;
  }
}
