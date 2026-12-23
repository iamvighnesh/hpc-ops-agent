import { useCallback, useEffect, useMemo, useState } from "react";

import type { AskRequest, AttentionItem } from "./api";
import { AskView } from "./components/AskView";
import type { Account } from "./components/AuthGate";
import { ChatsList, ChatView } from "./components/Chats";
import { ClusterScope } from "./components/ClusterScope";
import { CommandPalette, type PaletteActions } from "./components/CommandPalette";
import { Header } from "./components/Header";
import { Settings } from "./components/Settings";
import { Home } from "./components/Home";
import { Toast } from "./components/Toast";
import { useMode } from "./mode";
import { chatHref, hrefFor, useRoute } from "./route";
import { type Scope, scopeLabel } from "./scope";
import { useTheme } from "./theme";
import { useAsk } from "./useAsk";
import { useClusters } from "./useClusters";
import { useFleet } from "./useFleet";

export function App({ account = null }: { account?: Account | null }) {
  const { view, chat } = useRoute();
  const [theme, toggleTheme] = useTheme();
  const [mode, setMode] = useMode();
  const fleet = useFleet();
  const now = useNow(30_000);
  const { run, ask, stop, reset } = useAsk();
  const clusters = useClusters();
  // The scope stays until it is changed; a reload starts from every cluster again.
  const [scope, setScope] = useState<Scope>(null);
  const [picking, setPicking] = useState(false);
  // id restarts the toast's timer when a new change replaces one still showing.
  const [toast, setToast] = useState<{ id: number; message: string; undo?: () => void } | null>(null);
  const showToast = useCallback(
    (message: string, undo?: () => void) => setToast((t) => ({ id: (t?.id ?? 0) + 1, message, undo })),
    [],
  );
  const closePicker = useCallback(() => setPicking(false), []);
  const clearToast = useCallback(() => setToast(null), []);
  const [palette, setPalette] = useState(false);
  const closePalette = useCallback(() => setPalette(false), []);
  // A search handed over from the palette; the Chats view starts with it.
  const [chatsQuery, setChatsQuery] = useState("");

  useEffect(() => {
    // ⌘K (Ctrl+K off the Mac) opens the palette from any view, and closes it again.
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && !event.altKey && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPalette((open) => !open);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    // The handed-over search applies once; Chats opened later from the nav starts empty.
    if (view !== "chats") setChatsQuery("");
  }, [view]);

  const toggleMode = useCallback(() => {
    const next = mode === "multi" ? "single" : "multi";
    setMode(next);
    showToast(`New questions: ${next === "multi" ? "multi-agent" : "single agent"}`, () => setMode(mode));
  }, [mode, setMode, showToast]);

  const paletteActions = useMemo<PaletteActions>(
    () => ({
      openChat: (runId) => {
        window.location.hash = chatHref(runId);
      },
      newQuestion: () => {
        reset();
        window.location.hash = hrefFor("home");
      },
      chats: (query) => {
        setChatsQuery(query);
        window.location.hash = hrefFor("chats");
      },
      settings: () => {
        window.location.hash = hrefFor("settings");
      },
      toggleMode,
    }),
    [reset, toggleMode],
  );

  const total = clusters.kind === "ok" ? clusters.clusters.length : null;
  const applyScope = (next: Scope) => {
    setPicking(false);
    if (sameScope(next, scope)) return;
    const previous = scope;
    showToast(`Scope: ${scopeLabel(next, total)}`, () => setScope(previous));
    setScope(next);
  };

  const askAll = (question: string) =>
    ask(scope === null ? { question, mode } : { question, mode, clusters: scope });
  const investigate = (item: AttentionItem) =>
    ask({ question: item.question, mode, clusters: [item.cluster] });
  // A past chat is asked again as a new run on Home, with its question, mode and clusters.
  const askAgain = (request: AskRequest) => {
    ask(request);
    window.location.hash = hrefFor("home");
  };

  return (
    <>
      <Header view={view} theme={theme} onToggleTheme={toggleTheme} onHome={reset} account={account} />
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
          mode={{ mode, onToggle: toggleMode }}
          // The picker needs the server's cluster list; until it loads the chip is plain text.
          scope={clusters.kind === "ok" ? { label: scopeLabel(scope, total), onOpen: () => setPicking(true) } : undefined}
        />
      )}
      {view === "chats" && !chat && (
        <ChatsList key={`chats-${chatsQuery}`} now={now} signedIn={account !== null} initialQuery={chatsQuery} />
      )}
      {view === "chats" && chat && <ChatView key={chat} runId={chat} theme={theme} onAskAgain={askAgain} />}
      {view === "settings" && (
        <Settings
          key="settings"
          mode={mode}
          onMode={setMode}
          clusters={clusters}
          // Erased runs are deleted, not hidden, so this toast has no Undo.
          onErased={(count) => showToast(`Erased ${count} ${count === 1 ? "run" : "runs"}`)}
        />
      )}
      {palette && <CommandPalette mode={mode} now={now} actions={paletteActions} onClose={closePalette} />}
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
          key={toast.id}
          message={toast.message}
          onUndo={toast.undo}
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
