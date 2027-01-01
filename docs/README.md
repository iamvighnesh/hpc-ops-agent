# Documentation

These pages are the source of the [documentation site](https://iamvighnesh.github.io/hpc-ops-agent/), which adds search and navigation. They also work here on GitHub.

## Get started

- [Overview](overview.md)
- [Quickstart](quickstart.md)
- [Local clusters with kind](local-clusters.md)
- [Asking questions](asking-questions.md)

## Install

- [Install with Helm](deployment.md)
- [Several clusters](several-clusters.md)
- [Upgrade and remove](upgrade-and-remove.md)
- [Try it on AKS](aks-trial.md)
- [Try it on a GPU](scaleway-trial.md)

## Connect data

- [GPU utilisation](gpu-utilisation.md)
- [Spot evictions](spot-evictions.md)
- [Cost](cost.md)

## Secure

- [Permissions and data](permissions.md)
- [Sign-in](sign-in.md)
- [Microsoft Entra ID](entra-id.md)

## Operate

- [Run records in PostgreSQL](postgres-hosting.md)
- [Fleet sweep](fleet-sweep.md)
- [Tracing](tracing.md)
- [Troubleshooting](troubleshooting.md)

## Reference

- Tools: [list_clusters](reference/tools/list-clusters.md), [get_cluster_summary](reference/tools/get-cluster-summary.md), [get_nodepool_status](reference/tools/get-nodepool-status.md), [get_job_queue](reference/tools/get-job-queue.md), [get_gpu_utilization](reference/tools/get-gpu-utilization.md), [get_cost_summary](reference/tools/get-cost-summary.md), [get_spot_eviction_risk](reference/tools/get-spot-eviction-risk.md)
- [Command line](reference/command-line.md)
- [HTTP API](reference/http-api.md)
- [Run record](reference/run-record.md)
- [Chart values](reference/chart-values.md)
- [Clusters file](reference/clusters-file.md)
- [Environment variables](reference/environment-variables.md)

## How it works

- [Architecture](architecture.md)
- [Single and multi-agent](agent-modes.md)
- [Decision records](adr)

## Results and project

- [Evals](evals.md)
- [A run on a real AKS cluster](results/aks-2026-12-30.md)
- [A run on a real GPU](results/scaleway-2027-01-01.md)
- [A mock customer engagement](engagement.md)
- [Development](development.md)
- [Releases](releasing.md)
- [Changelog](../CHANGELOG.md)
