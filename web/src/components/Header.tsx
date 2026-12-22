import type { CSSProperties, ReactNode } from "react";

import { type View, VIEWS, hrefFor } from "../route";
import type { Theme } from "../theme";
import type { Account } from "./AuthGate";
import styles from "./Header.module.css";
import { Logo } from "./Logo";
import { UserMenu } from "./UserMenu";

const LABELS: Record<View, string> = { home: "Home", chats: "Chats", settings: "Settings" };

const ICONS: Record<View, ReactNode> = {
  home: (
    <>
      <path d="M4 11l8-6.5 8 6.5" />
      <path d="M6 9.5V20h12V9.5" />
      <path d="M10 20v-5h4v5" />
    </>
  ),
  chats: <path d="M4 5h16v11H9l-5 4z" />,
  settings: (
    <>
      <circle cx="12" cy="12" r="3" />
      <path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M5.3 18.7l2.1-2.1M16.6 7.4l2.1-2.1" />
    </>
  ),
};

export function Header({
  view,
  theme,
  onToggleTheme,
  onHome,
  account = null,
}: {
  view: View;
  theme: Theme;
  onToggleTheme: () => void;
  /** Called when a Home link is clicked, so it also leaves an open answer. */
  onHome: () => void;
  /** The signed-in person when sign-in is on; null leaves the account menu out. */
  account?: Account | null;
}) {
  const themeLabel = theme === "dark" ? "Switch to light mode" : "Switch to dark mode";
  return (
    <header className={styles.header}>
      <div className={styles.side}>
        <a href={hrefFor("home")} className={`${styles.home} hv`} aria-label="HPCOps home" onClick={onHome}>
          <Logo />
          <span className={styles.word}>
            HPC<span>Ops</span>
          </span>
        </a>
      </div>
      <nav aria-label="Main" className={styles.nav}>
        <span
          className={styles.pill}
          aria-hidden="true"
          style={{ "--index": VIEWS.indexOf(view) } as CSSProperties}
        />
        {VIEWS.map((v) => (
          <a
            key={v}
            href={hrefFor(v)}
            className={styles.item}
            aria-current={v === view ? "page" : undefined}
            onClick={v === "home" ? onHome : undefined}
          >
            <svg
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              {ICONS[v]}
            </svg>
            <span className={styles.label}>{LABELS[v]}</span>
          </a>
        ))}
      </nav>
      <div className={`${styles.side} ${styles.end}`}>
        <button
          type="button"
          className={`${styles.icon} tac hv`}
          onClick={onToggleTheme}
          aria-label={themeLabel}
          title={themeLabel}
        >
          <span className={`${styles.swap} ${theme === "dark" ? styles.off : ""}`} aria-hidden="true">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
              <circle cx="12" cy="12" r="4" />
              <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
            </svg>
          </span>
          <span className={`${styles.swap} ${theme === "dark" ? "" : styles.off}`} aria-hidden="true">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" />
            </svg>
          </span>
        </button>
        {account && <UserMenu account={account} />}
      </div>
    </header>
  );
}
