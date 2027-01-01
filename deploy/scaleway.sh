#!/usr/bin/env bash
# Try the published release on one real GPU: a Scaleway Kubernetes cluster with a single NVIDIA
# L4 node. Costs money from `up` until `down`.
#
# Usage: scaleway.sh COMMAND
#   check  show the GPU node's price and stock, and any cluster left over; creates nothing
#   up     create the cluster, then install Kueue, Prometheus and the app; safe to run again
#   gpu    compare the agent's GPU utilisation with nvidia-smi, for a job that holds a GPU idle
#          and for a busy one, and ask the agent two questions
#   down   delete the cluster, its disks and its private network
#
# Needs Scaleway's CLI, signed in with `scw init`, and ANTHROPIC_API_KEY exported during `up`.
# ZONE (default fr-par-2) and NODE_TYPE (default L4-1-24G) change the node. GPU_MINUTES (default
# 10) is how long `gpu` measures each job. The kubeconfig and the evidence go to OUT (default
# ~/hpc-ops-scaleway), so the usual kubeconfig is left alone.
set -euo pipefail

KUEUE_VERSION=v0.21.2
OUT="${OUT:-$HOME/hpc-ops-scaleway}"
# `up` saves its zone, so that `down` looks for the cluster in the right place.
ZONE="${ZONE:-$(cat "$OUT/zone" 2>/dev/null || echo fr-par-2)}"
REGION="${ZONE%-*}"
NODE_TYPE="${NODE_TYPE:-L4-1-24G}"
GPU_MINUTES="${GPU_MINUTES:-10}"
CLUSTER=hpc-ops-scaleway
OWNER_TAG=hpc-ops-agent-gpu-test
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

kubectl() { command kubectl --kubeconfig "$OUT/kubeconfig" "$@"; }
log() { printf '==> %s\n' "$*"; }
fail() { printf 'scaleway.sh: %s\n' "$*" >&2; exit 1; }

# again COMMAND... runs a command up to five times, because one lost connection to the cluster
# must not end a test that takes half an hour.
again() {
  for attempt in 1 2 3 4; do
    ! "$@" || return 0
    log "that failed, trying again ($attempt of 4)" >&2
    sleep 10
  done
  "$@"
}

# cluster_id prints the ID of the cluster that this script created, if there is one.
cluster_id() {
  local clusters
  clusters="$(scw k8s cluster list region="$REGION" name="$CLUSTER" -o json)" \
    || fail "Scaleway did not list the clusters; sign in first: scw init"
  jq -r --arg name "$CLUSTER" --arg tag "$OWNER_TAG" \
    '[.[]? | select(.name == $name and (.tags | index($tag)))][0].id // empty' <<<"$clusters"
}

check() {
  local types type id
  types="$(scw instance server-type list zone="$ZONE" -o json)" \
    || fail "Scaleway did not list the node types; sign in first: scw init"
  type="$(jq -c --arg name "$NODE_TYPE" '[.[] | select(.name == $name)][0] // empty' <<<"$types")"
  [ -n "$type" ] || fail "Scaleway has no $NODE_TYPE in $ZONE"
  log "$NODE_TYPE in $ZONE"
  jq . <<<"$type"
  id="$(cluster_id)"
  if [ -n "$id" ]; then log "cluster $CLUSTER exists and costs money"; else log "no cluster $CLUSTER"; fi
}

# gpus prints how many GPUs the nodes offer to pods.
gpus() {
  kubectl get nodes -o jsonpath='{range .items[*]}{.status.allocatable.nvidia\.com/gpu}{"\n"}{end}' | awk '{ n += $1 } END { print n + 0 }'
}

# operator_exporter prints the address of the GPU operator's dcgm-exporter, if it runs one.
operator_exporter() {
  kubectl get services -A --field-selector metadata.name=nvidia-dcgm-exporter \
    -o jsonpath='{range .items[*]}{.metadata.name}.{.metadata.namespace}.svc:{.spec.ports[0].port}{"\n"}{end}' | head -n 1
}

