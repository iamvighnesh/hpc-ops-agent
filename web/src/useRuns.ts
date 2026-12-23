import { useCallback, useEffect, useRef, useState } from "react";

import { type RunDetail, type RunSummary, RunsOffError, fetchRun, fetchRuns } from "./api";

export type RunsState =
  | { kind: "loading" }
  | { kind: "ok"; runs: RunSummary[]; next: string | null; loadingMore: boolean }
  | { kind: "off" }
  | { kind: "error"; message: string };

const SEARCH_DELAY_MS = 250;

/** The newest recorded runs whose question or clusters match `query`, a page at a time. */
export function useRuns(query: string, mine = false): { state: RunsState; loadMore: () => void } {
  const [state, setState] = useState<RunsState>({ kind: "loading" });
  const controller = useRef<AbortController | null>(null);

  useEffect(() => {
    const current = new AbortController();
    controller.current = current;
    setState((s) => (s.kind === "ok" ? s : { kind: "loading" }));
    // Wait for typing to pause; the first load has no query and starts at once.
    const timer = setTimeout(
      () => {
        fetchRuns({ q: query, mine }, current.signal).then(
          (page) => setState({ kind: "ok", runs: page.runs, next: page.next, loadingMore: false }),
          (err: unknown) => setState((s) => failed(err) ?? s),
        );
      },
      query ? SEARCH_DELAY_MS : 0,
    );
    return () => {
      clearTimeout(timer);
      current.abort();
    };
  }, [query, mine]);

  const loadMore = useCallback(() => {
    if (state.kind !== "ok" || !state.next || state.loadingMore) return;
    const current = controller.current;
    setState({ ...state, loadingMore: true });
    fetchRuns({ q: query, before: state.next, mine }, current?.signal).then(
      (page) =>
        setState((s) =>
          s.kind === "ok" ? { kind: "ok", runs: [...s.runs, ...page.runs], next: page.next, loadingMore: false } : s,
        ),
      (err: unknown) => setState((s) => failed(err) ?? s),
    );
  }, [state, query, mine]);

  return { state, loadMore };
}

export type RunState =
  | { kind: "loading" }
  | { kind: "ok"; run: RunDetail }
  | { kind: "missing" }
  | { kind: "off" }
  | { kind: "error"; message: string };

/** One recorded run, read back by id. */
export function useRun(runId: string): RunState {
  const [state, setState] = useState<RunState>({ kind: "loading" });
  useEffect(() => {
    const current = new AbortController();
    setState({ kind: "loading" });
    fetchRun(runId, current.signal).then(
      (run) => setState(run ? { kind: "ok", run } : { kind: "missing" }),
      (err: unknown) => {
        const state = failed(err);
        if (state) setState(state);
      },
    );
    return () => current.abort();
  }, [runId]);
  return state;
}

function failed(err: unknown): { kind: "off" } | { kind: "error"; message: string } | null {
  if (err instanceof DOMException && err.name === "AbortError") return null;
  if (err instanceof RunsOffError) return { kind: "off" };
  return {
    kind: "error",
    message: err instanceof Error && err.message.startsWith("The API") ? err.message : "The HPCOps API is not reachable.",
  };
}
