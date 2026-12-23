import type { RunDetail, RunSummary } from "./api";
import type { Run } from "./useAsk";

/** A recorded run in the shape the answer view shows a live one. */
export function runFromRecord(detail: RunDetail): Run {
  const clusters = detail.clusters ?? undefined;
  return {
    phase: detail.answer === null ? "error" : "answered",
    request: { question: detail.question, mode: detail.mode, ...(clusters ? { clusters } : {}) },
    started: {
      runId: detail.runId,
      mode: detail.mode,
      model: detail.model ?? "unknown",
      backend: detail.settings?.backend ?? "unknown",
      clusters: detail.clusters,
    },
    tools: detail.tools.map((tool) => ({
      agent: tool.agent,
      name: tool.name,
      arguments: tool.arguments,
      // A call with no recorded result is shown as failed, with a note in place of output.
      isError: tool.isError !== false,
      output: tool.isError === null ? "No result was recorded: the run ended before this call returned." : tool.output,
    })),
    running: [],
    answer:
      detail.answer === null
        ? null
        : {
            runId: detail.runId,
            outcome: detail.outcome ?? "other",
            answer: detail.answer,
            turns: detail.turns ?? 0,
            usage: detail.usage ?? { inputTokens: 0, outputTokens: 0 },
            recorded: true,
          },
    error:
      detail.answer === null ? `The run ended with outcome “${detail.outcome ?? "unknown"}” and no answer.` : null,
    recorded: {
      startedAt: detail.startedAt,
      durationSeconds: detail.durationSeconds,
      agentVersion: detail.agentVersion,
      // Records from before 0.14.0 have no askedBy.
      askedBy: detail.askedBy ?? null,
    },
  };
}

/** "All clusters", one or two names, or the first two and how many more. */
export function clustersText(clusters: string[] | null): string {
  if (clusters === null) return "All clusters";
  if (clusters.length <= 2) return clusters.join(", ");
  return `${clusters.slice(0, 2).join(", ")} +${clusters.length - 2}`;
}

/** A run's start time: the clock today, the date otherwise. */
export function whenText(iso: string | null, now: Date): string {
  if (!iso) return "Unknown";
  const at = new Date(iso);
  const time = at.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  if (at.toDateString() === now.toDateString()) return `Today ${time}`;
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  if (at.toDateString() === yesterday.toDateString()) return `Yesterday ${time}`;
  const sameYear = at.getFullYear() === now.getFullYear();
  const date = at.toLocaleDateString("en-GB", { day: "numeric", month: "short", ...(sameYear ? {} : { year: "numeric" }) });
  return `${date} ${time}`;
}

export type OutcomeTone = "ok" | "warn";

export function outcomeTone(summary: Pick<RunSummary, "outcome">): OutcomeTone {
  return summary.outcome === "answered" ? "ok" : "warn";
}
