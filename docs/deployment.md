# Deployment

The app ships as one container image and a Helm chart. The image holds everything a deployment needs: the Python API, the built web UI that the API serves on the same port, and the Go MCP server that the API starts as a subprocess. The chart runs on any conformant Kubernetes cluster and uses nothing specific to one cloud.

```mermaid
flowchart LR
    B[Browser] -->|HTTPS| I[Ingress]
    I --> A
    subgraph pod [hpc-ops-agent pod]
        A[API and web UI] -->|stdio| M[MCP server]
    end
    M -->|list only| K[Kubernetes API]
    M -->|PromQL| G[Prometheus]
    G -->|scrape| R[Spot eviction recorder]
    R -->|watch events| K
    M -->|HTTP| O[OpenCost]
    A --> D[(PostgreSQL)]
    A --> L[Anthropic API]
    A --> P[OIDC provider]
```

## Try it on kind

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

## Try it on AKS

`deploy/aks.sh` runs the published release on a small AKS cluster with one normal node, spot nodes and no GPUs. It checks what kind cannot: a real eviction notice from Azure, and real Azure prices.

```bash
az login
bash deploy/aks.sh check
bash deploy/aks.sh up
bash deploy/aks.sh report
bash deploy/aks.sh evict
bash deploy/aks.sh report
bash deploy/aks.sh down
```

- **Cost:** the nodes, disks, load balancer and public IP address cost money from `up` until `down`, which deletes the resource group and everything in it.
- **Subscription:** spot nodes need a standard pay-as-you-go, Enterprise Agreement, sponsored or partner subscription. Visual Studio, dev/test and free-credit subscriptions do not offer them. `check` creates nothing and reports the offer and the quota.
- **Little quota:** `aks.sh sizes` lists the sizes for the normal node that the subscription has quota for. `SYSTEM_SIZE`, `SPOT_SIZE`, `SPOT_NODES` and `LOCATION` change the cluster, for example `SPOT_NODES=1 bash deploy/aks.sh up`. One spot node is enough. `up` needs the same settings each time.
- **After an eviction:** AKS does not replace the node. Another `up` scales the spot pool back to `SPOT_NODES`.
- **Cost data:** `get_cost_summary` fails until the cluster has run past midnight UTC, because it reports whole past days.
- **Kubeconfig and evidence:** both go to `~/hpc-ops-aks`, so the usual kubeconfig is left alone.

## Sign-in decides how the app is reached

An open app would let anyone who can reach it ask about the clusters and read every recorded run. The API therefore refuses to listen beyond its own machine while sign-in is off ([sign-in.md](sign-in.md)), and the chart keeps that rule:

| `auth.*` values | The app listens on | How to reach it |
| --- | --- | --- |
| Empty | `127.0.0.1` inside the pod. No Service is created | `kubectl port-forward deployment/...`, so access follows the cluster's own RBAC |
| Issuer, client id and audience set | Every address, each API call needs a token | The Service, and an Ingress when `ingress.enabled` is true |

## Install on a real cluster

Every release has one version number for the app, the image and the chart. Both are in GitHub's container registry, and the image is built for amd64 and arm64:

| Artifact | Address |
| --- | --- |
| Image | `ghcr.io/iamvighnesh/hpc-ops-agent:VERSION` |
| Chart | `oci://ghcr.io/iamvighnesh/charts/hpc-ops-agent`, with `--version VERSION` |

