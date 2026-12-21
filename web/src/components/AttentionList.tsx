import type { AttentionItem } from "../api";
import { clock } from "../format";
import styles from "./AttentionList.module.css";

export function AttentionList({
  items,
  sweptAt,
  onInvestigate,
}: {
  items: AttentionItem[];
  sweptAt: string;
  onInvestigate: (item: AttentionItem) => void;
}) {
  return (
    <section className={styles.section} aria-labelledby="attention-heading">
      <div className={styles.head}>
        <h2 id="attention-heading">Needs attention</h2>
        <span className={styles.note}>Found by the {clock(sweptAt)} read-only sweep</span>
      </div>
      {items.length === 0 ? (
        <p className={`${styles.list} ${styles.empty}`}>Nothing needs attention. Every rule passed.</p>
      ) : (
        <ul className={styles.list}>
          {items.map((item, i) => (
            <li
              key={item.id}
              className={`${styles.row} hv stagger`}
              style={{ animationDelay: `${120 + i * 50}ms` }}
            >
              <span className={`${styles.sev} ${styles[item.severity]}`}>{item.severity}</span>
              <span className={styles.body}>
                <span className={styles.titleline}>
                  <strong className={styles.title}>{item.title}</strong>
                  <span className={styles.cluster}>{item.cluster}</span>
                </span>
                <span className={styles.detail} title={item.detail}>
                  {item.detail}
                </span>
              </span>
              <button
                type="button"
                className={`${styles.go} tac hv`}
                onClick={() => onInvestigate(item)}
                aria-label={`Investigate: ${item.title} on ${item.cluster}`}
                title={item.question}
              >
                Investigate
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M5 12h13M13 6l6 6-6 6" />
                </svg>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
