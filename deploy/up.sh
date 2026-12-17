#!/usr/bin/env bash
# Create the local hpc-ops cluster: kind for the system pool, KWOK for
# simulated GPU nodes, Kueue for the job queue, and jobs mirroring the
# default scenario. Safe to run again: an existing cluster is reused and
# every object is applied idempotently.
set -euo pipefail

KWOK_VERSION=v0.8.0
KUEUE_VERSION=v0.21.2
CLUSTER=hpc-ops
HERE="$(cd "$(dirname "$0")" && pwd)"

log() { printf '==> %s\n' "$*"; }

# wait_for_pods waits until a job's pods exist and are Ready. kubectl wait
# fails at once when no pod matches yet, so first wait for them to appear.
wait_for_pods() {
  local namespace="$1" job="$2"
  for _ in $(seq 1 60); do
    if [ -n "$(kubectl -n "$namespace" get pod -l "job-name=$job" -o name)" ]; then
      kubectl -n "$namespace" wait pod -l "job-name=$job" --for=condition=Ready --timeout=120s
      return
    fi
    sleep 2
  done
  echo "pods of job $namespace/$job did not appear" >&2
  return 1
}

if kind get clusters | grep -qx "$CLUSTER"; then
  log "kind cluster $CLUSTER already exists"
else
  log "creating kind cluster $CLUSTER"
  kind create cluster --config "$HERE/kind.yaml" --wait 120s
fi
kubectl config use-context "kind-$CLUSTER" >/dev/null

log "installing KWOK $KWOK_VERSION"
kubectl apply -f "https://github.com/kubernetes-sigs/kwok/releases/download/$KWOK_VERSION/kwok.yaml"
kubectl apply -f "https://github.com/kubernetes-sigs/kwok/releases/download/$KWOK_VERSION/stage-fast.yaml"
# stage-fast also completes Job pods as soon as they run. Remove that stage so
# simulated jobs keep running and keep holding their GPUs and quota.
kubectl delete stage pod-complete --ignore-not-found
kubectl -n kube-system rollout status deployment/kwok-controller --timeout=180s

log "installing Kueue $KUEUE_VERSION"
kubectl apply --server-side -f "https://github.com/kubernetes-sigs/kueue/releases/download/$KUEUE_VERSION/manifests.yaml"
kubectl -n kueue-system rollout status deployment/kueue-controller-manager --timeout=300s

log "adding simulated GPU nodes"
kubectl apply -f "$HERE/cluster/nodes.yaml"

# The Kueue rollout can report ready a few seconds before its webhook accepts
# connections. Probe the webhook with a server-side dry run of a throwaway
# ResourceFlavor: it passes through the same admission webhooks but stores
# nothing. Errors stay quiet until the last attempt.
kueue_webhook_probe() {
  kubectl apply --dry-run=server -f - <<'EOF'
apiVersion: kueue.x-k8s.io/v1beta2
kind: ResourceFlavor
metadata:
  name: webhook-probe
EOF
}

log "waiting for the Kueue webhook"
for attempt in $(seq 1 60); do
  if kueue_webhook_probe >/dev/null 2>&1; then
    break
  fi
  if [ "$attempt" -eq 60 ]; then
    kueue_webhook_probe >/dev/null || true
    echo "Kueue webhook did not answer within 2 minutes" >&2
    exit 1
  fi
  sleep 2
done

log "adding Kueue flavors, queues and priority classes"
kubectl apply -f "$HERE/cluster/kueue.yaml"

# Admitted jobs go in one at a time, so Kueue assigns flavors in the same
# order every run and the GPU placement matches the scenario.
for file in "$HERE"/cluster/jobs/admitted/*.yaml; do
  name="$(kubectl apply -f "$file" -o jsonpath='{.metadata.namespace}/{.metadata.name}')"
  namespace="${name%/*}"
  job="${name#*/}"
  log "waiting for Kueue to admit $name"
  kubectl -n "$namespace" wait "job/$job" --for=jsonpath='{.spec.suspend}'=false --timeout=120s
  wait_for_pods "$namespace" "$job"
done

# Pending jobs go in oldest first, a second apart, so StrictFIFO order is
# the order of the files.
for file in "$HERE"/cluster/jobs/pending/*.yaml; do
  kubectl apply -f "$file"
  sleep 1
done

log "cluster ready: kubectl context kind-$CLUSTER"
