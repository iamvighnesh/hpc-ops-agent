# GPU utilisation

`get_gpu_utilization` reads NVIDIA [dcgm-exporter](https://github.com/NVIDIA/dcgm-exporter) metrics from any server that speaks the Prometheus HTTP API.

## Set it up

The setting belongs to one cluster, so each cluster can have its own server:

```yaml
prometheusTokenSecret: hpc-ops-prometheus
clusters:
  - name: train-uksouth
    backend: kube
    prometheus:
      url: https://prometheus.example.com
      tokenFile: /etc/hpc-ops/prometheus-tokens/train-uksouth
      labels:
        cluster: train-uksouth
```

| Setting | Meaning |
| --- | --- |
| `url` | Base URL without `/api/v1`, for example `http://prometheus.monitoring.svc:9090` |
| `tokenFile` | Optional file with a bearer token, read again for every query. Needs an `https` URL. The chart mounts the Secret named in `prometheusTokenSecret` |
| `spotEvictions` | Optional. `true` once the [spot eviction recorder](spot-evictions.md) runs and this server scrapes it |
| `labels` | Optional labels added to every query, for a server that holds several clusters' metrics |

Azure, Google and AWS managed Prometheus expect short-lived cloud credentials. A static token does not work with them for long, so they need a proxy that signs in and adds the credentials, with `url` pointing at the proxy.

## How the numbers come about

- **Which workloads:** every pod that holds GPUs now, from the Kubernetes API. Pods are grouped under the same job names that the job queue tool uses.
- **Utilisation:** the average over the last hour, or since the pod started. DCGM counts a GPU as busy while any kernel runs on it, so a high figure does not prove that the GPU is well used, but a low one does show waste.
- **Memory:** used as a share of used plus free.
- **Metric names:** dcgm-exporter 4.9 renamed its default metrics (`DCGM_FI_DEV_GPU_UTIL` became `DCGM_FI_DEV_GPU_UTIL_RATIO`, for example). Both sets work, also side by side during an upgrade.
- **Pod labels:** `exported_namespace` and `exported_pod`, or `namespace` and `pod` when the scrape config sets `honor_labels`. The exporter must have its Kubernetes pod mapping on.
- **No metrics:** GPUs that are held but have no metrics are listed as `unmeasured` and left out of the totals. They are never reported as idle.

## Not covered

GPUs split with MIG, which report no utilisation through these metrics and show up as `unmeasured`, and GPUs that several pods share. A job that has just started can look underutilised while it loads its data, or because the exporter's first reading is still 0.

## Checked on a real GPU

On one NVIDIA L4, the tool showed 0% for an idle job, as `nvidia-smi` did, and 92.31% for a job that `nvidia-smi` showed at 100%. The difference is the job's first minute, when the exporter can still show the previous job's figure. A reading for a job that has just started can therefore be wrong. The [results page](results/scaleway-2027-01-01.md) has the raw output.
