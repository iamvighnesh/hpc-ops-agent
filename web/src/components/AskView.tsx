import { type CSSProperties, type ReactNode, useEffect, useState } from "react";

import type { ToolEvent, ToolStart } from "../api";
import type { Theme } from "../theme";
import { runningStatus, toolAction } from "../toolStatus";
import type { Run } from "../useAsk";
import { AskBox } from "./AskBox";
import styles from "./AskView.module.css";
import { CopyButton } from "./CopyButton";
import { Markdown } from "./Markdown";

const TABS = ["Answer", "Tool calls", "Run details"] as const;

// Run records name the asker only by an opaque id, so the view can say no more than this.
const ASKED_BY = {
  you: "You",
  other: "Another signed-in user",
  none: "Not recorded (sign-in off, or an older run)",
} as const;
type Tab = (typeof TABS)[number];

export function AskView({
  run,
  theme,
  onAsk,
  onStop,
  onRetry,
}: {
  run: Run;
  theme: Theme;
  onAsk: (question: string) => void;
  onStop: () => void;
  onRetry: () => void;
}) {
  return (
    <div className={styles.page}>
      <main className={`${styles.main} view`}>
        <Question run={run} />
        {run.phase === "running" && <Working run={run} />}
        {run.phase === "error" && (
          <Notice tone="error" title="The run failed" onRetry={onRetry}>
            {run.error ?? "Unknown error."} {toolsSoFar(run.tools)}
          </Notice>
        )}
        {run.phase === "stopped" && (
          <Notice tone="stopped" title="Stopped before an answer" onRetry={onRetry}>
            Nothing was recorded as an answer. {toolsSoFar(run.tools)}
          </Notice>
        )}
        {run.phase === "answered" && run.answer && <AnswerPanel run={run} theme={theme} />}
      </main>
      <div className={styles.bar}>
        <AskBox
          variant="bar"
          placeholder={followUpPlaceholder(run.request.clusters)}
          busy={run.phase === "running"}
          onAsk={onAsk}
          onStop={onStop}
        />
        <p className={styles.barnote}>Each question is a separate run; earlier answers are not sent with it.</p>
      </div>
    </div>
  );
}

export function Question({ run }: { run: Run }) {
  const clusters = run.started?.clusters ?? run.request.clusters ?? null;
  const scope = [
    clusters ? clusters.join(", ") : "All clusters",
    run.started ? `${run.started.mode} agent` : null,
    run.started?.model ?? null,
  ].filter(Boolean);
  return (
    <div className={styles.question}>
      <div className={styles.bubble}>{run.request.question}</div>
      <div className={styles.scope} aria-label="What this question ran against">
        {scope.join(" · ")}
      </div>
    </div>
  );
}

function Working({ run }: { run: Run }) {
  // tool_start says when a call begins, so the line names the tools now running; with
  // none running, the model is working on its next step.
  const multi = isMulti(run);
  const status = runningStatus(run.running, multi);
  const counts = `${plural(run.tools.length, "tool call")} finished${run.running.length ? `, ${run.running.length} running` : ""}`;
  return (
    <section className={styles.panel} aria-busy="true" aria-label="Working">
      <div className={styles.status}>
        <p className={styles.now} aria-live="polite">
          <span className={styles.spin} aria-hidden="true" />
          {status ? (
            <span key={`${status.agent}${status.text}${status.cluster}`} className={styles.statustext}>
              {status.agent && <span className={styles.statusagent}>{status.agent}:</span>}
              {status.text}
              {status.cluster && (
                <>
                  {" on "}
                  <span className="mono">{status.cluster}</span>
                </>
              )}
              …
            </span>
          ) : (
            <span key="thinking" className={styles.statustext}>
              Thinking…
            </span>
          )}
        </p>
        <span>{counts}</span>
      </div>
      <ToolList tools={run.tools} running={run.running} showAgent={multi} pending={run.running.length === 0} />
      <div className={styles.skels} aria-hidden="true">
        <span className="skel" style={{ width: "72%", height: 16 }} />
        <span className="skel" style={{ height: 12 }} />
        <span className="skel" style={{ width: "94%", height: 12 }} />
        <span className="skel" style={{ height: 120, borderRadius: 10 }} />
      </div>
    </section>
  );
}

export function ToolList({
  tools,
  running = [],
  showAgent,
  pending = false,
}: {
  tools: ToolEvent[];
  running?: ToolStart[];
  // Only multi mode has more than one agent, so single mode leaves the column out.
  showAgent: boolean;
  pending?: boolean;
}) {
  return (
    <ul className={styles.tools}>
      {tools.map((tool, i) => (
        <li key={i} className="handoff">
          {tool.isError ? (
            <span className={styles.err} role="img" aria-label="failed">
              !
            </span>
          ) : (
            <svg className="check" width="18" height="18" viewBox="0 0 18 18" role="img" aria-label="finished">
              <circle cx="9" cy="9" r="8" fill="var(--ok-bg)" />
              <path d="M5.2 9.3l2.4 2.4 5-5.3" stroke="var(--ok)" strokeWidth="2" fill="none" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          )}
          {showAgent && <span className={styles.agent}>{tool.agent}</span>}
          <code>{tool.name}</code>
          {typeof tool.arguments.cluster === "string" && <span className={styles.cluster}>{tool.arguments.cluster}</span>}
          {tool.output != null && (
            <details className={styles.output}>
              <summary>Output</summary>
              <pre className="mono">{prettyOutput(tool.output)}</pre>
            </details>
          )}
        </li>
      ))}
      {running.map((tool) => (
        <li key={tool.id} className="handoff">
          <span className={styles.spin} role="img" aria-label="running" />
          {showAgent && <span className={styles.agent}>{tool.agent}</span>}
          <code>{tool.name}</code>
          {typeof tool.arguments.cluster === "string" && <span className={styles.cluster}>{tool.arguments.cluster}</span>}
          <span className={styles.action}>{toolAction(tool.name)}</span>
        </li>
      ))}
      {pending && (
        <li aria-hidden="true">
          <span className="skel" style={{ width: 18, height: 18, borderRadius: 999 }} />
          <span className="skel" style={{ width: 120, height: 12 }} />
          <span className="skel" style={{ width: 180, height: 12 }} />
        </li>
      )}
    </ul>
  );
}

