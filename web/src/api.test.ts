import { afterEach, describe, expect, it, vi } from "vitest";

import { fetchFleet } from "./api";
import { fleetFixture, jsonResponse } from "./test/fixtures";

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
