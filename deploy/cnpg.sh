#!/usr/bin/env bash
# Install the CloudNativePG operator in a kind cluster and create the hpcops-db
# PostgreSQL cluster from deploy/postgres/cluster.yaml. Safe to run again.
#
# Usage: cnpg.sh [CLUSTER]
#   CLUSTER  kind cluster name (default hpc-ops); the kubectl context is kind-CLUSTER
set -euo pipefail

CNPG_VERSION=1.31.0
HERE="$(cd "$(dirname "$0")" && pwd)"
CONTEXT="kind-${1:-hpc-ops}"

kubectl() { command kubectl --context "$CONTEXT" "$@"; }
log() { printf '==> %s\n' "$*"; }

log "installing CloudNativePG $CNPG_VERSION"
kubectl apply --server-side -f \
  "https://raw.githubusercontent.com/cloudnative-pg/cloudnative-pg/release-${CNPG_VERSION%.*}/releases/cnpg-$CNPG_VERSION.yaml"
kubectl -n cnpg-system rollout status deployment/cnpg-controller-manager --timeout=300s

# The rollout can finish a few seconds before the operator's webhook answers, so
# retry the apply quietly until it is accepted.
log "creating the hpcops-db PostgreSQL cluster"
for attempt in $(seq 1 30); do
  if kubectl apply -f "$HERE/postgres/cluster.yaml" >/dev/null 2>&1; then
    break
  fi
  [ "$attempt" -lt 30 ] || kubectl apply -f "$HERE/postgres/cluster.yaml"
  sleep 2
done
kubectl -n hpc-ops-db wait cluster/hpcops-db --for=condition=Ready --timeout=300s
