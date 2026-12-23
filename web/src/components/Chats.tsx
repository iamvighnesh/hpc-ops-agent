import { useState } from "react";

import type { AskRequest } from "../api";
import { clustersText, outcomeTone, runFromRecord, whenText } from "../chats";
import { chatHref, hrefFor } from "../route";
import type { Theme } from "../theme";
import { useRun, useRuns } from "../useRuns";
import { AnswerPanel, Notice, Question } from "./AskView";
import styles from "./Chats.module.css";

const MINE_KEY = "hpcops-chats-mine";

/**
 * Every recorded run, newest first, with a search over questions and cluster names.
 * When sign-in is on, the Mine chip keeps only your own runs; it stays on for this tab.
 */
export function ChatsList({
  now,
  signedIn = false,
  initialQuery = "",
}: {
  now: Date;
  signedIn?: boolean;
  initialQuery?: string;
}) {
  const [query, setQuery] = useState(initialQuery);
  const [mineChosen, setMineChosen] = useState(() => sessionStorage.getItem(MINE_KEY) === "1");
  const mine = signedIn && mineChosen;
  const { state, loadMore } = useRuns(query, mine);
  const toggleMine = () => {
    const next = !mineChosen;
    sessionStorage.setItem(MINE_KEY, next ? "1" : "0");
    setMineChosen(next);
  };

  return (
    <main className={`${styles.main} view`}>
      <div className={styles.head}>
        <div>
          <h1>Chats</h1>
          <p>Every question the agent answered while run recording was on, read from the run file.</p>
        </div>
        <div className={styles.filters}>
          {signedIn && (
            <button
              type="button"
              className={`${styles.mine} tac`}
              aria-pressed={mine}
              onClick={toggleMine}
              title="Show only the chats you asked"
            >
              <span className={styles.mineicon} aria-hidden="true">
                <svg
                  className={styles.person}
                  width="15"
                  height="15"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                >
                  <circle cx="12" cy="8" r="3.6" />
                  <path d="M5 20c0-3.7 3.1-6 7-6s7 2.3 7 6" />
                </svg>
                <svg
                  className={styles.tick}
                  width="14"
                  height="14"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2.6"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <path d="M5 12.5l4.5 4.5L19 7.5" />
                </svg>
              </span>
              Mine
            </button>
          )}
          <label className={styles.search}>
            <input
              aria-label="Search chats"
              type="search"
              value={query}
              maxLength={200}
              placeholder="Search questions and clusters"
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
        </div>
      </div>
      {state.kind === "loading" && <ListSkeleton />}
      {state.kind === "off" && (
        <p className={styles.empty} role="status">
          Run recording is off on this server, so there are no chats to list. Start the API without <code>--no-record</code> to keep them.
        </p>
      )}
      {state.kind === "error" && (
        <p className={styles.empty} role="alert">
          {state.message}
        </p>
      )}
      {state.kind === "ok" && state.runs.length === 0 && (
        <p className={styles.empty} role="status">
          {emptyText(query.trim(), mine)}
        </p>
      )}
      {state.kind === "ok" && state.runs.length > 0 && (
        <>
          <table className={styles.table}>
            <thead>
              <tr>
                <th scope="col">Question</th>
                <th scope="col">Clusters</th>
                <th scope="col">When</th>
                <th scope="col">Agent</th>
                <th scope="col">Outcome</th>
              </tr>
            </thead>
            <tbody>
              {state.runs.map((run, i) => (
                <tr key={run.runId} className="stagger" style={{ animationDelay: `${Math.min(i, 12) * 30}ms` }}>
                  <td>
                    <a href={chatHref(run.runId)} className={styles.question}>
                      {run.question}
                    </a>
                    <span className={`${styles.runid} mono`}>{run.runId}</span>
                  </td>
                  <td title={run.clusters?.join(", ")}>{clustersText(run.clusters)}</td>
                  <td>
                    <time dateTime={run.startedAt ?? undefined}>{whenText(run.startedAt, now)}</time>
                  </td>
                  <td>{run.mode === "multi" ? "Multi-agent" : "Single agent"}</td>
                  <td>
                    <span className={`${styles.outcome} ${styles[outcomeTone(run)]}`}>{run.outcome ?? "unknown"}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {state.next && (
            <button type="button" className={`${styles.more} tac hv`} onClick={loadMore} disabled={state.loadingMore}>
              {state.loadingMore ? "Loading…" : "Load older chats"}
            </button>
          )}
        </>
      )}
    </main>
  );
}

function ListSkeleton() {
  return (
    <div className={styles.skels} aria-busy="true" aria-label="Loading chats">
      {[0, 1, 2, 3, 4].map((i) => (
        <span key={i} className="skel" style={{ height: 52, borderRadius: 10 }} />
      ))}
    </div>
  );
}

/** A recorded run, read only, with a way to ask the same question again as a new run. */
export function ChatView({
  runId,
  theme,
  onAskAgain,
}: {
  runId: string;
  theme: Theme;
  onAskAgain: (request: AskRequest) => void;
}) {
  const state = useRun(runId);
  const run = state.kind === "ok" ? runFromRecord(state.run) : null;

  return (
    <div className={styles.page}>
      <main className={`${styles.chat} view`}>
        <a href={hrefFor("chats")} className={`${styles.back} hv`}>
          ← All chats
        </a>
        {state.kind === "loading" && <ListSkeleton />}
        {state.kind === "missing" && (
          <p className={styles.empty} role="status">
            The run file has no run with this id. It may have been removed, or the server reads a different file.
          </p>
        )}
        {state.kind === "off" && (
          <p className={styles.empty} role="status">
            Run recording is off on this server, so past chats cannot be read back.
          </p>
        )}
        {state.kind === "error" && (
          <p className={styles.empty} role="alert">
            {state.message}
          </p>
        )}
        {run && <Question run={run} />}
        {run && run.answer && <AnswerPanel run={run} theme={theme} />}
        {run && !run.answer && (
          <Notice tone="error" title="This run has no answer" onRetry={() => onAskAgain(run.request)} retryLabel="Ask again">
            {run.error}
          </Notice>
        )}
      </main>
      {run && (
        <div className={styles.bar}>
          <p>
            Ask again runs the same question against {run.request.clusters ? run.request.clusters.join(", ") : "every cluster"} as a new
            run, on the data the clusters report now.
          </p>
          <button type="button" className={`${styles.again} tac`} onClick={() => onAskAgain(run.request)}>
            Ask again
          </button>
        </div>
      )}
    </div>
  );
}

function emptyText(query: string, mine: boolean): string {
  if (query) return mine ? `None of your chats match “${query}”.` : `No chats match “${query}”.`;
  return mine
    ? "You have not asked anything while signed in yet. Turn off Mine to see everyone's chats."
    : "No chats yet. Questions asked from Home show up here once they finish.";
}
