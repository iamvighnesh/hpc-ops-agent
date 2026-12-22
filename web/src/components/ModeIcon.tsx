import type { Mode } from "../api";

/** One person for the single agent, two for the orchestrator and its sub-agents. */
export function ModeIcon({ mode, size = 14 }: { mode: Mode; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {mode === "single" ? (
        <>
          <circle cx="12" cy="8" r="4" />
          <path d="M5 21v-1.5A4.5 4.5 0 0 1 9.5 15h5a4.5 4.5 0 0 1 4.5 4.5V21" />
        </>
      ) : (
        <>
          <circle cx="9" cy="8" r="3.5" />
          <path d="M2.5 21v-1.5A4.5 4.5 0 0 1 7 15h4a4.5 4.5 0 0 1 4.5 4.5V21" />
          <path d="M15.5 4.6a3.5 3.5 0 0 1 0 6.8" />
          <path d="M18 15.2a4.5 4.5 0 0 1 3.5 4.3V21" />
        </>
      )}
    </svg>
  );
}

export function modeLabel(mode: Mode): string {
  return mode === "multi" ? "Multi-agent" : "Single agent";
}
