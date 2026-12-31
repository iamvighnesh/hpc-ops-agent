# Local clusters with kind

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

## Run everything with one command

`make dev` runs the whole stack in one command. It runs `make up`, forwards Prometheus to port 9091 and OpenCost to port 9003, builds the MCP server, starts `hpc-ops serve` with `fleet.kind.yaml` in the background, waits for the API to answer, and runs the web UI in the foreground. Ctrl+C stops them all. It also needs Go, uv and npm, and model credentials (`ant auth login` or `ANTHROPIC_API_KEY`). `bash deploy/dev.sh mcp-server/fleet.example.yaml` runs the same stack against the five simulated clusters, with no Docker or kind.

Run records go to `agent/runs/runs.jsonl`. With `make dev DB=postgres` they go to a PostgreSQL container instead, and with `make dev DB=cnpg` to PostgreSQL run by the CloudNativePG operator in the `hpc-ops` kind cluster ([Run records in PostgreSQL](postgres-hosting.md)).

## How the clusters are built

`deploy/up.sh CLUSTER MANIFESTS` builds one cluster from a manifests directory (`deploy/cluster` or `deploy/cluster-dev`). It names the kubectl context on every call, so the current context is left alone.

Timestamps and Workload name hashes come from the live cluster, so they differ from the scenario's.

## Ask about them from the command line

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

## What is real and what is made up

### GPU utilisation

GPU utilisation comes from Prometheus, for clusters whose entry in the clusters file has a `prometheus` setting ([GPU utilisation](gpu-utilisation.md)). On `hpc-ops`, Run:ai's [fake-gpu-operator](https://github.com/run-ai/fake-gpu-operator) publishes the default scenario's numbers under the metric names that NVIDIA's dcgm-exporter had before version 4.9, so the queries are real and the numbers are not. The numbers come from annotations on the jobs in `deploy/cluster/jobs/admitted`. `hpc-ops-dev` has no Prometheus, so GPU utilisation is not covered there.

### Spot evictions

Spot evictions come from Kubernetes events, which an OpenTelemetry Collector records in Prometheus ([Spot evictions](spot-evictions.md)). On `hpc-ops` the recorder is the one that a real cluster uses, but the evictions are made up: `make up` posts the event that AKS would post for `gpu-spot-3` and `gpu-spot-5`, the two nodes that the default scenario lost in its last day. No node goes away. The notices count for 24 hours, so run `make up` again after that. The scenario's third eviction, three days back, is missing here, so a seven-day window differs. `hpc-ops-dev` has no recorder.

### Cost

Costs come from [OpenCost](https://opencost.io/), for clusters with an `opencost` setting ([Cost](cost.md)). On `hpc-ops`, OpenCost and its arithmetic are real, but the prices are made up, at 3 USD per GPU hour like the scenario. The cost tool reports whole past UTC days, which a new cluster does not have, so `make up` also writes seven days of history into Prometheus, as if the jobs had run all week. GPU costs then match the default scenario. CPU and memory costs do not: the jobs request neither, so OpenCost counts both as idle. `make up` writes the history again on every run, so run it again when the cluster is a day or more old. `hpc-ops-dev` has no OpenCost.

## Install the chart on kind

`make up` creates the local clusters. `make app` then builds the image, loads it into the `hpc-ops` cluster and installs the chart, and `make app-test` checks the result.

```bash
make up
export ANTHROPIC_API_KEY=...   # optional: without it the fleet view works and questions fail
make app
make app-test
kubectl --context kind-hpc-ops -n hpc-ops port-forward deployment/hpc-ops-agent 8000:8000
```

The app is then at <http://localhost:8000>. A login from `ant auth login` stays on the laptop, so the pod needs an API key.

CI runs the same two scripts on every pull request that touches the app, with no API key and no model calls.
