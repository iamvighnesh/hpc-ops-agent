import { CopyButton } from "./CopyButton";

/** A fenced code block with its language and a Copy button. */
export function CodeBlock({ language, code }: { language: string | null; code: string }) {
  return (
    <figure className="codeblock">
      <figcaption>
        <span className="mono">{language ?? "text"}</span>
        <CopyButton text={code} label="Copy" />
      </figcaption>
      <pre>
        <code>{code}</code>
      </pre>
    </figure>
  );
}
