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
    A --> D[(PostgreSQL)]
    A --> L[Anthropic API]
    A --> P[OIDC provider]
```

## Try it on kind

`make up` creates the local clusters. `make app` then builds the image, loads it into the `hpc-ops` cluster and installs the chart, and `make app-test` checks the result. Prerequisites on top of `make up`: Helm.

```bash
make up
export ANTHROPIC_API_KEY=...   # optional: without it the fleet view works and questions fail
make app
make app-test
kubectl --context kind-hpc-ops -n hpc-ops port-forward deployment/hpc-ops-agent 8000:8000
```

The app is then at <http://localhost:8000>. A login from `ant auth login` stays on the laptop, so the pod needs an API key.

CI runs the same two scripts on every pull request that touches the app, with no API key and no model calls.

## Sign-in decides how the app is reached

An open app would let anyone who can reach it ask about the clusters and read every recorded run. The API therefore refuses to listen beyond its own machine while sign-in is off ([sign-in.md](sign-in.md)), and the chart keeps that rule:

| `auth.*` values | The app listens on | How to reach it |
| --- | --- | --- |
| Empty | `127.0.0.1` inside the pod. No Service is created | `kubectl port-forward deployment/...`, so access follows the cluster's own RBAC |
| Issuer, client id and audience set | Every address, each API call needs a token | The Service, and an Ingress when `ingress.enabled` is true |

## Install on a real cluster

No image is published yet, so the first step is to build one and push it to a registry the cluster can pull from. `docker build --platform linux/amd64,linux/arm64` builds for both architectures.

```bash
TAG="$(git rev-parse --short HEAD)"
docker build --platform linux/amd64 --build-arg GIT_COMMIT="$TAG" -t REGISTRY/hpc-ops-agent:"$TAG" .
docker push REGISTRY/hpc-ops-agent:"$TAG"
```

`GIT_COMMIT` ends up in every run record as `agentCommit`, because an image has no git checkout to ask.

Secrets come next. The chart takes only the names of existing Secrets, never a key or password as a value, because Helm stores values in the cluster. A cloud secret store works too, through any operator that syncs it into Kubernetes Secrets.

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
image:
  repository: REGISTRY/hpc-ops-agent
  tag: "COMMIT"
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
helm upgrade --install hpc-ops-agent deploy/chart -n hpc-ops -f values.yaml
```

The identity provider must list `https://hpcops.example.com/redirect.html` and `https://hpcops.example.com` as redirect URIs. Every setting is described in [values.yaml](../deploy/chart/values.yaml), and the chart rejects misspelled ones.

## What the pod may do

- **In the cluster:** its ClusterRole has one verb, `list`, on nodes, pods, and Kueue's ClusterQueues, LocalQueues, ResourceFlavors and Workloads. It cannot read Secrets, use `exec`, or change anything. Pod specs can hold plain-text environment values, and the role can list those specs, although no tool returns them.
- **On the node:** it runs as user 65532 with a read-only root file system, no Linux capabilities, no privilege escalation and the default seccomp profile, which is meant to fit the `restricted` Pod Security Standard.
- **On the network:** it needs outbound HTTPS to `api.anthropic.com` and the identity provider, and access to PostgreSQL and the Kubernetes API. The chart ships no NetworkPolicy, because the right one depends on the cluster's network plugin.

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

## Run records and replicas

| Setup | What happens to runs |
| --- | --- |
| No `database.url` | Kept in the pod and lost when it restarts. Only one replica is allowed |
| `database.url` | Kept in PostgreSQL and shared by every replica ([postgres-hosting.md](postgres-hosting.md)) |

With sign-in and a database both on, the chart requires `userKeySecret`, because a key made inside a pod would give everyone a new user id after each restart. Each replica runs its own fleet sweep, so the cluster sees one set of list calls per replica every `sweepIntervalSeconds`.

A replaced pod gets `terminationGracePeriodSeconds` (120 by default) to finish running questions.

## Known gaps

- Cost, GPU utilisation and spot eviction history are not available from real clusters yet. The fleet view lists them as not covered, and answers that need them say so.
- No image or chart is published. Both are built from a checkout.
- An Ingress controller may cut a long answer short. The API sends a keep-alive comment while a question runs and asks nginx not to buffer, but a controller with a hard limit on request time needs that limit raised.

## Troubleshooting

| Symptom | Likely cause |
| --- | --- |
| `helm install` stops with a message about `auth`, `database` or `userKeySecret` | The settings would not work together; the message says what is missing |
| Pod log: "cannot read ... openid-configuration" | Wrong `auth.issuer`, or no outbound HTTPS to the identity provider |
| Pod log: "cannot reach PostgreSQL database" | Wrong host, password or CA, or a network rule in between |
| Fleet card is `unknown` | A tool failed. For "forbidden", check the ClusterRoleBinding; without Kueue in the cluster, the queue tool fails |
| Questions end with "no Anthropic credentials" | `model.apiKeySecret` is not set |
| Service has no endpoints | The pod is not ready; `kubectl describe pod` shows the failing probe |
