#!/usr/bin/env bash
# Try the published release on a small AKS cluster without GPUs: real spot nodes, a real
# eviction notice and real Azure prices. Costs money from `up` until `down`.
#
# Usage: aks.sh COMMAND
#   check   show the subscription and its quota; creates nothing
#   sizes   list the sizes for the system node that the subscription has quota for
#   up      create the cluster, then install Kueue, the recorder, Prometheus, OpenCost and
#           the app; safe to run again
#   evict   ask Azure to evict one spot node, and wait until the recorder has the notice
#   report  show what the agent's tools return, and OpenCost's prices next to Azure's
#   down    delete the resource group and everything in it
#
# LOCATION (default uksouth) and RESOURCE_GROUP (default hpc-ops-aks) can be set. The kubeconfig
# and the evidence go to OUT (default ~/hpc-ops-aks), so the usual kubeconfig is left alone.
# SYSTEM_SIZE, SPOT_SIZE and SPOT_NODES change the nodes, for a subscription with little quota:
# `check` and `up` read them. One spot node is enough for the eviction test.
# With ANTHROPIC_API_KEY exported during `up`, questions work too.
set -euo pipefail

KUEUE_VERSION=v0.21.2
LOCATION="${LOCATION:-uksouth}"
GROUP="${RESOURCE_GROUP:-hpc-ops-aks}"
OUT="${OUT:-$HOME/hpc-ops-aks}"
CLUSTER=hpc-ops-aks
SYSTEM_SIZE="${SYSTEM_SIZE:-Standard_D4as_v5}" # 4 vCPUs: AKS's own pods, Kueue and the app
SPOT_SIZE="${SPOT_SIZE:-Standard_D2as_v5}"
SPOT_NODES="${SPOT_NODES:-2}"
OWNER_TAG=hpc-ops-agent-aks-test
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# x64 sizes with room for the system pods, that a new subscription may use.
SYSTEM_SKUS="[?capabilities[?name=='vCPUs' && value=='4'] && capabilities[?name=='MemoryGB' && value=='16'] && capabilities[?name=='CpuArchitectureType' && value=='x64'] && !(restrictions[?type=='Location'])].[name, family]"
SPOT_LABEL=kubernetes.azure.com/scalesetpriority=spot

kubectl() { command kubectl --kubeconfig "$OUT/kubeconfig" "$@"; }
log() { printf '==> %s\n' "$*"; }
fail() { printf 'aks.sh: %s\n' "$*" >&2; exit 1; }

# usage_of NAME prints "used limit" of one quota, whatever the case of its name.
usage_of() {
  awk -F'\t' -v name="$1" 'tolower($1) == tolower(name) { print $2, $3 }' <<<"$usage"
}

check() {
  local id policy offer_ok=1 ok=1 name need used limit restricted
  id="$(az account show --query id -o tsv)" || fail "sign in first: az login"
  log "subscription: $(az account show --query name -o tsv)"
  policy="$(az rest --method get --url "https://management.azure.com/subscriptions/$id?api-version=2022-12-01" \
    --query subscriptionPolicies.quotaId -o tsv)"
  log "offer: $policy"
  # Spot nodes need an Enterprise Agreement, pay-as-you-go, sponsored or partner (CSP) offer:
  # https://learn.microsoft.com/azure/virtual-machines/spot-vms
  case "$policy" in
    MSDN_* | MSDNDevTest_* | MPN_* | FreeTrial_* | AzureForStudents_* | DreamSpark_* | AzurePass_* | AzureInOpen_*)
      echo "FAIL this offer (Visual Studio, dev/test or free credit) is not on Azure's list for spot nodes"
      offer_ok="" ;;
    *) echo "ok   the offer is not one of those known to lack spot nodes" ;;
  esac
  [ -n "$offer_ok" ] || fail "use a standard pay-as-you-go subscription, not a dev/test one: az account set --subscription NAME"
  # A new subscription has none of these yet, and Azure shows no quota without the first.
  for name in Microsoft.Compute Microsoft.Network Microsoft.ContainerService; do
    if [ "$(az provider show --namespace "$name" --query registrationState -o tsv)" != Registered ]; then
      fail "this subscription does not have $name yet: az provider register --wait --namespace $name"
    fi
  done
  read_usage
  # The node sizes name their own quotas. Spot nodes of every size share one.
  local size family vcpus system_family="" system_vcpus=0 spot_vcpus=0
  for size in "$SYSTEM_SIZE" "$SPOT_SIZE"; do
    read -r family vcpus restricted <<<"$(az vm list-skus --location "$LOCATION" --size "$size" \
      --resource-type virtualMachines --all -o tsv --query "[?name=='$size'].[family, capabilities[?name=='vCPUs'].value | [0], restrictions[?type=='Location'].reasonCode | [0]]")" || true
    if [ -z "${vcpus:-}" ]; then
      fail "Azure has no size $size in $LOCATION"
    elif [ -n "$restricted" ] && [ "$restricted" != None ]; then
      echo "FAIL $size in $LOCATION: $restricted"
      ok=""
    else
      echo "ok   $size is offered in $LOCATION"
    fi
    if [ "$size" = "$SYSTEM_SIZE" ]; then system_family="$family" system_vcpus="$vcpus"; fi
    if [ "$size" = "$SPOT_SIZE" ]; then spot_vcpus="$vcpus"; fi
  done
  while read -r name need; do
    read -r used limit <<<"$(usage_of "$name")" || true
    if [ -z "${limit:-}" ]; then
      echo "WARN no quota named $name in $LOCATION"
    elif [ $((limit - used)) -ge "$need" ]; then
      echo "ok   $name: needs $need vCPUs, $((limit - used)) of $limit free"
    else
      echo "FAIL $name: needs $need vCPUs, $((limit - used)) of $limit free"
      ok=""
    fi
  done <<EOF
