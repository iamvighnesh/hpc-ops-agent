import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiFetch, initials, resetAuthForTests } from "./auth";
import { AuthGate } from "./components/AuthGate";
import { Header } from "./components/Header";
import { jsonResponse } from "./test/fixtures";

// A stand-in for oidc-client-ts: the user it holds, and spies for each call the app makes.
const oidc = vi.hoisted(() => {
  interface FakeUser {
    access_token: string;
    expired: boolean;
    profile: { name?: string; preferred_username?: string; email?: string };
  }
  const state = {
    user: null as FakeUser | null,
    silent: async (): Promise<FakeUser | null> => null,
  };
  const calls = {
    settings: vi.fn((_settings: unknown) => {}),
    signinRedirect: vi.fn(async (_args?: unknown) => {}),
    signoutRedirect: vi.fn(async () => {}),
    signinSilent: vi.fn(async () => state.silent()),
  };
  class UserManager {
    constructor(settings: unknown) {
      calls.settings(settings);
    }
    getUser = async () => state.user;
    signinRedirect = calls.signinRedirect;
    signoutRedirect = calls.signoutRedirect;
    signinSilent = calls.signinSilent;
  }
  class WebStorageStateStore {
    constructor(readonly options: unknown) {}
  }
  return { state, calls, module: { UserManager, WebStorageStateStore } };
});
vi.mock("oidc-client-ts", () => oidc.module);

const ENTRA = {
  mode: "oidc",
  provider: "entra",
  providerName: "Microsoft",
  issuer: "https://login.microsoftonline.com/11111111-1111-1111-1111-111111111111/v2.0",
  clientId: "33333333-3333-3333-3333-333333333333",
  scope: "openid profile offline_access api://22222222-2222-2222-2222-222222222222/access_as_user",
};
const AUTH0 = {
  mode: "oidc",
  provider: "oidc",
  providerName: "Auth0",
  issuer: "https://tenant.auth0.example/",
  clientId: "web",
  scope: "openid profile read:clusters",
  audience: "https://hpc-ops/api",
};
const ADA = {
  access_token: "token-1",
  expired: false,
  profile: { name: "Ada Lovelace", preferred_username: "ada@example.com" },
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
    <StrictMode>
      <AuthGate>{(account) => <p>{account ? `app for ${account.user.name}` : "app without sign-in"}</p>}</AuthGate>
    </StrictMode>,
  );
}

function bearer(fetch: ReturnType<typeof stubApi>): string | null {
  return new Headers(fetch.mock.calls.at(-1)![1]?.headers).get("Authorization");
}

beforeEach(() => {
  resetAuthForTests();
  oidc.state.user = null;
  oidc.state.silent = async () => null;
  Object.values(oidc.calls).forEach((spy) => spy.mockClear());
  window.location.hash = "";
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
    expect(bearer(fetch)).toBeNull();
    expect(oidc.calls.settings).not.toHaveBeenCalled();
  });

  it("asks to sign in with Microsoft for an Entra ID issuer, and comes back to the same view", async () => {
    stubApi(ENTRA);
    window.location.hash = "#/chats";
    const user = userEvent.setup();
    renderGate();

    await user.click(await screen.findByRole("button", { name: "Sign in with Microsoft" }));

    expect(oidc.calls.signinRedirect).toHaveBeenCalledWith({ url_state: "#/chats" });
    expect(oidc.calls.settings).toHaveBeenCalledTimes(1);
    expect(oidc.calls.settings).toHaveBeenCalledWith(
      expect.objectContaining({
        authority: ENTRA.issuer,
        client_id: ENTRA.clientId,
        scope: ENTRA.scope,
        response_type: "code",
        redirect_uri: `${window.location.origin}/redirect.html`,
        post_logout_redirect_uri: window.location.origin,
        extraQueryParams: {},
      }),
    );
    expect(screen.queryByText(/^app/)).not.toBeInTheDocument();
  });

  it("names any other IdP and sends the audience when it needs one", async () => {
    stubApi(AUTH0);
    renderGate();

    expect(await screen.findByRole("button", { name: "Sign in with Auth0" })).toBeInTheDocument();
    expect(oidc.calls.settings).toHaveBeenCalledWith(
      expect.objectContaining({ authority: AUTH0.issuer, extraQueryParams: { audience: AUTH0.audience } }),
    );
  });

  it("opens the app for a signed-in user and puts their access token on API calls", async () => {
    oidc.state.user = ADA;
    const fetch = stubApi(ENTRA);
    renderGate();

    expect(await screen.findByText("app for Ada Lovelace")).toBeInTheDocument();
    await apiFetch("/api/fleet", { headers: { Accept: "application/json" } });
    expect(bearer(fetch)).toBe("Bearer token-1");
    expect(new Headers(fetch.mock.calls.at(-1)![1]?.headers).get("Accept")).toBe("application/json");
  });

  it("renews an expired token once for calls made together", async () => {
    oidc.state.user = ADA;
    const fetch = stubApi(ENTRA);
    renderGate();
    await screen.findByText("app for Ada Lovelace");

    oidc.state.user = { ...ADA, expired: true };
    oidc.state.silent = async () => {
      await new Promise((resolve) => setTimeout(resolve, 10));
      oidc.state.user = { ...ADA, access_token: "token-2" };
      return oidc.state.user;
    };
    await Promise.all([apiFetch("/api/fleet"), apiFetch("/api/clusters")]);

    expect(oidc.calls.signinSilent).toHaveBeenCalledTimes(1);
    expect(bearer(fetch)).toBe("Bearer token-2");
  });

  it("goes back to the IdP when the token cannot be renewed silently", async () => {
    oidc.state.user = ADA;
    stubApi(ENTRA);
    renderGate();
    await screen.findByText("app for Ada Lovelace");

    oidc.state.user = { ...ADA, expired: true };
    oidc.state.silent = async () => {
      throw new Error("login_required");
    };

    await expect(apiFetch("/api/fleet")).rejects.toThrow("login_required");
    expect(oidc.calls.signinRedirect).toHaveBeenCalled();
  });

  it("shows the sign-in screen when a stored session has expired and cannot be renewed", async () => {
    oidc.state.user = { ...ADA, expired: true };
    oidc.state.silent = async () => {
      throw new Error("login_required");
    };
    stubApi(ENTRA);
    renderGate();

    expect(await screen.findByRole("button", { name: "Sign in with Microsoft" })).toBeInTheDocument();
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
