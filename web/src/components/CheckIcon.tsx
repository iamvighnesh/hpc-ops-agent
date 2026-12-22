import type { CheckId, CheckState } from "../checks";

// Line icons on a 24-unit grid, drawn with the current text colour.
const PATHS: Record<CheckId, React.ReactNode> = {
  // An hourglass: workloads waiting in the queue.
  queue: <path d="M6 3h12M6 21h12M7 3c0 5 10 5 10 9s-10 4-10 9M17 3c0 5-10 5-10 9s10 4 10 9" />,
  // Two stacked servers: node pools.
  pools: (
    <>
      <rect x="4" y="4" width="16" height="6" rx="1.5" />
      <rect x="4" y="14" width="16" height="6" rx="1.5" />
      <path d="M8 7h.01M8 17h.01" />
    </>
  ),
  // A gauge: GPU utilisation.
  gpu: (
    <>
      <path d="M4 18a8 8 0 1 1 16 0" />
      <path d="M12 18l4-6" />
    </>
  ),
  // A cloud with a bolt: spot capacity that can be taken away.
  spot: (
    <>
      <path d="M7 17a4 4 0 0 1-.6-7.96A6 6 0 0 1 18 9.5 3.5 3.5 0 0 1 17.5 17" />
      <path d="M12 12l-2 4h3l-2 4" />
    </>
  ),
};

// The glyph in a state's corner badge, so a state never rests on colour alone.
const GLYPHS: Record<CheckState, React.ReactNode> = {
  clear: <path d="M5 12l5 5 9-10" />,
  high: <path d="M12 5v8M12 18.5v.5" />,
  medium: <path d="M12 5v8M12 18.5v.5" />,
  off: <path d="M6 12h12" />,
  failed: <path d="M7 7l10 10M17 7L7 17" />,
};

function Svg({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {children}
    </svg>
  );
}

export function CheckIcon({ id, className }: { id: CheckId; className?: string }) {
  return <Svg className={className}>{PATHS[id]}</Svg>;
}

export function StateGlyph({ state, className }: { state: CheckState; className?: string }) {
  return <Svg className={className}>{GLYPHS[state]}</Svg>;
}
