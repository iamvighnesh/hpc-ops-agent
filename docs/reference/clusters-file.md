# Clusters file

The clusters file lists the clusters that one MCP server serves. `hpc-ops ask` and `hpc-ops serve` take it with `--clusters`, the MCP server with `-clusters`, and the Helm chart builds it from `clusters` in its values. [clusters.example.yaml](../../mcp-server/clusters.example.yaml) is a commented template.

```yaml
clusters:
  - name: scenario-default
    backend: fake
    scenario: default
  - name: train-uksouth
    backend: kube
    provider: azure
    region: uksouth
    kubeconfigContext: train-uksouth
    poolLabel: kubernetes.azure.com/agentpool
    prometheus:
      url: https://prometheus.example.com
      tokenFile: /etc/hpc-ops/prometheus-tokens/train-uksouth
      spotEvictions: true
      labels:
        cluster: train-uksouth
    opencost:
      url: http://opencost.opencost.svc:9003
```

An unknown field, a repeated name or a setting that belongs to the other backend stops the server with a message.

## Every cluster

| Field | Required | Meaning |
| --- | --- | --- |
| `name` | Yes | Lowercase letters, digits and hyphens, at most 63 characters. Answers and the web UI show it |
| `backend` | Yes | `kube` reads a real cluster, `fake` serves a simulated scenario |
| `provider` | No | A label such as `azure`. It changes nothing in what is read |
| `region` | No | A label such as `uksouth` |

## `fake` clusters

| Field | Required | Meaning |
| --- | --- | --- |
| `scenario` | Yes | `default`, `backlog`, `spot-storm`, `inference` or `quiet` |

| Scenario | What it shows |
| --- | --- |
| `default` | On-demand and spot pools, a blocked queue, an idle workload and a node that is not ready |
| `backlog` | A full on-demand research cluster with a strict queue and a long backlog |
| `spot-storm` | A spot batch cluster with four evictions in a day and two nodes that are not ready |
| `inference` | An on-demand inference cluster with two underused deployments |
| `quiet` | A small development cluster with no findings |

## `kube` clusters

| Field | Required | Meaning |
| --- | --- | --- |
| `kubeconfig` | No | Path of a kubeconfig. Without it, the server looks where kubectl does, and inside a pod it uses the pod's service account |
| `kubeconfigContext` | No | Context in that file. The current context by default |
| `poolLabel` | No | Node label that names a node's pool. `karpenter.sh/nodepool` by default |
| `prometheus` | No | Source of GPU utilisation and spot evictions |
| `opencost` | No | Source of costs |

### `prometheus`

| Field | Required | Meaning |
| --- | --- | --- |
| `url` | Yes | Base URL without `/api/v1` |
| `tokenFile` | No | File with a bearer token, read again for every query. Needs an `https` URL |
| `labels` | No | Labels added to every query, for a server that holds several clusters' metrics |
| `spotEvictions` | No | `true` once the [spot eviction recorder](../spot-evictions.md) runs and this server scrapes it |

### `opencost`

| Field | Required | Meaning |
| --- | --- | --- |
| `url` | Yes | Base URL of the OpenCost API, port 9003 by default |
| `tokenFile` | No | File with a bearer token. Needs an `https` URL |
| `cluster` | No | OpenCost cluster ID, when one OpenCost covers several clusters |
