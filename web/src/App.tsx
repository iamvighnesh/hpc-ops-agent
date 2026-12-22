import { useCallback, useEffect, useState } from "react";

import type { AskRequest, AttentionItem } from "./api";
import { AskView } from "./components/AskView";
import { ChatsList, ChatView } from "./components/Chats";
import { ClusterScope } from "./components/ClusterScope";
import { ComingSoon } from "./components/ComingSoon";
import { Header } from "./components/Header";
import { Home } from "./components/Home";
import { SimBanner } from "./components/SimBanner";
import { Toast } from "./components/Toast";
import { hrefFor, useRoute } from "./route";
import { type Scope, scopeLabel } from "./scope";
import { useTheme } from "./theme";
import { useAsk } from "./useAsk";
import { useClusters } from "./useClusters";
import { useFleet } from "./useFleet";

export function App() {
  const { view, chat } = useRoute();
  const [theme, toggleTheme] = useTheme();
  const fleet = useFleet();
  const now = useNow(30_000);
  const { run, ask, stop, reset } = useAsk();
  const clusters = useClusters();
  // The scope stays until it is changed; a reload starts from every cluster again.
  const [scope, setScope] = useState<Scope>(null);
  const [picking, setPicking] = useState(false);
  const [toast, setToast] = useState<{ message: string; previous: Scope } | null>(null);
  const closePicker = useCallback(() => setPicking(false), []);
  const clearToast = useCallback(() => setToast(null), []);

  const total = clusters.kind === "ok" ? clusters.clusters.length : null;
  const applyScope = (next: Scope) => {
    setPicking(false);
    if (sameScope(next, scope)) return;
    setToast({ message: `Scope: ${scopeLabel(next, total)}`, previous: scope });
    setScope(next);
  };

  const askAll = (question: string) =>
    ask(scope === null ? { question, mode: "single" } : { question, mode: "single", clusters: scope });
  const investigate = (item: AttentionItem) =>
    ask({ question: item.question, mode: "single", clusters: [item.cluster] });
  // A past chat is asked again as a new run on Home, with its question, mode and clusters.
  const askAgain = (request: AskRequest) => {
    ask(request);
    window.location.hash = hrefFor("home");
  };

  return (
    <>
      <Header view={view} theme={theme} onToggleTheme={toggleTheme} onHome={reset} />
      {fleet.kind === "ok" && <SimBanner fleet={fleet.fleet} />}
      {view === "home" && run && (
        <AskView
          key="ask"
          run={run}
          theme={theme}
          // A follow-up keeps the clusters of the question before it; the bar says which.
          onAsk={(question) => ask({ ...run.request, question })}
          onStop={stop}
          onRetry={() => ask(run.request)}
        />
      )}
      {view === "home" && !run && (
        <Home
          key="home"
          state={fleet}
          now={now}
          onAsk={askAll}
          onInvestigate={investigate}
          // The picker needs the server's cluster list; until it loads the chip is plain text.
          scope={clusters.kind === "ok" ? { label: scopeLabel(scope, total), onOpen: () => setPicking(true) } : undefined}
        />
      )}
      {view === "chats" && !chat && <ChatsList key="chats" now={now} />}
      {view === "chats" && chat && <ChatView key={chat} runId={chat} theme={theme} onAskAgain={askAgain} />}
      {view === "settings" && (
        <ComingSoon key="settings" title="Settings">
          Model, data source and guardrail settings will be shown here.
        </ComingSoon>
      )}
      {picking && clusters.kind === "ok" && (
        <ClusterScope
          clusters={clusters.clusters}
          cards={fleet.kind === "ok" ? fleet.fleet.clusters : null}
          scope={scope}
          onApply={applyScope}
          onClose={closePicker}
        />
      )}
      {toast && (
        <Toast
          message={toast.message}
          onUndo={() => setScope(toast.previous)}
          onDone={clearToast}
        />
      )}
    </>
  );
}

function sameScope(a: Scope, b: Scope): boolean {
  if (a === null || b === null) return a === b;
  return a.length === b.length && a.every((name) => b.includes(name));
}

/** The current time, refreshed so greetings and freshness labels stay right. */
function useNow(everyMs: number): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), everyMs);
    return () => clearInterval(id);
  }, [everyMs]);
  return now;
}
