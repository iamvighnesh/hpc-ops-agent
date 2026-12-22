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
