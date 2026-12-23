import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import { clustersFixture, fleetFixture, settingsFixture, jsonResponse, sse, sseResponse } from "./test/fixtures";

function stubApi(settings: () => Response = () => jsonResponse(settingsFixture())) {
  const fetch = vi.fn(async (url: string) => {
    if (url === "/api/settings") return settings();
    if (url === "/api/clusters") return jsonResponse(clustersFixture());
    if (url === "/api/ask") {
      return sseResponse([
        sse("run", { runId: "run-1", mode: "multi", model: "claude-opus-5-5", backend: "fake", clusters: null }),
        sse("answer", { runId: "run-1", outcome: "answered", answer: "Done.", turns: 1, usage: { inputTokens: 1, outputTokens: 1 }, recorded: true }),
      ]);
    }
    return jsonResponse(fleetFixture());
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

beforeEach(() => {
  window.location.hash = "#/settings";
  localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("settings", () => {
  it("shows what the server runs with", async () => {
    stubApi();
    render(<App />);

    const server = await screen.findByRole("region", { name: "Server" });
    const values = Object.fromEntries(
      (await within(server).findAllByRole("term")).map((term) => [term.textContent, term.nextElementSibling!.textContent]),
    );
    expect(values).toEqual({
      Model: "claude-opus-5-5",
      Effort: "high",
      "Prompt cache": "On",
      "Max turns": "10 model calls per agent; each sub-agent has its own",
      "Data source": "A clusters file (--clusters)",
      "Sign-in": "Off (--auth off): anyone who can reach the API can use it",
      Clusters: "train-uksouth, research-eastus, batch-northeurope, infer-westeurope, dev-uksouth (5 of 5 simulated)",
      "Run recording": "On: every answered question is kept and listed in Chats",
      "Fleet sweep": "Every 5 min",
      "Agent version": "0.12.0 at c933fdbuncommitted changes",
      "Prompt SHA-256": "single f7719765c382 · multi b5da2122459e",
    });
  });

  it("asks new questions in the mode chosen here, and remembers it", async () => {
    const fetch = stubApi();
    const user = userEvent.setup();
    const { unmount } = render(<App />);

    expect(await screen.findByRole("radio", { name: /Single agent/ })).toBeChecked();
    await user.click(screen.getByRole("radio", { name: /Multi-agent/ }));
    expect(localStorage.getItem("hpcops-mode")).toBe("multi");

    unmount();
    window.location.hash = "#/";
    render(<App />);
    await screen.findByRole("region", { name: "Clusters" });
    expect(screen.getByRole("button", { name: "Agent: Multi-agent. Switch" })).toBeInTheDocument();
    await user.type(screen.getByRole("textbox"), "Where is GPU money wasted?{Enter}");

    expect(await screen.findByText("Done.")).toBeInTheDocument();
    const call = fetch.mock.calls.find(([url]) => url === "/api/ask") as unknown as [string, RequestInit];
    expect(JSON.parse(String(call[1].body))).toEqual({ question: "Where is GPU money wasted?", mode: "multi" });
  });

  it("says when the server settings cannot be read", async () => {
    stubApi(() => new Response("", { status: 502, statusText: "Bad Gateway" }));
    render(<App />);

    expect(await screen.findByRole("alert")).toHaveTextContent("The API answered 502");
    expect(screen.getByRole("radio", { name: /Single agent/ })).toBeChecked();
  });

  it("switches the mode from the chip on Home, with Undo", async () => {
    stubApi();
    window.location.hash = "#/";
    const user = userEvent.setup();
    render(<App />);
    await screen.findByRole("region", { name: "Clusters" });

    await user.click(screen.getByRole("button", { name: "Agent: Single agent. Switch" }));

    expect(screen.getByRole("status")).toHaveTextContent("New questions: multi-agent");
    expect(localStorage.getItem("hpcops-mode")).toBe("multi");
    await user.click(screen.getByRole("button", { name: "Undo" }));
    expect(screen.getByRole("button", { name: "Agent: Single agent. Switch" })).toBeInTheDocument();
    expect(localStorage.getItem("hpcops-mode")).toBe("single");
  });
});

describe("erasing your runs", () => {
  function stubSignedIn(matching: number) {
    let left = matching;
    const fetch = vi.fn(async (url: string, init: RequestInit = {}) => {
      if (url === "/api/settings") return jsonResponse({ ...settingsFixture(), auth: "oidc", authIssuer: "https://idp.example" });
      if (url.startsWith("/api/runs/mine") && init.method === "DELETE") {
        if (url.endsWith("dryRun=true")) return jsonResponse({ erased: 0, matching: left });
        const erased = left;
        left = 0;
        return jsonResponse({ erased, matching: 0 });
      }
      if (url === "/api/clusters") return jsonResponse(clustersFixture());
      return jsonResponse(fleetFixture());
    });
    vi.stubGlobal("fetch", fetch);
    return fetch;
  }

  it("is not offered when sign-in is off", async () => {
    stubApi();
    render(<App />);
    await screen.findByRole("region", { name: "Server" });
    expect(screen.queryByRole("region", { name: "Your runs" })).not.toBeInTheDocument();
  });

  it("counts your runs, asks to confirm, then erases them with a toast and no Undo", async () => {
    const user = userEvent.setup();
    const fetch = stubSignedIn(2);
    render(<App />);
    const section = await screen.findByRole("region", { name: "Your runs" });
    expect(await within(section).findByText("You asked 2 of the recorded runs.")).toBeInTheDocument();

    await user.click(within(section).getByRole("button", { name: "Erase my runs…" }));
    const confirm = within(section).getByRole("alertdialog", { name: "Erase the 2 runs you asked?" });
    expect(within(confirm).getByRole("button", { name: "Cancel" })).toHaveFocus();
    expect(fetch.mock.calls.filter(([url]) => String(url).includes("confirm=erase"))).toHaveLength(0);

    await user.click(within(confirm).getByRole("button", { name: "Erase 2 runs" }));

    expect(await screen.findByRole("status")).toHaveTextContent("Erased 2 runs");
    expect(screen.queryByRole("button", { name: "Undo" })).not.toBeInTheDocument();
    expect(fetch.mock.calls.some(([url]) => url === "/api/runs/mine?confirm=erase")).toBe(true);
    expect(within(section).getByText("You have no recorded runs.")).toBeInTheDocument();
    expect(within(section).getByRole("button", { name: "Erase my runs…" })).toBeDisabled();
  });

  it("can be cancelled", async () => {
    const user = userEvent.setup();
    const fetch = stubSignedIn(1);
    render(<App />);
    const section = await screen.findByRole("region", { name: "Your runs" });
    await user.click(await within(section).findByRole("button", { name: "Erase my runs…" }));
    await user.click(within(section).getByRole("button", { name: "Cancel" }));

    expect(within(section).queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(fetch.mock.calls.some(([url]) => String(url).includes("confirm=erase"))).toBe(false);
  });
});