up() {
  local version id exporter=""
  [ -n "${ANTHROPIC_API_KEY:-}" ] || fail "export ANTHROPIC_API_KEY first; the test asks the agent questions"
  version="$(awk '$1 == "version:" {print $2}' "$ROOT/deploy/chart/Chart.yaml")"
  mkdir -p "$OUT"
  printf '%s\n' "$ZONE" >"$OUT/zone"

  id="$(cluster_id)"
  trap '[ $? -eq 0 ] || echo "scaleway.sh: up did not finish. Run it again, or run: bash deploy/scaleway.sh down" >&2' EXIT
  if [ -z "$id" ]; then
    log "creating cluster $CLUSTER with one $NODE_TYPE node in $ZONE"
    scw k8s cluster create name="$CLUSTER" region="$REGION" tags.0="$OWNER_TAG" \
      pools.0.name=gpu pools.0.node-type="$NODE_TYPE" pools.0.size=1 pools.0.zone="$ZONE" pools.0.labels.pool=gpu \
      pools.0.root-volume-type=sbs_5k pools.0.root-volume-size=100GB -o json >"$OUT/cluster.json"
    id="$(cluster_id)"
    [ -n "$id" ] || fail "Scaleway does not list the new cluster yet"
  fi
  log "waiting for the cluster and its node, which takes several minutes"
  scw k8s cluster wait "$id" wait-for-pools=true timeout=20m region="$REGION" >/dev/null
  (umask 077 && scw k8s kubeconfig get "$id" region="$REGION" >"$OUT/kubeconfig")
  kubectl wait node --all --for=condition=Ready --timeout=300s

  # First, because installing the driver can restart the node's containers.
  log "waiting for NVIDIA's GPU operator to install the driver"
  for attempt in $(seq 1 180); do
    [ "$(gpus)" -eq 0 ] || break
    if [ "$attempt" -eq 180 ]; then
      kubectl get pods -A >&2
      fail "the node offers no GPU after 15 minutes"
    fi
    sleep 5
  done

  log "installing Kueue $KUEUE_VERSION"
  kubectl apply --server-side --force-conflicts -f "https://github.com/kubernetes-sigs/kueue/releases/download/$KUEUE_VERSION/manifests.yaml" >/dev/null
  kubectl -n kueue-system rollout status deployment/kueue-controller-manager --timeout=300s

  log "installing Prometheus"
  kubectl create namespace hpc-ops-metrics --dry-run=client -o yaml | kubectl apply -f -
  exporter="$(operator_exporter)"
  if [ -z "$exporter" ]; then
    log "the GPU operator has no dcgm-exporter, so adding one"
    kubectl apply -f "$ROOT/deploy/scaleway/dcgm-exporter.yaml"
    kubectl -n hpc-ops-metrics rollout status daemonset/dcgm-exporter --timeout=300s
    exporter=dcgm-exporter:9400
  fi
  sed "s/EXPORTER/$exporter/" "$ROOT/deploy/scaleway/prometheus.yml" \
    | kubectl -n hpc-ops-metrics create configmap prometheus --from-file=prometheus.yml=/dev/stdin --dry-run=client -o yaml \
    | kubectl apply -f -
  kubectl apply -f "$ROOT/deploy/gpu-metrics/prometheus.yaml"
  kubectl -n hpc-ops-metrics rollout restart deployment/prometheus >/dev/null # reads its config at start
  kubectl -n hpc-ops-metrics rollout status deployment/prometheus --timeout=300s
  for attempt in $(seq 1 60); do
    ! query 'DCGM_FI_DEV_FB_FREE or DCGM_FI_DEV_FB_FREE_BYTES' | jq -e '.data.result | length > 0' >/dev/null || break
    [ "$attempt" -lt 60 ] || fail "Prometheus has no GPU metrics from $exporter after 5 minutes"
    sleep 5
  done

  log "installing the app, version $version, from GHCR"
  kubectl create namespace hpc-ops --dry-run=client -o yaml | kubectl apply -f -
  # Through stdin, so the key never shows up in the process list.
  printf %s "$ANTHROPIC_API_KEY" \
    | kubectl -n hpc-ops create secret generic hpc-ops-model \
      --from-file=api-key=/dev/stdin --dry-run=client -o yaml \
    | kubectl apply -f - >/dev/null
  helm upgrade --install hpc-ops-agent oci://ghcr.io/iamvighnesh/charts/hpc-ops-agent --version "$version" \
    --kubeconfig "$OUT/kubeconfig" --namespace hpc-ops \
    --set "clusters[0].name=$CLUSTER,clusters[0].backend=kube,clusters[0].provider=scaleway" \
    --set "clusters[0].region=$REGION,clusters[0].poolLabel=pool" \
    --set "clusters[0].prometheus.url=http://prometheus.hpc-ops-metrics.svc:9090" \
    --set model.apiKeySecret.name=hpc-ops-model >/dev/null
  kubectl -n hpc-ops rollout status deployment/hpc-ops-agent --timeout=300s
  log "ready; it costs money until: bash deploy/scaleway.sh down"
}

