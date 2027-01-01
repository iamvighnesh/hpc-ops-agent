# Overview

hpc-ops-agent answers operations questions about Kubernetes clusters that run GPU and HPC workloads, such as "Why is rl-sweep-1 still pending?" or "Where are we wasting GPU money?". It reads the clusters through seven read-only tools and answers with the numbers, the cause, what the data cannot show, and safe next steps. HPCOps is the name of its web UI.

![The web UI on a simulated five-cluster fleet](images/fleet.png)

## What it does

- **Answers from tool data.** The tools cover node pools, the Kueue job queue, GPU utilisation from Prometheus, cost from OpenCost and spot eviction risk. An answer says when the tools cannot show something.
- **Watches a fleet without model calls.** A [sweep](fleet-sweep.md) every five minutes applies fixed rules and turns each finding into a suggested question.
- **Scopes questions to clusters.** One server reads [several clusters](several-clusters.md) and refuses any cluster outside a question's scope.
- **Never changes a cluster.** There is no tool that writes. Commands in an answer are for a person to run, and the agent is told to put a read-only check before any command that changes something.
- **Records every run.** Each question leaves a [JSON record](reference/run-record.md) and, when tracing is set up, one [OpenTelemetry trace](tracing.md).

## What it reads

| Question | Source | Needed in the cluster |
| --- | --- | --- |
| Which nodes are ready, and how many GPUs are free? | Kubernetes API | Nothing extra |
| Why is a job pending? | [Kueue](https://kueue.sigs.k8s.io/) | Kueue |
| Which jobs hold GPUs without using them? | [GPU utilisation](gpu-utilisation.md) | dcgm-exporter and Prometheus |
| What does each namespace cost? | [Cost](cost.md) | OpenCost |
| Which spot pools lose nodes? | [Spot evictions](spot-evictions.md) | Prometheus and a small recorder |

A source that is not set up makes only its own tool unavailable. The other tools keep working, and `list_clusters` names the gap.

## Where to go next

- [Quickstart](quickstart.md): five simulated clusters on a laptop, with no Docker and no GPU.
- [Install with Helm](deployment.md): the published image and chart on a real cluster.
- [Architecture](architecture.md): the parts and how they fit together.

## Status

Milestone 1, a read-only agent, targets February 2027. The MCP server, the agent, the web UI, sign-in, the Helm chart and the local test clusters are built. All seven tools can read live data. Node prices, costs and one spot eviction were checked on [a real AKS cluster](results/aks-2026-12-30.md), and GPU utilisation on [a real NVIDIA L4](results/scaleway-2027-01-01.md).

All demo data is simulated and labelled as such.
