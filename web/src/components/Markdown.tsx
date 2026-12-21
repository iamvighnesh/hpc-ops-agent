import { type ReactElement, type ReactNode, Suspense, isValidElement, lazy } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

import type { Theme } from "../theme";
import { CodeBlock } from "./CodeBlock";
import { Mermaid } from "./Mermaid";

// Recharts is large, so it loads only when an answer contains a chart, like Mermaid.
const Chart = lazy(() => import("./Chart").then((m) => ({ default: m.Chart })));

/**
 * Renders an agent answer. Raw HTML in the Markdown is not rendered (react-markdown
 * leaves it out unless a raw-HTML plugin is added), and links open in a new tab.
 */
export function Markdown({ text, theme }: { text: string; theme: Theme }) {
  const components: Components = {
    pre: ({ children }) => {
      const { language, code } = codeOf(children);
      if (language === "mermaid") return <Mermaid code={code} theme={theme} />;
      if (language === "chart")
        return (
          <Suspense fallback={<div className="diagram" aria-busy="true" />}>
            <Chart code={code} />
          </Suspense>
        );
      return <CodeBlock language={language} code={code} />;
    },
    a: ({ href, children }) => (
      <a href={href} target="_blank" rel="noopener noreferrer">
        {children}
      </a>
    ),
    table: ({ children }) => (
      <div className="tablewrap">
        <table>{children}</table>
      </div>
    ),
  };
  return (
    <div className="markdown">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {text}
      </ReactMarkdown>
    </div>
  );
}

/** The language and text of the <code> element inside a <pre>. */
function codeOf(children: ReactNode): { language: string | null; code: string } {
  const child = Array.isArray(children) ? children[0] : children;
  if (!isValidElement(child)) return { language: null, code: String(children ?? "") };
  const props = (child as ReactElement<{ className?: string; children?: ReactNode }>).props;
  const language = /language-([\w-]+)/.exec(props.className ?? "")?.[1] ?? null;
  return { language, code: String(props.children ?? "").replace(/\n$/, "") };
}