# query PROMQL asks Prometheus through the Kubernetes API.
query() {
  kubectl get --raw "/api/v1/namespaces/hpc-ops-metrics/services/prometheus:9090/proxy/api/v1/query?query=$(jq -rn --arg q "$1" '$q | @uri')"
}

# history FILE saves the last day of GPU metrics.
history() { query '{__name__=~"DCGM_FI_DEV_(GPU_UTIL|FB_).*"}[1d]' >"$1"; }

# tools FILE prints what the agent's tools return, and saves it.
tools() {
  kubectl -n hpc-ops exec -i deployment/hpc-ops-agent -- python - "$CLUSTER" <<'PY' | tee "$1"
import asyncio, os, sys
from hpc_ops.mcp_tools import McpTools

async def main():
    args = ["-clusters", "/etc/hpc-ops/config/clusters.yaml"]
    async with McpTools(os.environ["HPC_OPS_MCP_SERVER"], args) as tools:
        for name in ("get_cluster_summary", "get_nodepool_status", "get_job_queue", "get_gpu_utilization"):
            out = await tools.call(name, {"cluster": sys.argv[1]})
            print(f"-- {name}{' FAILED' if out.is_error else ''}\n{out.text}")

asyncio.run(main())
PY
}

# measure JOB DIR waits for the job's pod, reads nvidia-smi in it every 15 seconds for GPU_MINUTES,
# and then shows what the tools return.
measure() {
  local pod="" n missed=0
  for attempt in $(seq 1 60); do
    pod="$(kubectl -n team-gpu get pods -l "job-name=$1" --field-selector status.phase=Running -o jsonpath='{.items[*].metadata.name}')" || true
    [ -z "$pod" ] || break
    if [ "$attempt" -eq 60 ]; then
      kubectl -n team-gpu describe workloads,pods >&2
      fail "job $1 did not start within 10 minutes"
    fi
    sleep 10
  done
  log "reading nvidia-smi in $1 for $GPU_MINUTES minutes"
  for n in $(seq 1 $((GPU_MINUTES * 4))); do
    if kubectl -n team-gpu exec "$pod" -- nvidia-smi \
      --query-gpu=timestamp,name,utilization.gpu,memory.used,memory.total --format=csv,noheader,nounits; then
      missed=0
    else
      missed=$((missed + 1))
      [ "$missed" -lt 5 ] || fail "five readings in a row failed"
      log "one reading failed, carrying on" >&2
    fi
    [ "$n" -eq $((GPU_MINUTES * 4)) ] || sleep 15
  done >"$2/$1-nvidia-smi.csv"
  [ -s "$2/$1-nvidia-smi.csv" ] || fail "no reading of nvidia-smi worked"
  sleep 60 # dcgm-exporter and Prometheus are up to a minute behind
  awk -F', ' -v job="$1" '{ util += $3; used += $4; total += $5 }
    END { printf "nvidia-smi, %s: %.1f%% busy, %.1f%% of memory used, %d readings\n", job, util / NR, 100 * used / total, NR }' \
    "$2/$1-nvidia-smi.csv" | tee "$2/$1-average.txt"
  again tools "$2/$1-tools.txt"
}

