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
