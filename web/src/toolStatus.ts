import type { ToolStart } from "./api";

// What each tool does, in plain words, for the status line while it runs. A tool not
// listed here (a newer server) is named as it is.
const ACTIONS: Record<string, string> = {
  list_clusters: "Listing the clusters",
  get_cluster_summary: "Reading the cluster summary",
  get_nodepool_status: "Checking the node pools",
  get_spot_eviction_risk: "Checking spot eviction risk",
  get_job_queue: "Checking the job queue",
  get_gpu_utilization: "Measuring GPU use",
  get_cost_summary: "Adding up GPU cost",
  ask_cluster_health: "Asking the cluster-health specialist",
  ask_workload_and_cost: "Asking the workload-and-cost specialist",
};

/** The plain-words action of one running call, such as "Checking the job queue". */
export function toolAction(name: string): string {
  return ACTIONS[name] ?? `Running ${name}`;
}

function cluster(call: ToolStart): string | null {
  return typeof call.arguments.cluster === "string" ? call.arguments.cluster : null;
}

export interface Status {
  // "workload-and-cost" in multi mode, so the line says which agent is at work.
  agent: string | null;
  text: string;
  cluster: string | null;
}

/**
 * The status line for the calls now running. The newest call that reads a cluster
 * leads, since a specialist's own calls say more than the orchestrator's call to it.
 * Several calls at once read "A and B" or "A and 2 more". null: no tool is running, so
 * the model itself is working.
 */
export function runningStatus(running: ToolStart[], multi: boolean): Status | null {
  // Specialists' calls first (newest first), then the orchestrator's calls to them.
  const [lead, ...rest] = [...running].reverse().sort((a, b) => rank(a) - rank(b));
  if (!lead) return null;
  const sameAgent = rest.filter((c) => c.agent === lead.agent);
  const first = toolAction(lead.name);
  const [second] = sameAgent;
  let text = first;
  if (sameAgent.length === 1 && second) text = `${first} and ${lowerFirst(toolAction(second.name))}`;
  else if (sameAgent.length > 1) text = `${first} and ${sameAgent.length} more`;
  const where = cluster(lead);
  const allSameCluster = sameAgent.every((c) => cluster(c) === where);
  return { agent: multi ? lead.agent : null, text, cluster: allSameCluster ? where : null };
}

function rank(call: ToolStart): number {
  return call.name.startsWith("ask_") ? 1 : 0;
}

function lowerFirst(text: string): string {
  return text.charAt(0).toLowerCase() + text.slice(1);
}
