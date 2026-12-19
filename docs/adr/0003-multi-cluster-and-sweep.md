# 3. Multi-cluster tools and a rules-based attention sweep

Date: 2026-12-19

## Status

Accepted

## Context

The web UI mocks (frozen at v11) open on a fleet view: one card per cluster with health, pending jobs and GPUs in use, a cluster picker that scopes each question to one or more clusters, and a "Needs attention" list found by a read-only sweep. The current system cannot serve that view:

- The MCP server reads exactly one cluster, chosen by start-up flags (`-backend`, `-scenario`, `-kubeconfig`, `-cluster-name`).
- No tool output names the cluster a fact came from, so an answer about several clusters could not attribute its numbers.
- Nothing runs without a question, so there is no source for the fleet cards or the attention list.

Two constraints shape the choice:

- `agent-evals` grades answers against tool output, so the tool set must stay small and stable as clusters are added.
- The project is read-only by design. Anything that runs on a schedule must stay read-only and should not spend model tokens unless a person asks.

## Decision

### Clusters

1. One MCP server process holds a registry of named clusters, each with its own `Backend`. The registry comes from a YAML file passed with `-clusters`:

   ```yaml
   clusters:
     - name: aks-uksouth-train
       backend: kube
       kubeconfigContext: aks-uksouth-train
       poolLabel: kubernetes.azure.com/agentpool
     - name: scenario-default
       backend: fake
       scenario: default
   ```

   The existing single-cluster flags stay as a shorthand for a registry with one entry, so local runs and CI keep working.

2. Every tool gains a required `cluster` string argument. An unknown name returns a tool error that lists the known names.

3. A seventh tool, `list_clusters`, returns each cluster's name, backend, provider and region when known, and whether it is simulated.

4. Every tool output carries a top-level `cluster` field, so the agent and `agent-evals` can attribute each fact.

5. The server takes an optional `-allow-clusters` list. The agent starts its per-run server with the clusters the question is scoped to, so the scope is enforced by the server, not only by the prompt.

6. `POST /api/ask` gains `clusters` (a list of names, default all). The system prompt names the clusters in scope and asks the agent to name the cluster for each fact. The agent already runs the tool calls of one turn concurrently, so a question across five clusters does not take five times as long.

### Attention sweep

7. `hpc-ops serve` runs a sweep every 5 minutes (configurable) in its own asyncio task, plus once at start-up. The sweep keeps one long-lived MCP server with every cluster and calls the read-only tools directly. It makes no model calls.

8. Fixed rules in a `sweep.py` module turn tool output into attention items, each with a severity, a cluster, a title, a detail line and a suggested question:

   | Rule | Severity | Source |
   | --- | --- | --- |
   | A pending workload has waited 2 hours or more | High | `get_job_queue` |
   | An admitted workload averages under 30% GPU utilisation | Medium | `get_gpu_utilization` |
   | A spot pool's eviction band is high | Medium | `get_spot_eviction_risk` |
   | A node pool has NotReady nodes | Medium | `get_nodepool_status` |

9. The latest snapshot is held in memory and served by `GET /api/fleet`: per-cluster cards (health, pending count, GPUs in use and total), the attention items, and the snapshot's `asOf` time. A tool that fails for a cluster marks that card as unknown instead of failing the whole snapshot.

10. "Investigate" in the UI sends the item's suggested question to `POST /api/ask` scoped to the item's cluster. Model cost happens only when a person asks.

## Options considered

### How a question reaches several clusters

| Option | Why not chosen |
| --- | --- |
| One MCP server per cluster, tool names prefixed with the cluster | Six tools per cluster: 30 tools at five clusters, which grows prompts, makes tool choice harder for the model and changes the tool set that eval cases depend on |
| One server per cluster, results merged by the agent | Keeps tool shapes, but hides the fan-out from the model and the run record, and puts merge logic for six tool shapes in the agent |

### How the sweep finds attention items

| Option | Why not chosen |
| --- | --- |
| Rules only, with no way to investigate | Finds items cheaply but leaves the person to write the follow-up question |
| A scheduled agent run per cluster | Richer findings, but spends tokens every 5 minutes whether anyone looks, and needs its own eval cases before its output can be trusted |

## Consequences

- Positive: the tool set grows by one tool, not by six per cluster; each fact names its cluster; the sweep is free to run, deterministic and testable with the fake backend; scope is enforced by the server.
- Negative: the `cluster` argument changes every tool's contract, so the agent version moves to 0.9.0 and existing eval cases stay pinned to earlier versions until new runs are recorded. The rules can only find what they encode, and the thresholds are guesses until real clusters show otherwise.
- Work this creates: more embedded scenarios so the fake backend can simulate a five-cluster fleet; a sweep span in traces; a Settings view of the cluster registry, read-only at first.
- Security: one server process holds credentials for every cluster. The server stays read-only, and the API keeps listening on localhost until Entra ID sign-in is added.
- Revisit when: a fleet grows past about 20 clusters (one process and one 5-minute sweep may no longer be enough), or a rule's false-positive rate in practice makes the attention list noisy.

## Delivery

1. Go server: cluster registry, `-clusters` and `-allow-clusters`, `cluster` argument and output field, `list_clusters`, more scenarios.
2. Agent and API: `clusters` in requests, server scope, prompt changes, version 0.9.0.
3. Sweep: `sweep.py` rules, scheduler in `hpc-ops serve`, `GET /api/fleet`.
4. React UI against these endpoints.