cores $system_vcpus
$system_family $system_vcpus
lowPriorityCores $((spot_vcpus * SPOT_NODES))
EOF
  [ -n "$ok" ] || fail "ask for more quota, set SPOT_NODES=1, pick another SYSTEM_SIZE (aks.sh sizes) or another LOCATION"
}

read_usage() {
  usage="$(az vm list-usage --location "$LOCATION" --query "[].[name.value, currentValue, limit]" -o tsv)"
}

sizes() {
  local size family used limit found=""
  read_usage
  log "sizes in $LOCATION with 4 vCPUs, 16 GiB and enough quota for one system node"
  while read -r size family; do
    read -r used limit <<<"$(usage_of "$family")" || true
    if [ -n "${limit:-}" ] && [ $((limit - used)) -ge 4 ]; then
      echo "$size  ($family: $((limit - used)) of $limit free)"
      found=1
    fi
  done <<<"$(az vm list-skus --location "$LOCATION" --resource-type virtualMachines -o tsv --query "$SYSTEM_SKUS")"
  [ -n "$found" ] || echo "none; ask for quota, or try another LOCATION"
}

up() {
  local version
  version="$(awk '$1 == "version:" {print $2}' "$ROOT/deploy/chart/Chart.yaml")"
  mkdir -p "$OUT"

  if [ "$(az group exists --name "$GROUP")" = true ]; then
    owned || fail "resource group $GROUP exists and this script did not create it; set RESOURCE_GROUP"
  else
    check
    log "creating resource group $GROUP in $LOCATION"
    az group create --name "$GROUP" --location "$LOCATION" --tags "purpose=$OWNER_TAG" -o none
  fi
  trap '[ $? -eq 0 ] || echo "aks.sh: up did not finish. Run it again, or run: bash deploy/aks.sh down" >&2' EXIT
  if ! az aks show --resource-group "$GROUP" --name "$CLUSTER" -o none 2>/dev/null; then
    log "creating AKS cluster $CLUSTER, which takes about five minutes"
    az aks create --resource-group "$GROUP" --name "$CLUSTER" --location "$LOCATION" --tier free \
      --nodepool-name system --node-count 1 --node-vm-size "$SYSTEM_SIZE" --node-osdisk-size 64 \
      --enable-managed-identity --no-ssh-key -o none
  fi
  if ! az aks nodepool show --resource-group "$GROUP" --cluster-name "$CLUSTER" --name spot -o none 2>/dev/null; then
    log "adding $SPOT_NODES spot nodes"
    az aks nodepool add --resource-group "$GROUP" --cluster-name "$CLUSTER" --name spot \
      --priority Spot --eviction-policy Delete --spot-max-price -1 \
      --node-count "$SPOT_NODES" --node-vm-size "$SPOT_SIZE" --node-osdisk-size 64 -o none
  fi
  az aks get-credentials --resource-group "$GROUP" --name "$CLUSTER" --file "$OUT/kubeconfig" --overwrite-existing
  # An evicted spot node does not come back by itself.
  if [ "$(spot_nodes)" -lt "$SPOT_NODES" ]; then
    log "scaling the spot pool to $SPOT_NODES"
    az aks nodepool scale --resource-group "$GROUP" --cluster-name "$CLUSTER" --name spot --node-count "$SPOT_NODES" -o none
    [ "$(spot_nodes)" -ge "$SPOT_NODES" ] || echo "WARN the spot pool has $(spot_nodes) of $SPOT_NODES nodes"
  fi
  kubectl wait node --all --for=condition=Ready --timeout=300s

  log "installing Kueue $KUEUE_VERSION"
  # AKS adds its own namespaceSelector to every webhook, which a second apply would conflict with.
  kubectl apply --server-side --force-conflicts -f "https://github.com/kubernetes-sigs/kueue/releases/download/$KUEUE_VERSION/manifests.yaml" >/dev/null
  kubectl -n kueue-system rollout status deployment/kueue-controller-manager --timeout=300s

  log "installing the recorder, Prometheus and OpenCost"
  kubectl create namespace hpc-ops-metrics --dry-run=client -o yaml | kubectl apply -f -
  kubectl kustomize "$ROOT/deploy/aks" --load-restrictor LoadRestrictionsNone | kubectl apply -f -
  for name in spot-evictions prometheus opencost; do
    kubectl -n hpc-ops-metrics rollout status "deployment/$name" --timeout=300s
  done

  log "adding the queue and a job on the spot nodes"
  # Kueue's webhook can answer a few seconds after its rollout is done. A running job stays as
  # it is on a second run, because applying it again would suspend it.
  if [ "$(kubectl -n team-batch get job spot-worker -o jsonpath='{.spec.suspend}' 2>/dev/null)" != false ]; then
    for attempt in $(seq 1 30); do
      ! kubectl apply -f "$ROOT/deploy/aks/kueue.yaml" >"$OUT/kueue.log" 2>&1 || break
      [ "$attempt" -lt 30 ] || { cat "$OUT/kueue.log" >&2; fail "Kueue does not accept the queue"; }
      sleep 4
    done
  fi

  log "installing the app, version $version, from GHCR"
  kubectl create namespace hpc-ops --dry-run=client -o yaml | kubectl apply -f -
  local model=()
  if [ -n "${ANTHROPIC_API_KEY:-}" ]; then
    # Through stdin, so the key never shows up in the process list.
    printf %s "$ANTHROPIC_API_KEY" \
      | kubectl -n hpc-ops create secret generic hpc-ops-model \
        --from-file=api-key=/dev/stdin --dry-run=client -o yaml \
      | kubectl apply -f - >/dev/null
    model=(--set model.apiKeySecret.name=hpc-ops-model)
  fi
  helm upgrade --install hpc-ops-agent oci://ghcr.io/iamvighnesh/charts/hpc-ops-agent --version "$version" \
    --kubeconfig "$OUT/kubeconfig" --namespace hpc-ops \
    --set "clusters[0].name=$CLUSTER,clusters[0].backend=kube,clusters[0].provider=azure" \
    --set "clusters[0].region=$LOCATION,clusters[0].poolLabel=kubernetes.azure.com/agentpool" \
    --set "clusters[0].prometheus.url=http://prometheus.hpc-ops-metrics.svc:9090" \
    --set "clusters[0].prometheus.spotEvictions=true" \
    --set "clusters[0].opencost.url=http://opencost.hpc-ops-metrics.svc:9003" \
    ${model[@]+"${model[@]}"} >/dev/null
  kubectl -n hpc-ops rollout status deployment/hpc-ops-agent --timeout=300s
  log "ready; it costs money until: bash deploy/aks.sh down"
}

