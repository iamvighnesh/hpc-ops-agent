// The four read-only checks the fleet sweep runs on every cluster, and the state each
// one is in on a card. The rules live in agent/src/hpc_ops/sweep.py.

import type { AttentionItem, ClusterCard, Severity } from "./api";

export type CheckId = "queue" | "pools" | "gpu" | "spot";
export type CheckState = "clear" | "high" | "medium" | "off" | "failed";

export interface Check {
  id: CheckId;
  // The MCP tool the sweep calls, as notCovered and failed name it.
  tool: string;
  // The sweep rule whose attention items this check raises.
  rule: string;
  name: string;
  clear: string;
  // What the cluster's backend lacks when the tool is not available there.
  source: string;
}

export const CHECKS: readonly Check[] = [
  {
    id: "queue",
    tool: "get_job_queue",
    rule: "pending",
    name: "Job queue",
    clear: "Checked: nothing has waited 2 h or more",
    source: "the job queue",
  },
  {
    id: "pools",
    tool: "get_nodepool_status",
    rule: "not-ready",
    name: "Node pools",
    clear: "Checked: every node is Ready",
    source: "node pools",
  },
  {
    id: "gpu",
    tool: "get_gpu_utilization",
    rule: "underutilized",
    name: "GPU utilisation",
    clear: "Checked: no workload is under 30% GPU",
    source: "GPU metrics",
  },
  {
    id: "spot",
    tool: "get_spot_eviction_risk",
    rule: "spot-risk",
    name: "Spot eviction risk",
    clear: "Checked: no spot pool is at high risk",
    source: "spot eviction history",
  },
];

export const STATE_LABEL: Record<CheckState, string> = {
  clear: "clear",
  high: "high finding",
  medium: "finding",
  off: "not covered",
  failed: "failed",
};

export interface CheckResult {
  check: Check;
  state: CheckState;
  // One plain sentence for the tooltip.
  text: string;
}

/** Each check's state on one card, from the card's gaps and the cluster's attention items. */
export function checkResults(card: ClusterCard, attention: AttentionItem[]): CheckResult[] {
  return CHECKS.map((check) => {
    if (card.failed.includes(check.tool)) {
      return { check, state: "failed", text: "Failed: the tool returned an error on the last sweep" };
    }
    if (card.notCovered.includes(check.tool)) {
      return {
        check,
        state: "off",
        text: `Not covered: this cluster's backend does not provide ${check.source}`,
      };
    }
    const found = attention.filter((item) => item.cluster === card.name && item.rule === check.rule);
    if (found.length === 0) return { check, state: "clear", text: check.clear };
    const more = found.length > 1 ? `, and ${found.length - 1} more` : "";
    return { check, state: worst(found.map((item) => item.severity)), text: `${plural(found.length)}: ${found[0]!.title}${more}` };
  });
}

function worst(severities: Severity[]): Severity {
  return severities.includes("high") ? "high" : "medium";
}

function plural(n: number): string {
  return n === 1 ? "1 finding" : `${n} findings`;
}
