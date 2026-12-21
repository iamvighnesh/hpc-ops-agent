import { useEffect } from "react";

import styles from "./Toast.module.css";

export const TOAST_MS = 5000;

/** A short-lived note at the bottom of the page, with an optional Undo. */
export function Toast({
  message,
  onUndo,
  onDone,
}: {
  message: string;
  onUndo?: () => void;
  onDone: () => void;
}) {
  useEffect(() => {
    const id = setTimeout(onDone, TOAST_MS);
    return () => clearTimeout(id);
  }, [message, onDone]);

  return (
    <div className={styles.toast} role="status">
      <svg className={styles.check} width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M5 12.5l4.5 4.5L19 7.5" />
      </svg>
      <span>{message}</span>
      {onUndo && (
        <button
          type="button"
          className={styles.undo}
          onClick={() => {
            onUndo();
            onDone();
          }}
        >
          Undo
        </button>
      )}
      <span className={styles.timer} aria-hidden="true" style={{ animationDuration: `${TOAST_MS}ms` }} />
    </div>
  );
}
