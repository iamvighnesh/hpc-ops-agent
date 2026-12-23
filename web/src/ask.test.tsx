import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import { clustersFixture, fleetFixture, jsonResponse, sse, sseResponse } from "./test/fixtures";

const RUN = { runId: "run-1", mode: "single", model: "claude-opus-5-5", backend: "fake", clusters: null };
const TOOL = { agent: "hpc-ops", name: "get_job_queue", arguments: { cluster: "train-uksouth" }, isError: false };
const ANSWER = {
  runId: "run-1",
  outcome: "answered",
  answer: "## Quota\n\n| Queue | Free |\n|---|---|\n| gpu-training | 8 |\n",
  turns: 3,
  usage: { inputTokens: 1200, outputTokens: 340 },
  recorded: true,
};

/** Routes /api/fleet and /api/clusters to the fixtures and /api/ask to the given handler. */
function stubApi(ask: (init: RequestInit) => Response) {
  const fetch = vi.fn(async (url: string, init: RequestInit = {}) => {
    if (url === "/api/ask") return ask(init);
    return jsonResponse(url === "/api/clusters" ? clustersFixture() : fleetFixture());
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

/** An ask stream that sends `first` and then stays open until the request is aborted. */
function openStream(init: RequestInit, first: string[]): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of first) controller.enqueue(encoder.encode(chunk));
      init.signal?.addEventListener("abort", () => controller.error(new DOMException("aborted", "AbortError")));
    },
  });
  return new Response(body, { status: 200 });
}

function askedBody(fetch: ReturnType<typeof stubApi>): unknown {
  const call = fetch.mock.calls.find(([url]) => url === "/api/ask");
  return JSON.parse(String(call?.[1]?.body));
}

