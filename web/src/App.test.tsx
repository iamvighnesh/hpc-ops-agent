import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import { POLL_MS } from "./useFleet";
import { fleetFixture, jsonResponse, runsFixture, withClusters } from "./test/fixtures";

beforeEach(() => {
  window.location.hash = "";
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("home", () => {
  it("shows a card per cluster and every attention item", async () => {
    vi.stubGlobal("fetch", vi.fn(withClusters(async () => jsonResponse(fleetFixture()))));

    render(<App />);

    const clusters = await screen.findByRole("region", { name: "Clusters" });
    const cards = within(clusters).getAllByRole("article");
    expect(cards.map((c) => c.getAttribute("aria-label"))).toEqual([
      "train-uksouth: Needs attention",
      "research-eastus: Needs attention",
      "batch-northeurope: Warning",
      "infer-westeurope: Warning",
      "dev-uksouth: Healthy",
    ]);
    expect(within(cards[0]!).getByText("64 of 80 GPUs in use")).toBeInTheDocument();
    const attention = screen.getByRole("region", { name: "Needs attention" });
    expect(within(attention).getAllByRole("listitem")).toHaveLength(10);
    expect(screen.getByRole("note")).toHaveTextContent("Every cluster here is a fake scenario");
  });

  it("shows skeletons while the first sweep runs, then the fleet", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(
        jsonResponse({ detail: "the first fleet sweep has not finished" }, { status: 503, headers: { "Retry-After": "5" } }),
      )
      .mockResolvedValue(jsonResponse(fleetFixture()));
    vi.stubGlobal("fetch", vi.fn(withClusters(fetch)));

    render(<App />);

    expect(await screen.findByText("The first read-only sweep is running…")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Clusters loading" })).toHaveAttribute("aria-busy", "true");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5_000);
    });
    expect(await screen.findByRole("region", { name: "Clusters" })).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("keeps the last sweep when a later poll fails", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(fleetFixture()))
      .mockRejectedValue(new TypeError("Failed to fetch"));
    vi.stubGlobal("fetch", vi.fn(withClusters(fetch)));

    render(<App />);
    await screen.findByRole("region", { name: "Clusters" });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(POLL_MS);
    });

    expect(fetch).toHaveBeenCalledTimes(2);
    expect(screen.getByRole("region", { name: "Clusters" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("explains when the sweep is off", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({ detail: "off" }, { status: 404 })));

    render(<App />);

    expect(await screen.findByRole("status")).toHaveTextContent("The fleet sweep is off");
  });

  it("shows an error when the API is unreachable", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("Failed to fetch"))));

    render(<App />);

    expect(await screen.findByRole("alert")).toHaveTextContent("The HPCOps API is not reachable.");
  });
});

describe("shell", () => {
  it("moves between views with the top nav", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(withClusters(async (url) => jsonResponse(url === "/api/runs" ? runsFixture() : fleetFixture()))),
    );
    const user = userEvent.setup();
    render(<App />);

    await user.click(screen.getByRole("link", { name: "Chats" }));

    expect(await screen.findByRole("heading", { name: "Chats" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Chats" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Home" })).not.toHaveAttribute("aria-current");
  });

  it("switches theme and remembers it", async () => {
    vi.stubGlobal("fetch", vi.fn(withClusters(async () => jsonResponse(fleetFixture()))));
    const user = userEvent.setup();
    render(<App />);

    await user.click(screen.getByRole("button", { name: "Switch to dark mode" }));

    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(localStorage.getItem("hpcops-theme")).toBe("dark");
    expect(screen.getByRole("button", { name: "Switch to light mode" })).toBeInTheDocument();
  });
});
