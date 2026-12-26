#!/usr/bin/env bash
# Create one local cluster: kind for the system pool, KWOK for simulated GPU
# nodes, Kueue for the job queue, jobs mirroring a scenario and, when the
# scenario has them, fake GPU metrics and spot evictions in Prometheus and costs
# in OpenCost. Safe to run again: an existing cluster is reused, and its jobs are
# left alone while they match the scenario and recreated when they do not.
#
# Usage: up.sh [CLUSTER] [MANIFESTS]
#   CLUSTER    kind cluster name (default hpc-ops); the kubectl context is kind-CLUSTER
#   MANIFESTS  directory with nodes.yaml, kueue.yaml and jobs/{admitted,pending}
#              (default deploy/cluster)
#
# Every kubectl call names the context, so the current context is left alone.
set -euo pipefail

KWOK_VERSION=v0.8.0
KUEUE_VERSION=v0.21.2
HERE="$(cd "$(dirname "$0")" && pwd)"
CLUSTER="${1:-hpc-ops}"
MANIFESTS="${2:-$HERE/cluster}"
CONTEXT="kind-$CLUSTER"

# A cluster may have no pending jobs, so empty globs expand to nothing.
shopt -s nullglob

kubectl() { command kubectl --context "$CONTEXT" "$@"; }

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
  log "creating kind cluster $CLUSTER from $MANIFESTS"
  # --name overrides the name in kind.yaml, so every cluster shares one layout.
  kind create cluster --name "$CLUSTER" --config "$HERE/kind.yaml" --wait 120s
fi

log "installing KWOK $KWOK_VERSION"
kubectl apply -f "https://github.com/kubernetes-sigs/kwok/releases/download/$KWOK_VERSION/kwok.yaml"
# stage-fast also completes Job pods as soon as they run, which would end the
# simulated jobs and free their GPUs and quota. Leave that stage out rather than
# delete it afterwards: even a second of it finishes jobs from an earlier run.
curl -fsSL "https://github.com/kubernetes-sigs/kwok/releases/download/$KWOK_VERSION/stage-fast.yaml" \
  | awk '
      /^---/ { if (!skip) printf "%s", doc; doc = ""; skip = 0 }
      { doc = doc $0 "\n" }
      /^  name: pod-complete$/ { skip = 1 }
      END { if (!skip) printf "%s", doc }' \
  | kubectl apply -f -
kubectl delete stage pod-complete --ignore-not-found
kubectl -n kube-system rollout status deployment/kwok-controller --timeout=180s

log "installing Kueue $KUEUE_VERSION"
kubectl apply --server-side -f "https://github.com/kubernetes-sigs/kueue/releases/download/$KUEUE_VERSION/manifests.yaml"
kubectl -n kueue-system rollout status deployment/kueue-controller-manager --timeout=300s

log "adding simulated GPU nodes"
kubectl apply -f "$MANIFESTS/nodes.yaml"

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
kubectl apply -f "$MANIFESTS/kueue.yaml"

has_gpu_metrics() { grep -q "run.ai/simulated-gpu-node-pool:" "$MANIFESTS/nodes.yaml"; }

# Before the jobs, because the metrics cover only pods that start afterwards.
if has_gpu_metrics; then
  bash "$HERE/gpu-metrics.sh" "$CLUSTER"
fi

# finish runs once the jobs are in place, because the cost history covers the pods that run.
finish() {
  if has_gpu_metrics; then
    # In this order, because the second one restarts Prometheus.
    bash "$HERE/spot-evictions.sh" "$CLUSTER"
    bash "$HERE/opencost.sh" "$CLUSTER"
  fi
  log "cluster ready: kubectl context $CONTEXT"
}

# job_state prints a job's state: missing, finished, pending (suspended, waiting
# for quota) or admitted.
job_state() {
  local state
  state="$(kubectl get -f "$1" --ignore-not-found \
    -o jsonpath='{.spec.suspend} {.status.conditions[?(@.status=="True")].type}')"
  case "$state" in
    "") echo missing ;;
    *Complete* | *Failed*) echo finished ;;
    true*) echo pending ;;
    *) echo admitted ;;
  esac
}

# annotations prints the pod annotations that set a job's fake GPU metrics. The
# arguments go to kubectl.
annotations() {
  kubectl "$@" -o jsonpath='{.spec.template.metadata.annotations.run\.ai/simulated-gpu-utilization} {.spec.template.metadata.annotations.gpu-fraction}'
}

# jobs_match_scenario checks that every job is where its folder says, and that it
# reports the scenario's GPU metrics.
jobs_match_scenario() {
  local want file state
  for want in admitted pending; do
    for file in "$MANIFESTS/jobs/$want"/*.yaml; do
      state="$(job_state "$file")"
      if [ "$state" != "$want" ]; then
        log "$(basename "$file" .yaml) is $state, not $want"
        return 1
      fi
      if [ "$(annotations get -f "$file")" != "$(annotations create --dry-run=client -f "$file")" ]; then
        log "$(basename "$file" .yaml) has other GPU metrics than its file"
        return 1
      fi
    done
  done
}

# Applying a job again would set suspend back to true, which stops a running job
# and leaves a finished one suspended for good. So existing jobs are either all
# kept or all replaced. Replacing them one by one would not do: a pending job may
# already hold the quota that a finished one gave up.
if jobs_match_scenario; then
  log "jobs already match the scenario"
  finish
  exit 0
fi
log "creating the scenario's jobs from scratch"
job_files=()
for file in "$MANIFESTS"/jobs/admitted/*.yaml "$MANIFESTS"/jobs/pending/*.yaml; do
  job_files+=(-f "$file")
done
kubectl delete "${job_files[@]}" --ignore-not-found --cascade=foreground --timeout=120s

# Admitted jobs go in one at a time, so Kueue assigns flavors in the same
# order every run and the GPU placement matches the scenario.
for file in "$MANIFESTS"/jobs/admitted/*.yaml; do
  name="$(kubectl apply -f "$file" -o jsonpath='{.metadata.namespace}/{.metadata.name}')"
  namespace="${name%/*}"
  job="${name#*/}"
  log "waiting for Kueue to admit $name"
  kubectl -n "$namespace" wait "job/$job" --for=jsonpath='{.spec.suspend}'=false --timeout=120s
  wait_for_pods "$namespace" "$job"
done

# Pending jobs go in oldest first, a second apart, so StrictFIFO order is
# the order of the files.
for file in "$MANIFESTS"/jobs/pending/*.yaml; do
  kubectl apply -f "$file"
  sleep 1
done

finish
