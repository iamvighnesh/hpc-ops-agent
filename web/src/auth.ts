// Microsoft Entra ID sign-in. The API says at GET /api/auth/config whether it wants
// tokens; when it does, MSAL signs in with a redirect (authorization code + PKCE, no
// secret) and every API call carries an access token for the API's access_as_user scope.

import type { AccountInfo, IPublicClientApplication } from "@azure/msal-browser";

export type AuthConfig = { mode: "off" } | { mode: "entra"; tenantId: string; clientId: string; scope: string };

export interface SignedInUser {
  name: string;
  username: string;
}

export type AuthState =
  | { kind: "loading" }
  | { kind: "off" }
  | { kind: "signedOut"; signIn: () => void }
  | { kind: "signedIn"; user: SignedInUser; signOut: () => void }
  | { kind: "error"; message: string };

// MSAL's bridge page: it hands the sign-in response back to this app. Register this
// exact URL as a SPA redirect URI on the web app registration.
export const REDIRECT_PATH = "/redirect.html";

type TokenSource = () => Promise<string>;
let tokenSource: TokenSource | null = null;

/** fetch() for the API: adds the access token when sign-in is on. */
export async function apiFetch(input: string, init: RequestInit = {}): Promise<Response> {
  if (!tokenSource) return fetch(input, init);
  const token = await tokenSource();
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${token}`);
  return fetch(input, { ...init, headers });
}

export async function fetchAuthConfig(): Promise<AuthConfig> {
  const response = await fetch("/api/auth/config", { headers: { Accept: "application/json" } });
  if (!response.ok) throw new Error(`The API answered ${response.status} for its sign-in settings.`);
  const body = (await response.json()) as Partial<AuthConfig>;
  return body.mode === "entra" ? (body as AuthConfig) : { mode: "off" };
}

/** Reads the API's sign-in settings, finishes a sign-in redirect if one is returning, and reports who is signed in. */
// One sign-in start per page load. MSAL wants a single PublicClientApplication, and its
// handleRedirectPromise consumes the response Microsoft sent back: a second instance (React
// StrictMode runs effects twice in development) would find nothing and show the sign-in
// screen again, even though the first instance just signed the user in.
let started: Promise<AuthState> | null = null;

export function startAuth(): Promise<AuthState> {
  started ??= begin();
  return started;
}

// Tests start each case from a fresh page load.
export function resetAuthForTests(): void {
  started = null;
  tokenSource = null;
}

async function begin(): Promise<AuthState> {
  const config = await fetchAuthConfig();
  if (config.mode === "off") {
    tokenSource = null;
    return { kind: "off" };
  }

  // MSAL loads only when the API asks for sign-in.
  const msal = await import("@azure/msal-browser");
  const origin = window.location.origin;
  const app: IPublicClientApplication = new msal.PublicClientApplication({
    auth: {
      clientId: config.clientId,
      authority: `https://login.microsoftonline.com/${config.tenantId}`,
      redirectUri: `${origin}${REDIRECT_PATH}`,
      postLogoutRedirectUri: origin,
    },
    // Tokens live for this tab's session only, not across browser restarts.
    cache: { cacheLocation: "sessionStorage" },
  });
  await app.initialize();
  const returned = await app.handleRedirectPromise();
  const account: AccountInfo | null = returned?.account ?? app.getAllAccounts()[0] ?? null;
  const scopes = [config.scope];

  if (!account) {
    tokenSource = null;
    return { kind: "signedOut", signIn: () => void app.loginRedirect({ scopes }) };
  }

  app.setActiveAccount(account);
  tokenSource = async () => {
    try {
      // Served from the cache until the token nears expiry, then refreshed silently.
      return (await app.acquireTokenSilent({ scopes, account })).accessToken;
    } catch (err) {
      if (err instanceof msal.InteractionRequiredAuthError) {
        // The session ended or consent is needed: back to Microsoft, then back here.
        await app.acquireTokenRedirect({ scopes, account });
      }
      throw err;
    }
  };
  return {
    kind: "signedIn",
    user: { name: account.name ?? account.username, username: account.username },
    signOut: () => void app.logoutRedirect({ account }),
  };
}

/** Initials for the avatar: first letters of the first and last words of the name. */
export function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) return "?";
  const first = words[0]![0]!;
  const last = words.length > 1 ? words[words.length - 1]![0]! : "";
  return (first + last).toUpperCase();
}
