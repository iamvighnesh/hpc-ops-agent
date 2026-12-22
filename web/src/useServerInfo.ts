import { useEffect, useState } from "react";

import { type ServerInfo, fetchServerInfo } from "./api";

export type ServerInfoState = { kind: "loading" } | { kind: "ok"; info: ServerInfo } | { kind: "error"; message: string };

/** Loads /api/settings once; the settings only change when the server restarts. */
export function useServerInfo(): ServerInfoState {
  const [state, setState] = useState<ServerInfoState>({ kind: "loading" });
  useEffect(() => {
    const controller = new AbortController();
    fetchServerInfo(controller.signal).then(
      (info) => setState({ kind: "ok", info }),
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
