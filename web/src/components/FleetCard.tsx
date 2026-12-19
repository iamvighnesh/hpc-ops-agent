import type { ClusterCard } from "../api";
import { HEALTH_LABEL, gpuShare, pendingText } from "../format";
import styles from "./FleetCard.module.css";

export function FleetCard({ card, index }: { card: ClusterCard; index: number }) {
  const share = gpuShare(card);
  const gaps = [
    card.failed.length > 0 ? `failed: ${card.failed.join(", ")}` : null,
    card.notCovered.length > 0 ? `not covered: ${card.notCovered.join(", ")}` : null,
  ].filter((g): g is string => g !== null);

  return (
    <article
      className={`${styles.card} ${styles[card.health]} stagger`}
      style={{ animationDelay: `${index * 40}ms` }}
      aria-label={`${card.name}: ${HEALTH_LABEL[card.health]}`}
    >
      <span className={styles.name} title={card.name}>
        {card.name}
      </span>
      <span className={styles.row}>
        <span className={styles.badge}>
          <span className={styles.dot} aria-hidden="true" />
          {HEALTH_LABEL[card.health]}
        </span>
        <span>{pendingText(card)}</span>
      </span>
      {share === null ? (
        <span className={styles.small}>GPU numbers not covered</span>
      ) : (
        <span className={styles.gpus}>
          <span className={styles.bar} aria-hidden="true">
            <span className={styles.fill} style={{ width: `${share}%` }} />
          </span>
          <span className={styles.small}>
            {card.gpusAllocated} of {card.gpusTotal} GPUs in use
          </span>
        </span>
      )}
      {gaps.length > 0 && (
        <span className={styles.small} title={gaps.join("; ")}>
          {gaps.join(" · ")}
        </span>
      )}
    </article>
  );
}

export function FleetCardSkeleton({ index }: { index: number }) {
  return (
    <div
      className={`${styles.card} ${styles.skeleton} stagger`}
      style={{ animationDelay: `${index * 40}ms` }}
      aria-hidden="true"
    >
      <span className="skel" style={{ height: 14, width: "70%" }} />
      <span className="skel" style={{ height: 18, width: "60%" }} />
      <span className="skel" style={{ height: 6 }} />
      <span className="skel" style={{ height: 12, width: "50%" }} />
    </div>
  );
}
