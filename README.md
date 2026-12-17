# hpc-ops-agent

An AI agent that answers operations questions about Kubernetes-based HPC and GPU clusters: node pool health, spot eviction risk, job queues and cost.

> **Status:** early development. Milestone 1, a read-only agent running on a local cluster, targets February 2027. The MCP server and its six read-only tools run against a simulated scenario. The agent service is being built.

## Planned architecture

| Component | Language | Role |
| --- | --- | --- |
| `mcp-server` | Go | MCP server exposing read-only cluster tools, with a live Kubernetes backend and a deterministic fake backend |
| `agent` | Python | Orchestrator with two sub-agents and a provider-agnostic model interface |
| `web` | TypeScript | Chat UI with Entra ID sign-in |
| `deploy` | YAML, shell | Local kind cluster with simulated GPU and spot nodes (KWOK) and Kueue; OpenCost later |

## Development

Prerequisites: Go (version in `mcp-server/go.mod`) and [uv](https://docs.astral.sh/uv/).

```bash
cd mcp-server
go test -race ./...
```

```bash
cd agent
uv sync
uv run pytest
```

The MCP server reads a simulated scenario by default. With `-backend kube` it reads the cluster in the current kubeconfig context instead: nodes are grouped into pools by the `karpenter.sh/nodepool` label (change with `-pool-label`, for example `kubernetes.azure.com/agentpool` on AKS), GPUs are the `nvidia.com/gpu` resource, and the job queue comes from Kueue's `v1beta2` ClusterQueues, LocalQueues, Workloads and ResourceFlavors, with each flavor's free GPUs counted on the Ready nodes that carry its node labels. Cost, GPU utilisation and spot eviction data are not read from a cluster yet, so those tools return an error in kube mode.

### Local cluster

`make up` creates a kind cluster named `hpc-ops` that mirrors the default scenario: two real system nodes, ten simulated GPU nodes (KWOK) in the `gpu-ondemand` and `gpu-spot` pools with `gpu-spot-6` never Ready, Kueue with the `gpu-training` and `gpu-inference` ClusterQueues, and Jobs that Kueue admits or leaves pending as in the scenario. No GPUs are needed: KWOK marks pods on its nodes Running without starting containers. Prerequisites: Docker, [kind](https://kind.sigs.k8s.io/) and kubectl.

```bash
make up    # create the cluster and wait for the admitted jobs to run
make e2e   # run the kube backend tests against it
make down  # delete the cluster
```

Timestamps and Workload name hashes come from the live cluster, so they differ from the scenario's.

To ask the agent about the cluster instead of the embedded scenario, run it with `--backend kube`. The server reads the current kubeconfig context, following `$KUBECONFIG` like kubectl. `--kubeconfig`, `--cluster-name` and `--pool-label` override that, and the run record stores the backend in `settings.backend`.

```bash
cd agent
uv run hpc-ops ask "Why is rl-sweep-1 still pending?" --backend kube
```

Cost, GPU utilisation and spot eviction tools return an error on this backend, so answers that need them say the data is not available.

## Design principles

- Read-only by default; any write action requires explicit human approval.
- Every run is traced end to end with OpenTelemetry and recorded for evaluation.
- Model-agnostic: the same agent runs against more than one model provider.
- Simulated infrastructure is always labelled as simulated.

## License

MIT. See [LICENSE](LICENSE).
