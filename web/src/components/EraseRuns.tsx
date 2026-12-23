import { useEffect, useRef, useState } from "react";

import { eraseMyRuns } from "../api";
import styles from "./Settings.module.css";

type State =
  | { kind: "counting" }
  | { kind: "ready"; count: number }
  | { kind: "confirm"; count: number }
  | { kind: "erasing"; count: number }
  | { kind: "error"; message: string };

/**
 * Settings section for erasing every run the signed-in user asked. It counts them first,
 * and erasing needs a second, explicit step: there is no Undo, because erased runs are
 * deleted, not hidden.
 */
export function EraseRuns({ onErased }: { onErased: (count: number) => void }) {
  const [state, setState] = useState<State>({ kind: "counting" });
  const cancel = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    eraseMyRuns(true, controller.signal).then(
      (result) => setState({ kind: "ready", count: result.matching }),
      (err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setState({ kind: "error", message: message(err) });
      },
    );
    return () => controller.abort();
  }, []);

  useEffect(() => {
    // Cancel is the safe choice, so the confirm step starts there.
    if (state.kind === "confirm") cancel.current?.focus();
  }, [state.kind]);

  const erase = (count: number) => {
    setState({ kind: "erasing", count });
    eraseMyRuns(false).then(
      (result) => {
        setState({ kind: "ready", count: 0 });
        onErased(result.erased);
      },
      (err: unknown) => setState({ kind: "error", message: message(err) }),
    );
  };

  return (
    <section className={styles.panel} aria-labelledby="settings-runs">
      <h2 id="settings-runs">Your runs</h2>
      <p className={styles.note}>
        Runs record an opaque id for the signed-in person who asked them, never a name or email. Erasing removes every
        run you asked from this server's run store.
      </p>
      {state.kind === "counting" && <span className="skel" style={{ width: 260, height: 36, borderRadius: 10 }} aria-busy="true" />}
      {state.kind === "error" && <p role="alert">{state.message}</p>}
      {state.kind === "ready" && (
        <div className={styles.erase}>
          <button
            type="button"
            className={`${styles.danger} tac`}
            disabled={state.count === 0}
            onClick={() => setState({ kind: "confirm", count: state.count })}
          >
            Erase my runs…
          </button>
          <span className={styles.note}>
            {state.count === 0 ? "You have no recorded runs." : `You asked ${state.count} of the recorded runs.`}
          </span>
        </div>
      )}
      {(state.kind === "confirm" || state.kind === "erasing") && (
        <div role="alertdialog" aria-labelledby="erase-title" aria-describedby="erase-text" className={`${styles.confirm} handoff`}>
          <p id="erase-title" className={styles.confirmtitle}>
            Erase the {runs(state.count)} you asked?
          </p>
          <p id="erase-text" className={styles.note}>
            They are deleted from the run store for everyone, and this cannot be undone. Copies already exported, or in
            eval fixtures and backups, are not touched.
          </p>
          <div className={styles.confirmbar}>
            <button
              ref={cancel}
              type="button"
              className={`${styles.plain} tac`}
              disabled={state.kind === "erasing"}
              onClick={() => setState({ kind: "ready", count: state.count })}
            >
              Cancel
            </button>
            <button
              type="button"
              className={`${styles.destroy} tac`}
              disabled={state.kind === "erasing"}
              aria-busy={state.kind === "erasing"}
              onClick={() => erase(state.count)}
            >
              {state.kind === "erasing" ? "Erasing…" : `Erase ${runs(state.count)}`}
            </button>
          </div>
        </div>
      )}
    </section>
  );
}

function message(err: unknown): string {
  return err instanceof Error && err.message.startsWith("The API") ? err.message : "The HPCOps API is not reachable.";
}

function runs(n: number): string {
  return `${n} ${n === 1 ? "run" : "runs"}`;
}
