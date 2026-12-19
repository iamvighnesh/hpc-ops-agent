import type { ClusterCard, Fleet, Health } from "./api";

export const HEALTH_LABEL: Record<Health, string> = {
  attention: "Needs attention",
  warning: "Warning",
  ok: "Healthy",
  unknown: "Unknown",
};

/** Greeting by the local hour; late at night it asks instead. */
export function greeting(now: Date): string {
  const hour = now.getHours();
  if (hour >= 22 || hour < 5) return "Working late?";
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

/** One line under the greeting, e.g. "5 clusters · 208 of 256 GPUs in use · ...". */
export function fleetSummary(fleet: Fleet): string {
  const clusters = fleet.clusters;
  const parts = [plural(clusters.length, "cluster")];
  const counted = clusters.filter((c) => c.gpusAllocated !== null && c.gpusTotal !== null);
  if (counted.length > 0) {
    const used = sum(counted.map((c) => c.gpusAllocated ?? 0));
    const total = sum(counted.map((c) => c.gpusTotal ?? 0));
    const note = counted.length < clusters.length ? ` on ${counted.length}` : "";
    parts.push(`${used} of ${total} GPUs in use${note}`);
  }
  const degraded = clusters.filter((c) => c.health !== "ok").length;
  parts.push(`${degraded} need a look`);
  const pending = sum(clusters.map((c) => c.pendingWorkloads ?? 0));
  parts.push(plural(pending, "job") + " pending");
  return parts.join(" · ");
}

export function pendingText(card: ClusterCard): string {
  if (card.pendingWorkloads === null) return "queue not covered";
  return card.pendingWorkloads === 0 ? "nothing pending" : `${card.pendingWorkloads} pending`;
}

/** GPU use as a 0-100 share, or null when either number is missing. */
export function gpuShare(card: ClusterCard): number | null {
  if (card.gpusAllocated === null || card.gpusTotal === null || card.gpusTotal === 0) return null;
  return Math.round((100 * card.gpusAllocated) / card.gpusTotal);
}

/** "13:40" in the viewer's time zone. */
export function clock(iso: string): string {
  return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/** "15 Dec, 09:00 UTC": data times are shown in UTC because scenarios fix them in UTC. */
export function utcStamp(iso: string): string {
  const date = new Date(iso);
  const day = date.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
  const time = date.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" });
  return `${day}, ${time} UTC`;
}

/** The data times the clusters report, oldest first, without repeats. */
export function dataTimes(fleet: Fleet): string[] {
  const times = new Set(fleet.clusters.flatMap((c) => (c.dataAsOf ? [c.dataAsOf] : [])));
  return [...times].sort();
}

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

function sum(values: number[]): number {
  return values.reduce((a, b) => a + b, 0);
}