spot_nodes() { kubectl get nodes -l "$SPOT_LABEL" -o name | grep -c . || true; }

metrics_of() { kubectl get --raw "/api/v1/namespaces/hpc-ops-metrics/services/$1/proxy/metrics"; }

evict() {
  local node id notice="" recorded=""
  node="$(kubectl get nodes -l "$SPOT_LABEL" -o jsonpath='{.items[0].metadata.name}' 2>/dev/null)" \
    || fail "no spot node is left; wait for AKS to add one, or scale the spot pool"
  id="$(kubectl get node "$node" -o jsonpath='{.spec.providerID}')"
  log "asking Azure to evict $node at $(date -u +%H:%M:%SZ)"
  az vmss simulate-eviction --ids "${id#azure://}" -o none
  log "waiting up to 40 minutes for the notice"
  for _ in $(seq 1 480); do
    if [ -z "$notice" ]; then
      notice="$(kubectl get events -A -o json --field-selector "involvedObject.kind=Node,involvedObject.name=$node,reason=PreemptScheduled" \
        | tee "$OUT/notice.json" | grep '"reason"' || true)"
      [ -z "$notice" ] || log "AKS posted PreemptScheduled at $(date -u +%H:%M:%SZ), saved in $OUT/notice.json"
    fi
    recorded="$(metrics_of spot-evictions:8889 | grep "^hpc_ops_spot_evictions_total{.*k8s_node_name=\"$node\"" || true)"
    [ -z "$recorded" ] || break
    if ! kubectl get node "$node" >/dev/null 2>&1; then
      kubectl get events -A --field-selector "involvedObject.name=$node" >"$OUT/node-events.txt" 2>&1 || true
      fail "$node went away without a recorded notice; its events are in $OUT/node-events.txt"
    fi
    sleep 5
  done
  [ -n "$recorded" ] || fail "no notice within 40 minutes"
  # The tool reads Prometheus, which collects from the recorder every 15 seconds.
  for attempt in $(seq 1 12); do
    ! kubectl get --raw "/api/v1/namespaces/hpc-ops-metrics/services/prometheus:9090/proxy/api/v1/query?query=hpc_ops_spot_evictions_total" \
      | grep "\"k8s_node_name\":\"$node\"" >/dev/null || break
    [ "$attempt" -lt 12 ] || fail "Prometheus does not collect from the recorder"
    sleep 5
  done
  kubectl get events -A --field-selector "involvedObject.name=$node" | tee "$OUT/node-events.txt"
  printf '%s\n' "$recorded" | tee "$OUT/recorded.txt"
  log "the recorder and Prometheus have the eviction of $node"
}

