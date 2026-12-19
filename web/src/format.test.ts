import { describe, expect, it } from "vitest";

import { fleetSummary, gpuShare, greeting, pendingText, utcStamp } from "./format";
import { fleetFixture } from "./test/fixtures";

describe("greeting", () => {
  it.each([
    [4, "Working late?"],
    [5, "Good morning"],
    [11, "Good morning"],
    [12, "Good afternoon"],
    [17, "Good afternoon"],
    [18, "Good evening"],
    [21, "Good evening"],
    [22, "Working late?"],
  ])("at %i:00 says %s", (hour, expected) => {
    expect(greeting(new Date(2026, 11, 19, hour, 0))).toBe(expected);
  });
});

describe("fleetSummary", () => {
  it("sums GPUs and pending jobs across the example fleet", () => {
    expect(fleetSummary(fleetFixture())).toBe(
      "5 clusters · 208 of 256 GPUs in use · 4 need a look · 8 jobs pending",
    );
  });

  it("says how many clusters the GPU numbers cover when some are missing", () => {
    const fleet = fleetFixture();
    const first = fleet.clusters[0]!;
    first.gpusAllocated = null;
    first.gpusTotal = null;
    first.health = "unknown";
    expect(fleetSummary(fleet)).toBe(
      "5 clusters · 144 of 176 GPUs in use on 4 · 4 need a look · 8 jobs pending",
    );
  });
});

describe("card numbers", () => {
  it("rounds the GPU share and treats missing numbers as not covered", () => {
    const card = fleetFixture().clusters[0]!;
    expect(gpuShare(card)).toBe(80);
    expect(gpuShare({ ...card, gpusTotal: null })).toBeNull();
    expect(gpuShare({ ...card, gpusTotal: 0 })).toBeNull();
  });

  it("describes the queue", () => {
    const card = fleetFixture().clusters[0]!;
    expect(pendingText(card)).toBe("4 pending");
    expect(pendingText({ ...card, pendingWorkloads: 0 })).toBe("nothing pending");
    expect(pendingText({ ...card, pendingWorkloads: null })).toBe("queue not covered");
  });
});

it("shows data times in UTC", () => {
  expect(utcStamp("2026-12-15T09:00:00Z")).toBe("15 Dec, 09:00 UTC");
});
