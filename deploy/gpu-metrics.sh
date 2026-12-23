#!/usr/bin/env bash
# Install Run:ai's fake-gpu-operator and Prometheus in a kind cluster, so GPU utilisation can
# be read the way a real cluster provides it. The numbers are made up: they come from
# annotations on the scenario's jobs. Safe to run again.
#
# Usage: gpu-metrics.sh CLUSTER
#   CLUSTER  kind cluster name; the kubectl context is kind-CLUSTER
set -euo pipefail

FGO_VERSION=0.2.1
HERE="$(cd "$(dirname "$0")" && pwd)"
CONTEXT="kind-$1"
FGO_NAMESPACE=fake-gpu-operator
NAMESPACE=hpc-ops-metrics

kubectl() { command kubectl --context "$CONTEXT" "$@"; }
log() { printf '==> %s\n' "$*"; }

command -v helm >/dev/null || { echo "gpu-metrics.sh: helm is not installed" >&2; exit 1; }

log "installing fake-gpu-operator $FGO_VERSION"
helm upgrade --install fake-gpu-operator oci://ghcr.io/run-ai/fake-gpu-operator/fake-gpu-operator \
  --version "$FGO_VERSION" --kube-context "$CONTEXT" --namespace "$FGO_NAMESPACE" --create-namespace \
  --values "$HERE/gpu-metrics/fake-gpu-operator.yaml" >/dev/null
kubectl -n "$FGO_NAMESPACE" rollout status deployment/status-updater --timeout=300s
kubectl -n "$FGO_NAMESPACE" rollout status deployment/nvidia-dcgm-exporter-kwok --timeout=300s

# The operator ignores a pod that lands on a node it has not registered yet, and does not
# try again. So wait for its record of every node before any job starts.
nodes="$(kubectl get nodes -l run.ai/simulated-gpu-node-pool -o name | wc -l)"
log "waiting for fake-gpu-operator to register $((nodes)) nodes"
for attempt in $(seq 1 60); do
  registered="$(kubectl -n "$FGO_NAMESPACE" get configmap -l node-name -o name | wc -l)"
  [ "$registered" -lt "$nodes" ] || break
  if [ "$attempt" -eq 60 ]; then
    echo "fake-gpu-operator registered only $((registered)) of $((nodes)) nodes" >&2
    exit 1
  fi
  sleep 2
done

log "installing Prometheus"
kubectl create namespace "$NAMESPACE" --dry-run=client -o yaml | kubectl apply -f -
config="$(kubectl -n "$NAMESPACE" create configmap prometheus \
  --from-file=prometheus.yml="$HERE/gpu-metrics/prometheus.yml" --dry-run=client -o yaml | kubectl apply -f -)"
kubectl apply -f "$HERE/gpu-metrics/prometheus.yaml"
# Prometheus does not reload its file by itself, so restart it after a change.
if [[ "$config" == *configured ]]; then
  kubectl -n "$NAMESPACE" rollout restart deployment/prometheus
fi
kubectl -n "$NAMESPACE" rollout status deployment/prometheus --timeout=180s
