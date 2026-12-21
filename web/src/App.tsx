import { useEffect, useState } from "react";

import type { AttentionItem } from "./api";
import { AskView } from "./components/AskView";
import { ComingSoon } from "./components/ComingSoon";
import { Header } from "./components/Header";
import { Home } from "./components/Home";
import { SimBanner } from "./components/SimBanner";
import { useView } from "./route";
import { useTheme } from "./theme";
import { useAsk } from "./useAsk";
import { useFleet } from "./useFleet";

export function App() {
  const view = useView();
  const [theme, toggleTheme] = useTheme();
  const fleet = useFleet();
  const now = useNow(30_000);
  const { run, ask, stop, reset } = useAsk();

  const askAll = (question: string) => ask({ question, mode: "single" });
  const investigate = (item: AttentionItem) =>
    ask({ question: item.question, mode: "single", clusters: [item.cluster] });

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
        <Home key="home" state={fleet} now={now} onAsk={askAll} onInvestigate={investigate} />
      )}
      {view === "chats" && (
        <ComingSoon key="chats" title="Chats">
          Past questions and answers will be listed here once runs can be read back from the API.
        </ComingSoon>
      )}
      {view === "settings" && (
        <ComingSoon key="settings" title="Settings">
          Model, data source and guardrail settings will be shown here.
        </ComingSoon>
      )}
    </>
  );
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
