import { useState } from "react";

import type { AttentionItem, Fleet } from "../api";
import { clock, dataTimes, greeting, utcStamp } from "../format";
import type { FleetState } from "../useFleet";
import { AskBox, type ModeChip } from "./AskBox";
import { AttentionList } from "./AttentionList";
import { FleetCard, FleetCardSkeleton } from "./FleetCard";
import { FleetSummary } from "./FleetSummary";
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
    <>
      <main className={`${styles.main} view`}>
        <div className={styles.head}>
          <div>
            <h1 className={styles.greet}>{greeting(now)}</h1>
            {/* The strip and cards say what a summary line would; only the waiting states need words. */}
            {state.kind !== "ok" && <p className={styles.summary}>{status(state)}</p>}
          </div>
          {state.kind === "ok" && <Freshness fleet={state.fleet} now={now} />}
        </div>
        <Body state={state} onInvestigate={onInvestigate} />
      </main>
      {/* Outside main: the view's entry blur would otherwise anchor this fixed box to main. */}
      <div className={styles.dock}>
        <AskBox onAsk={onAsk} scope={scope} mode={mode} />
      </div>
    </>
  );
}

function Body({ state, onInvestigate }: { state: FleetState; onInvestigate: (item: AttentionItem) => void }) {
  switch (state.kind) {
    case "loading":
    case "warming":
      return <SkeletonGrid />;
    case "off":
      return (
        <div className={styles.panel} role="status">
          <h2>The fleet sweep is off</h2>
          <p>
            The API was started with <code>--no-sweep</code>. Start <code>hpc-ops serve</code> without it to see
            cluster cards here.
          </p>
        </div>
      );
    case "error":
      return (
        <div className={`${styles.panel} ${styles.error}`} role="alert">
          <h2>Fleet data is unavailable</h2>
          <p>{state.message} Retrying every minute.</p>
        </div>
      );
    case "ok":
      return <FleetBody fleet={state.fleet} onInvestigate={onInvestigate} />;
  }
}

// With one or two clusters the strip would only repeat the cards.
const SUMMARY_FROM = 3;

function FleetBody({
  fleet,
  onInvestigate,
}: {
  fleet: Fleet;
  onInvestigate: (item: AttentionItem) => void;
}) {
  // The cluster whose attention items alone are listed; null lists every cluster's.
  const [only, setOnly] = useState<string | null>(null);
  const shown = fleet.clusters.some((c) => c.name === only) ? only : null;
  return (
    <>
      {fleet.clusters.length >= SUMMARY_FROM && <FleetSummary clusters={fleet.clusters} />}
      <section aria-label="Clusters" className={styles.fleet}>
        {fleet.clusters.map((card, i) => (
          <FleetCard
            key={card.name}
            card={card}
            attention={fleet.attention}
            index={i}
            selected={card.name === shown}
            onSelect={setOnly}
          />
        ))}
      </section>
      <AttentionList
        items={shown === null ? fleet.attention : fleet.attention.filter((item) => item.cluster === shown)}
        sweptAt={fleet.asOf}
        onInvestigate={onInvestigate}
        cluster={shown}
        onShowAll={() => setOnly(null)}
      />
    </>
  );
}

function SkeletonGrid() {
  return (
    <>
      <span className={`skel ${styles.stripSkeleton}`} aria-hidden="true" />
      <section aria-label="Clusters loading" aria-busy="true" className={styles.fleet}>
        {[0, 1, 2, 3, 4].map((i) => (
          <FleetCardSkeleton key={i} index={i} />
        ))}
      </section>
    </>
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
