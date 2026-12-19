import type { Fleet } from "../api";
import raw from "./fleet.json";

/** /api/fleet from `hpc-ops serve --clusters mcp-server/fleet.example.yaml` (0.11.0). */
export function fleetFixture(): Fleet {
  return structuredClone(raw) as Fleet;
}

export function jsonResponse(body: unknown, init: ResponseInit = {}): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    ...init,
    headers: { "content-type": "application/json", ...init.headers },
  });
}
