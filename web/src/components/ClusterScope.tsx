import { type CSSProperties, useEffect, useMemo, useRef, useState } from "react";

import type { ClusterCard, ClusterInfo, Health } from "../api";
import { HEALTH_LABEL } from "../format";
import { type Scope, scopeFrom } from "../scope";
import styles from "./ClusterScope.module.css";

const SORTS = ["Name", "GPUs", "Health", "Pending"] as const;
type Sort = (typeof SORTS)[number];

// Worst first, so the clusters that need a look rise to the top.
const HEALTH_RANK: Record<Health, number> = { attention: 0, warning: 1, unknown: 2, ok: 3 };

interface Row {
  info: ClusterInfo;
  card: ClusterCard | null;
}

/**
 * Chooses the clusters a question runs against. Every cluster selected means no
 * scope (the server's whole list), so a cluster added later is included too.
 */
export function ClusterScope({
  clusters,
  cards,
  scope,
  onApply,
  onClose,
}: {
  clusters: ClusterInfo[];
  cards: ClusterCard[] | null;
  scope: Scope;
  onApply: (scope: Scope) => void;
  onClose: () => void;
}) {
  const all = useMemo(() => clusters.map((c) => c.name), [clusters]);
  const [selected, setSelected] = useState<string[]>(() => scope ?? all);
  const [filter, setFilter] = useState("");
  const [sort, setSort] = useState<Sort>("Name");
  const filterBox = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    filterBox.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      opener?.focus();
    };
  }, [onClose]);

  const rows = useMemo(() => {
    const byName = new Map((cards ?? []).map((c) => [c.name, c]));
    const needle = filter.trim().toLowerCase();
    const list: Row[] = clusters
      .map((info) => ({ info, card: byName.get(info.name) ?? null }))
      .filter(({ info }) =>
        [info.name, info.provider, info.region, info.backend].some((v) => v?.toLowerCase().includes(needle)),
      );
    return list.sort((a, b) => compare(a, b, sort) || a.info.name.localeCompare(b.info.name));
  }, [clusters, cards, filter, sort]);

  const visible = rows.map((r) => r.info.name);
  const allVisibleSelected = visible.length > 0 && visible.every((n) => selected.includes(n));
  const someVisibleSelected = visible.some((n) => selected.includes(n));

  const toggle = (name: string) =>
    setSelected((s) => (s.includes(name) ? s.filter((n) => n !== name) : [...s, name]));
  const toggleVisible = () =>
    setSelected((s) =>
      allVisibleSelected ? s.filter((n) => !visible.includes(n)) : [...new Set([...s, ...visible])],
    );

  return (
    <div className={styles.scrim} onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={styles.dialog} role="dialog" aria-modal="true" aria-labelledby="scope-title">
        <div className={styles.head}>
          <h2 id="scope-title">Clusters for this question</h2>
          <p>The agent reads only the clusters you select. The server enforces it.</p>
        </div>
        <div className={styles.tools}>
          <input
            ref={filterBox}
            className={styles.filter}
            type="search"
            placeholder="Filter by name, provider or region"
            aria-label="Filter clusters"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          />
          <div className={styles.sorts} role="radiogroup" aria-label="Sort by">
            <span className={styles.pill} aria-hidden="true" style={{ "--index": SORTS.indexOf(sort) } as CSSProperties} />
            {SORTS.map((s) => (
              <button key={s} type="button" role="radio" aria-checked={s === sort} onClick={() => setSort(s)}>
                {s}
              </button>
            ))}
          </div>
        </div>
        <label className={styles.all}>
          <input
            type="checkbox"
            checked={allVisibleSelected}
            ref={(el) => {
              if (el) el.indeterminate = someVisibleSelected && !allVisibleSelected;
            }}
            onChange={toggleVisible}
            disabled={visible.length === 0}
          />
          {filter.trim() ? `Select all ${visible.length} shown` : "Select all"}
          <span className={styles.count}>
            {selected.length} of {all.length} selected
          </span>
        </label>
        <ul className={styles.list} aria-label="Clusters">
          {rows.length === 0 && <li className={styles.none}>No cluster matches “{filter}”.</li>}
          {rows.map(({ info, card }, i) => (
            <li key={info.name} className="stagger" style={{ animationDelay: `${i * 30}ms` }}>
              <label className={`${styles.row} hv`}>
                <input type="checkbox" checked={selected.includes(info.name)} onChange={() => toggle(info.name)} />
                <span className={styles.name}>
                  <span className="mono">{info.name}</span>
                  <span className={styles.where}>
                    {[info.provider, info.region, info.backend].filter(Boolean).join(" · ")}
                    {info.simulated && <span className={styles.sim}>simulated</span>}
                  </span>
                </span>
                {card ? (
                  <span className={styles.facts}>
                    <span className={`${styles.health} ${styles[card.health]}`}>{HEALTH_LABEL[card.health]}</span>
                    <span>{gpuText(card)}</span>
                    <span>{card.pendingWorkloads === null ? "pending unknown" : `${card.pendingWorkloads} pending`}</span>
                  </span>
                ) : (
                  <span className={styles.facts}>
                    <span className={styles.muted}>No sweep data</span>
                  </span>
                )}
              </label>
            </li>
          ))}
        </ul>
        <div className={styles.actions}>
          <button type="button" className="tac hv" onClick={onClose}>
            Cancel
          </button>
          <button
            type="button"
            className={`${styles.apply} tac`}
            disabled={selected.length === 0}
            onClick={() => onApply(scopeFrom(selected, all))}
          >
            {selected.length === 0 ? "Select a cluster" : "Apply"}
          </button>
        </div>
      </div>
    </div>
  );
}

function gpuText(card: ClusterCard): string {
  if (card.gpusAllocated === null || card.gpusTotal === null) return "GPUs unknown";
  return `${card.gpusAllocated}/${card.gpusTotal} GPUs`;
}

// Clusters without sweep data sort last on every column but Name.
function compare(a: Row, b: Row, sort: Sort): number {
  if (sort === "Name") return 0;
  if (!a.card || !b.card) return Number(!a.card) - Number(!b.card);
  switch (sort) {
    case "Health":
      return HEALTH_RANK[a.card.health] - HEALTH_RANK[b.card.health];
    case "GPUs":
      return (b.card.gpusTotal ?? -1) - (a.card.gpusTotal ?? -1);
    case "Pending":
      return (b.card.pendingWorkloads ?? -1) - (a.card.pendingWorkloads ?? -1);
  }
}
