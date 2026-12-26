#!/usr/bin/env bash
# Install the spot eviction recorder in a kind cluster and post an eviction notice for each of
# the two nodes that the default scenario lost in its last day. The recorder is the one a real
# cluster uses; the notices are made up, and no node goes away. Safe to run again.
#
# Usage: spot-evictions.sh CLUSTER
#   CLUSTER  kind cluster name; the kubectl context is kind-CLUSTER
#
# Run it before Prometheus restarts (deploy/opencost.sh): the recorder starts afresh here, and
# an old Prometheus would keep the notices of the run before and count those evictions twice.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
CONTEXT="kind-$1"
NAMESPACE=hpc-ops-metrics
NODES=(gpu-spot-3 gpu-spot-5)

kubectl() { command kubectl --context "$CONTEXT" "$@"; }
log() { printf '==> %s\n' "$*"; }

log "installing the spot eviction recorder"
kubectl apply -f "$HERE/spot-evictions/collector.yaml"
kubectl -n "$NAMESPACE" rollout restart deployment/spot-evictions
kubectl -n "$NAMESPACE" rollout status deployment/spot-evictions --timeout=300s

# post_notice creates the event that AKS posts on a node when Azure is about to take it back.
post_notice() {
  local now
  now="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  kubectl create -f - >/dev/null <<EOF
apiVersion: v1
kind: Event
metadata: {generateName: $1., namespace: default}
involvedObject: {apiVersion: v1, kind: Node, name: $1, uid: $1}
type: Warning
reason: PreemptScheduled
message: Made-up eviction notice from deploy/spot-evictions.sh
source: {component: deploy-spot-evictions, host: $1}
firstTimestamp: $now
lastTimestamp: $now
count: 1
EOF
}

recorded() {
  kubectl get --raw "/api/v1/namespaces/$NAMESPACE/services/spot-evictions:8889/proxy/metrics" \
    | grep "^hpc_ops_spot_evictions_total{.*k8s_node_name=\"$1\"" >/dev/null
}

# The recorder can be ready a moment before its watch is, so post again until it has seen the
# notice. Notices for one node within ten minutes count as one eviction.
for node in "${NODES[@]}"; do
  log "posting a made-up eviction notice for $node"
  for attempt in $(seq 1 12); do
    post_notice "$node"
    sleep 5
    ! recorded "$node" || break
    if [ "$attempt" -eq 12 ]; then
      echo "the recorder does not see events; see: kubectl --context $CONTEXT -n $NAMESPACE logs deployment/spot-evictions" >&2
      exit 1
    fi
  done
done
