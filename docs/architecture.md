# Architecture

hpc-ops-agent has three parts: a web UI, a Python agent and a Go MCP server that reads the clusters. The diagram shows multi mode. In single mode, one agent with all seven tools replaces the orchestrator and the sub-agents.

![hpc-ops-agent architecture](images/architecture.svg)

Solid grey arrows are request paths. Dashed blue lines are telemetry. The dashed arrow to Model APIs marks calls that leave the machine.

## Components

| Component | Language | Role |
| --- | --- | --- |
| Web UI | TypeScript | Fleet overview, streamed answers over SSE, past chats and settings, with optional OpenID Connect sign-in |
| Agent | Python | `hpc-ops ask` CLI and `hpc-ops serve` HTTP API. Single mode: one agent with all MCP tools. Multi mode (`--mode multi`): an orchestrator that delegates to two sub-agents, cluster health, and workload and cost. Tool calls of one model turn run concurrently |
| MCP server | Go | Seven read-only tools behind a `Backend` interface, with a `fake` backend and a `kube` backend. One server reads several named clusters (`-clusters`), and every tool but `list_clusters` takes a `cluster` argument |
| Image and Helm chart | Dockerfile, YAML | One image with the API, the web UI and the MCP server, and a chart that runs it with read-only access to its cluster ([Install with Helm](deployment.md)) |
| Scenario YAML | YAML | Data for the `fake` backend that makes eval runs and demos repeatable |
| Local kind cluster | YAML, shell | `make up`: kind, simulated GPU and spot nodes (KWOK), Kueue queues and ResourceFlavors, Prometheus with fake GPU metrics and made-up spot evictions, and OpenCost with made-up prices and history |
| Spot eviction recorder | YAML | An OpenTelemetry Collector that keeps eviction notices from Kubernetes events in Prometheus ([Spot evictions](spot-evictions.md)) |
| Telemetry | Go and Python SDKs | OpenTelemetry traces over OTLP/HTTP to Grafana LGTM (Tempo), plus a JSON Lines run record per agent run |

## MCP tools by backend

| Tool | `fake` | `kube` |
| --- | --- | --- |
| `list_clusters` | Yes | Yes |
| `get_cluster_summary` | Yes | Yes |
| `get_nodepool_status` | Yes | Yes |
| `get_job_queue` | Yes | Yes, from Kueue ClusterQueues, Workloads and ResourceFlavors |
| `get_spot_eviction_risk` | Yes | Yes, from Kubernetes events recorded in Prometheus, for clusters with `prometheus.spotEvictions` |
| `get_cost_summary` | Yes | Yes, from OpenCost, for clusters with an `opencost` setting |
| `get_gpu_utilization` | Yes | Yes, from dcgm-exporter metrics in Prometheus, for clusters with a `prometheus` setting |

## Telemetry

The agent emits OpenTelemetry GenAI spans: `invoke_agent` for each run, `chat` for each model call and `execute_tool` for each tool call. The MCP client injects W3C trace context into the request's `params._meta`, and the MCP server starts one SERVER span per request as a child of that context, so one question produces one trace across both processes. The Anthropic SDK's own client spans are kept, but trace-context propagation to the model API is turned off. Traces are exported only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set.

Every run is also appended to `agent/runs/runs.jsonl` with the question, settings, messages, token usage, agent version, git commit and prompt hash. The agent-evals repository grades these records offline.

## Decisions

| Record | Decision |
| --- | --- |
| [ADR 0001](adr/0001-architecture.md) | Three services along protocol boundaries |
| [ADR 0002](adr/0002-no-agent-framework.md) | No agent framework |
| [ADR 0003](adr/0003-multi-cluster-and-sweep.md) | One server for several clusters, and a sweep with fixed rules |
| [ADR 0004](adr/0004-run-storage.md) | Run records in PostgreSQL, hosted anywhere |
