# hpc-ops-agent

An AI agent that answers operations questions about Kubernetes-based HPC and GPU clusters: node pool health, spot eviction risk, job queues and cost.

> **Status:** early development. Milestone 1, a read-only agent running on a local cluster, targets February 2027. The MCP server and its six read-only tools run against a simulated scenario. The agent service is being built.

## Planned architecture

| Component | Language | Role |
| --- | --- | --- |
| `mcp-server` | Go | MCP server exposing read-only cluster tools, with a live Kubernetes backend and a deterministic fake backend |
| `agent` | Python | Orchestrator with two sub-agents and a provider-agnostic model interface |
| `web` | TypeScript | Chat UI with Entra ID sign-in |
| `deploy` | Helm | Local kind cluster with simulated GPU and spot nodes (KWOK), Kueue and OpenCost |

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

The MCP server reads a simulated scenario by default. With `-backend kube` it reads the cluster in the current kubeconfig context instead: nodes are grouped into pools by the `karpenter.sh/nodepool` label (change with `-pool-label`, for example `kubernetes.azure.com/agentpool` on AKS), GPUs are the `nvidia.com/gpu` resource, and the job queue comes from Kueue's `v1beta2` ClusterQueues, LocalQueues and Workloads. Cost, GPU utilisation and spot eviction data are not read from a cluster yet, so those tools return an error in kube mode.

## Design principles

- Read-only by default; any write action requires explicit human approval.
- Every run is traced end to end with OpenTelemetry and recorded for evaluation.
- Model-agnostic: the same agent runs against more than one model provider.
- Simulated infrastructure is always labelled as simulated.

## License

MIT. See [LICENSE](LICENSE).
