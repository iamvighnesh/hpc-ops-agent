#!/usr/bin/env bash
# Install OpenCost in a kind cluster that has Prometheus and GPU jobs (deploy/gpu-metrics.sh),
# and give it a week of cost history. OpenCost and its arithmetic are real; the prices and the
# history are made up. Safe to run again: the history is written afresh, so it always covers
# the last seven days and the jobs that run now.
#
# Usage: opencost.sh CLUSTER
#   CLUSTER  kind cluster name; the kubectl context is kind-CLUSTER
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
CONTEXT="kind-$1"
NAMESPACE=hpc-ops-metrics

kubectl() { command kubectl --context "$CONTEXT" "$@"; }
log() { printf '==> %s\n' "$*"; }

log "installing OpenCost"
kubectl apply -f "$HERE/opencost/opencost.yaml"
# New pods: Prometheus drops the previous history with its volume, and OpenCost reads its
# prices and the running jobs at once instead of within a minute.
kubectl -n "$NAMESPACE" rollout restart deployment/prometheus deployment/opencost
kubectl -n "$NAMESPACE" rollout status deployment/prometheus --timeout=180s
kubectl -n "$NAMESPACE" rollout status deployment/opencost --timeout=300s

# Through the API server's proxy: wget in the Prometheus image has crashed on this request.
opencost_metrics() { kubectl get --raw "/api/v1/namespaces/$NAMESPACE/services/opencost:9003/proxy/metrics"; }

# The history must hold exactly the GPU pods of the scenario's jobs, or their costs would be
# too low, or counted twice for replaced pods.
running_pods() {
  kubectl get pods -A -l job-name --field-selector=status.phase=Running \
    -o jsonpath='{range .items[*]}{.metadata.uid}{"\n"}{end}' | sort
}
priced_pods() {
  opencost_metrics \
    | sed -n '/^container_gpu_allocation{.* 0$/d; s/^container_gpu_allocation{.*uid="\([^"]*\)".*/\1/p' | sort
}
log "waiting for OpenCost to price every GPU pod"
for attempt in $(seq 1 60); do
  want="$(running_pods)"
  got="$(priced_pods || true)"
  [ -z "$want" ] || [ "$got" != "$want" ] || break
  if [ "$attempt" -eq 60 ]; then
    echo "OpenCost does not price the pods that run now; see: kubectl --context $CONTEXT -n $NAMESPACE logs deployment/opencost" >&2
    exit 1
  fi
  sleep 3
done

log "writing seven days of cost history"
opencost_metrics \
  | kubectl -n "$NAMESPACE" exec -i deployment/prometheus -- sh -c "$(cat "$HERE/opencost/history.sh")"
