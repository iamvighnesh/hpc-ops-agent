import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { RunDetail } from "./api";
import { App } from "./App";
import { clustersText, runFromRecord, whenText } from "./chats";
import { chatFromHash, viewFromHash } from "./route";
import { clustersFixture, fleetFixture, jsonResponse, runFixture, runsFixture, sse, sseResponse } from "./test/fixtures";

const OLDEST = runFixture();

/** The API with the run file of the fixtures; `runs` answers GET /api/runs?… */
function stubApi(runs: (params: URLSearchParams) => Response = () => jsonResponse(runsFixture())) {
  const fetch = vi.fn(async (url: string) => {
    const [path, query = ""] = url.split("?");
    if (path === "/api/runs") return runs(new URLSearchParams(query));
    if (path === `/api/runs/${OLDEST.runId}`) return jsonResponse(runFixture());
    if (path!.startsWith("/api/runs/")) return jsonResponse({ detail: "no run with that id" }, { status: 404 });
    if (path === "/api/ask") {
      return sseResponse([
        sse("run", { runId: "new-run", mode: "single", model: "claude-opus-5-5", backend: "fake", clusters: OLDEST.clusters }),
        sse("answer", { runId: "new-run", outcome: "answered", answer: "Asked again.", turns: 1, usage: { inputTokens: 1, outputTokens: 1 }, recorded: true }),
      ]);
    }
    return jsonResponse(path === "/api/clusters" ? clustersFixture() : fleetFixture());
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

function runsCalls(fetch: ReturnType<typeof stubApi>): string[] {
  return fetch.mock.calls.map(([url]) => url).filter((url) => url.startsWith("/api/runs?") || url === "/api/runs");
}

beforeEach(() => {
  window.location.hash = "#/chats";
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("chats list", () => {
  it("lists every recorded run, newest first", async () => {
    stubApi();
    render(<App />);

    const table = await screen.findByRole("table");
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows.map((row) => within(row).getAllByRole("cell").map((cell) => cell.textContent))).toEqual([
      [
        "Why is rl-sweep-1 still pending?a45333e8-9bd3-48ea-b8b1-91650b0abdcf",
        "train-uksouth, research-eastus +1",
        expect.any(String),
        "Single agent",
        "max_tokens",
      ],
      ["Where are we wasting GPU money?460f164b-30c1-4899-bb96-6545d6918398", "All clusters", expect.any(String), "Multi-agent", "answered"],
      [
        `Which GPU pools on train-uksouth are free right now?${OLDEST.runId}`,
        "train-uksouth",
        expect.any(String),
        "Single agent",
        "answered",
      ],
    ]);
    expect(within(rows[2]!).getByRole("link")).toHaveAttribute("href", `#/chats/${OLDEST.runId}`);
  });

  it("searches on the server once typing pauses", async () => {
    const fetch = stubApi((params) => jsonResponse(params.get("q") ? { runs: [], next: null } : runsFixture()));
    const user = userEvent.setup();
    render(<App />);
    await screen.findByRole("table");

    await user.type(screen.getByRole("searchbox", { name: "Search chats" }), "spot");

    expect(await screen.findByText("No chats match “spot”.")).toBeInTheDocument();
    expect(runsCalls(fetch)).toEqual(["/api/runs", "/api/runs?q=spot"]);
  });

  it("loads older chats from the cursor the server returns", async () => {
    const [newest, ...older] = runsFixture().runs;
    const fetch = stubApi((params) =>
      jsonResponse(params.get("before") ? { runs: older, next: null } : { runs: [newest], next: newest!.runId }),
    );
    const user = userEvent.setup();
    render(<App />);

    await user.click(await screen.findByRole("button", { name: "Load older chats" }));

    await waitFor(() => expect(within(screen.getByRole("table")).getAllByRole("row")).toHaveLength(4));
    expect(screen.queryByRole("button", { name: "Load older chats" })).not.toBeInTheDocument();
    expect(runsCalls(fetch)).toEqual(["/api/runs", `/api/runs?before=${newest!.runId}`]);
  });

  it("says when the server does not record runs", async () => {
    stubApi(() => jsonResponse({ detail: "run recording is off" }, { status: 404 }));
    render(<App />);

    expect(await screen.findByRole("status")).toHaveTextContent("Run recording is off on this server");
  });
});

describe("a past chat", () => {
  it("replays the recorded answer, tool output and run details", async () => {
    stubApi();
    const user = userEvent.setup();
    render(<App />);

    await user.click(await screen.findByRole("link", { name: OLDEST.question }));

    expect(window.location.hash).toBe(`#/chats/${OLDEST.runId}`);
    expect(await screen.findByRole("heading", { name: "Free GPUs on train-uksouth" })).toBeInTheDocument();
    expect(screen.getByLabelText("What this question ran against")).toHaveTextContent(
      "train-uksouth · single agent · claude-opus-5-5",
    );

    await user.click(screen.getByRole("tab", { name: "Tool calls" }));
    const tools = screen.getByRole("tabpanel", { name: "Tool calls" });
    expect(tools).toHaveTextContent("Listed in the order the model asked for them");
    expect(within(tools).getByText("get_nodepool_status")).toBeInTheDocument();
    expect(within(tools).getByText(/"gpuFreeOnReadyNodes": 0/)).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Run details" }));
    const details = screen.getByRole("tabpanel", { name: "Run details" });
    expect(details).toHaveTextContent("Agent version0.12.0");
    expect(details).toHaveTextContent("Tokens3,600 in · 240 out");
    expect(details).toHaveTextContent("Asked byYou");
  });

  it("asks the same question again as a new run on Home", async () => {
    const fetch = stubApi();
    window.location.hash = `#/chats/${OLDEST.runId}`;
    const user = userEvent.setup();
    render(<App />);

    await user.click(await screen.findByRole("button", { name: "Ask again" }));

    expect(await screen.findByText("Asked again.")).toBeInTheDocument();
    expect(window.location.hash).toBe("#/");
    const call = fetch.mock.calls.find(([url]) => url === "/api/ask") as unknown as [string, RequestInit];
    expect(JSON.parse(String(call[1].body))).toEqual({
      question: OLDEST.question,
      mode: "single",
      clusters: ["train-uksouth"],
    });
  });

  it("says when the run file has no run with that id", async () => {
    stubApi();
    window.location.hash = "#/chats/00000000-0000-0000-0000-000000000000";
    render(<App />);

    expect(await screen.findByRole("status")).toHaveTextContent("The run file has no run with this id.");
    expect(screen.getByRole("link", { name: "← All chats" })).toHaveAttribute("href", "#/chats");
  });
});

describe("chat helpers", () => {
  it("routes #/chats/<runId> to the chats view with that chat open", () => {
    expect(viewFromHash(`#/chats/${OLDEST.runId}`)).toBe("chats");
    expect(chatFromHash(`#/chats/${OLDEST.runId}`)).toBe(OLDEST.runId);
    expect(chatFromHash("#/chats")).toBeNull();
    expect(chatFromHash("#/chats/not-a-run")).toBeNull();
  });

  it("shows a call with no recorded result as failed, and a run with no answer as an error", () => {
    const record: RunDetail = {
      ...runFixture(),
      answer: null,
      outcome: "turn_limit",
      tools: [{ agent: "hpc-ops", name: "get_job_queue", arguments: {}, isError: null, output: null }],
    };

    const run = runFromRecord(record);

    expect(run.phase).toBe("error");
    expect(run.answer).toBeNull();
    expect(run.error).toBe("The run ended with outcome “turn_limit” and no answer.");
    expect(run.tools[0]).toMatchObject({ isError: true, output: expect.stringContaining("No result was recorded") });
  });

  it("says who asked a run, and nothing for records from before 0.14.0", () => {
    expect(runFromRecord({ ...runFixture(), askedBy: "other" }).recorded?.askedBy).toBe("other");
    const older: Partial<RunDetail> = { ...runFixture() };
    delete older.askedBy;
    expect(runFromRecord(older as RunDetail).recorded?.askedBy).toBeNull();
  });

  it("names clusters and times briefly", () => {
    expect(clustersText(null)).toBe("All clusters");
    expect(clustersText(["a", "b"])).toBe("a, b");
    expect(clustersText(["a", "b", "c", "d"])).toBe("a, b +2");
    const now = new Date(2026, 11, 22, 15, 0);
    expect(whenText(new Date(2026, 11, 22, 9, 5).toISOString(), now)).toBe("Today 09:05");
    expect(whenText(new Date(2026, 11, 21, 23, 30).toISOString(), now)).toBe("Yesterday 23:30");
    expect(whenText(new Date(2026, 10, 3, 8, 0).toISOString(), now)).toBe("3 Nov 08:00");
    expect(whenText(new Date(2025, 10, 3, 8, 0).toISOString(), now)).toBe("3 Nov 2025 08:00");
    expect(whenText(null, now)).toBe("Unknown");
  });
});

describe("mine filter", () => {
  const ACCOUNT = { user: { name: "Ada", username: "ada@example.com" }, signOut: () => {} };

  beforeEach(() => sessionStorage.clear());

  it("is hidden when sign-in is off", async () => {
    stubApi();
    render(<App />);
    await screen.findByRole("table");
    expect(screen.queryByRole("button", { name: "Mine" })).not.toBeInTheDocument();
  });

  it("keeps only your own runs and stays on for the tab", async () => {
    const user = userEvent.setup();
    const fetch = stubApi((params) =>
      jsonResponse(params.get("mine") === "true" ? { runs: runsFixture().runs.slice(0, 1), next: null } : runsFixture()),
    );
    const { unmount } = render(<App account={ACCOUNT} />);
    await screen.findByRole("table");
    const mine = screen.getByRole("button", { name: "Mine" });
    expect(mine).toHaveAttribute("aria-pressed", "false");

    await user.click(mine);

    expect(mine).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(within(screen.getByRole("table")).getAllByRole("row")).toHaveLength(2));
    expect(runsCalls(fetch).at(-1)).toBe("/api/runs?mine=true");
    unmount();

    render(<App account={ACCOUNT} />);
    expect(await screen.findByRole("button", { name: "Mine" })).toHaveAttribute("aria-pressed", "true");
  });

  it("says when you have no chats of your own", async () => {
    const user = userEvent.setup();
    stubApi((params) => jsonResponse(params.get("mine") === "true" ? { runs: [], next: null } : runsFixture()));
    render(<App account={ACCOUNT} />);
    await screen.findByRole("table");
    await user.click(screen.getByRole("button", { name: "Mine" }));
    expect(await screen.findByText(/You have not asked anything while signed in yet/)).toBeInTheDocument();
  });
});
