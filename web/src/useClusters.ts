import { useEffect, useState } from "react";

import { type ClusterInfo, fetchClusters } from "./api";

export type ClustersState =
  | { kind: "loading" }
  | { kind: "ok"; clusters: ClusterInfo[] }
  | { kind: "error"; message: string };

/** Loads /api/clusters once. The list only changes when the server restarts. */
export function useClusters(): ClustersState {
  const [state, setState] = useState<ClustersState>({ kind: "loading" });
  useEffect(() => {
    const controller = new AbortController();
    fetchClusters(controller.signal).then(
      (clusters) => setState({ kind: "ok", clusters }),
      (err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setState({
          kind: "error",
          message: err instanceof Error && err.message.startsWith("The API") ? err.message : "The HPCOps API is not reachable.",
        });
      },
    );
    return () => controller.abort();
  }, []);
  return state;
}
