import type { Fleet } from "../api";

/** Says plainly that some clusters serve simulated data, so their facts are not real. */
export function SimBanner({ fleet }: { fleet: Fleet }) {
  const simulated = fleet.clusters.filter((c) => c.simulated).map((c) => c.name);
  if (simulated.length === 0) return null;
  const all = simulated.length === fleet.clusters.length;
  return (
    <div role="note" className="simbanner">
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true">
        <ellipse cx="12" cy="6" rx="7" ry="3" />
        <path d="M5 6v12c0 1.7 3.1 3 7 3s7-1.3 7-3V6" />
      </svg>
      <span>
        <strong>Simulated data.</strong>{" "}
        {all
          ? "Every cluster here is a fake scenario; its facts are not real."
          : `${simulated.join(", ")} ${simulated.length === 1 ? "is a fake scenario" : "are fake scenarios"}; their facts are not real.`}
      </span>
    </div>
  );
}
