import { type KeyboardEvent, type ReactNode, useEffect, useMemo, useRef, useState } from "react";

import { type Mode, type RunSummary, RunsOffError, fetchRuns } from "../api";
import { clustersText, whenText } from "../chats";
import styles from "./CommandPalette.module.css";

const RECENT = 5;
const SEARCH_DELAY_MS = 150;

export interface PaletteActions {
  openChat: (runId: string) => void;
  newQuestion: () => void;
  chats: (query: string) => void;
  settings: () => void;
  toggleMode: () => void;
}

interface Item {
  id: string;
  group: "Recent chats" | "Chats" | "Go to";
  icon: ReactNode;
  label: ReactNode;
  // Words the query is matched against, for actions.
  words?: string;
  sub?: string;
  right?: string;
  run: () => void;
}

type ChatsState = { kind: "loading" } | { kind: "ok"; runs: RunSummary[] } | { kind: "off" } | { kind: "error" };

/**
 * ⌘K from anywhere: search past chats (GET /api/runs?q=) and jump to a view. The list is
 * a combobox: arrow keys move, Enter opens, Escape closes and returns focus.
 */
export function CommandPalette({
  mode,
  now,
  actions,
  onClose,
}: {
  mode: Mode;
  now: Date;
  actions: PaletteActions;
  onClose: () => void;
}) {
  const [query, setQuery] = useState("");
  const [chats, setChats] = useState<ChatsState>({ kind: "loading" });
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const q = query.trim();

  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    input.current?.focus();
    return () => opener?.focus();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(
      () => {
        fetchRuns({ q, limit: RECENT }, controller.signal).then(
          (page) => setChats({ kind: "ok", runs: page.runs }),
          (err: unknown) => {
            if (err instanceof DOMException && err.name === "AbortError") return;
            setChats({ kind: err instanceof RunsOffError ? "off" : "error" });
          },
        );
      },
      q ? SEARCH_DELAY_MS : 0,
    );
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [q]);

  const items = useMemo<Item[]>(() => {
    const close = (run: () => void) => () => {
      onClose();
      run();
    };
    const found: Item[] =
      chats.kind === "ok"
        ? chats.runs.map((run) => ({
            id: `chat-${run.runId}`,
            group: q ? "Chats" : "Recent chats",
            icon: <ChatIcon />,
            label: highlight(run.question, q),
            sub: clustersText(run.clusters),
            right: whenText(run.startedAt, now),
            run: close(() => actions.openChat(run.runId)),
          }))
        : [];
    const goTo: Item[] = [
      {
        id: "new",
        group: "Go to",
        icon: <PlusIcon />,
        label: "New question",
        words: "new question ask home",
        right: "Home",
        run: close(actions.newQuestion),
      },
      {
        id: "chats",
        group: "Go to",
        icon: <ListIcon />,
        label: "Chats",
        words: "chats history runs",
        run: close(() => actions.chats("")),
      },
      {
        id: "settings",
        group: "Go to",
        icon: <GearIcon />,
        label: "Settings",
        words: "settings server erase",
        run: close(actions.settings),
      },
      {
        id: "mode",
        group: "Go to",
        icon: <PeopleIcon />,
        label: mode === "multi" ? "Use single agent for new questions" : "Use multi-agent for new questions",
        words: "mode agent single multi sub-agent orchestrator",
        sub: mode === "multi" ? "now multi-agent" : "now single agent",
        run: close(actions.toggleMode),
      },
    ];
    const needle = q.toLowerCase();
    const matching = needle
      ? goTo.filter((item) => `${String(item.label)} ${item.words ?? ""}`.toLowerCase().includes(needle))
      : goTo;
    const all: Item[] =
      q && chats.kind === "ok" && chats.runs.length > 0
        ? [
            ...matching,
            {
              id: "all",
              group: "Go to",
              icon: <ListIcon />,
              label: `All chats matching “${q}”`,
              right: "Chats",
              run: close(() => actions.chats(q)),
            },
          ]
        : matching;
    return [...found, ...all];
  }, [chats, q, mode, now, actions, onClose]);

  useEffect(() => setActive(0), [q, chats.kind]);
  const current = Math.min(active, items.length - 1);

  useEffect(() => {
    list.current?.querySelector(`[data-index="${current}"]`)?.scrollIntoView?.({ block: "nearest" }); // jsdom has no scrollIntoView
  }, [current]);

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    const count = items.length;
    if (event.key === "Escape") {
      // Only the palette closes, not a dialog open under it.
      event.preventDefault();
      event.stopPropagation();
      onClose();
    } else if (event.key === "ArrowDown" && count) {
      event.preventDefault();
      setActive((current + 1) % count);
    } else if (event.key === "ArrowUp" && count) {
      event.preventDefault();
      setActive((current - 1 + count) % count);
    } else if (event.key === "Enter" && count) {
      event.preventDefault();
      items[current]?.run();
    } else if (event.key === "Tab") {
      // Focus stays in the dialog: the list is reached with the arrow keys.
      event.preventDefault();
    }
  };

  const groups = [...new Set(items.map((item) => item.group))];

  return (
    <div className={styles.scrim} onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <div role="dialog" aria-modal="true" aria-label="Search chats and go to" className={styles.dialog}>
        <div className={styles.searchrow}>
          <SearchIcon />
          <input
            ref={input}
            role="combobox"
            aria-expanded="true"
            aria-controls="palette-list"
            aria-activedescendant={items[current] ? `palette-${items[current].id}` : undefined}
            aria-autocomplete="list"
            aria-label="Search chats or go to"
            placeholder="Search chats or jump to…"
            value={query}
            maxLength={200}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={onKeyDown}
          />
          <kbd aria-hidden="true">esc</kbd>
        </div>
        <div ref={list} id="palette-list" role="listbox" aria-label="Results" className={styles.list}>
          {chats.kind === "loading" && (
            <div className={styles.group} aria-hidden="true">
              <span className="skel" style={{ width: 110, height: 10, margin: "10px 12px" }} />
              {[0, 1, 2].map((i) => (
                <span key={i} className="skel" style={{ height: 32, margin: "6px 12px", borderRadius: 8 }} />
              ))}
            </div>
          )}
          {groups.map((group) => (
            <div key={group} role="group" aria-labelledby={`palette-group-${slug(group)}`} className={styles.group}>
              <div id={`palette-group-${slug(group)}`} className={styles.grouptitle}>
                {group}
              </div>
              {items.map((item, index) =>
                item.group !== group ? null : (
                  <div
                    key={item.id}
                    id={`palette-${item.id}`}
                    data-index={index}
                    role="option"
                    aria-selected={index === current}
                    className={styles.option}
                    onMouseMove={() => index !== current && setActive(index)}
                    onClick={item.run}
                  >
                    <span className={styles.icon} aria-hidden="true">
                      {item.icon}
                    </span>
                    <span className={styles.label}>
                      {item.label}
                      {item.sub && <span className={styles.sub}>{item.sub}</span>}
                    </span>
                    {item.right && <span className={styles.right}>{item.right}</span>}
                    <kbd className={styles.enter} aria-hidden="true">
                      ↵
                    </kbd>
                  </div>
                ),
              )}
            </div>
          ))}
          {chats.kind !== "loading" && items.length === 0 && (
            <p className={styles.empty} role="status">
              No chats or actions match “{q}”.
            </p>
          )}
          {chats.kind === "off" && !q && (
            <p className={styles.empty} role="status">
              Run recording is off on this server, so there are no chats to search.
            </p>
          )}
          {chats.kind === "error" && (
            <p className={styles.empty} role="status">
              Chats could not be loaded from the HPCOps API.
            </p>
          )}
        </div>
        <div className={styles.foot} aria-hidden="true">
          <span>
            <kbd>↑</kbd> <kbd>↓</kbd> move
          </span>
          <span>
            <kbd>↵</kbd> open
          </span>
          <span>
            <kbd>esc</kbd> close
          </span>
          <span className={styles.hint}>
            <kbd>⌘K</kbd> opens this anywhere
          </span>
        </div>
      </div>
    </div>
  );
}

