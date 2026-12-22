import { useId } from "react";

import type { AttentionItem, ClusterCard } from "../api";
import { type CheckResult, checkResults, STATE_LABEL } from "../checks";
import { HEALTH_LABEL, gpuShare } from "../format";
import { CheckIcon, StateGlyph } from "./CheckIcon";
import { HealthIcon } from "./HealthIcon";
import styles from "./FleetCard.module.css";

export function FleetCard({
  card,
  attention,
  index,
  selected,
  onSelect,
}: {
  card: ClusterCard;
  attention: AttentionItem[];
  index: number;
  selected: boolean;
  onSelect: (cluster: string | null) => void;
}) {
  const share = gpuShare(card);
  return (
    <article
      className={`${styles.card} ${styles[card.health]} ${selected ? styles.selected : ""} stagger`}
      style={{ animationDelay: `${index * 40}ms` }}
      aria-label={`${card.name}: ${HEALTH_LABEL[card.health]}`}
    >
      <div className={styles.top}>
        <span className={styles.name} title={card.name}>
          {card.name}
        </span>
        <span className={styles.badge}>
          <HealthIcon health={card.health} className={styles.badgeIcon} />
          {HEALTH_LABEL[card.health]}
        </span>
      </div>
      <div className={styles.numbers}>
        <span className={styles.stat}>
          <b>{share === null ? "–" : card.gpusAllocated}</b>
          {share !== null && <span className={styles.of}>/{card.gpusTotal}</span>} GPUs
        </span>
        <span className={styles.bar} aria-hidden="true">
          {share !== null && <span className={styles.fill} style={{ width: `${share}%` }} />}
        </span>
        <span className={styles.stat}>
          <b>{card.pendingWorkloads ?? "–"}</b> pending
        </span>
      </div>
      <div className={styles.foot}>
        <ul className={styles.checks} aria-label="Checks">
          {checkResults(card, attention).map((result) => (
            <Check key={result.check.id} result={result} />
          ))}
        </ul>
        <button
          type="button"
          className={`${styles.go} hv`}
          aria-pressed={selected}
          aria-label={`Show only ${card.name} in Needs attention`}
          title={selected ? "Show every cluster" : `Show only ${card.name} below`}
          onClick={() => onSelect(selected ? null : card.name)}
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
            <path d="M9 6l6 6-6 6" />
          </svg>
        </button>
      </div>
    </article>
  );
}

function Check({ result }: { result: CheckResult }) {
  const tip = useId();
  const { check, state, text } = result;
  return (
    // Focusable so the tooltip opens from the keyboard as it does on hover.
    <li className={`${styles.check} ${styles[state]}`} tabIndex={0} aria-label={`${check.name}: ${STATE_LABEL[state]}`} aria-describedby={tip}>
      <CheckIcon id={check.id} className={styles.icon} />
      <span className={styles.mark}>
        <StateGlyph state={state} />
      </span>
      <span role="tooltip" id={tip} className={styles.tip}>
        <b>{check.name}</b>
        {text}
      </span>
    </li>
  );
}

export function FleetCardSkeleton({ index }: { index: number }) {
  return (
    <div className={`${styles.card} ${styles.skeleton} stagger`} style={{ animationDelay: `${index * 40}ms` }} aria-hidden="true">
      <span className="skel" style={{ height: 16, width: "70%" }} />
      <span className="skel" style={{ height: 18 }} />
      <span className="skel" style={{ height: 24, width: "60%" }} />
    </div>
  );
}
