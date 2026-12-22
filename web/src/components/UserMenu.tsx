import { useEffect, useId, useRef, useState } from "react";

import { initials } from "../auth";
import type { Account } from "./AuthGate";
import styles from "./UserMenu.module.css";

/** The signed-in person's initials; the menu opens from the button's corner and holds Sign out. */
export function UserMenu({ account }: { account: Account }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const menuId = useId();
  const { user } = account;

  useEffect(() => {
    if (!open) return;
    const close = (event: Event) => {
      if (event instanceof KeyboardEvent ? event.key === "Escape" : !box.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("pointerdown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("pointerdown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  return (
    <div className={styles.box} ref={box}>
      <button
        type="button"
        className={`${styles.avatar} tac`}
        aria-label={`Account: ${user.name}`}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={menuId}
        onClick={() => setOpen((o) => !o)}
      >
        {initials(user.name)}
      </button>
      {open && (
        <div id={menuId} role="menu" aria-label="Account" className={styles.menu}>
          <div className={styles.who}>
            <span className={styles.name}>{user.name}</span>
            <span className={styles.username}>{user.username}</span>
          </div>
          <button type="button" role="menuitem" className={`${styles.item} hv`} onClick={account.signOut}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9" />
            </svg>
            Sign out
          </button>
        </div>
      )}
    </div>
  );
}