The chart installs the image of its own version by default. There is no `latest` tag, so an install always names what it runs. [Building an image](#building-an-image) covers a commit that has no release, or a private registry.

Secrets come first. The chart takes only the names of existing Secrets, never a key or password as a value, because Helm stores values in the cluster. A cloud secret store works too, through any operator that syncs it into Kubernetes Secrets.

```bash
kubectl create namespace hpc-ops
kubectl -n hpc-ops create secret generic hpc-ops-model --from-file=api-key=./anthropic-api-key
kubectl -n hpc-ops create secret generic hpc-ops-db --from-file=password=./db-password --from-file=ca.crt=./db-ca.pem
openssl rand -hex 32 > user-key
kubectl -n hpc-ops create secret generic hpc-ops-user-key --from-file=user-key
```

The files passed to `--from-file` must hold the bare value with no trailing newline, except the CA certificate and the user key.

A values file ties them together. This one shows Microsoft Entra ID; [sign-in.md](sign-in.md) has the settings for other providers.

```yaml
replicas: 2
model:
  apiKeySecret:
    name: hpc-ops-model
clusters:
  - name: train-uksouth
    backend: kube
    provider: azure
    region: uksouth
    poolLabel: kubernetes.azure.com/agentpool
auth:
  issuer: https://login.microsoftonline.com/TENANT_ID/v2.0
  clientId: SPA_CLIENT_ID
  audience: API_CLIENT_ID
  scopes: offline_access api://API_CLIENT_ID/access_as_user
  requiredScope: access_as_user
database:
  url: postgresql://hpcops@db.example.com:5432/hpcops?sslmode=verify-full
  passwordSecret:
    name: hpc-ops-db
  caSecret:
    name: hpc-ops-db
userKeySecret:
  name: hpc-ops-user-key
ingress:
  enabled: true
  className: nginx
  host: hpcops.example.com
  tlsSecretName: hpcops-tls
```

```bash
helm upgrade --install hpc-ops-agent oci://ghcr.io/iamvighnesh/charts/hpc-ops-agent \
  --version VERSION -n hpc-ops -f values.yaml
```

The identity provider must list `https://hpcops.example.com/redirect.html` and `https://hpcops.example.com` as redirect URIs. Every setting is described in [values.yaml](../deploy/chart/values.yaml), and the chart rejects misspelled ones.

## Building an image

```bash
TAG="$(git rev-parse --short HEAD)"
docker build --platform linux/amd64 --build-arg GIT_COMMIT="$TAG" -t REGISTRY/hpc-ops-agent:"$TAG" .
docker push REGISTRY/hpc-ops-agent:"$TAG"
helm upgrade --install hpc-ops-agent deploy/chart -n hpc-ops -f values.yaml \
  --set image.repository=REGISTRY/hpc-ops-agent --set-string image.tag="$TAG"
```

`GIT_COMMIT` ends up in every run record as `agentCommit`, because an image has no git checkout to ask.

## Publishing a release

1. A pull request sets the new version in `agent/pyproject.toml`, `agent/uv.lock` and both lines of `deploy/chart/Chart.yaml`, and adds a section for it at the top of [CHANGELOG.md](../CHANGELOG.md). CI fails when the chart and the agent disagree, or when the section is missing.
2. After the merge, a tag on `main` starts the `release` workflow:

   ```bash
   git tag vVERSION
   git push origin vVERSION
   ```

3. The workflow runs the kind install test for the tagged commit, starts the image on each architecture, then publishes the image and the chart. Last, it creates a GitHub release with that section as its notes. It stops when the tag does not match the chart's version, is not on `main`, or was published before. A run that failed halfway can be started again. When only the notes failed, **Re-run failed jobs** creates them without publishing anything twice.

GitHub creates each new package as private. After the first release, both packages need **Change visibility** once, under **Package settings**, before anyone else can pull them. A public package cannot be made private again.

## What the pod may do

- **In the cluster:** its ClusterRole has one verb, `list`, on nodes, pods, and Kueue's ClusterQueues, LocalQueues, ResourceFlavors and Workloads. It cannot read Secrets, use `exec`, or change anything. Pod specs can hold plain-text environment values, and the role can list those specs, although no tool returns them.
- **On the node:** it runs as user 65532 with a read-only root file system, no Linux capabilities, no privilege escalation and the default seccomp profile, which is meant to fit the `restricted` Pod Security Standard.
- **On the network:** it needs outbound HTTPS to `api.anthropic.com` and the identity provider, and access to PostgreSQL, the Kubernetes API and, where they are set up, Prometheus for GPU utilisation and spot evictions, and OpenCost for cost. The chart ships no NetworkPolicy, because the right one depends on the cluster's network plugin.

`rbac.create: false` leaves the role out when RBAC is managed elsewhere.

## Several clusters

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

## GPU utilisation

`get_gpu_utilization` reads NVIDIA [dcgm-exporter](https://github.com/NVIDIA/dcgm-exporter) metrics from any server that speaks the Prometheus HTTP API. The setting belongs to one cluster, so each cluster can have its own server:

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
| `spotEvictions` | Optional. `true` once the [spot eviction recorder](#spot-evictions) runs and this server scrapes it |
| `labels` | Optional labels added to every query, for a server that holds several clusters' metrics |

Azure, Google and AWS managed Prometheus expect short-lived cloud credentials. A static token does not work with them for long, so they need a proxy that signs in and adds the credentials, with `url` pointing at the proxy.

How the numbers come about:

- **Which workloads:** every pod that holds GPUs now, from the Kubernetes API. Pods are grouped under the same job names that the job queue tool uses.
- **Utilisation:** the average over the last hour, or since the pod started. DCGM counts a GPU as busy while any kernel runs on it, so a high figure does not prove that the GPU is well used, but a low one does show waste.
- **Memory:** used as a share of used plus free.
- **Metric names:** dcgm-exporter 4.9 renamed its default metrics (`DCGM_FI_DEV_GPU_UTIL` became `DCGM_FI_DEV_GPU_UTIL_RATIO`, for example). Both sets work, also side by side during an upgrade.
- **Pod labels:** `exported_namespace` and `exported_pod`, or `namespace` and `pod` when the scrape config sets `honor_labels`. The exporter must have its Kubernetes pod mapping on.
- **No metrics:** GPUs that are held but have no metrics are listed as `unmeasured` and left out of the totals. They are never reported as idle.

Not covered: GPUs split with MIG, which report no utilisation through these metrics and show up as `unmeasured`, and GPUs that several pods share. A job that has just started can look underutilised while it loads its data.

## Spot evictions

`get_spot_eviction_risk` counts the notices that arrive when a cloud takes a spot node back. Kubernetes stores them as events and deletes those after an hour by default, so something has to record them. [collector.yaml](../deploy/spot-evictions/collector.yaml) does that: an OpenTelemetry Collector watches events and publishes one Prometheus series per notice, with the node, its pool and the time.

| Reason of the event | Posted by |
| --- | --- |
| `PreemptScheduled` | AKS, through its [node problem detector](https://learn.microsoft.com/azure/aks/node-problem-detector) |
| `SpotInterrupted` | Karpenter on AWS, with interruption handling set up |
| `SpotInterruption` | AWS Node Termination Handler |

Another tool's reason can be added to the condition in the file. It must be posted on the Node object.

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

4. Turn it on in the app's values, next to the settings under [GPU utilisation](#gpu-utilisation):

   ```yaml
   clusters:
     - name: train-uksouth
       backend: kube
       prometheus:
         url: https://prometheus.example.com
         spotEvictions: true
   ```

The recorder has its own service account, which can read events and nodes in the whole cluster and pods in its own namespace. The app's permissions do not change.

What the figures mean:

- **Notices, not proof:** a node that disappears without a notice is not counted. Azure describes its notice as best effort. The tool does not guess from missing nodes, because a scale-down looks the same.
- **History:** starts when the recorder does. `hoursWithData` says how much of the window was recorded, and a "low" risk with few hours behind it means little. Evictions while the recorder is down are missed.
- **Rate:** evictions divided by the nodes that the pool has now. A pool that lost all its nodes is still listed, with a rate of 1.
- **Repeats:** notices for one node within ten minutes count as one eviction.
- **Windows:** up to 168 hours, if Prometheus keeps its data that long.

What has been tested:

- **AKS:** one eviction on 30 December 2026, with Kubernetes 1.36.6 in UK South. Azure was asked to evict a spot node with `az vmss simulate-eviction`. AKS posted `PreemptScheduled` 37 seconds later, and the recorder counted it once, under the right pool. An eviction that Azure starts by itself has not been observed yet. The [results page](results/aks-2026-12-30.md) has the raw output, and [Try it on AKS](#try-it-on-aks) repeats the test.
- **AWS:** not tested. The two reasons come from the source code of the tools.
- **Google Cloud:** not covered.

## Cost

`get_cost_summary` reads [OpenCost](https://opencost.io/), which must already run in or next to the cluster with its own Prometheus. The chart does not install it.

```yaml
clusters:
  - name: train-uksouth
    backend: kube
    opencost:
      url: http://opencost.opencost.svc:9003
```

| Setting | Meaning |
| --- | --- |
| `url` | Base URL of the OpenCost API, port 9003 by default. The UI on port 9090 does not work |
| `tokenFile` | Optional file with a bearer token, for an API behind a proxy that asks for one. Needs an `https` URL. The chart mounts the Secret named in `opencostTokenSecret` at `/etc/hpc-ops/opencost-tokens` |
| `cluster` | Optional OpenCost cluster ID. Needed only when one OpenCost covers several clusters; without it the tool then fails instead of adding their costs together |

What the figures mean:

- **Estimates, not a bill:** OpenCost multiplies resource use by the prices it is set up with. By default those are on-demand list prices, so negotiated discounts and reservations may be missing. The tool passes this on in its `note`.
- **GPU prices:** these deserve a check before anyone relies on the total, because GPUs dominate it. `gpuCost` divided by the GPU hours of a day should give the price that is really paid per GPU hour. OpenCost's custom pricing settings correct it.
- **Currency:** the tool reports USD. OpenCost does not say which currency its prices are in, so it must be set up with USD prices.
- **Days:** whole UTC days before today. A day when OpenCost was installed or down for some hours counts as a day with data, although its cost is too low.
- **Idle:** the cost of capacity that no pod requested, in the namespace `__idle__`. OpenCost charges a pod for the larger of what it requests and what it uses, so a pod that holds a GPU without using it is not idle here. GPU utilisation shows that.
- **Network:** includes load balancers.
- **New nodes:** OpenCost 1.122.0 can list a new node twice, once without its cloud ID, and add a price for it that does not depend on running time. In the [AKS run](results/aks-2026-12-30.md#the-cost-of-the-day), such an entry added 0.13 USD. This is reported as [opencost/opencost#4637](https://github.com/opencost/opencost/issues/4637). It matters on short-lived clusters and on pools whose nodes are replaced often.
- **Left out:** the managed control plane's fee and anything outside the cluster, such as storage accounts and egress that OpenCost is not set up to measure.

A request for many days on a large cluster can take a while, because OpenCost computes each day from Prometheus. The tool gives up after two minutes.

## Run records and replicas

| Setup | What happens to runs |
| --- | --- |
| No `database.url` | Kept in the pod and lost when it restarts. Only one replica is allowed |
| `database.url` | Kept in PostgreSQL and shared by every replica ([postgres-hosting.md](postgres-hosting.md)) |

With sign-in and a database both on, the chart requires `userKeySecret`, because a key made inside a pod would give everyone a new user id after each restart. Each replica runs its own fleet sweep, so the cluster sees one set of list calls per replica every `sweepIntervalSeconds`.

A replaced pod gets `terminationGracePeriodSeconds` (120 by default) to finish running questions.

## Known gaps

- Spot evictions are recorded only from the moment the recorder runs, and only on clouds that post an event for them ([Spot evictions](#spot-evictions)).
- Costs are OpenCost estimates, not the cloud bill ([Cost](#cost)).
- The published image and chart are not signed.
- An Ingress controller may cut a long answer short. The API sends a keep-alive comment while a question runs and asks nginx not to buffer, but a controller with a hard limit on request time needs that limit raised.

## Troubleshooting

| Symptom | Likely cause |
| --- | --- |
| `helm` or the pod gets "denied" or "unauthorized" from `ghcr.io` | The package is still private, or the version does not exist |
| `helm install` stops with a message about `auth`, `database` or `userKeySecret` | The settings would not work together; the message says what is missing |
| Pod log: "cannot read ... openid-configuration" | Wrong `auth.issuer`, or no outbound HTTPS to the identity provider |
| Pod log: "cannot reach PostgreSQL database" | Wrong host, password or CA, or a network rule in between |
| Fleet card is `unknown` | A tool failed. For "forbidden", check the ClusterRoleBinding; without Kueue in the cluster, the queue tool fails |
| GPU utilisation fails with "no DCGM GPU metrics" | Prometheus does not scrape dcgm-exporter, or `prometheus.labels` matches nothing |
| Every workload is listed as `unmeasured` | The metrics name no pods, or different ones; see [GPU utilisation](#gpu-utilisation) |
| Spot evictions fail with "no spot eviction history" | The recorder is not running, Prometheus does not scrape it, or `prometheus.labels` matches nothing. On a new cluster, wait for the first event and scrape |
| Evictions are listed under the pool `unknown` | The recorder's `POOL_LABEL` is not the cluster's `poolLabel` |
| Cost fails with "no costs for these days" | OpenCost has not stored a whole UTC day yet, or `opencost.cluster` matches nothing |
| Cost fails with "not an allocation API response" | `opencost.url` points at the OpenCost UI (port 9090) instead of the API (port 9003) |
| Cost fails with "HTTP 500" | OpenCost cannot reach its Prometheus; its log has the details |
| Questions end with "no Anthropic credentials" | `model.apiKeySecret` is not set |
| Service has no endpoints | The pod is not ready; `kubectl describe pod` shows the failing probe |
