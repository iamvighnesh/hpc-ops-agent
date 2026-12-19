import { useEffect, useState } from "react";

import { ComingSoon } from "./components/ComingSoon";
import { Header } from "./components/Header";
import { Home } from "./components/Home";
import { SimBanner } from "./components/SimBanner";
import { useView } from "./route";
import { useTheme } from "./theme";
import { useFleet } from "./useFleet";

export function App() {
  const view = useView();
  const [theme, toggleTheme] = useTheme();
  const fleet = useFleet();
  const now = useNow(30_000);

  return (
    <>
      <Header view={view} theme={theme} onToggleTheme={toggleTheme} />
      {fleet.kind === "ok" && <SimBanner fleet={fleet.fleet} />}
      {view === "home" && <Home key="home" state={fleet} now={now} />}
      {view === "chats" && (
        <ComingSoon key="chats" title="Chats">
          Past questions and answers will be listed here once the ask flow lands.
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
