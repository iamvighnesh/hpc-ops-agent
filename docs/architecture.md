# Architecture (planned)

Status: planned design for milestone 1. Components are built incrementally; see the README for current status.

![hpc-ops-agent architecture (planned)](images/architecture.svg)

Solid grey arrows are request paths. Dashed blue lines are telemetry. The dashed arrow to Model APIs marks calls that leave the cluster.

## Components

| Component | Language | Role |
| --- | --- | --- |
| Web UI | TypeScript | Chat interface with Entra ID sign-in; streams answers over SSE |
| Agent service | Python | Orchestrator that plans and delegates to two sub-agents: cluster health, and workload and cost |
| MCP server | Go | Five read-only tools behind a `Backend` interface, with a live `kube` backend and a deterministic `fake` backend |
| Local kind cluster | Helm | Kubernetes API with simulated GPU and spot nodes (KWOK), Kueue job queues, and OpenCost |
| Scenario YAML | YAML | Fixed tool responses that make eval runs and demos repeatable |
| Telemetry | Go and Python SDKs | OpenTelemetry traces to Jaeger, plus a JSON Lines run record per agent run |
