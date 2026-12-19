import { useEffect, useState } from "react";

export type View = "home" | "chats" | "settings";
export const VIEWS: readonly View[] = ["home", "chats", "settings"];

const PATHS: Record<View, string> = { home: "#/", chats: "#/chats", settings: "#/settings" };

export function viewFromHash(hash: string): View {
  const match = VIEWS.find((v) => PATHS[v] === hash);
  return match ?? "home";
}

export function hrefFor(view: View): string {
  return PATHS[view];
}

/** The current view, from the URL hash so links and the back button work. */
export function useView(): View {
  const [view, setView] = useState<View>(() => viewFromHash(window.location.hash));
  useEffect(() => {
    const onChange = () => setView(viewFromHash(window.location.hash));
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return view;
}
