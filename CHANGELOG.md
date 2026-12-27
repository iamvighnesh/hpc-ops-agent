# Changelog

Each version covers the app, the container image and the Helm chart, which share one number. The [release workflow](.github/workflows/release.yml) publishes a version's section as its GitHub release notes. Versions before 0.14.0 were not released.

## 0.17.0 (2026-12-27)

Spot evictions now come from real clusters, so every tool can work on real data.

### Added

- `get_spot_eviction_risk` works on real clusters. An OpenTelemetry Collector records eviction notices from Kubernetes events in Prometheus, and the MCP server reads them from there. It recognises notices from AKS, Karpenter on AWS and AWS Node Termination Handler. (#74)
- The tool's output has a new optional field, `hoursWithData`, which says how much of the requested window was recorded. (#74)
- The documentation has a mock customer engagement brief. (#76)

### Changed

- `get_spot_eviction_risk` also lists pools that lost all their nodes. (#74)
- Traces from the MCP server follow the current OpenTelemetry conventions for MCP. `rpc.status_code` replaces `rpc.response.status_code`, a tool error sets `error.type` to `_OTHER` instead of `tool_error`, and a caller's mistake no longer marks a span as failed. (#77)
- The README is a short overview with a demo. The reference sections moved to `docs/development.md`. (#75)

### Fixed

- On the local kind cluster, no job is placed on the simulated node that never becomes ready, which could make `make up` time out. (#74)

### Upgrading from 0.16.0

- Eviction history is off until a cluster sets `prometheus.spotEvictions: true` and runs the recorder. The [deployment guide](https://github.com/iamvighnesh/hpc-ops-agent/blob/v0.17.0/docs/deployment.md#spot-evictions) has the steps.
- Dashboards and alerts that use the renamed trace attributes need an update.

### Known limits

- Eviction history starts when the recorder is installed, and an eviction without a notice is missed.
- It has not yet been checked against a real eviction on AKS or AWS. Google Cloud is not covered.

## 0.16.0 (2026-12-24)

Costs now come from real clusters, through OpenCost.

### Added

- `get_cost_summary` works on real clusters that have an `opencost` setting. The chart accepts the address for each cluster and an optional `opencostTokenSecret`. (#73)
- The tool's output has a new optional field, `note`, which says that the figures are OpenCost estimates and not the cloud bill. (#73)

### Changed

- `make up` installs OpenCost on the local kind cluster, with made-up prices and seven days of generated history. (#73)

### Upgrading from 0.15.0

- The chart does not install OpenCost. Without the `opencost` setting, the cost tool stays unavailable for that cluster.

### Known limits

- Prices come from OpenCost's own settings, so discounts and reservations may be missing.
- OpenCost does not name a currency, and US dollars are assumed.

## 0.15.0 (2026-12-24)

GPU utilisation now comes from real clusters, through Prometheus.

### Added

- `get_gpu_utilization` works on real clusters that have a `prometheus` setting. It reads NVIDIA dcgm-exporter metrics, with the metric names from before and after dcgm-exporter 4.9. (#71)
- GPUs that are held but have no metrics are listed as `unmeasured` and left out of the totals. (#71)

### Changed

- `make up` installs Prometheus and simulated GPU metrics on the local kind cluster, and now needs Helm. (#71)

### Upgrading from 0.14.0

- Without the `prometheus` setting, the utilisation tool stays unavailable for that cluster.

### Known limits

- Managed Prometheus on Azure, Google Cloud and AWS needs a proxy that signs in.
- GPUs split with MIG are listed as `unmeasured`.

## 0.14.0 (2026-12-23)

The first published release: a read-only AI agent that answers questions about Kubernetes HPC and GPU clusters.

### Added

- One container image, for amd64 and arm64, holds the API, the web UI and the MCP server. It runs as a non-root user and works with a read-only root file system. (#69, #70)
- A Helm chart installs it. The pod's service account can only list nodes, pods and Kueue objects. (#69)
- With sign-in off, the app listens only inside its pod. A Service and an Ingress need OpenID Connect sign-in. (#69)

### Known limits

- On real clusters, the agent reads nodes, pods and Kueue queues. Costs, GPU utilisation and spot evictions work only on simulated clusters.
- The image and the chart are not signed.
