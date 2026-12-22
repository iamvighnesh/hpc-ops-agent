import { useCallback, useEffect, useRef, useState } from "react";

import { type Answer, type AskRequest, type RunStarted, type ToolEvent, streamAsk } from "./api";

export type Phase = "running" | "answered" | "error" | "stopped";

export interface Run {
  phase: Phase;
  request: AskRequest;
  started: RunStarted | null;
  // In the order they finished; calls in one model turn run concurrently.
  tools: ToolEvent[];
  answer: Answer | null;
  error: string | null;
  // Set when the run was read back from the run file rather than streamed.
  recorded?: {
    startedAt: string | null;
    durationSeconds: number | null;
    agentVersion: string | null;
    askedBy: "you" | "other" | null;
  };
}

export interface AskApi {
  run: Run | null;
  ask: (request: AskRequest) => void;
  stop: () => void;
  reset: () => void;
}

/** Runs one question at a time against POST /api/ask. A new ask stops the last one. */
export function useAsk(): AskApi {
  const [run, setRun] = useState<Run | null>(null);
  const controller = useRef<AbortController | null>(null);

  const cancel = useCallback(() => {
    controller.current?.abort();
    controller.current = null;
  }, []);

  const ask = useCallback(
    (request: AskRequest) => {
      cancel();
      const current = new AbortController();
      controller.current = current;
      setRun({ phase: "running", request, started: null, tools: [], answer: null, error: null });
      const update = (change: (run: Run) => Run) =>
        setRun((previous) => (previous && controller.current === current ? change(previous) : previous));

      void (async () => {
        try {
          for await (const event of streamAsk(request, current.signal)) {
            switch (event.type) {
              case "run":
                update((r) => ({ ...r, started: event.data }));
                break;
              case "tool":
                update((r) => ({ ...r, tools: [...r.tools, event.data] }));
                break;
              case "answer":
                update((r) => ({ ...r, phase: "answered", answer: event.data }));
                break;
              case "error":
                update((r) => ({ ...r, phase: "error", error: event.data.message }));
                break;
            }
          }
          update((r) =>
            r.phase === "running" ? { ...r, phase: "error", error: "The stream ended without an answer." } : r,
          );
        } catch (err) {
          if (err instanceof DOMException && err.name === "AbortError") return;
          update((r) => ({ ...r, phase: "error", error: "The answer stream broke off." }));
        }
      })();
    },
    [cancel],
  );

  const stop = useCallback(() => {
    // Closing the stream makes the API cancel the run and stop its MCP server.
    setRun((r) => (r && r.phase === "running" ? { ...r, phase: "stopped" } : r));
    cancel();
  }, [cancel]);

  const reset = useCallback(() => {
    cancel();
    setRun(null);
  }, [cancel]);

  useEffect(() => cancel, [cancel]);

  return { run, ask, stop, reset };
}
