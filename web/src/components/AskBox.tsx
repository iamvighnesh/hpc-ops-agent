import { type FormEvent, useEffect, useState } from "react";

import type { Mode } from "../api";
import styles from "./AskBox.module.css";
import { ModeIcon, modeLabel } from "./ModeIcon";

export const MAX_QUESTION = 4000;

// Set once the mark's welcome glow has played, so it plays once per browser tab.
const INTRO_KEY = "hpcops-ask-intro";

function introPending(): boolean {
  try {
    return sessionStorage.getItem(INTRO_KEY) === null;
  } catch {
    return false;
  }
}

/** The hero's agent-mode chip: the mode for new questions and what switches it. */
export interface ModeChip {
  mode: Mode;
  onToggle: () => void;
}

/** The question box: Enter asks, Shift+Enter adds a line. */
export function AskBox({
  onAsk,
  placeholder = "Ask anything about your GPU clusters",
  variant = "hero",
  busy = false,
  onStop,
  scope,
  mode,
}: {
  onAsk: (question: string) => void;
  placeholder?: string;
  variant?: "hero" | "bar";
  busy?: boolean;
  onStop?: () => void;
  /** The hero's scope chip: its label and what opens the cluster picker. */
  scope?: { label: string; onOpen: () => void };
  mode?: ModeChip;
}) {
  const [text, setText] = useState("");
  const [intro] = useState(introPending);
  useEffect(() => {
    if (!intro) return;
    try {
      sessionStorage.setItem(INTRO_KEY, "1");
    } catch {
      // Storage can be off; the glow then simply plays on every load.
    }
  }, [intro]);
  const question = text.trim();

  const submit = (event?: FormEvent) => {
    event?.preventDefault();
    if (!question || busy) return;
    onAsk(question);
    setText("");
  };

  return (
    <form className={`${styles.box} ${styles[variant]}`} onSubmit={submit} role="search" aria-label="Ask the agent">
      {variant === "bar" && <span className={`${styles.glow} ${busy ? styles.busy : ""}`} aria-hidden="true" />}
      <div className={styles.inner}>
        {/* The HPCOps rack mark: three utilisation bars that breathe, faster while the agent works,
            with a short glow the first time the box appears. */}
        <svg className={`${styles.mark} ${busy ? styles.markBusy : ""} ${intro ? styles.markIntro : ""}`} width="20" height="20" viewBox="0 0 20 20" aria-hidden="true">
          <rect className={styles.bar1} x="2" y="3" width="16" height="3.2" rx="1.6" />
          <rect className={styles.bar2} x="2" y="8.4" width="11" height="3.2" rx="1.6" />
          <circle className={styles.dot} cx="16.4" cy="10" r="1.6" />
          <rect className={styles.bar3} x="2" y="13.8" width="13.5" height="3.2" rx="1.6" />
        </svg>
        <textarea
          className={styles.input}
          rows={1}
          value={text}
          maxLength={MAX_QUESTION}
          placeholder={placeholder}
          aria-label="Question"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) submit(e);
          }}
        />
        {busy && onStop ? (
          <button type="button" className={`${styles.stop} tac hv`} onClick={onStop}>
            <span className={styles.square} aria-hidden="true" />
            Stop
          </button>
        ) : (
          <button type="submit" className={`${styles.ask} tac`} disabled={!question || busy}>
            Ask
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M5 12h13M13 6l6 6-6 6" />
            </svg>
          </button>
        )}
      </div>
      {variant === "hero" && (
        <div className={styles.foot}>
          <div className={styles.chips}>
            {scope ? (
              <button type="button" className={`${styles.chip} hv`} onClick={scope.onOpen} aria-haspopup="dialog">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <rect x="3" y="4" width="18" height="6" rx="1.5" />
                  <rect x="3" y="14" width="18" height="6" rx="1.5" />
                  <path d="M7 7h.01M7 17h.01" />
                </svg>
                <span>{scope.label}</span>
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M6 9l6 6 6-6" />
                </svg>
              </button>
            ) : (
              <span>All clusters</span>
            )}
            {mode && (
              <button
                type="button"
                className={`${styles.chip} hv`}
                onClick={mode.onToggle}
                aria-label={`Agent: ${modeLabel(mode.mode)}. Switch`}
                title="Switch between single and multi-agent for new questions"
              >
                {/* Both icons stay mounted so a switch cross-fades them. */}
                <span className={styles.icons}>
                  <span className={`${styles.swap} ${mode.mode === "single" ? "" : styles.off}`}>
                    <ModeIcon mode="single" />
                  </span>
                  <span className={`${styles.swap} ${mode.mode === "multi" ? "" : styles.off}`}>
                    <ModeIcon mode="multi" />
                  </span>
                </span>
                {modeLabel(mode.mode)}
              </button>
            )}
          </div>
          <span className={styles.lock}>
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" aria-hidden="true">
              <rect x="5" y="11" width="14" height="10" rx="2" />
              <path d="M8 11V8a4 4 0 0 1 8 0v3" />
            </svg>
            Read-only. Answers never change a cluster.
          </span>
        </div>
      )}
    </form>
  );
}
