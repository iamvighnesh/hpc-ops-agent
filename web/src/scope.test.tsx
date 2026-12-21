import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import { TOAST_MS } from "./components/Toast";
import { scopeFrom, scopeLabel } from "./scope";
import { clustersFixture, fleetFixture, jsonResponse, sse, sseResponse } from "./test/fixtures";

const RUN = { runId: "run-1", mode: "single", model: "claude-opus-5-5", backend: "fake", clusters: null };
const ANSWER = { runId: "run-1", outcome: "answered", answer: "Done.", turns: 1, usage: null, recorded: true };

function stubApi() {
  const fetch = vi.fn(async (url: string) => {
    if (url === "/api/ask") return sseResponse([sse("run", RUN), sse("answer", ANSWER)]);
    return jsonResponse(url === "/api/clusters" ? clustersFixture() : fleetFixture());
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

function askedBody(fetch: ReturnType<typeof stubApi>): unknown {
  const call = fetch.mock.calls.find(([url]) => url === "/api/ask") as unknown as [string, RequestInit] | undefined;
  return JSON.parse(String(call?.[1].body));
}

async function openPicker(user: ReturnType<typeof userEvent.setup>) {
  render(<App />);
  await screen.findByRole("region", { name: "Clusters" });
  await user.click(await screen.findByRole("button", { name: "All clusters (5)" }));
  return screen.getByRole("dialog", { name: "Clusters for this question" });
}

function rowNames(dialog: HTMLElement): string[] {
  const list = within(dialog).getByRole("list", { name: "Clusters" });
  return within(list)
    .getAllByRole("checkbox")
    .map((box) => box.closest("label")!.querySelector(".mono")!.textContent!);
}

beforeEach(() => {
  window.location.hash = "";
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("scope helpers", () => {
  it("labels the scope chip", () => {
    expect(scopeLabel(null, 5)).toBe("All clusters (5)");
    expect(scopeLabel(null, null)).toBe("All clusters");
    expect(scopeLabel(["dev-uksouth"], 5)).toBe("dev-uksouth");
    expect(scopeLabel(["a", "b"], 5)).toBe("2 of 5 clusters");
  });

  it("treats every cluster selected as no scope, in server order", () => {
    expect(scopeFrom(["b", "a", "c"], ["a", "b", "c"])).toBeNull();
    expect(scopeFrom(["c", "a"], ["a", "b", "c"])).toEqual(["a", "c"]);
  });
});

describe("cluster scope picker", () => {
  it("filters by name or region and closes on Escape, returning focus", async () => {
    const user = userEvent.setup();
    stubApi();
    const dialog = await openPicker(user);

    expect(rowNames(dialog)).toHaveLength(5);
    expect(within(dialog).getByRole("searchbox", { name: "Filter clusters" })).toHaveFocus();
    await user.type(within(dialog).getByRole("searchbox"), "eastus");
    expect(rowNames(dialog)).toEqual(["research-eastus"]);
    expect(within(dialog).getByText("Select all 1 shown")).toBeInTheDocument();

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "All clusters (5)" })).toHaveFocus();
  });

  it("sorts by health and GPUs from the last sweep", async () => {
    const user = userEvent.setup();
    stubApi();
    const dialog = await openPicker(user);

    await user.click(within(dialog).getByRole("radio", { name: "Health" }));
    expect(rowNames(dialog)).toEqual([
      "research-eastus",
      "train-uksouth",
      "batch-northeurope",
      "infer-westeurope",
      "dev-uksouth",
    ]);
    await user.click(within(dialog).getByRole("radio", { name: "GPUs" }));
    expect(rowNames(dialog)[0]).toBe("train-uksouth");
    expect(within(dialog).getByRole("radio", { name: "GPUs" })).toHaveAttribute("aria-checked", "true");
  });

  it("needs at least one cluster before Apply", async () => {
    const user = userEvent.setup();
    stubApi();
    const dialog = await openPicker(user);

    const all = within(dialog).getByRole("checkbox", { name: /Select all/ });
    expect(all).toBeChecked();
    await user.click(all);
    expect(within(dialog).getByText("0 of 5 selected")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Select a cluster" })).toBeDisabled();
  });

  it("asks only the applied clusters, and Undo restores every cluster", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const fetch = stubApi();
    const dialog = await openPicker(user);

    await user.click(within(dialog).getByRole("checkbox", { name: /Select all/ }));
    await user.click(within(dialog).getByRole("checkbox", { name: /dev-uksouth/ }));
    await user.click(within(dialog).getByRole("checkbox", { name: /train-uksouth/ }));
    expect(within(dialog).getByText("2 of 5 selected")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Apply" }));

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Scope: 2 of 5 clusters");
    expect(screen.getByRole("button", { name: "2 of 5 clusters" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Undo" }));
    expect(screen.getByRole("button", { name: "All clusters (5)" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Undo" })).not.toBeInTheDocument();

    // Apply again and let the toast time out; the scope stays.
    await user.click(screen.getByRole("button", { name: "All clusters (5)" }));
    const again = screen.getByRole("dialog");
    await user.click(within(again).getByRole("checkbox", { name: /Select all/ }));
    await user.click(within(again).getByRole("checkbox", { name: /dev-uksouth/ }));
    await user.click(within(again).getByRole("button", { name: "Apply" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(TOAST_MS);
    });
    expect(screen.queryByRole("button", { name: "Undo" })).not.toBeInTheDocument();

    await user.type(screen.getByRole("textbox", { name: "Question" }), "Anything pending?{Enter}");
    expect(askedBody(fetch)).toEqual({ question: "Anything pending?", mode: "single", clusters: ["dev-uksouth"] });
  });
});
