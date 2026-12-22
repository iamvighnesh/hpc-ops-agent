import { describe, expect, it } from "vitest";

import { gpuShare, greeting, utcStamp } from "./format";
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

describe("card numbers", () => {
  it("rounds the GPU share and treats missing numbers as not covered", () => {
    const card = fleetFixture().clusters[0]!;
    expect(gpuShare(card)).toBe(80);
    expect(gpuShare({ ...card, gpusTotal: null })).toBeNull();
    expect(gpuShare({ ...card, gpusTotal: 0 })).toBeNull();
  });
});

it("shows data times in UTC", () => {
  expect(utcStamp("2026-12-15T09:00:00Z")).toBe("15 Dec, 09:00 UTC");
});
