import { useEffect, useState } from "react";

/** Copies text; the icon cross-fades to a drawn checkmark for a moment. */
export function CopyButton({ text, label = "Copy", className }: { text: string; label?: string; className?: string }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const id = setTimeout(() => setCopied(false), 1600);
    return () => clearTimeout(id);
  }, [copied]);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    } catch {
      // Clipboard access can be refused; the button then does nothing.
    }
  };

  return (
    <button type="button" className={`copybtn tac ${className ?? ""}`} onClick={copy} aria-label={copied ? "Copied" : label}>
      <span className="copyicon" aria-hidden="true">
        <span className={`swapicon ${copied ? "off" : ""}`}>
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <rect x="8" y="8" width="12" height="12" rx="2" />
            <path d="M16 8V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3" />
          </svg>
        </span>
        <span className={`swapicon ${copied ? "" : "off"}`}>
          {copied && (
            <svg className="check" width="14" height="14" viewBox="0 0 18 18">
              <path d="M3.5 9.5l3.5 3.5 7.5-8" stroke="var(--ok)" strokeWidth="2.2" fill="none" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          )}
        </span>
      </span>
      {copied ? "Copied" : label}
    </button>
  );
}
