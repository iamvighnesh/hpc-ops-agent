import { useCallback, useState } from "react";

import type { Mode } from "./api";

const KEY = "hpcops-mode";

function initialMode(): Mode {
  return localStorage.getItem(KEY) === "multi" ? "multi" : "single";
}

/** The agent mode for new questions, kept in this browser's localStorage. */
export function useMode(): [Mode, (mode: Mode) => void] {
  const [mode, setMode] = useState<Mode>(initialMode);
  const choose = useCallback((next: Mode) => {
    localStorage.setItem(KEY, next);
    setMode(next);
  }, []);
  return [mode, choose];
}
