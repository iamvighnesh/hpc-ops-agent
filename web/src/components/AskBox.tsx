import { type FormEvent, useState } from "react";

import styles from "./AskBox.module.css";

export const MAX_QUESTION = 4000;

/** The question box: Enter asks, Shift+Enter adds a line. */
export function AskBox({
  onAsk,
  placeholder = "Ask anything about your GPU clusters",
  variant = "hero",
  busy = false,
  onStop,
}: {
  onAsk: (question: string) => void;
  placeholder?: string;
  variant?: "hero" | "bar";
  busy?: boolean;
  onStop?: () => void;
}) {
  const [text, setText] = useState("");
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
        <svg className={styles.spark} width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 3l1.8 4.9L19 9.7l-5.2 1.8L12 16.4l-1.8-4.9L5 9.7l5.2-1.8z" />
          <path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z" />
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
          <span>All clusters</span>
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
