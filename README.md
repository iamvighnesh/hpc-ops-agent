# hpc-ops-agent

An AI agent that answers operations questions about Kubernetes-based HPC and GPU clusters: node pool health, spot eviction risk, job queues and cost.

> **Status:** early development. Milestone 1, a read-only agent running on a local cluster, targets February 2027. The MCP server and its seven read-only tools run against simulated scenarios or a kind cluster, and one server can read several clusters. The agent, its web UI and the MCP server ship as one container image with a Helm chart.

## Planned architecture

| Component | Language | Role |
| --- | --- | --- |
| `mcp-server` | Go | MCP server exposing read-only cluster tools, with a live Kubernetes backend and a deterministic fake backend |
| `agent` | Python | Orchestrator with two sub-agents and a provider-agnostic model interface |
| `web` | TypeScript | React UI: fleet overview, cluster scope, streamed answers, past chats, settings and OpenID Connect sign-in |
| `deploy` | YAML, shell | Helm chart for the app, and a local kind cluster with simulated GPU and spot nodes (KWOK), Kueue, Prometheus and OpenCost |

## Development

Prerequisites: Go (version in `mcp-server/go.mod`) and [uv](https://docs.astral.sh/uv/).

```bash
cd mcp-server
go test -race ./...
```

```bash
cd agent
uv sync
uv run pytest
```

The MCP server reads a simulated scenario by default. With `-backend kube` it reads the cluster in the current kubeconfig context instead: nodes are grouped into pools by the `karpenter.sh/nodepool` label (change with `-pool-label`, for example `kubernetes.azure.com/agentpool` on AKS), GPUs are the `nvidia.com/gpu` resource, and the job queue comes from Kueue's `v1beta2` ClusterQueues, LocalQueues, Workloads and ResourceFlavors, with each flavor's free GPUs counted on the Ready nodes that carry its node labels. GPU utilisation needs Prometheus, spot evictions need Prometheus and a small recorder, and cost needs OpenCost, all set per cluster in a clusters file ([docs/deployment.md](docs/deployment.md#gpu-utilisation)). A tool without its data returns an error, and `list_clusters` names it in the cluster's `unavailableTools`.

### Several clusters

One server can read several clusters ([ADR 0003](docs/adr/0003-multi-cluster-and-sweep.md)). Every tool except `list_clusters` takes a required `cluster` argument and names the cluster in its output. The single-cluster flags above describe one cluster: a fake one is named after its scenario, such as `scenario-default`, and a kube one after `-cluster-name` or the kubeconfig context. For more, list them in a file and pass `-clusters`; [clusters.example.yaml](mcp-server/clusters.example.yaml) shows the fields. `-allow-clusters a,b` serves only the named clusters and builds backends for those alone, so a question's scope is enforced by the server and a cluster outside it needs no credentials.

```bash
cd mcp-server
go build -o bin/hpc-ops-mcp ./cmd/server
./bin/hpc-ops-mcp -clusters clusters.example.yaml -allow-clusters scenario-default
```

The agent passes a clusters file to its server with `--clusters FILE`, which replaces `--backend`, `--scenario` and the kube flags. `--cluster NAME`, repeatable, scopes one question: the agent starts its server with `-allow-clusters`, and the run record stores the scope in `settings.clusters` (`null` means every cluster). The example file includes the `kind-hpc-ops` cluster from `make up`, so serving the whole file needs that cluster; a question scoped to `scenario-default` does not.

```bash
cd agent
uv run hpc-ops ask "Where are we wasting GPU money?" \
  --clusters ../mcp-server/clusters.example.yaml --cluster scenario-default
```

A simulated five-cluster fleet needs no credentials: [fleet.example.yaml](mcp-server/fleet.example.yaml) serves the embedded scenarios `default`, `backlog`, `spot-storm`, `inference` and `quiet` under cluster names with Azure regions. Each scenario exercises different sweep rules, so the fleet shows every health state.

### HTTP API

`hpc-ops serve` takes the same server, backend, model and record flags as `ask` and serves the API the [web UI](web/README.md) uses, on `127.0.0.1:8000` by default.

| Method and path | What it does |
| --- | --- |
| `GET /api/health` | Reports that the API is up, and its version; always open |
| `GET /api/auth/config` | Tells the web UI whether sign-in is on, and if so the IdP's issuer and name, the web app's client id and the scopes to ask for; always open |
| `GET /api/settings` | Reports the run settings, whether runs are recorded, the sweep interval, sign-in, the agent commit and the SHA-256 of the single-agent and multi-agent prompts |
| `GET /api/fleet` | Returns the latest read-only sweep: a card per cluster (health, pending workloads, GPUs) and the attention items |
| `GET /api/clusters` | Lists the clusters the server serves, as `list_clusters` reports them; 503 if the server cannot start |
| `POST /api/ask` | Takes `{"question", "mode", "clusters"}` and streams `run`, `tool`, `answer` or `error` as server-sent events |
| `GET /api/runs` | Lists recorded runs from the run file, newest first, 50 a page; `q` filters on question and cluster names, `before` takes the `next` run id of the last page |
| `GET /api/runs/{runId}` | Returns one recorded run: the answer, usage, settings, provenance, and each tool call with its output |

Sign-in turns on by itself when its settings are in the environment (`--auth auto`, the default) and is off otherwise. With it off, `serve` refuses to listen anywhere but this machine. With it on, the API requires an access token from an OpenID Connect identity provider on every endpoint except health and auth config: 401 without a valid one, 403 without the required scope. Any IdP that issues JWT access tokens works, such as Microsoft Entra ID, Okta, Auth0 or Keycloak; the issuer, client id and audience come from `HPC_OPS_OIDC_*` variables. [docs/sign-in.md](docs/sign-in.md) covers the settings and the setup.

`clusters` is optional. An unknown or repeated cluster name is rejected with 422 before the stream starts.

The runs endpoints read the file that `--record` names, or PostgreSQL when `HPC_OPS_DATABASE_URL` is set (see [agent/README.md](agent/README.md)), and answer 404 when the API runs with `--no-record`. They read every run in the file, including runs from `hpc-ops ask`, and reread it only when its size or modification time changes. A malformed line is skipped with a warning.

`hpc-ops serve` sweeps every cluster at start and then every 5 minutes (`--sweep-interval SECONDS`, or `--no-sweep` to turn it off). The sweep calls four read-only tools and applies fixed rules, with no model calls ([ADR 0003](docs/adr/0003-multi-cluster-and-sweep.md)):

| Rule | Severity |
| --- | --- |
| A pending workload has waited 2 hours or more | High |
| An admitted workload is under 30% GPU utilisation | Medium |
| A spot pool's eviction risk band is high | Medium |
| A node pool has NotReady nodes | Medium |

Each item carries a suggested question for `POST /api/ask`, scoped to its cluster. A card's health is the worst item's severity, or `unknown` when a tool fails; tools without a data source for that cluster, such as spot eviction risk without its recorder, are listed in `notCovered` instead. `GET /api/fleet` returns 503 with `Retry-After` until the first sweep ends.

```bash
cd agent
uv run hpc-ops serve --clusters ../mcp-server/fleet.example.yaml
curl -N localhost:8000/api/ask -H 'content-type: application/json' \
  -d '{"question": "Why is rl-sweep-1 still pending?", "clusters": ["train-uksouth"]}'
```

### Local cluster

`make up` creates two kind clusters. No GPUs are needed: KWOK marks pods on its simulated nodes Running without starting containers. Prerequisites: Docker, [kind](https://kind.sigs.k8s.io/), kubectl and Helm.

| Cluster | kubectl context | Mirrors | What it holds |
|---|---|---|---|
| `hpc-ops` | `kind-hpc-ops` | default scenario | Two real system nodes, ten simulated GPU nodes in the `gpu-ondemand` and `gpu-spot` pools with `gpu-spot-6` never Ready, Kueue with the `gpu-training` and `gpu-inference` ClusterQueues, Jobs that Kueue admits or leaves pending as in the scenario, Prometheus with fake GPU metrics, a spot eviction recorder with two made-up notices, and OpenCost with made-up prices and a week of history |
| `hpc-ops-dev` | `kind-hpc-ops-dev` | quiet scenario | Two real system nodes, two simulated on-demand GPU nodes, the `dev` ClusterQueue with 16 GPUs of quota and two admitted Jobs; nothing pending |

```bash
make up    # create both clusters and wait for the admitted jobs to run
make dev   # make up, then build the MCP server and run the API and the web UI
make e2e   # run the kube backend tests against hpc-ops
make app   # build the image and install the Helm chart into hpc-ops
make down  # delete both clusters
```

`deploy/up.sh CLUSTER MANIFESTS` builds one cluster from a manifests directory (`deploy/cluster` or `deploy/cluster-dev`). It names the kubectl context on every call, so the current context is left alone.

Timestamps and Workload name hashes come from the live cluster, so they differ from the scenario's.

To ask the agent about these clusters instead of the embedded scenarios, pass `mcp-server/fleet.kind.yaml` with `--clusters`; `--cluster` scopes a question to one of them. `--backend kube` still works for a single cluster: it reads the current kubeconfig context, following `$KUBECONFIG` like kubectl, and `--kubeconfig`, `--cluster-name` and `--pool-label` override that.

```bash
(cd mcp-server && go build -o bin/hpc-ops-mcp ./cmd/server)
export HPC_OPS_MCP_SERVER="$PWD/mcp-server/bin/hpc-ops-mcp"
kubectl --context kind-hpc-ops -n hpc-ops-metrics port-forward svc/prometheus 9091:9090 >/dev/null &
kubectl --context kind-hpc-ops -n hpc-ops-metrics port-forward svc/opencost 9003:9003 >/dev/null &
cd agent
uv run hpc-ops ask "Why is rl-sweep-1 still pending?" --clusters ../mcp-server/fleet.kind.yaml --cluster kind-hpc-ops
uv run hpc-ops serve --clusters ../mcp-server/fleet.kind.yaml
```

`serve` runs the API that the [web UI](web/README.md) uses, for both clusters.

GPU utilisation comes from Prometheus, for clusters whose entry in the clusters file has a `prometheus` setting ([docs/deployment.md](docs/deployment.md#gpu-utilisation)). On `hpc-ops`, Run:ai's [fake-gpu-operator](https://github.com/run-ai/fake-gpu-operator) publishes the default scenario's numbers under the metric names that NVIDIA's dcgm-exporter had before version 4.9, so the queries are real and the numbers are not. The numbers come from annotations on the jobs in `deploy/cluster/jobs/admitted`. `hpc-ops-dev` has no Prometheus, so GPU utilisation is not covered there.

Spot evictions come from Kubernetes events, which an OpenTelemetry Collector records in Prometheus ([docs/deployment.md](docs/deployment.md#spot-evictions)). On `hpc-ops` the recorder is the one that a real cluster uses, but the evictions are made up: `make up` posts the event that AKS would post for `gpu-spot-3` and `gpu-spot-5`, the two nodes that the default scenario lost in its last day. No node goes away. The notices count for 24 hours, so run `make up` again after that. The scenario's third eviction, three days back, is missing here, so a seven-day window differs. `hpc-ops-dev` has no recorder.

Costs come from [OpenCost](https://opencost.io/), for clusters with an `opencost` setting ([docs/deployment.md](docs/deployment.md#cost)). On `hpc-ops`, OpenCost and its arithmetic are real, but the prices are made up, at 3 USD per GPU hour like the scenario. The cost tool reports whole past UTC days, which a new cluster does not have, so `make up` also writes seven days of history into Prometheus, as if the jobs had run all week. GPU costs then match the default scenario. CPU and memory costs do not: the jobs request neither, so OpenCost counts both as idle. `make up` writes the history again on every run, so run it again when the cluster is a day or more old. `hpc-ops-dev` has no OpenCost.

`make dev` does all of the above in one command: it runs `make up`, forwards Prometheus to port 9091 and OpenCost to port 9003, builds the MCP server, starts `hpc-ops serve` with `fleet.kind.yaml` in the background, waits for the API to answer, and runs the web UI in the foreground. Ctrl+C stops them all. It also needs Go, uv and npm, and model credentials (`ant auth login` or `ANTHROPIC_API_KEY`). `bash deploy/dev.sh mcp-server/fleet.example.yaml` runs the same stack against the five simulated clusters, with no Docker or kind. Run records go to `agent/runs/runs.jsonl`. With `make dev DB=postgres` they go to a PostgreSQL container instead, and with `make dev DB=cnpg` to PostgreSQL run by the CloudNativePG operator in the `hpc-ops` kind cluster ([docs/postgres-hosting.md](docs/postgres-hosting.md)).

## Deployment

One container image holds the API, the built web UI and the MCP server, and [deploy/chart](deploy/chart) installs it with Helm. The pod reads its own cluster through a service account that can only list nodes, pods and Kueue objects. With sign-in off, the app listens only inside its pod and `kubectl port-forward` is the way in; a Service and an Ingress need OpenID Connect sign-in. [docs/deployment.md](docs/deployment.md) covers the settings, building an image and publishing a release.

A version tag publishes both to GitHub's container registry, for amd64 and arm64.

## Design principles

- Read-only by default; any write action requires explicit human approval.
- Every run is traced end to end with OpenTelemetry and recorded for evaluation.
- Model-agnostic: the same agent runs against more than one model provider.
- Simulated infrastructure is always labelled as simulated.

## License

MIT. See [LICENSE](LICENSE).
