import { useEffect, useState } from "react";

import { type FleetResult, fetchFleet } from "./api";

// The sweep runs every few minutes, so polling once a minute keeps the page at most
// a minute behind it without loading the API.
export const POLL_MS = 60_000;

export type FleetState = { kind: "loading" } | FleetResult;

/** Loads /api/fleet, retries while the first sweep runs, then polls. */
export function useFleet(): FleetState {
  const [state, setState] = useState<FleetState>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;

    const load = async () => {
      try {
        const result = await fetchFleet(controller.signal);
        // Keep showing the last good sweep if a later poll fails.
        setState((previous) =>
          result.kind === "error" && previous.kind === "ok" ? previous : result,
        );
        const wait = result.kind === "warming" ? result.retryAfterSeconds * 1000 : POLL_MS;
        if (result.kind !== "off") timer = setTimeout(load, wait);
      } catch {
        // Aborted on unmount.
      }
    };
    void load();

    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, []);

  return state;
}
