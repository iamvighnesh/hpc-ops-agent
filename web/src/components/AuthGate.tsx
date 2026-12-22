import { type ReactNode, useEffect, useState } from "react";

import { type AuthState, type SignedInUser, startAuth } from "../auth";
import { useTheme } from "../theme";
import styles from "./AuthGate.module.css";
import { Logo } from "./Logo";

export interface Account {
  user: SignedInUser;
  signOut: () => void;
}

/** Shows the app once the API's sign-in needs are met: at once with auth off, after Microsoft sign-in with it on. */
export function AuthGate({ children }: { children: (account: Account | null) => ReactNode }) {
  const [state, setState] = useState<AuthState>({ kind: "loading" });
  // The gate shows before the app, so it applies the saved theme itself.
  useTheme();

  useEffect(() => {
    let live = true;
    startAuth().then(
      (next) => live && setState(next),
      (err: unknown) =>
        live &&
        setState({
          kind: "error",
          message: err instanceof Error && err.message.startsWith("The API") ? err.message : "The HPCOps API is not reachable.",
        }),
    );
    return () => {
      live = false;
    };
  }, []);

  switch (state.kind) {
    case "off":
      return children(null);
    case "signedIn":
      return children({ user: state.user, signOut: state.signOut });
    case "loading":
      return <div className={styles.page} aria-busy="true" aria-label="Loading" />;
    case "signedOut":
      return (
        <main className={`${styles.page} view`}>
          <section className={styles.card} aria-labelledby="signin-title">
            <Logo size={44} />
            <h1 id="signin-title">Sign in to HPCOps</h1>
            <p>This HPCOps server asks you to sign in with {state.providerName}.</p>
            <button type="button" className={`${styles.signin} tac`} onClick={state.signIn}>
              {state.provider === "entra" ? <MicrosoftMark /> : <KeyMark />}
              Sign in with {state.providerName}
            </button>
            <p className={styles.note}>
              Read-only: signing in lets you ask about the clusters. Answers never change a cluster.
            </p>
          </section>
        </main>
      );
    case "error":
      return (
        <main className={`${styles.page} view`}>
          <section className={styles.card} role="alert">
            <Logo size={44} />
            <h1>HPCOps cannot start</h1>
            <p>{state.message}</p>
          </section>
        </main>
      );
  }
}

/** A key, for sign-in with an IdP that has no logo here. */
function KeyMark() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="7.5" cy="15.5" r="4.5" />
      <path d="m10.7 12.3 9.3-9.3M17 6l3 3M14 9l2 2" />
    </svg>
  );
}

/** The four-square Microsoft logo, as Microsoft's sign-in button guidelines show it. */
function MicrosoftMark() {
  return (
    <svg width="18" height="18" viewBox="0 0 21 21" aria-hidden="true">
      <rect x="1" y="1" width="9" height="9" fill="#f25022" />
      <rect x="11" y="1" width="9" height="9" fill="#7fba00" />
      <rect x="1" y="11" width="9" height="9" fill="#00a4ef" />
      <rect x="11" y="11" width="9" height="9" fill="#ffb900" />
    </svg>
  );
}
