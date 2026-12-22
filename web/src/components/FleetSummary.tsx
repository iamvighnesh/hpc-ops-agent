import type { ClusterCard, Health } from "../api";
import { HEALTH_LABEL } from "../format";
import { HealthIcon } from "./HealthIcon";
import styles from "./FleetSummary.module.css";

const ORDER: Health[] = ["ok", "warning", "attention", "unknown"];

/** Clusters counted by health; the counts always add up to the total. */
export function FleetSummary({ clusters }: { clusters: ClusterCard[] }) {
  const count = (health: Health) => clusters.filter((c) => c.health === health).length;
  return (
    <section aria-label="Clusters by health">
      <dl className={styles.strip}>
        <Tile tone="all" label="Clusters" value={clusters.length} />
        {ORDER.map((health) => (
          <Tile key={health} tone={health} label={HEALTH_LABEL[health]} value={count(health)} />
        ))}
      </dl>
    </section>
  );
}

function Tile({ tone, label, value }: { tone: Health | "all"; label: string; value: number }) {
  return (
    <div className={`${styles.tile} ${styles[tone]} ${value === 0 ? styles.zero : ""}`}>
      <span className={styles.icon}>
        <HealthIcon health={tone} />
      </span>
      <span>
        <dt>{label}</dt>
        <dd>{value}</dd>
      </span>
    </div>
  );
}