beforeEach(() => {
  window.location.hash = "";
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ask flow", () => {
  it("asks across all clusters, lists tool calls and renders the answer", async () => {
    const user = userEvent.setup();
    const fetch = stubApi(() => sseResponse([sse("run", RUN), sse("tool", TOOL), sse("answer", ANSWER)]));
    render(<App />);
    await screen.findByRole("region", { name: "Clusters" });

    await user.type(screen.getByRole("textbox", { name: "Question" }), "Why is rl-sweep-1 pending?{Enter}");

    expect(askedBody(fetch)).toEqual({ question: "Why is rl-sweep-1 pending?", mode: "single" });
    const answer = await screen.findByRole("region", { name: "Answer" });
    expect(within(answer).getByRole("heading", { name: "Quota" })).toBeInTheDocument();
    expect(within(answer).getByRole("cell", { name: "gpu-training" })).toBeInTheDocument();
    expect(screen.getByText("All clusters · single agent · claude-opus-5-5")).toBeInTheDocument();

    await user.click(within(answer).getByRole("tab", { name: "Tool calls" }));
    expect(within(answer).getByText("get_job_queue")).toBeInTheDocument();
    await user.click(within(answer).getByRole("tab", { name: "Run details" }));
    expect(within(answer).getByText("1,200 in · 340 out")).toBeInTheDocument();
  });

  it("investigates an attention item on its own cluster", async () => {
    const user = userEvent.setup();
    const fetch = stubApi(() => sseResponse([sse("run", { ...RUN, clusters: ["research-eastus"] }), sse("answer", ANSWER)]));
    render(<App />);
    const attention = await screen.findByRole("region", { name: "Needs attention" });
    const item = fleetFixture().attention[0]!;

    await user.click(within(attention).getAllByRole("button", { name: /^Investigate/ })[0]!);

    expect(askedBody(fetch)).toEqual({ question: item.question, mode: "single", clusters: [item.cluster] });
    expect(await screen.findByText(item.question)).toBeInTheDocument();
    // A follow-up keeps the cluster, and the box says so.
    await screen.findByRole("region", { name: "Answer" });
    await user.type(screen.getByPlaceholderText(`Ask another question about ${item.cluster}`), "And now?{Enter}");
    const bodies = fetch.mock.calls.filter(([url]) => url === "/api/ask").map(([, init]) => JSON.parse(String(init?.body)));
    expect(bodies[1]).toEqual({ question: "And now?", mode: "single", clusters: [item.cluster] });
  });

  it("names the agent of each tool call in multi mode", async () => {
    const user = userEvent.setup();
    stubApi(() =>
      sseResponse([
        sse("run", { ...RUN, mode: "multi" }),
        sse("tool", { ...TOOL, agent: "workload-and-cost" }),
        sse("answer", ANSWER),
      ]),
    );
    localStorage.setItem("hpcops-mode", "multi");
    render(<App />);
    await screen.findByRole("region", { name: "Clusters" });
    await user.type(screen.getByRole("textbox", { name: "Question" }), "Why?{Enter}");

    const answer = await screen.findByRole("region", { name: "Answer" });
    await user.click(within(answer).getByRole("tab", { name: "Tool calls" }));
    expect(within(answer).getByText("workload-and-cost")).toBeInTheDocument();
    localStorage.removeItem("hpcops-mode");
  });

  it("says which tool is running while it runs, then ticks it off", async () => {
    const user = userEvent.setup();
    let send: (chunk: string) => void = () => {};
    stubApi((init) => {
      const encoder = new TextEncoder();
      const body = new ReadableStream<Uint8Array>({
        start(controller) {
          send = (chunk) => controller.enqueue(encoder.encode(chunk));
          init.signal?.addEventListener("abort", () => controller.error(new DOMException("aborted", "AbortError")));
        },
      });
      return new Response(body, { status: 200 });
    });
    render(<App />);
    await screen.findByRole("region", { name: "Clusters" });
    await user.type(screen.getByRole("textbox", { name: "Question" }), "Why?{Enter}");
    const working = await screen.findByRole("region", { name: "Working" });
    send(sse("run", RUN));
    expect(await within(working).findByText("Thinking…")).toBeInTheDocument();

    send(sse("tool_start", { id: "call_1", agent: "hpc-ops", name: "get_job_queue", arguments: { cluster: "train-uksouth" } }));
    const status = await within(working).findByText(/Checking the job queue on/);
    expect(status).toHaveTextContent("Checking the job queue on train-uksouth…");
    expect(within(working).getByText("0 tool calls finished, 1 running")).toBeInTheDocument();
    expect(within(working).getByRole("img", { name: "running" })).toBeInTheDocument();

    send(sse("tool", { ...TOOL, id: "call_1" }));
    expect(await within(working).findByText("1 tool call finished")).toBeInTheDocument();
    expect(within(working).getByText("Thinking…")).toBeInTheDocument();
    expect(within(working).queryByRole("img", { name: "running" })).not.toBeInTheDocument();
    expect(within(working).getByRole("img", { name: "finished" })).toBeInTheDocument();
  });

  it("stops a running question and offers a retry", async () => {
    const user = userEvent.setup();
    const fetch = stubApi((init) => openStream(init, [sse("run", RUN), sse("tool", TOOL)]));
    render(<App />);
    await screen.findByRole("region", { name: "Clusters" });
    await user.type(screen.getByRole("textbox", { name: "Question" }), "Why?{Enter}");
    expect(await screen.findByText("1 tool call finished")).toBeInTheDocument();
    const working = screen.getByRole("region", { name: "Working" });
    expect(within(working).getByText("Thinking…")).toBeInTheDocument();
    // One agent answers in single mode, so its name is not repeated on every row.
    expect(within(working).queryByText("hpc-ops")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Stop" }));

    expect(screen.getByRole("status")).toHaveTextContent("Stopped before an answer");
    expect(screen.getByRole("status")).toHaveTextContent("1 tool call had finished.");
    const signal = fetch.mock.calls.find(([url]) => url === "/api/ask")?.[1]?.signal;
    expect(signal?.aborted).toBe(true);
  });

  it("shows an error event with a retry that asks again", async () => {
    const user = userEvent.setup();
    const fetch = stubApi(() => sseResponse([sse("run", RUN), sse("error", { message: "The model is overloaded." })]));
    render(<App />);
    await screen.findByRole("region", { name: "Clusters" });
    await user.type(screen.getByRole("textbox", { name: "Question" }), "Why?{Enter}");

    expect(await screen.findByRole("alert")).toHaveTextContent("The model is overloaded.");
    await user.click(screen.getByRole("button", { name: "Retry" }));

    expect(fetch.mock.calls.filter(([url]) => url === "/api/ask")).toHaveLength(2);
  });

  it("goes back to the fleet when Home is clicked", async () => {
    const user = userEvent.setup();
    stubApi(() => sseResponse([sse("run", RUN), sse("answer", ANSWER)]));
    render(<App />);
    await screen.findByRole("region", { name: "Clusters" });
    await user.type(screen.getByRole("textbox", { name: "Question" }), "Why?{Enter}");
    await screen.findByRole("region", { name: "Answer" });

    await user.click(screen.getByRole("link", { name: "HPCOps home" }));

    expect(await screen.findByRole("region", { name: "Clusters" })).toBeInTheDocument();
  });
});
