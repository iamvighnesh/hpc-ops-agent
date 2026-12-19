// Types and fetchers for the hpc-ops HTTP API (agent/src/hpc_ops/api.py).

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
    return typeof body.detail === "string" ? body.detail : response.statusText;
  } catch {
    return response.statusText;
  }
}