export function AnswerPanel({ run, theme }: { run: Run; theme: Theme }) {
  const [tab, setTab] = useState<Tab>("Answer");
  const answer = run.answer!;
  useEffect(() => setTab("Answer"), [answer.runId]);

  return (
    <section className={`${styles.answer} handoff`} aria-label="Answer">
      <div className={styles.answerbar}>
        <div role="tablist" aria-label="Response sections" className={styles.tabs}>
          <span className={styles.pill} aria-hidden="true" style={{ "--index": TABS.indexOf(tab) } as CSSProperties} />
          {TABS.map((t) => (
            <button key={t} type="button" role="tab" aria-selected={t === tab} onClick={() => setTab(t)}>
              {t}
            </button>
          ))}
        </div>
        <CopyButton text={answer.answer} label="Copy answer" />
      </div>
      {tab === "Answer" && (
        <article className={`${styles.body} handoff`} role="tabpanel" aria-label="Answer">
          {answer.outcome !== "answered" && (
            <p className={styles.warn}>The run ended with outcome “{answer.outcome}”, so this answer may be incomplete.</p>
          )}
          <Markdown text={answer.answer} theme={theme} />
        </article>
      )}
      {tab === "Tool calls" && (
        <div className={`${styles.body} handoff`} role="tabpanel" aria-label="Tool calls">
          <p className={styles.note}>
            {run.recorded
              ? "Listed in the order the model asked for them, from the run record."
              : "Listed in the order they finished. Calls in one model turn run at the same time."}
          </p>
          <ToolList tools={run.tools} showAgent={isMulti(run)} />
        </div>
      )}
      {tab === "Run details" && (
        <div className={`${styles.body} handoff`} role="tabpanel" aria-label="Run details">
          <dl className={styles.details}>
            <dt>Run id</dt>
            <dd className="mono">{answer.runId}</dd>
            <dt>Outcome</dt>
            <dd>{answer.outcome}</dd>
            <dt>Model</dt>
            <dd className="mono">{run.started?.model ?? "unknown"}</dd>
            <dt>Mode</dt>
            <dd>{run.started?.mode ?? "single"}</dd>
            <dt>Model turns</dt>
            <dd>{answer.turns}</dd>
            <dt>Tokens</dt>
            <dd>
              {answer.usage.inputTokens.toLocaleString()} in · {answer.usage.outputTokens.toLocaleString()} out
            </dd>
            {run.recorded ? (
              <>
                <dt>Started</dt>
                <dd>{run.recorded.startedAt ? new Date(run.recorded.startedAt).toLocaleString("en-GB") : "unknown"}</dd>
                <dt>Duration</dt>
                <dd>{run.recorded.durationSeconds === null ? "unknown" : `${run.recorded.durationSeconds.toFixed(1)} s`}</dd>
                <dt>Agent version</dt>
                <dd className="mono">{run.recorded.agentVersion ?? "unknown"}</dd>
                <dt>Asked by</dt>
                <dd>{ASKED_BY[run.recorded.askedBy ?? "none"]}</dd>
              </>
            ) : (
              <>
                <dt>Recorded</dt>
                <dd>{answer.recorded ? "Yes, in the run record" : "No"}</dd>
              </>
            )}
          </dl>
        </div>
      )}
    </section>
  );
}

export function Notice({
  tone,
  title,
  children,
  onRetry,
  retryLabel = "Retry",
}: {
  tone: "error" | "stopped";
  title: string;
  children: ReactNode;
  onRetry: () => void;
  retryLabel?: string;
}) {
  return (
    <section role={tone === "error" ? "alert" : "status"} className={`${styles.panel} ${styles.notice} handoff`}>
      <span className={`${styles.badge} ${styles[tone]}`} aria-hidden="true" />
      <div>
        <h2>{title}</h2>
        <p>{children}</p>
      </div>
      <button type="button" className="tac hv" onClick={onRetry}>
        {retryLabel}
      </button>
    </section>
  );
}

function followUpPlaceholder(clusters: string[] | undefined): string {
  return clusters && clusters.length > 0 ? `Ask another question about ${clusters.join(", ")}` : "Ask another question";
}

function toolsSoFar(tools: ToolEvent[]): string {
  return tools.length === 0 ? "No tool calls had finished." : `${plural(tools.length, "tool call")} had finished.`;
}

function isMulti(run: Run): boolean {
  return (run.started?.mode ?? run.request.mode) === "multi";
}

/** JSON tool output, indented; any other text as it came. */
function prettyOutput(text: string): string {
  try {
    return JSON.stringify(JSON.parse(text), null, 2);
  } catch {
    return text;
  }
}

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}
