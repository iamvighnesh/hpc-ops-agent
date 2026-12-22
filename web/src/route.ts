import { useEffect, useState } from "react";

export type View = "home" | "chats" | "settings";
export const VIEWS: readonly View[] = ["home", "chats", "settings"];

const PATHS: Record<View, string> = { home: "#/", chats: "#/chats", settings: "#/settings" };

// A past chat opens at #/chats/<runId>.
const CHAT = /^#\/chats\/([0-9a-f-]{36})$/;

export function viewFromHash(hash: string): View {
  if (CHAT.test(hash)) return "chats";
  const match = VIEWS.find((v) => PATHS[v] === hash);
  return match ?? "home";
}

export function chatFromHash(hash: string): string | null {
  return CHAT.exec(hash)?.[1] ?? null;
}

export function hrefFor(view: View): string {
  return PATHS[view];
}

export function chatHref(runId: string): string {
  return `#/chats/${runId}`;
}

export interface Route {
  view: View;
  // The run id of the open chat, on #/chats/<runId>.
  chat: string | null;
}

export function routeFromHash(hash: string): Route {
  return { view: viewFromHash(hash), chat: chatFromHash(hash) };
}

/** The current view and open chat, from the URL hash so links and the back button work. */
export function useRoute(): Route {
  const [route, setRoute] = useState<Route>(() => routeFromHash(window.location.hash));
  useEffect(() => {
    const onChange = () => setRoute(routeFromHash(window.location.hash));
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
}
