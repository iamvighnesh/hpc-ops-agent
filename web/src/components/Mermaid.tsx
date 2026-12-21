import { useEffect, useId, useRef, useState } from "react";

import type { Theme } from "../theme";
import { CodeBlock } from "./CodeBlock";

type MermaidApi = typeof import("mermaid").default;
let loading: Promise<MermaidApi> | null = null;

/** Loads mermaid on first use, so pages without diagrams never download it. */
function loadMermaid(): Promise<MermaidApi> {
  loading ??= import("mermaid").then((m) => m.default);
  return loading;
}

/**
 * Renders a Mermaid diagram from an answer. securityLevel "strict" sanitises labels
 * and turns off click handlers, since the diagram text is model output.
 * If the diagram does not parse, the source is shown as a code block instead.
 */
export function Mermaid({ code, theme }: { code: string; theme: Theme }) {
  const id = `mermaid-${useId().replace(/[^a-zA-Z0-9-]/g, "")}`;
  const target = useRef<HTMLDivElement>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let live = true;
    setFailed(false);
    void (async () => {
      try {
        const mermaid = await loadMermaid();
        mermaid.initialize({
          startOnLoad: false,
          securityLevel: "strict",
          theme: theme === "dark" ? "dark" : "neutral",
          fontFamily: "Inter, system-ui, sans-serif",
        });
        const { svg } = await mermaid.render(id, code);
        if (live && target.current) target.current.innerHTML = svg;
      } catch {
        if (live) setFailed(true);
      }
    })();
    return () => {
      live = false;
    };
  }, [code, id, theme]);

  if (failed) return <CodeBlock language="mermaid" code={code} />;
  return <div ref={target} className="diagram" role="img" aria-label="Diagram from the answer" />;
}
