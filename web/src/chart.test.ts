import { describe, expect, it } from "vitest";

import { formatValue, parseChart, plainName } from "./chart";

const POOLS = {
  type: "stacked",
  title: "GPUs by pool on train-uksouth",
  unit: "GPUs",
  x: "pool",
  series: ["allocated", "free"],
  rows: [
    { pool: "gpu-ondemand", allocated: 24, free: 8 },
    { pool: "gpu-spot", allocated: 40, free: 8 },
  ],
};

function reason(spec: unknown): string {
  const parsed = parseChart(typeof spec === "string" ? spec : JSON.stringify(spec));
  return parsed.ok ? "ok" : parsed.reason;
}

describe("parseChart", () => {
  it("accepts a stacked chart and keeps row order", () => {
    const parsed = parseChart(JSON.stringify(POOLS));
    expect(parsed).toEqual({
      ok: true,
      spec: {
        type: "stacked",
        title: "GPUs by pool on train-uksouth",
        unit: "GPUs",
        x: "pool",
        series: ["allocated", "free"],
        xName: "Pool",
        names: ["Allocated", "Free"],
        rows: [
          { label: "gpu-ondemand", values: [24, 8] },
          { label: "gpu-spot", values: [40, 8] },
        ],
      },
    });
  });

  it("turns numeric labels into text and an empty unit into none", () => {
    const parsed = parseChart(JSON.stringify({ ...POOLS, type: "line", unit: " ", x: "day", rows: [{ day: 14, allocated: 1, free: 2 }, { day: 15, allocated: 3, free: 4 }] }));
    expect(parsed.ok && parsed.spec.rows[0]!.label).toBe("14");
    expect(parsed.ok && parsed.spec.unit).toBeNull();
  });

  it.each([
    ["not json", "{type: bar}", "it is not valid JSON"],
    ["an array", [], "it is not a JSON object"],
    ["an unknown type", { ...POOLS, type: "pie" }, "type must be one of bar, stacked, line"],
    ["no title", { ...POOLS, title: "" }, "title is missing"],
    ["five series", { ...POOLS, series: ["a", "b", "c", "d", "e"] }, "series must list 1 to 4 keys"],
    ["x as a series", { ...POOLS, series: ["pool"] }, "every series must be a key other than x"],
    ["a repeated series", { ...POOLS, series: ["free", "free"] }, "series repeats a key"],
    ["no rows", { ...POOLS, rows: [] }, "rows must hold 1 to 24 entries"],
    ["a missing number", { ...POOLS, rows: [{ pool: "a", allocated: 1 }] }, "row 1 has no number for free"],
    ["a text number", { ...POOLS, rows: [{ pool: "a", allocated: "1", free: 2 }] }, "row 1 has no number for allocated"],
    ["a negative stack", { ...POOLS, rows: [{ pool: "a", allocated: -1, free: 2 }] }, "a stacked chart cannot hold negative values"],
    ["a one-point line", { ...POOLS, type: "line", rows: [POOLS.rows[0]] }, "a line needs at least 2 rows"],
    ["a repeated label", { ...POOLS, rows: [POOLS.rows[0], POOLS.rows[0]] }, "two rows share the same pool"],
  ])("rejects %s", (_name, spec, expected) => {
    expect(reason(spec)).toBe(expected);
  });
});

describe("formatValue", () => {
  it("groups thousands, rounds to two decimals and adds the unit", () => {
    expect(formatValue(43218, "USD")).toBe("43,218 USD");
    expect(formatValue(7.0433, null)).toBe("7.04");
  });
});

describe("plainName", () => {
  it.each([
    ["freeOnReadyNodes", "Free on ready nodes"],
    ["free_on_ready_nodes", "Free on ready nodes"],
    ["idle-gpu-equivalents", "Idle GPU equivalents"],
    ["idleGpuEquivalents", "Idle GPU equivalents"],
    ["allocatedGPUs", "Allocated GPUs"],
    ["GPUFree", "GPU free"],
    ["costUsd", "Cost USD"],
    ["memoryGiB", "Memory GiB"],
    ["nodesA100", "Nodes A100"],
    ["pool", "Pool"],
    ["Free on ready nodes", "Free on ready nodes"],
  ])("%s reads %s", (key, expected) => {
    expect(plainName(key)).toBe(expected);
  });
});
