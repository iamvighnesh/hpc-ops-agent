import type { ClusterInfo, Fleet } from "../api";
import clustersRaw from "./clusters.json";
import raw from "./fleet.json";

/** /api/fleet from `hpc-ops serve --clusters mcp-server/fleet.example.yaml` (0.11.0). */
export function fleetFixture(): Fleet {
  return structuredClone(raw) as Fleet;
}

/** /api/clusters for the same fleet file. */
export function clustersFixture(): { clusters: ClusterInfo[] } {
  return structuredClone(clustersRaw);
}

/** Answers /api/clusters from the fixture and hands every other URL to `rest`. */
export function withClusters(rest: (url: string, init?: RequestInit) => Promise<Response>) {
  return (url: string, init?: RequestInit) =>
    url === "/api/clusters" ? Promise.resolve(jsonResponse(clustersFixture())) : rest(url, init);
}

export function jsonResponse(body: unknown, init: ResponseInit = {}): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    ...init,
    headers: { "content-type": "application/json", ...init.headers },
  });
}

/** A text/event-stream response that sends each chunk as it is read. */
export function sseResponse(chunks: string[]): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    pull(controller) {
      const next = chunks.shift();
      if (next === undefined) controller.close();
      else controller.enqueue(encoder.encode(next));
    },
  });
  return new Response(body, { status: 200, headers: { "content-type": "text/event-stream" } });
}

/** One SSE event as the API writes it. */
export function sse(event: string, data: unknown): string {
  return `event: ${event}\r\ndata: ${JSON.stringify(data)}\r\n\r\n`;
}
