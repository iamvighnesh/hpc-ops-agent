# hpc-ops-agent

An AI agent that answers operations questions about Kubernetes-based HPC and GPU clusters: node pool health, spot eviction risk, job queues and cost.

> **Status:** early development. Milestone 1, a read-only agent running on a local cluster, targets February 2027. Nothing below works yet.

## Planned architecture

| Component | Language | Role |
| --- | --- | --- |
| `mcp-server` | Go | MCP server exposing read-only cluster tools, with a live Kubernetes backend and a deterministic fake backend |
| `agent` | Python | Orchestrator with two sub-agents and a provider-agnostic model interface |
| `web` | TypeScript | Chat UI with Entra ID sign-in |
| `deploy` | Helm | Local kind cluster with simulated GPU and spot nodes (KWOK), Kueue and OpenCost |

## Design principles

- Read-only by default; any write action requires explicit human approval.
- Every run is traced end to end with OpenTelemetry and recorded for evaluation.
- Model-agnostic: the same agent runs against more than one model provider.
- Simulated infrastructure is always labelled as simulated.

## License

MIT. See [LICENSE](LICENSE).
