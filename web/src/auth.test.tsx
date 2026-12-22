import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiFetch, initials, resetAuthForTests } from "./auth";
import { AuthGate } from "./components/AuthGate";
import { Header } from "./components/Header";
import { jsonResponse } from "./test/fixtures";

// A stand-in for MSAL: the account it holds, and spies for each call the app makes.
const msal = vi.hoisted(() => {
  class InteractionRequiredAuthError extends Error {}
  const state = {
    account: null as null | { name: string; username: string; homeAccountId: string },
    // The response Microsoft sent back; handleRedirectPromise consumes it once.
    returned: null as null | { name: string; username: string; homeAccountId: string },
    silent: async () => ({ accessToken: "token-1" }) as { accessToken: string },
  };
  const calls = {
    initialize: vi.fn(async () => {}),
    loginRedirect: vi.fn(async (_request: unknown) => {}),
    logoutRedirect: vi.fn(async (_request: unknown) => {}),
    acquireTokenRedirect: vi.fn(async (_request: unknown) => {}),
    config: vi.fn((_config: unknown) => {}),
  };
  class PublicClientApplication {
    constructor(config: unknown) {
      calls.config(config);
    }
    initialize = calls.initialize;
    handleRedirectPromise = async () => {
      const account = state.returned;
      state.returned = null;
      if (!account) return null;
      // The code-for-token exchange takes a moment before the account is in the cache.
      await new Promise((resolve) => setTimeout(resolve, 10));
      state.account = account;
      return { account };
    };
    getAllAccounts = () => (state.account ? [state.account] : []);
    setActiveAccount = () => {};
    acquireTokenSilent = () => state.silent();
    loginRedirect = calls.loginRedirect;
    logoutRedirect = calls.logoutRedirect;
    acquireTokenRedirect = calls.acquireTokenRedirect;
  }
  return { state, calls, module: { PublicClientApplication, InteractionRequiredAuthError } };
});
vi.mock("@azure/msal-browser", () => msal.module);

const ENTRA = {
  mode: "entra",
  tenantId: "11111111-1111-1111-1111-111111111111",
  clientId: "33333333-3333-3333-3333-333333333333",
  scope: "api://22222222-2222-2222-2222-222222222222/access_as_user",
};

function stubApi(config: unknown) {
  const fetch = vi.fn(async (url: string, _init?: RequestInit) =>
    url === "/api/auth/config" ? jsonResponse(config) : jsonResponse({ ok: true }),
  );
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

function renderGate() {
  return render(
    <AuthGate>{(account) => <p>{account ? `app for ${account.user.name}` : "app without sign-in"}</p>}</AuthGate>,
  );
}

beforeEach(() => {
  resetAuthForTests();
  msal.state.account = null;
  msal.state.returned = null;
  msal.state.silent = async () => ({ accessToken: "token-1" });
  Object.values(msal.calls).forEach((spy) => spy.mockClear());
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("sign-in", () => {
  it("opens the app straight away when the API has sign-in off, and sends no token", async () => {
    const fetch = stubApi({ mode: "off" });
    renderGate();

    expect(await screen.findByText("app without sign-in")).toBeInTheDocument();
    await apiFetch("/api/fleet");
    expect(new Headers(fetch.mock.calls.at(-1)![1]?.headers).has("Authorization")).toBe(false);
    expect(msal.calls.initialize).not.toHaveBeenCalled();
  });

  it("asks to sign in with Microsoft, for the API's scope, when nobody is signed in", async () => {
    stubApi(ENTRA);
    const user = userEvent.setup();
    renderGate();

    await user.click(await screen.findByRole("button", { name: "Sign in with Microsoft" }));

    expect(msal.calls.loginRedirect).toHaveBeenCalledWith({ scopes: [ENTRA.scope] });
    expect(msal.calls.config).toHaveBeenCalledWith(
      expect.objectContaining({
        auth: expect.objectContaining({
          clientId: ENTRA.clientId,
          authority: `https://login.microsoftonline.com/${ENTRA.tenantId}`,
          redirectUri: `${window.location.origin}/redirect.html`,
        }),
      }),
    );
    expect(screen.queryByText(/^app/)).not.toBeInTheDocument();
  });

  it("opens the app for a signed-in user and puts their access token on API calls", async () => {
    msal.state.account = { name: "Ada Lovelace", username: "ada@example.com", homeAccountId: "a" };
    const fetch = stubApi(ENTRA);
    renderGate();

    expect(await screen.findByText("app for Ada Lovelace")).toBeInTheDocument();
    await apiFetch("/api/fleet", { headers: { Accept: "application/json" } });
    const headers = new Headers(fetch.mock.calls.at(-1)![1]?.headers);
    expect(headers.get("Authorization")).toBe("Bearer token-1");
    expect(headers.get("Accept")).toBe("application/json");
  });

  it("signs in once when coming back from Microsoft, even when React runs effects twice", async () => {
    msal.state.returned = { name: "Ada Lovelace", username: "ada@example.com", homeAccountId: "a" };
    stubApi(ENTRA);
    render(
      <StrictMode>
        <AuthGate>{(account) => <p>{account ? `app for ${account.user.name}` : "app without sign-in"}</p>}</AuthGate>
      </StrictMode>,
    );

    expect(await screen.findByText("app for Ada Lovelace")).toBeInTheDocument();
    expect(msal.calls.initialize).toHaveBeenCalledTimes(1);
  });

  it("goes back to Microsoft when the token cannot be refreshed silently", async () => {
    msal.state.account = { name: "Ada Lovelace", username: "ada@example.com", homeAccountId: "a" };
    msal.state.silent = async () => {
      throw new msal.module.InteractionRequiredAuthError("expired");
    };
    stubApi(ENTRA);
    renderGate();
    await screen.findByText("app for Ada Lovelace");

    await expect(apiFetch("/api/fleet")).rejects.toThrow("expired");
    expect(msal.calls.acquireTokenRedirect).toHaveBeenCalledWith(expect.objectContaining({ scopes: [ENTRA.scope] }));
  });

  it("says when the API cannot be reached", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("Failed to fetch"))));
    renderGate();

    expect(await screen.findByRole("alert")).toHaveTextContent("The HPCOps API is not reachable.");
  });
});

describe("account menu", () => {
  it("shows who is signed in and signs out", async () => {
    const signOut = vi.fn();
    const user = userEvent.setup();
    render(
      <Header
        view="home"
        theme="light"
        onToggleTheme={() => {}}
        onHome={() => {}}
        account={{ user: { name: "Ada Lovelace", username: "ada@example.com" }, signOut }}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Account: Ada Lovelace" }));
    const menu = screen.getByRole("menu", { name: "Account" });
    expect(menu).toHaveTextContent("ada@example.com");
    await user.click(screen.getByRole("menuitem", { name: "Sign out" }));
    expect(signOut).toHaveBeenCalled();

    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("menu")).not.toBeInTheDocument());
  });

  it("makes initials from the first and last names", () => {
    expect(initials("Ada Lovelace")).toBe("AL");
    expect(initials("Grace Brewster Murray Hopper")).toBe("GH");
    expect(initials("ada")).toBe("A");
    expect(initials("  ")).toBe("?");
  });
});
