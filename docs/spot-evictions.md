# Spot evictions

`get_spot_eviction_risk` counts the notices that arrive when a cloud takes a spot node back. Kubernetes stores them as events and deletes those after an hour by default, so something has to record them. [collector.yaml](../deploy/spot-evictions/collector.yaml) does that: an OpenTelemetry Collector watches events and publishes one Prometheus series per notice, with the node, its pool and the time.

## Recognised notices

| Reason of the event | Posted by |
| --- | --- |
| `PreemptScheduled` | AKS, through its [node problem detector](https://learn.microsoft.com/azure/aks/node-problem-detector) |
| `SpotInterrupted` | Karpenter on AWS, with interruption handling set up |
| `SpotInterruption` | AWS Node Termination Handler |

Another tool's reason can be added to the condition in the file. It must be posted on the Node object.

## Set it up

1. Set `POOL_LABEL` in the file to the cluster's `poolLabel`, for example `kubernetes.azure.com/agentpool` on AKS.
2. Install it:

   ```bash
   kubectl create namespace hpc-ops-metrics
   kubectl apply -f deploy/spot-evictions/collector.yaml
   ```

3. Make the cluster's Prometheus scrape it:

   ```yaml
   scrape_configs:
     - job_name: spot-evictions
       static_configs:
         - targets: [spot-evictions.hpc-ops-metrics.svc:8889]
   ```

4. Turn it on in the app's values, next to the settings under [GPU utilisation](gpu-utilisation.md):

   ```yaml
   clusters:
     - name: train-uksouth
       backend: kube
       prometheus:
         url: https://prometheus.example.com
         spotEvictions: true
   ```

The recorder has its own service account, which can read events and nodes in the whole cluster and pods in its own namespace. The app's permissions do not change.

## What the figures mean

- **Notices, not proof:** a node that disappears without a notice is not counted. Azure describes its notice as best effort. The tool does not guess from missing nodes, because a scale-down looks the same.
- **History:** starts when the recorder does. `hoursWithData` says how much of the window was recorded, and a "low" risk with few hours behind it means little. Evictions while the recorder is down are missed.
- **Rate:** evictions divided by the nodes that the pool has now. A pool that lost all its nodes is still listed, with a rate of 1.
- **Repeats:** notices for one node within ten minutes count as one eviction.
- **Windows:** up to 168 hours, if Prometheus keeps its data that long.

## What has been tested

- **AKS:** one eviction on 30 December 2026, with Kubernetes 1.36.6 in UK South. Azure was asked to evict a spot node with `az vmss simulate-eviction`. AKS posted `PreemptScheduled` 37 seconds later, and the recorder counted it once, under the right pool. An eviction that Azure starts by itself has not been observed yet. The [results page](results/aks-2026-12-30.md) has the raw output, and [Try it on AKS](aks-trial.md) repeats the test.
- **AWS:** not tested. The two reasons come from the source code of the tools.
- **Google Cloud:** not covered.
