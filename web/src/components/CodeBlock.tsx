import { CopyButton } from "./CopyButton";

/** True when a kubectl line in the block does not name its context. */
export function runsOnCurrentContext(code: string): boolean {
  return code
    .split("\n")
    .some((line) => /\bkubectl\b/.test(line) && !/--context[=\s]/.test(line));
}

/**
 * A fenced code block with its language and a Copy button. Blocks with kubectl
 * commands that do not pass --context carry a warning: kubectl runs them against
 * whatever context is current, which may not be the cluster the answer is about.
 */
export function CodeBlock({ language, code }: { language: string | null; code: string }) {
  return (
    <figure className="codeblock">
      <figcaption>
        <span className="mono">{language ?? "text"}</span>
        <CopyButton text={code} label="Copy" />
      </figcaption>
      {runsOnCurrentContext(code) && (
        <p className="cmdwarn" role="note">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M12 3l9.5 17h-19z" />
            <path d="M12 10v4M12 17.5v.01" />
          </svg>
          <span>
            These commands do not name a cluster, so kubectl runs them against your current context. Check it with{" "}
            <code>kubectl config current-context</code> before running them.
          </span>
        </p>
      )}
      <pre>
        <code>{code}</code>
      </pre>
    </figure>
  );
}
