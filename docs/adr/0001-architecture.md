# 1. System architecture for milestone 1

Date: 2026-12-14

## Status

Accepted

## Context

hpc-ops-agent answers operations questions about Kubernetes-based HPC and GPU clusters: node pool health, spot eviction risk, job queues and cost. Milestone 1 must:

- run end to end on a laptop, with no cloud account and no GPUs;
- keep all cluster access read-only;
- produce repeatable runs, so a later evaluation harness (`agent-evals`) can score the agent and compare models;
- stay independent of any single model provider.

## Decision

The system is split into three services along clear protocol boundaries, as shown in [the architecture overview](../architecture.md).

1. **MCP server in Go.** All cluster access goes through a Model Context Protocol server. Tools are read-only and sit behind a `Backend` interface with two implementations: `kube` (live Kubernetes API) and `fake` (fixed responses from scenario YAML files).
2. **Agent service in Python.** An orchestrator delegates to two sub-agents, each limited to its own tools. Model calls go through a small provider-agnostic interface.
3. **Web UI in TypeScript.** A thin chat client that signs in with Entra ID and streams answers over server-sent events.
4. **Local runtime.** The whole stack runs on a kind cluster. KWOK simulates GPU and spot nodes, Kueue provides job queues, and OpenCost provides cost data.
5. **Observability.** Every service emits OpenTelemetry traces, and each agent run is also written as a JSON Lines record.

## Options considered

| Option                                                    | Why not chosen                                                                                               |
| --------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| Single Python service calling the Kubernetes API directly | Simpler, but couples tools to the agent; MCP lets any MCP client reuse the tools and gives a clean test seam |
| Tools in Python as well                                   | One language fewer, but Go matches the Kubernetes ecosystem (client-go) and the official MCP Go SDK          |
| Managed cloud runtime (Azure Container Apps or AKS)       | Adds cost and setup for every reviewer; the `kube` backend can still target AKS later without code changes   |
| Real GPU nodes                                            | Unavailable at reasonable cost and not needed, since models are called through APIs                          |

## Consequences

- Positive: anyone can run the full system with one command; the fake backend makes eval runs deterministic; the MCP boundary can be tested on its own.
- Negative: three languages mean three toolchains in CI. KWOK nodes run no real workloads, so GPU and spot behaviour is simulated and must be labelled as simulated in all documentation.
- Follow-up: ADR 0002 records the choice of a hand-written agent loop over an agent framework.
