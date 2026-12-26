#!/usr/bin/env bash
# Build the hpc-ops-agent image, load it into a kind cluster and install the Helm chart
# with sign-in off. Safe to run again: it upgrades the release and restarts the pod.
#
# Usage: app.sh [CLUSTER]
#   CLUSTER  kind cluster name (default hpc-ops); the kubectl context is kind-CLUSTER
#
# With ANTHROPIC_API_KEY exported, the key goes into the hpc-ops-model Secret and questions
# work. Without it the fleet view works and questions fail.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CLUSTER="${1:-hpc-ops}"
CONTEXT="kind-$CLUSTER"
NAMESPACE=hpc-ops
RELEASE=hpc-ops-agent

kubectl() { command kubectl --context "$CONTEXT" "$@"; }
log() { printf '==> %s\n' "$*"; }

for tool in docker kind kubectl helm git; do
  command -v "$tool" >/dev/null || { echo "app.sh: $tool is not installed" >&2; exit 1; }
done

commit="$(git -C "$ROOT" rev-parse --short HEAD)"
image="hpc-ops-agent:kind"

log "building $image from $commit"
# One plain manifest: `kind load` can fail on the attestation index buildx adds by default.
docker build --provenance=false --build-arg GIT_COMMIT="$commit" -t "$image" "$ROOT"
log "loading it into kind cluster $CLUSTER"
kind load docker-image "$image" --name "$CLUSTER"

kubectl create namespace "$NAMESPACE" --dry-run=client -o yaml | kubectl apply -f -
model=()
if [ -n "${ANTHROPIC_API_KEY:-}" ]; then
  log "storing ANTHROPIC_API_KEY in the hpc-ops-model Secret"
  # Through stdin, so the key never shows up in the process list.
  printf %s "$ANTHROPIC_API_KEY" \
    | kubectl -n "$NAMESPACE" create secret generic hpc-ops-model \
      --from-file=api-key=/dev/stdin --dry-run=client -o yaml \
    | kubectl apply -f - >/dev/null
  model=(--set model.apiKeySecret.name=hpc-ops-model)
fi

# up.sh installs Prometheus, the spot eviction recorder and OpenCost only in clusters whose scenario has GPU metrics.
metrics=()
if kubectl -n hpc-ops-metrics get service prometheus >/dev/null 2>&1; then
  metrics=(--set "clusters[0].prometheus.url=http://prometheus.hpc-ops-metrics.svc:9090")
fi
if kubectl -n hpc-ops-metrics get service spot-evictions >/dev/null 2>&1; then
  metrics+=(--set "clusters[0].prometheus.spotEvictions=true")
fi
if kubectl -n hpc-ops-metrics get service opencost >/dev/null 2>&1; then
  metrics+=(--set "clusters[0].opencost.url=http://opencost.hpc-ops-metrics.svc:9003")
fi

log "installing the chart"
# The podAnnotation changes on every run, so a rebuilt image under the same tag is picked up.
helm upgrade --install "$RELEASE" "$ROOT/deploy/chart" \
  --kube-context "$CONTEXT" --namespace "$NAMESPACE" \
  --set image.repository=hpc-ops-agent --set image.tag=kind --set image.pullPolicy=Never \
  --set "clusters[0].name=$CONTEXT" --set "clusters[0].backend=kube" \
  --set-string "podAnnotations.deployed-at=$(date +%s)" \
  ${metrics[@]+"${metrics[@]}"} \
  ${model[@]+"${model[@]}"}
kubectl -n "$NAMESPACE" rollout status "deployment/$RELEASE" --timeout=180s
