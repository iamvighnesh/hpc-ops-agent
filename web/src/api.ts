// Types and fetchers for the hpc-ops HTTP API (agent/src/hpc_ops/api.py).

import { apiFetch } from "./auth";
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
  const response = await apiFetch("/api/clusters", { signal, headers: { Accept: "application/json" } });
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
    response = await apiFetch("/api/fleet", { signal, headers: { Accept: "application/json" } });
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

// Sent as each tool call begins; its tool event carries the same id when it ends.
export interface ToolStart {
  id: string;
  agent: string;
  name: string;
  arguments: Record<string, unknown>;
}

export interface ToolEvent {
  // Set on streamed events (the same id as the call's tool_start); recorded runs have none.
  id?: string;
  agent: string;
  name: string;
  arguments: Record<string, unknown>;
  isError: boolean;
  // Only recorded runs carry the tool's output text.
  output?: string | null;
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
  | { type: "tool_start"; data: ToolStart }
  | { type: "tool"; data: ToolEvent }
  | { type: "answer"; data: Answer }
  | { type: "error"; data: { message: string } };

const ASK_EVENTS = new Set(["run", "tool_start", "tool", "answer", "error"]);

/** Starts a run and yields its events. Errors before the stream become an error event. */
export async function* streamAsk(request: AskRequest, signal: AbortSignal): AsyncGenerator<AskEvent> {
  let response: Response;
  try {
    response = await apiFetch("/api/ask", {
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

// GET /api/runs and GET /api/runs/{runId} read the run file; see agent/src/hpc_ops/runs.py.

export interface RunSummary {
  runId: string;
  startedAt: string | null;
  question: string;
  outcome: string | null;
  mode: Mode;
  // null: the run could read every cluster the server served.
  clusters: string[] | null;
  model: string | null;
  agentVersion: string | null;
  toolCalls: number;
}

export interface RunPage {
  runs: RunSummary[];
  // The runId to pass as `before` for the next page; null on the last page.
  next: string | null;
}

export interface RecordedTool {
  agent: string;
  name: string;
  arguments: Record<string, unknown>;
  // null: the run ended before the call returned.
  isError: boolean | null;
  output: string | null;
}

export interface RunDetail extends RunSummary {
  answer: string | null;
  turns: number | null;
  durationSeconds: number | null;
  usage: { inputTokens: number; outputTokens: number } | null;
  settings: { backend?: string | null } | null;
  agentCommit: string | null;
  agentDirty: boolean | null;
  promptSha256: string | null;
  // Whether the signed-in user asked the run; null when it was asked without sign-in.
  askedBy: "you" | "other" | null;
  tools: RecordedTool[];
}

export async function fetchRuns(
  params: { q?: string; before?: string | null; limit?: number; mine?: boolean },
  signal?: AbortSignal,
): Promise<RunPage> {
  const query = new URLSearchParams();
  if (params.q?.trim()) query.set("q", params.q.trim());
  if (params.mine) query.set("mine", "true");
  if (params.before) query.set("before", params.before);
  if (params.limit) query.set("limit", String(params.limit));
  const response = await apiFetch(`/api/runs${query.size ? `?${query}` : ""}`, {
    signal,
    headers: { Accept: "application/json" },
  });
  if (response.status === 404) throw new RunsOffError();
  if (!response.ok) throw new Error(`The API answered ${response.status}: ${await errorDetail(response)}`);
  return (await response.json()) as RunPage;
}

/** Returns null when the run file has no run with that id. */
export async function fetchRun(runId: string, signal?: AbortSignal): Promise<RunDetail | null> {
  const response = await apiFetch(`/api/runs/${encodeURIComponent(runId)}`, {
    signal,
    headers: { Accept: "application/json" },
  });
  if (response.status === 404 || response.status === 422) {
    const detail = await errorDetail(response);
    if (detail === "run recording is off") throw new RunsOffError();
    return null;
  }
  if (!response.ok) throw new Error(`The API answered ${response.status}: ${await errorDetail(response)}`);
  return (await response.json()) as RunDetail;
}

/**
 * DELETE /api/runs/mine: erases every run the signed-in user asked. With dryRun it only
 * counts them (matching); otherwise it deletes them (erased).
 */
export async function eraseMyRuns(dryRun: boolean, signal?: AbortSignal): Promise<{ erased: number; matching: number }> {
  const query = dryRun ? "dryRun=true" : "confirm=erase";
  const response = await apiFetch(`/api/runs/mine?${query}`, {
    method: "DELETE",
    signal,
    headers: { Accept: "application/json" },
  });
  if (response.status === 404) throw new RunsOffError();
  if (!response.ok) throw new Error(`The API answered ${response.status}: ${await errorDetail(response)}`);
  return (await response.json()) as { erased: number; matching: number };
}

/** The API was started with --no-record, so there are no runs to list. */
export class RunsOffError extends Error {
  constructor() {
    super("Run recording is off.");
  }
}

// GET /api/settings: what the server runs with, for the Settings view.

export interface ServerInfo {
  version: string;
  // oidc: every API call needs an access token from the OpenID Connect provider at authIssuer.
  auth: "off" | "oidc";
  authIssuer: string | null;
  model: string;
  effort: string;
  promptCache: boolean;
  backend: string;
  scenario: string | null;
  clusterName: string | null;
  maxTurns: number;
  recording: boolean;
  // null: the fleet sweep is off.
  sweepIntervalSeconds: number | null;
  // null: the server does not run from a git checkout.
  agentCommit: string | null;
  agentDirty: boolean | null;
  promptSha256: { single: string; multi: string };
}

export async function fetchServerInfo(signal?: AbortSignal): Promise<ServerInfo> {
  const response = await apiFetch("/api/settings", { signal, headers: { Accept: "application/json" } });
  if (!response.ok) throw new Error(`The API answered ${response.status}: ${await errorDetail(response)}`);
  return (await response.json()) as ServerInfo;
}
