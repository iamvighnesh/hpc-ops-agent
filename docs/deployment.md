# Install with Helm

The app ships as one container image and a Helm chart. The image holds the Python API, the built web UI that the API serves on the same port, and the Go MCP server that the API starts as a subprocess. The chart uses nothing specific to one cloud.

```mermaid
flowchart TB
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

## Before the install

| Needed | Why |
| --- | --- |
| Kubernetes with [Kueue](https://kueue.sigs.k8s.io/) | The job queue tool reads Kueue. Without it that tool fails, and the fleet card reads `unknown` |
| Helm and kubectl | The chart is an OCI artifact in GitHub's container registry |
| An Anthropic API key | Questions call the model. The fleet view works without one |

Every release has one version number for the app, the image and the chart. The image is built for amd64 and arm64:

| Artifact | Address |
| --- | --- |
| Image | `ghcr.io/iamvighnesh/hpc-ops-agent:VERSION` |
| Chart | `oci://ghcr.io/iamvighnesh/charts/hpc-ops-agent`, with `--version VERSION` |

The [changelog](../CHANGELOG.md) lists the versions. The chart installs the image of its own version, and there is no `latest` tag, so an install always names what it runs.

## Sign-in decides how the app is reached

An open app would let anyone who can reach it ask about the clusters and read every recorded run. The API therefore refuses to listen beyond its own machine while [sign-in](sign-in.md) is off, and the chart keeps that rule:

| `auth.*` values | The app listens on | How to reach it |
| --- | --- | --- |
| Empty | `127.0.0.1` inside the pod. No Service is created | `kubectl port-forward deployment/...`, so access follows the cluster's own RBAC |
| Issuer, client id and audience set | Every address, each API call needs a token | The Service, and an Ingress when `ingress.enabled` is true |

A first install is easiest with sign-in off.

## Install without sign-in

1. Create the namespace and the Secret with the API key. The file must hold the bare key with no trailing newline.

   ```bash
   kubectl create namespace hpc-ops
   kubectl -n hpc-ops create secret generic hpc-ops-model --from-file=api-key=./anthropic-api-key
   ```

2. Write `values.yaml`. `poolLabel` is the node label that names a node's pool: `kubernetes.azure.com/agentpool` on AKS, and `karpenter.sh/nodepool` when it is left out.

   ```yaml
   model:
     apiKeySecret:
       name: hpc-ops-model
   clusters:
     - name: train-uksouth
       backend: kube
       poolLabel: kubernetes.azure.com/agentpool
   ```

3. Install the chart.

   ```bash
   helm upgrade --install hpc-ops-agent oci://ghcr.io/iamvighnesh/charts/hpc-ops-agent \
     --version 0.17.0 -n hpc-ops -f values.yaml
   ```

4. Forward the port, then open <http://localhost:8000>.

   ```bash
   kubectl -n hpc-ops port-forward deployment/hpc-ops-agent 8000:8000
   ```

A cluster card with GPU numbers means that the pod can read the cluster. [Troubleshooting](troubleshooting.md) covers the usual failures.

## Install with sign-in

This setup adds sign-in, PostgreSQL for the run records, two replicas and an Ingress.

Secrets come first. The chart takes only the names of existing Secrets, never a key or password as a value, because Helm stores values in the cluster. A cloud secret store works too, through any operator that syncs it into Kubernetes Secrets.

```bash
kubectl create namespace hpc-ops
kubectl -n hpc-ops create secret generic hpc-ops-model --from-file=api-key=./anthropic-api-key
kubectl -n hpc-ops create secret generic hpc-ops-db --from-file=password=./db-password --from-file=ca.crt=./db-ca.pem
openssl rand -hex 32 > user-key
kubectl -n hpc-ops create secret generic hpc-ops-user-key --from-file=user-key
```

The files passed to `--from-file` must hold the bare value with no trailing newline, except the CA certificate and the user key.

A values file ties them together. This one shows [Microsoft Entra ID](entra-id.md); [Sign-in](sign-in.md) has the settings for other providers.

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
  --version 0.17.0 -n hpc-ops -f values.yaml
```

The identity provider must list `https://hpcops.example.com/redirect.html` and `https://hpcops.example.com` as redirect URIs. [Chart values](reference/chart-values.md) describes every setting, and the chart rejects misspelled ones.

## Connect the data sources

Node pools and queues work right after the install. The other three tools each need a source:

- [GPU utilisation](gpu-utilisation.md) reads dcgm-exporter metrics from Prometheus.
- [Spot evictions](spot-evictions.md) reads notices that a small recorder keeps in Prometheus.
- [Cost](cost.md) reads OpenCost.

## Run records and replicas

| Setup | What happens to runs |
| --- | --- |
| No `database.url` | Kept in the pod and lost when it restarts. Only one replica is allowed |
| `database.url` | Kept in [PostgreSQL](postgres-hosting.md) and shared by every replica |

With sign-in and a database both on, the chart requires `userKeySecret`, because a key made inside a pod would give everyone a new user id after each restart. Each replica runs its own fleet sweep, so the cluster sees one set of list calls per replica every `sweepIntervalSeconds`.

A replaced pod gets `terminationGracePeriodSeconds` (120 by default) to finish running questions.

## Known gaps

- Spot evictions are recorded only from the moment the recorder runs, and only on clouds that post an event for them.
- Costs are OpenCost estimates, not the cloud bill.
- The published image and chart are not signed.
- An Ingress controller may cut a long answer short. The API sends a keep-alive comment while a question runs and asks nginx not to buffer, but a controller with a hard limit on request time needs that limit raised.