# ask DIR NAME QUESTION asks the agent, and saves the answer and the run record.
ask() {
  local record
  record="/data/$2-$(date -u +%H%M%S).jsonl"
  log "asking the agent: $3"
  kubectl -n hpc-ops exec deployment/hpc-ops-agent -- hpc-ops ask "$3" \
    --clusters /etc/hpc-ops/config/clusters.yaml --record "$record" | tee "$1/$2-answer.txt" || return 1
  again kubectl -n hpc-ops exec deployment/hpc-ops-agent -- cat "$record" >"$1/$2-run.jsonl"
}

gpu() {
  local dir
  dir="$OUT/gpu-$(date -u +%Y%m%dT%H%M%SZ)"
  mkdir -p "$dir"
  again kubectl version -o json >"$dir/version.json"
  # Waits for the old pods to go, so that none of them is measured.
  again kubectl -n team-gpu delete job notebook train --ignore-not-found --cascade=foreground # from an earlier run

  log "one job holds the GPU idle, and a second one waits for it"
  # Kueue's webhook can answer a few seconds after its rollout is done.
  for attempt in $(seq 1 30); do
    ! kubectl apply -f "$ROOT/deploy/scaleway/notebook.yaml" >"$OUT/kueue.log" 2>&1 || break
    [ "$attempt" -lt 30 ] || { cat "$OUT/kueue.log" >&2; fail "Kueue does not accept the queue"; }
    sleep 4
  done
  again kubectl -n team-gpu wait job/notebook --for=jsonpath='{.spec.suspend}'=false --timeout=120s
  again kubectl apply -f "$ROOT/deploy/scaleway/train.yaml"
  measure notebook "$dir"
  again ask "$dir" pending "Why is train still pending?"
  again ask "$dir" waste "Which GPUs are we paying for but not using?"

  log "ending the idle job, so that the busy one gets the GPU"
  again kubectl -n team-gpu delete job notebook --ignore-not-found --cascade=foreground
  measure train "$dir"
  # Prometheus goes away with the cluster.
  again history "$dir/history.json"
  log "saved in $dir"
}

down() {
  local id answer
  id="$(cluster_id)"
  [ -n "$id" ] || { log "cluster $CLUSTER is already gone"; return; }
  read -r -p "Delete cluster $CLUSTER ($id) and everything in it? (y/n) " answer
  [ "$answer" = y ] || fail "nothing was deleted"
  log "deleting the cluster, its disks and its private network"
  scw k8s cluster delete "$id" with-additional-resources=true region="$REGION" --wait >/dev/null
  id="$(cluster_id)"
  [ -z "$id" ] || fail "cluster $CLUSTER is still there"
  rm -f "$OUT/kubeconfig" "$OUT/zone"
  log "deleted. What is left in $ZONE, which should be nothing:"
  scw instance server list zone="$ZONE"
  scw block volume list zone="$ZONE"
  # The CLI makes a network for each cluster. An empty one costs nothing.
  scw vpc private-network list region="$REGION" tags.0=created-along-with-k8s-cluster
}

command="${1:-}"
case "$command" in
  check | up | gpu | down) ;;
  *) fail "usage: scaleway.sh check|up|gpu|down" ;;
esac
for tool in scw jq kubectl helm; do
  command -v "$tool" >/dev/null || fail "$tool is not installed"
done
[ "$command" != gpu ] || [ -f "$OUT/kubeconfig" ] || fail "run scaleway.sh up first"
"$command"
