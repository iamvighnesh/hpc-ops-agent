// The ```chart block the agent writes: one JSON object that the UI draws with Recharts.
// The agent's prompt describes the same shape (CHART_RULES in agent/src/hpc_ops/agent.py).

export const CHART_TYPES = ["bar", "stacked", "line"] as const;
export type ChartType = (typeof CHART_TYPES)[number];

export const MAX_SERIES = 4;
export const MAX_ROWS = 24;

export interface ChartSpec {
  type: ChartType;
  title: string;
  /** What the numbers count, such as "GPUs" or "USD". */
  unit: string | null;
  /** The row key that labels each bar or point. */
  x: string;
  /** The row keys holding the numbers, one per series. */
  series: string[];
  rows: { label: string; values: number[] }[];
}

export type ParsedChart = { ok: true; spec: ChartSpec } | { ok: false; reason: string };

/**
 * Parses and checks a chart block. Anything the UI cannot draw faithfully is
 * rejected with a reason, and the block is then shown as source instead.
 */
export function parseChart(source: string): ParsedChart {
  let raw: unknown;
  try {
    raw = JSON.parse(source);
  } catch {
    return fail("it is not valid JSON");
  }
  if (!isObject(raw)) return fail("it is not a JSON object");

  const { type, title, unit, x, series, rows } = raw;
  if (typeof type !== "string" || !(CHART_TYPES as readonly string[]).includes(type))
    return fail(`type must be one of ${CHART_TYPES.join(", ")}`);
  if (typeof title !== "string" || !title.trim()) return fail("title is missing");
  if (unit !== undefined && unit !== null && typeof unit !== "string") return fail("unit must be text");
  if (typeof x !== "string" || !x) return fail("x must name the label key");
  if (!Array.isArray(series) || series.length === 0 || series.length > MAX_SERIES)
    return fail(`series must list 1 to ${MAX_SERIES} keys`);
  if (!series.every((s): s is string => typeof s === "string" && s !== "" && s !== x))
    return fail("every series must be a key other than x");
  if (new Set(series).size !== series.length) return fail("series repeats a key");
  if (!Array.isArray(rows) || rows.length === 0 || rows.length > MAX_ROWS)
    return fail(`rows must hold 1 to ${MAX_ROWS} entries`);
  if (type === "line" && rows.length < 2) return fail("a line needs at least 2 rows");

  const parsed: ChartSpec["rows"] = [];
  for (const [i, row] of rows.entries()) {
    if (!isObject(row)) return fail(`row ${i + 1} is not an object`);
    const label = row[x];
    if (typeof label !== "string" && typeof label !== "number") return fail(`row ${i + 1} has no ${x}`);
    const values: number[] = [];
    for (const key of series) {
      const value = row[key];
      if (typeof value !== "number" || !Number.isFinite(value)) return fail(`row ${i + 1} has no number for ${key}`);
      if (type === "stacked" && value < 0) return fail("a stacked chart cannot hold negative values");
      values.push(value);
    }
    parsed.push({ label: String(label), values });
  }
  if (new Set(parsed.map((r) => r.label)).size !== parsed.length) return fail(`two rows share the same ${x}`);

  return {
    ok: true,
    spec: { type: type as ChartType, title: title.trim(), unit: unit?.trim() || null, x, series, rows: parsed },
  };
}

/** A number as the chart shows it: grouped thousands, at most two decimals. */
export function formatValue(value: number, unit: string | null): string {
  const text = value.toLocaleString("en-GB", { maximumFractionDigits: 2 });
  return unit ? `${text} ${unit}` : text;
}

function fail(reason: string): ParsedChart {
  return { ok: false, reason };
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
