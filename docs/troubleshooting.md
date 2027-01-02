# Troubleshooting

Sign-in problems have their own table in [Sign-in](sign-in.md#troubleshooting).

## First checks

```bash
kubectl -n hpc-ops get pods
kubectl -n hpc-ops describe pod -l app.kubernetes.io/name=hpc-ops-agent
kubectl -n hpc-ops logs deployment/hpc-ops-agent
```

The log shows the messages of the MCP server too.

## Symptoms and causes

| Symptom | Likely cause |
| --- | --- |
| `helm` or the pod gets "denied" or "unauthorized" from `ghcr.io` | The package is still private, or the version does not exist |
| `helm install` stops with a message about `auth`, `database` or `userKeySecret` | The settings would not work together; the message says what is missing |
| Pod log: "cannot read ... openid-configuration" | Wrong `auth.issuer`, or no outbound HTTPS to the identity provider |
| Pod log: "cannot reach PostgreSQL database" | Wrong host, password or CA, or a network rule in between |
| Fleet card is `unknown` | A tool failed. For "forbidden", check the ClusterRoleBinding; without Kueue in the cluster, the queue tool fails |
| GPU utilisation fails with "no DCGM GPU metrics" | Prometheus does not scrape dcgm-exporter, or `prometheus.labels` matches nothing |
| A workload is listed as `unmeasured` with `justStarted` | It is less than five minutes old. Ask again a few minutes later |
| Every workload is listed as `unmeasured` | The metrics name no pods, or different ones; see [GPU utilisation](gpu-utilisation.md) |
| Spot evictions fail with "no spot eviction history" | The recorder is not running, Prometheus does not scrape it, or `prometheus.labels` matches nothing. On a new cluster, wait for the first event and scrape |
| Evictions are listed under the pool `unknown` | The recorder's `POOL_LABEL` is not the cluster's `poolLabel` |
| Cost fails with "no costs for these days" | OpenCost has not stored a whole UTC day yet, or `opencost.cluster` matches nothing |
| Cost fails with "not an allocation API response" | `opencost.url` points at the OpenCost UI (port 9090) instead of the API (port 9003) |
| Cost fails with "HTTP 500" | OpenCost cannot reach its Prometheus; its log has the details |
| Questions end with "no Anthropic credentials" | `model.apiKeySecret` is not set |
| Service has no endpoints | The pod is not ready; `kubectl describe pod` shows the failing probe |
