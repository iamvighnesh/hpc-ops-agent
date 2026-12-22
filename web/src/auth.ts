// Sign-in with any OpenID Connect identity provider (IdP). The API says at
// GET /api/auth/config whether it wants tokens; when it does, oidc-client-ts signs in with
// a redirect (authorization code + PKCE, no secret) and every API call carries the access
// token. Microsoft Entra ID is one such IdP, set up the same way as any other.

import type { User, UserManager } from "oidc-client-ts";

export type AuthConfig =
  | { mode: "off" }
  | {
      mode: "oidc";
      // "entra" for a Microsoft Entra ID issuer, so the button can show Microsoft's logo.
      provider: string;
      providerName: string;
      issuer: string;
      clientId: string;
      scope: string;
      // Sent on the sign-in request when the IdP needs it to pick the API, as Auth0 does.
      audience?: string;
    };
type OidcAuthConfig = Extract<AuthConfig, { mode: "oidc" }>;

export interface SignedInUser {
  name: string;
  username: string;
}

export type AuthState =
  | { kind: "loading" }
  | { kind: "off" }
  | { kind: "signedOut"; provider: string; providerName: string; signIn: () => void }
  | { kind: "signedIn"; user: SignedInUser; signOut: () => void }
  | { kind: "error"; message: string };

// The page the IdP sends the browser back to, after sign-in and for silent renewal in a
// hidden iframe. Register this exact URL as a redirect URI on the IdP's client.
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
  return body.mode === "oidc" ? (body as AuthConfig) : { mode: "off" };
}

/** The OpenID Connect client for the API's IdP. oidc-client-ts loads only when sign-in is on. */
export async function createUserManager(config: OidcAuthConfig): Promise<UserManager> {
  const oidc = await import("oidc-client-ts");
  const origin = window.location.origin;
  return new oidc.UserManager({
    authority: config.issuer,
    client_id: config.clientId,
    redirect_uri: `${origin}${REDIRECT_PATH}`,
    silent_redirect_uri: `${origin}${REDIRECT_PATH}`,
    post_logout_redirect_uri: origin,
    response_type: "code",
    scope: config.scope,
    extraQueryParams: config.audience ? { audience: config.audience } : {},
    // Tokens live for this tab's session only, not across browser restarts.
    userStore: new oidc.WebStorageStateStore({ store: window.sessionStorage }),
    // Renews the access token shortly before it expires: with the refresh token when the IdP
    // issued one (offline_access), otherwise in a hidden iframe.
    automaticSilentRenew: true,
    // The ID token's claims name the user; the userinfo endpoint is not needed.
    loadUserInfo: false,
  });
}

function signedInUser(user: User): SignedInUser {
  const profile = user.profile;
  const username = profile.preferred_username ?? profile.email ?? "";
  return { name: profile.name ?? (username || "Signed in"), username };
}

// One sign-in start per page load: React StrictMode runs effects twice in development, and a
// second client could act on a half-finished sign-in.
let started: Promise<AuthState> | null = null;

/** Reads the API's sign-in settings and reports who is signed in, if anyone. */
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

  const manager = await createUserManager(config);
  // Back to the same view after sign-in: the hash route travels through the IdP and back.
  const signIn = () => void manager.signinRedirect({ url_state: window.location.hash });

  let renewing: Promise<User | null> | null = null;
  const renew = () => {
    renewing ??= manager.signinSilent().finally(() => {
      renewing = null;
    });
    return renewing;
  };

  let user = await manager.getUser();
  if (user?.expired) user = await renew().catch(() => null);
  if (!user) {
    tokenSource = null;
    return { kind: "signedOut", provider: config.provider, providerName: config.providerName, signIn };
  }

  tokenSource = async () => {
    let current = await manager.getUser();
    if (!current || current.expired) {
      try {
        current = await renew();
      } catch (err) {
        // The session at the IdP ended: back to it, then back here.
        signIn();
        throw err;
      }
    }
    if (!current) {
      signIn();
      throw new Error("The sign-in session ended.");
    }
    return current.access_token;
  };
  return {
    kind: "signedIn",
    user: signedInUser(user),
    signOut: () => void manager.signoutRedirect(),
  };
}

export function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) return "?";
  const first = words[0]![0]!;
  const last = words.length > 1 ? words[words.length - 1]![0]! : "";
  return (first + last).toUpperCase();
}