function slug(text: string): string {
  return text.toLowerCase().replace(/\W+/g, "-");
}

/** The question with the first match of the query marked. */
function highlight(text: string, query: string): ReactNode {
  const at = query ? text.toLowerCase().indexOf(query.toLowerCase()) : -1;
  if (at === -1) return text;
  return (
    <>
      {text.slice(0, at)}
      <mark>{text.slice(at, at + query.length)}</mark>
      {text.slice(at + query.length)}
    </>
  );
}

function Svg({ children, size = 16 }: { children: ReactNode; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {children}
    </svg>
  );
}

function SearchIcon() {
  return (
    <Svg size={18}>
      <circle cx="11" cy="11" r="7" />
      <path d="M20 20l-3.5-3.5" />
    </Svg>
  );
}

function ChatIcon() {
  return (
    <Svg>
      <path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z" />
    </Svg>
  );
}

function PlusIcon() {
  return (
    <Svg>
      <path d="M12 5v14M5 12h14" />
    </Svg>
  );
}

function ListIcon() {
  return (
    <Svg>
      <path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01" />
    </Svg>
  );
}

function GearIcon() {
  return (
    <Svg>
      <circle cx="12" cy="12" r="3" />
      <path d="M12 2v3M12 19v3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M2 12h3M19 12h3M4.9 19.1L7 17M17 7l2.1-2.1" />
    </Svg>
  );
}

function PeopleIcon() {
  return (
    <Svg>
      <circle cx="9" cy="8" r="3.2" />
      <path d="M3 20c0-3.3 2.7-5.5 6-5.5s6 2.2 6 5.5" />
      <circle cx="17" cy="9" r="2.6" />
      <path d="M16.5 14.6c2.6.3 4.5 2.3 4.5 5.4" />
    </Svg>
  );
}
