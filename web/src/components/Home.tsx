import type { AttentionItem, Fleet } from "../api";
import { clock, dataTimes, fleetSummary, greeting, utcStamp } from "../format";
import type { FleetState } from "../useFleet";
import { AskBox, type ModeChip } from "./AskBox";
import { AttentionList } from "./AttentionList";
import { FleetCard, FleetCardSkeleton } from "./FleetCard";
import styles from "./Home.module.css";

export function Home({
  state,
  now,
  onAsk,
  onInvestigate,
  scope,
  mode,
}: {
  state: FleetState;
  now: Date;
  onAsk: (question: string) => void;
  onInvestigate: (item: AttentionItem) => void;
  scope?: { label: string; onOpen: () => void };
  mode?: ModeChip;
}) {
  return (
    <main className={`${styles.main} view`}>
      <div className={styles.head}>
        <div>
          <h1 className={styles.greet}>{greeting(now)}</h1>
          <p className={styles.summary}>{state.kind === "ok" ? fleetSummary(state.fleet) : status(state)}</p>
        </div>
        {state.kind === "ok" && <Freshness fleet={state.fleet} now={now} />}
      </div>
      <Body state={state} onAsk={onAsk} onInvestigate={onInvestigate} scope={scope} mode={mode} />
    </main>
  );
}

function Body({
  state,
  onAsk,
  onInvestigate,
  scope,
  mode,
}: {
  state: FleetState;
  onAsk: (question: string) => void;
  onInvestigate: (item: AttentionItem) => void;
  scope?: { label: string; onOpen: () => void };
  mode?: ModeChip;
}) {
  // The ask box works without fleet data: the agent reads clusters through its own tools.
  const box = <AskBox onAsk={onAsk} scope={scope} mode={mode} />;
  switch (state.kind) {
    case "loading":
    case "warming":
      return (
        <>
          <SkeletonGrid />
          {box}
        </>
      );
    case "off":
      return (
        <>
          <div className={styles.panel} role="status">
            <h2>The fleet sweep is off</h2>
            <p>
              The API was started with <code>--no-sweep</code>. Start <code>hpc-ops serve</code> without it to see
              cluster cards here.
            </p>
          </div>
          {box}
        </>
      );
    case "error":
      return (
        <>
          <div className={`${styles.panel} ${styles.error}`} role="alert">
            <h2>Fleet data is unavailable</h2>
            <p>{state.message} Retrying every minute.</p>
          </div>
          {box}
        </>
      );
    case "ok":
      return (
        <>
          <section aria-label="Clusters" className={styles.fleet}>
            {state.fleet.clusters.map((card, i) => (
              <FleetCard key={card.name} card={card} index={i} />
            ))}
          </section>
          {box}
          <AttentionList items={state.fleet.attention} sweptAt={state.fleet.asOf} onInvestigate={onInvestigate} />
        </>
      );
  }
}

function SkeletonGrid() {
  return (
    <section aria-label="Clusters loading" aria-busy="true" className={styles.fleet}>
      {[0, 1, 2, 3, 4].map((i) => (
        <FleetCardSkeleton key={i} index={i} />
      ))}
    </section>
  );
}

function Freshness({ fleet, now }: { fleet: Fleet; now: Date }) {
  // A sweep older than two intervals means the sweeper has stopped working.
  const ageSeconds = (now.getTime() - new Date(fleet.asOf).getTime()) / 1000;
  const stale = ageSeconds > 2 * fleet.intervalSeconds || fleet.lastError !== null;
  const minutes = Math.round(fleet.intervalSeconds / 60);
  const times = dataTimes(fleet);
  const title = [
    times.length > 0 ? `Cluster data as of ${times.map(utcStamp).join(", ")}` : null,
    fleet.lastError ? `Last sweep error: ${fleet.lastError}` : null,
  ]
    .filter(Boolean)
    .join(". ");
  return (
    <span className={styles.fresh} title={title || undefined}>
      <span aria-hidden="true" className={`${styles.live} ${stale ? styles.stale : ""}`} />
      Swept at {clock(fleet.asOf)} · refreshes every {minutes} min{stale ? " · sweep is behind" : ""}
    </span>
  );
}

function status(state: Exclude<FleetState, { kind: "ok" }>): string {
  switch (state.kind) {
    case "loading":
      return "Loading the fleet…";
    case "warming":
      return "The first read-only sweep is running…";
    case "off":
      return "No fleet data: the sweep is off.";
    case "error":
      return "No fleet data right now.";
  }
}
