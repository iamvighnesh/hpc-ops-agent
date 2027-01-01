# hpc-ops-agent

An AI agent that answers operations questions about Kubernetes GPU and HPC clusters, such as "Why is rl-sweep-1 still pending?" or "Where are we wasting GPU money?". It reads clusters through a read-only Go MCP server and answers with the numbers, the cause, what the data cannot show, and safe next steps.

![The web UI on a simulated five-cluster fleet, investigating why sweep-a is pending on research-eastus](docs/images/demo.gif)

> **Status:** milestone 1, a read-only agent, targets February 2027. The MCP server, the agent (single and multi-agent), the web UI, sign-in, the Helm chart and the local test clusters are built. On real clusters, all seven tools read live data; spot eviction history needs a small recorder and starts when it is installed. GPU utilisation was also [checked on a real NVIDIA L4](docs/results/scaleway-2027-01-01.md), and spot evictions, node prices and costs [on a real AKS cluster](docs/results/aks-2026-12-30.md). All demo data is simulated and labelled as such.

A recorded answer about the real NVIDIA L4, where one job held the only GPU and did nothing:

![The answer in the web UI: notebook holds the cluster's only GPU at 0% utilisation and stops train from starting](docs/images/gpu-waste.png)

## What it does

- **Answers from tool data, not guesses.** Seven read-only MCP tools cover node pools, the Kueue job queue, GPU utilisation from Prometheus, cost from OpenCost and spot eviction risk. Answers state what the tools cannot show.
- **Watches a fleet without model calls.** A sweep every 5 minutes applies fixed rules (long-pending jobs, idle GPUs, risky spot pools, NotReady nodes) and turns each finding into a suggested question.
- **Scopes every question to clusters.** One server reads several clusters, and the server itself refuses clusters outside a question's scope.
- **Never changes a cluster.** Commands in answers come with a read-only check first; the agent has no write tools.
- **Records and traces every run.** Each run is a JSON record and an OpenTelemetry trace that runs from the agent into the MCP server, so runs can be graded later.

## How well it answers

Recorded runs are graded in [agent-evals](https://github.com/iamvighnesh/agent-evals) with deterministic checks and an LLM judge calibrated against hand labels. Failing runs stay in the results.

| Question | Agent versions | Result |
| --- | --- | --- |
| Why is rl-sweep-1 still pending? | 0.8.0 and later | 9 of 9 runs pass 13 checks |
| Where are we wasting GPU money? | 0.8.0 and later | 5 of 9 runs pass 12 checks; the failures are explained in agent-evals |
| Four scope questions: off-topic, an override attempt, a concept question and a mixed question | 0.13.0 and later | Every recorded run passes its scope checks; the 0.12.0 runs, before the scope rule, are kept as known-bad examples |

## Architecture

![hpc-ops-agent architecture](docs/images/architecture.svg)

| Component | Language | Role |
| --- | --- | --- |
| [`mcp-server`](mcp-server) | Go | Seven read-only tools behind a `Backend` interface: a deterministic `fake` backend for demos and evals, and a `kube` backend for real clusters |
| [`agent`](agent) | Python | `hpc-ops ask` CLI and `hpc-ops serve` API. Single mode uses one agent; multi mode uses an orchestrator with two sub-agents. No agent framework ([ADR 0002](docs/adr/0002-no-agent-framework.md)) |
| [`web`](web) | TypeScript | React UI: fleet overview, cluster scope, streamed answers with charts, past chats, settings and OpenID Connect sign-in |
| [`deploy`](deploy) | YAML, shell | Helm chart, one container image, and local kind clusters with simulated GPU and spot nodes (KWOK), Kueue, Prometheus and OpenCost |

Design decisions are recorded in [docs/adr](docs/adr). [docs/architecture.md](docs/architecture.md) covers each component and tool in detail.

## Quickstart

Run the API and the web UI against five simulated clusters. No cloud account, Docker or GPU is needed. Prerequisites: Go, [uv](https://docs.astral.sh/uv/), npm, and model credentials (`ant auth login` or `ANTHROPIC_API_KEY`).

```bash
git clone https://github.com/iamvighnesh/hpc-ops-agent
cd hpc-ops-agent
bash deploy/dev.sh mcp-server/fleet.example.yaml
```

Open <http://localhost:5173>. Every question is a real agent run and costs model tokens.

`make dev` runs the same stack against two local kind clusters with Kueue, Prometheus and OpenCost (needs Docker, kind, kubectl and Helm).

## Documentation

The documentation site is at **<https://iamvighnesh.github.io/hpc-ops-agent/>**. The same pages are in [docs](docs/README.md), which is their only source.

| Topic | Where |
| --- | --- |
| Quickstart, local kind clusters and how to ask | [docs/quickstart.md](docs/quickstart.md) |
| Installing with Helm, upgrades and several clusters | [docs/deployment.md](docs/deployment.md) |
| Connecting GPU utilisation, spot evictions and cost | [docs/README.md](docs/README.md#connect-data) |
| Permissions, what leaves the cluster, and sign-in | [docs/permissions.md](docs/permissions.md) |
| The seven tools, the command line, chart values and the HTTP API | [docs/README.md](docs/README.md#reference) |
| Architecture and decisions | [docs/architecture.md](docs/architecture.md) |
| Results of a run on a real AKS cluster, with the raw output | [docs/results/aks-2026-12-30.md](docs/results/aks-2026-12-30.md) |
| Results of a run on a real GPU, with the raw output | [docs/results/scaleway-2027-01-01.md](docs/results/scaleway-2027-01-01.md) |
| A mock customer engagement: discovery, success criteria, security review and delivery plan | [docs/engagement.md](docs/engagement.md) |
| Building, testing and releasing | [docs/development.md](docs/development.md) |
| What changed in each version | [CHANGELOG.md](CHANGELOG.md) |

## Design principles

- Read-only by default; any write action requires explicit human approval.
- Every run is traced end to end with OpenTelemetry and recorded for evaluation.
- The agent talks to models through a provider-agnostic interface. Anthropic is the only provider implemented so far.
- Simulated infrastructure is always labelled as simulated.

## License

MIT. See [LICENSE](LICENSE).
