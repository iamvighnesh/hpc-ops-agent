import { useId, useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { type ChartSpec, formatValue, parseChart } from "../chart";
import styles from "./Chart.module.css";
import { CodeBlock } from "./CodeBlock";

// The chart fills the answer's width; WIDTH is only the size before it is measured.
const WIDTH = 720;
const HEIGHT = 280;
const MARGIN = { top: 12, right: 16, bottom: 4, left: 0 };
const RADIUS = 4;
const TICK = { fill: "var(--muted)", fontSize: 11 };

/**
 * Draws a ```chart block from an answer with Recharts. A block
 * that does not parse is shown as its source with the reason, never half-drawn.
 */
export function Chart({ code }: { code: string }) {
  const parsed = useMemo(() => parseChart(code), [code]);
  const [view, setView] = useState<"chart" | "table">("chart");
  const titleId = useId();

  if (!parsed.ok) {
    return (
      <div className={styles.invalid}>
        <p role="note">The chart was not drawn: {parsed.reason}.</p>
        <CodeBlock language="chart" code={code} />
      </div>
    );
  }
  const { spec } = parsed;
  return (
    <figure className={styles.chart} aria-labelledby={titleId}>
      <figcaption className={styles.head}>
        <span className={styles.title} id={titleId}>
          {spec.title}
        </span>
        <span className={styles.views} role="tablist" aria-label={`${spec.title} view`}>
          {(["chart", "table"] as const).map((v) => (
            <button key={v} type="button" role="tab" aria-selected={view === v} onClick={() => setView(v)}>
              {v === "chart" ? "Chart" : "Table"}
            </button>
          ))}
        </span>
      </figcaption>
      {spec.series.length > 1 && <Legend names={spec.names} />}
      {view === "chart" ? <Plot spec={spec} /> : <DataTable spec={spec} />}
    </figure>
  );
}

function Legend({ names }: { names: string[] }) {
  return (
    <ul className={styles.legend} aria-label="Series">
      {names.map((name, i) => (
        <li key={i}>
          <span className={styles.swatch} style={{ background: color(i) }} aria-hidden="true" />
          {name}
        </li>
      ))}
    </ul>
  );
}

function Plot({ spec }: { spec: ChartSpec }) {
  // Recharts reads rows by key; index keys keep any series name (spaces, dots) safe.
  const data = spec.rows.map((row) => Object.fromEntries([["label", row.label], ...row.values.map((v, i) => [key(i), v])]));
  const axes = (
    <>
      <CartesianGrid vertical={false} stroke="var(--line)" />
      <XAxis dataKey="label" tickLine={false} axisLine={{ stroke: "var(--muted)" }} tick={TICK} interval="preserveStartEnd" />
      <YAxis
        width={56}
        tickLine={false}
        axisLine={false}
        tick={TICK}
        tickFormatter={(v: number) => formatValue(v, null)}
      />
      <Tooltip
        content={({ active, label }) => (active ? <ChartTip spec={spec} label={String(label)} /> : null)}
        cursor={spec.type === "line" ? { stroke: "var(--muted)", strokeDasharray: "3 3" } : { fill: "var(--hover)", stroke: "none" }}
        isAnimationActive={false}
      />
    </>
  );
  const last = spec.series.length - 1;
  return (
    <div className={styles.plot}>
      {spec.unit && <span className={styles.unit}>{spec.unit}</span>}
      <ResponsiveContainer width="100%" height={HEIGHT} initialDimension={{ width: WIDTH, height: HEIGHT }}>
        {spec.type === "line" ? (
          <LineChart data={data} margin={MARGIN}>
            {axes}
            {spec.series.map((name, i) => (
              <Line
                key={name}
                dataKey={key(i)}
                name={spec.names[i]}
                type="linear"
                stroke={color(i)}
                strokeWidth={2}
                dot={spec.rows.length <= 12 ? { r: 4, fill: color(i), stroke: "var(--surface)", strokeWidth: 2 } : false}
                activeDot={{ r: 5, fill: color(i), stroke: "var(--surface)", strokeWidth: 2 }}
                animationDuration={400}
              />
            ))}
          </LineChart>
        ) : (
          <BarChart data={data} margin={MARGIN} barCategoryGap="22%" barGap={3}>
            {axes}
            {spec.series.map((name, i) => (
              <Bar
                key={name}
                dataKey={key(i)}
                name={spec.names[i]}
                fill={color(i)}
                stackId={spec.type === "stacked" ? "stack" : undefined}
                // Round only the data end: every bar alone, or the top segment of a stack.
                radius={spec.type === "bar" || i === last ? [RADIUS, RADIUS, 0, 0] : 0}
                // A 2px surface gap between stacked segments.
                stroke={spec.type === "stacked" ? "var(--surface)" : undefined}
                strokeWidth={spec.type === "stacked" ? 2 : 0}
                maxBarSize={72}
                animationDuration={400}
              />
            ))}
          </BarChart>
        )}
      </ResponsiveContainer>
    </div>
  );
}

export function ChartTip({ spec, label }: { spec: ChartSpec; label: string }) {
  const data = spec.rows.find((r) => r.label === label);
  if (!data) return null;
  const total = data.values.reduce((a, b) => a + b, 0);
  return (
    <div className={styles.tip} role="tooltip">
      <strong>{data.label}</strong>
      {spec.series.map((name, i) => (
        <span key={name} className={styles.tiprow}>
          {spec.series.length > 1 && <span className={styles.swatch} style={{ background: color(i) }} aria-hidden="true" />}
          <span>{spec.names[i]}</span>
          <span className={styles.num}>{formatValue(data.values[i]!, spec.unit)}</span>
        </span>
      ))}
      {spec.type === "stacked" && spec.series.length > 1 && (
        <span className={`${styles.tiprow} ${styles.total}`}>
          <span>Total</span>
          <span className={styles.num}>{formatValue(total, spec.unit)}</span>
        </span>
      )}
    </div>
  );
}

function DataTable({ spec }: { spec: ChartSpec }) {
  return (
    <div className="tablewrap">
      <table>
        <thead>
          <tr>
            <th>{spec.xName}</th>
            {spec.names.map((name, i) => (
              <th key={spec.series[i]} className={styles.numcell}>
                {spec.unit && !name.toLowerCase().includes(spec.unit.toLowerCase()) ? `${name} (${spec.unit})` : name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {spec.rows.map((row) => (
            <tr key={row.label}>
              <td>{row.label}</td>
              {row.values.map((v, i) => (
                <td key={spec.series[i]} className={styles.numcell}>
                  {formatValue(v, null)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function key(i: number): string {
  return `s${i}`;
}

function color(i: number): string {
  return `var(--series-${i + 1})`;
}
