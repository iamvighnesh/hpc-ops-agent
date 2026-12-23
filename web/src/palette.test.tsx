import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import { clustersFixture, fleetFixture, jsonResponse, runFixture, runsFixture, settingsFixture } from "./test/fixtures";

function stubApi() {
  const fetch = vi.fn(async (url: string) => {
    const [path, query = ""] = url.split("?");
    if (path === "/api/runs") {
      const q = new URLSearchParams(query).get("q")?.toLowerCase() ?? "";
      const runs = runsFixture().runs.filter((run) => run.question.toLowerCase().includes(q));
      return jsonResponse({ runs, next: null });
    }
    if (path!.startsWith("/api/runs/")) return jsonResponse(runFixture());
    if (path === "/api/settings") return jsonResponse(settingsFixture());
    return jsonResponse(path === "/api/clusters" ? clustersFixture() : fleetFixture());
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

async function openPalette(user: ReturnType<typeof userEvent.setup>) {
  await user.keyboard("{Meta>}k{/Meta}");
  return screen.findByRole("dialog", { name: "Search chats and go to" });
}

beforeEach(() => {
  window.location.hash = "#/";
  localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("command palette", () => {
  it("opens with ⌘K anywhere and lists recent chats, then the views", async () => {
    const user = userEvent.setup();
    const fetch = stubApi();
    render(<App />);
    await screen.findByRole("region", { name: "Clusters" });

    const dialog = await openPalette(user);

    const input = within(dialog).getByRole("combobox");
    expect(input).toHaveFocus();
    const recent = await within(dialog).findByRole("group", { name: "Recent chats" });
    expect(within(recent).getAllByRole("option")).toHaveLength(3);
    expect(fetch.mock.calls.some(([url]) => url === "/api/runs?limit=5")).toBe(true);
    const goTo = within(dialog).getByRole("group", { name: "Go to" });
    expect(within(goTo).getAllByRole("option").map((o) => o.textContent)).toEqual([
      expect.stringContaining("New question"),
      expect.stringContaining("Chats"),
      expect.stringContaining("Settings"),
      expect.stringContaining("Use multi-agent for new questions"),
    ]);
    expect(within(recent).getAllByRole("option")[0]).toHaveAttribute("aria-selected", "true");
  });

  it("searches chats as you type and opens one with Enter", async () => {
    const user = userEvent.setup();
    stubApi();
    render(<App />);
    await screen.findByRole("region", { name: "Clusters" });
    const dialog = await openPalette(user);

    await user.type(within(dialog).getByRole("combobox"), "pools");

    const chats = await within(dialog).findByRole("group", { name: "Chats" });
    await waitFor(() => expect(within(chats).getAllByRole("option")).toHaveLength(1));
    expect(within(chats).getByRole("option")).toHaveTextContent("Which GPU pools on train-uksouth are free right now?");
    await user.keyboard("{Enter}");

    expect(screen.queryByRole("dialog", { name: "Search chats and go to" })).not.toBeInTheDocument();
    const run = runsFixture().runs.find((r) => r.question.includes("pools"))!;
    expect(window.location.hash).toBe(`#/chats/${run.runId}`);
  });

  it("moves with the arrow keys and goes to Settings", async () => {
    const user = userEvent.setup();
    stubApi();
    render(<App />);
    await screen.findByRole("region", { name: "Clusters" });
    const dialog = await openPalette(user);
    await within(dialog).findByRole("group", { name: "Recent chats" });

    // Three chats, then New question, Chats, Settings.
    await user.keyboard("{ArrowDown}{ArrowDown}{ArrowDown}{ArrowDown}{ArrowDown}");
    expect(within(dialog).getByRole("option", { name: /Settings/ })).toHaveAttribute("aria-selected", "true");
    await user.keyboard("{Enter}");

    expect(window.location.hash).toBe("#/settings");
    expect(await screen.findByRole("heading", { name: "Settings" })).toBeInTheDocument();
  });

  it("switches the agent mode with an Undo toast", async () => {
    const user = userEvent.setup();
    stubApi();
    render(<App />);
    await screen.findByRole("region", { name: "Clusters" });
    const dialog = await openPalette(user);

    await user.click(within(dialog).getByRole("option", { name: /Use multi-agent/ }));

    expect(localStorage.getItem("hpcops-mode")).toBe("multi");
    expect(screen.getByRole("status")).toHaveTextContent("New questions: multi-agent");
    await user.click(screen.getByRole("button", { name: "Undo" }));
    expect(localStorage.getItem("hpcops-mode")).toBe("single");
  });

  it("closes with Escape and gives focus back", async () => {
    const user = userEvent.setup();
    stubApi();
    render(<App />);
    await screen.findByRole("region", { name: "Clusters" });
    const box = screen.getByRole("textbox", { name: "Question" });
    box.focus();
    await openPalette(user);

    await user.keyboard("{Escape}");

    expect(screen.queryByRole("dialog", { name: "Search chats and go to" })).not.toBeInTheDocument();
    expect(box).toHaveFocus();
  });

  it("hands a search over to Chats", async () => {
    const user = userEvent.setup();
    stubApi();
    render(<App />);
    await screen.findByRole("region", { name: "Clusters" });
    const dialog = await openPalette(user);
    await user.type(within(dialog).getByRole("combobox"), "GPU");
    await user.click(await within(dialog).findByRole("option", { name: /All chats matching “GPU”/ }));

    expect(window.location.hash).toBe("#/chats");
    expect(await screen.findByRole("searchbox", { name: "Search chats" })).toHaveValue("GPU");
  });
});
