import { afterEach, describe, expect, it, vi } from "vitest";

import { type AskEvent, type AskRequest, fetchFleet, streamAsk } from "./api";
import { fleetFixture, jsonResponse, sse, sseResponse } from "./test/fixtures";

afterEach(() => {
  vi.unstubAllGlobals();
});

function stubFetch(response: Response | Error) {
  const fetch = vi.fn(async () => {
    if (response instanceof Error) throw response;
    return response;
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

describe("fetchFleet", () => {
  it("returns the sweep", async () => {
    const fetch = stubFetch(jsonResponse(fleetFixture()));

    const result = await fetchFleet();

    expect(fetch).toHaveBeenCalledWith("/api/fleet", expect.anything());
    expect(result.kind).toBe("ok");
    if (result.kind === "ok") expect(result.fleet.clusters).toHaveLength(5);
  });

  it("reports the sweep as off on 404", async () => {
    stubFetch(jsonResponse({ detail: "the fleet sweep is off" }, { status: 404 }));
    expect(await fetchFleet()).toEqual({ kind: "off" });
  });

  it("waits for Retry-After while the first sweep runs", async () => {
    stubFetch(
      jsonResponse(
        { detail: "the first fleet sweep has not finished" },
        { status: 503, headers: { "Retry-After": "7" } },
      ),
    );
    expect(await fetchFleet()).toEqual({
      kind: "warming",
      retryAfterSeconds: 7,
      detail: "the first fleet sweep has not finished",
    });
  });

  it("passes other errors on with the API's detail", async () => {
    stubFetch(jsonResponse({ detail: "boom" }, { status: 500 }));
    expect(await fetchFleet()).toEqual({ kind: "error", message: "The API answered 500: boom" });
  });

  it("says the API is unreachable when fetch fails", async () => {
    stubFetch(new TypeError("Failed to fetch"));
    expect(await fetchFleet()).toEqual({ kind: "error", message: "The HPCOps API is not reachable." });
  });
});

async function collect(request: AskRequest = { question: "Why?", mode: "single" }): Promise<AskEvent[]> {
  const events: AskEvent[] = [];
  for await (const event of streamAsk(request, new AbortController().signal)) events.push(event);
  return events;
}

describe("streamAsk", () => {
  it("posts the question and yields the run, tool and answer events", async () => {
    const fetch = stubFetch(
      sseResponse([
        sse("run", { runId: "r1", mode: "single", model: "m", backend: "fake", clusters: ["a"] }),
        ": keep-alive\r\n\r\n",
        sse("tool", { agent: "hpc-ops", name: "get_job_queue", arguments: { cluster: "a" }, isError: false }),
        sse("unknown", {}),
        sse("answer", { runId: "r1", outcome: "answered", answer: "# Hi", turns: 2, usage: { inputTokens: 1, outputTokens: 2 }, recorded: true }),
      ]),
    );

    const events = await collect({ question: "Why?", mode: "single", clusters: ["a"] });

    expect(events.map((e) => e.type)).toEqual(["run", "tool", "answer"]);
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/ask");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ question: "Why?", mode: "single", clusters: ["a"] });
  });

  it("turns a 422 into one error event with every message", async () => {
    stubFetch(
      jsonResponse({ detail: [{ msg: "String should have at most 4000 characters" }, { msg: "bad mode" }] }, { status: 422 }),
    );

    expect(await collect()).toEqual([
      { type: "error", data: { message: "The API answered 422: String should have at most 4000 characters; bad mode" } },
    ]);
  });

  it("reports an unreachable API as an error event", async () => {
    stubFetch(new TypeError("fetch failed"));

    expect(await collect()).toEqual([{ type: "error", data: { message: "The HPCOps API is not reachable." } }]);
  });
});
