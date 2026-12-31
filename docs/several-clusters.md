# Several clusters

One installation can answer for several clusters. Each tool call reads one cluster, named by its `cluster` argument, and names that cluster in its output ([ADR 0003](adr/0003-multi-cluster-and-sweep.md)).

## With the Helm chart

The pod reads its own cluster by default. Other clusters need a kubeconfig each, in one Secret:

```bash
kubectl -n hpc-ops create secret generic hpc-ops-kubeconfigs --from-file=research=./research.kubeconfig
```

```yaml
kubeconfigSecret: hpc-ops-kubeconfigs
clusters:
  - name: train-uksouth
    backend: kube
  - name: research-eastus
    backend: kube
    kubeconfig: /etc/hpc-ops/kubeconfigs/research
```

Those kubeconfigs should hold a service account token with the same `list` permissions. Ones that call a login plugin, such as `kubelogin` or `aws`, do not work, because the image does not contain those tools.

## With a clusters file

Outside the chart, the clusters go in a file, and `--clusters` passes it to the agent. It replaces `--backend`, `--scenario` and the kube flags. [Clusters file](reference/clusters-file.md) lists the fields.

```bash
cd agent
uv run hpc-ops serve --clusters ../mcp-server/fleet.example.yaml
```

| File | What it serves |
| --- | --- |
| [fleet.example.yaml](../mcp-server/fleet.example.yaml) | Five simulated clusters. Between them they show every health state. No credentials needed |
| [fleet.kind.yaml](../mcp-server/fleet.kind.yaml) | The two [local kind clusters](local-clusters.md) |
| [clusters.example.yaml](../mcp-server/clusters.example.yaml) | A commented template |

## Limiting a question to some clusters

`--cluster NAME`, repeatable, scopes one question. The agent starts its MCP server with `-allow-clusters`, so the server enforces the scope, and a cluster outside it needs no credentials. The run record stores the scope in `settings.clusters`, where `null` means every cluster.

```bash
uv run hpc-ops ask "Where are we wasting GPU money?" \
  --clusters ../mcp-server/clusters.example.yaml --cluster scenario-default
```

## One cluster without a file

`--backend kube` reads the cluster of the current kubeconfig context, like kubectl. `--kubeconfig`, `--cluster-name` and `--pool-label` override what it finds. A simulated cluster is named after its scenario, such as `scenario-default`.