report() {
  # One folder per run, because a spot node's price is gone once the node is.
  local dir
  dir="$OUT/report-$(date -u +%Y%m%dT%H%M%SZ)"
  mkdir -p "$dir"
  log "OpenCost's price per node hour, next to Azure's price list (USD)"
  for attempt in $(seq 1 24); do # OpenCost looks prices up after it starts
    ! metrics_of opencost:9003 | grep '^node_total_hourly_cost{' >"$dir/node-prices.txt" || break
    [ "$attempt" -lt 24 ] || fail "OpenCost has no node prices"
    sleep 5
  done
  # In the app's pod, because a proxy on the way out of an office network can break Python here.
  kubectl -n hpc-ops exec -i deployment/hpc-ops-agent -- python -c "$(cat "$ROOT/deploy/aks/prices.py")" \
    <"$dir/node-prices.txt" | tee "$dir/prices.txt"
  log "what the agent's tools return"
  kubectl -n hpc-ops exec -i deployment/hpc-ops-agent -- python - "$CLUSTER" <<'PY' | tee "$dir/tools.txt"
import asyncio, os, sys
from hpc_ops.mcp_tools import McpTools

async def main():
    args = ["-clusters", "/etc/hpc-ops/config/clusters.yaml"]
    async with McpTools(os.environ["HPC_OPS_MCP_SERVER"], args) as tools:
        for name in ("get_cluster_summary", "get_nodepool_status", "get_job_queue",
                     "get_spot_eviction_risk", "get_gpu_utilization", "get_cost_summary"):
            out = await tools.call(name, {"cluster": sys.argv[1]})
            print(f"-- {name}{' FAILED' if out.is_error else ''}\n{out.text}")

asyncio.run(main())
PY
  log "saved in $dir"
}

# owned succeeds when this script created the resource group.
owned() { [ "$(az group show --name "$GROUP" --query tags.purpose -o tsv)" = "$OWNER_TAG" ]; }

down() {
  [ "$(az group exists --name "$GROUP")" = true ] || { log "resource group $GROUP is already gone"; return; }
  owned || fail "this script did not create resource group $GROUP, so it does not delete it"
  log "deleting resource group $GROUP and everything in it, which takes a few minutes"
  az group delete --name "$GROUP" # asks first
  [ "$(az group exists --name "$GROUP")" = false ] || fail "resource group $GROUP is still there"
  rm -f "$OUT/kubeconfig"
  log "deleted; nothing costs money any more"
}

command="${1:-}"
case "$command" in
  check | sizes | up | evict | report | down) ;;
  *) fail "usage: aks.sh check|sizes|up|evict|report|down" ;;
esac
for tool in az kubectl helm; do
  command -v "$tool" >/dev/null || fail "$tool is not installed"
done
case "$command" in
  evict | report) [ -f "$OUT/kubeconfig" ] || fail "run aks.sh up first" ;;
esac
"$command"
