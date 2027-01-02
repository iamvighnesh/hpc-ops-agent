#!/usr/bin/env bash
# Check the release that deploy/app.sh installed: the web UI and the API answer through
# port-forward, the pod reads its own cluster, and its service account can only read.
# Makes no model calls.
#
# Usage: app-test.sh [CLUSTER]
#   CLUSTER  kind cluster name (default hpc-ops); the kubectl context is kind-CLUSTER
set -euo pipefail

CLUSTER="${1:-hpc-ops}"
CONTEXT="kind-$CLUSTER"
NAMESPACE=hpc-ops
RELEASE=hpc-ops-agent
PORT="${PORT:-18000}"
URL="http://127.0.0.1:$PORT"

kubectl() { command kubectl --context "$CONTEXT" "$@"; }
ok() { printf 'ok   %s\n' "$*"; }
fail() { printf 'FAIL %s\n' "$*" >&2; exit 1; }

kubectl -n "$NAMESPACE" port-forward "deployment/$RELEASE" "$PORT:8000" >/dev/null &
forward=$!
trap 'kill "$forward" 2>/dev/null || true' EXIT
for _ in $(seq 1 30); do
  curl -sf "$URL/api/health" >/dev/null && break
  kill -0 "$forward" 2>/dev/null || fail "port-forward stopped; is port $PORT in use?"
  sleep 1
done
curl -sf "$URL/api/health" >/dev/null || fail "GET /api/health"
ok "GET /api/health"

curl -sf "$URL/" | grep -q '<title>HPCOps</title>' || fail "GET / is not the web UI"
script="$(curl -sf "$URL/" | grep -o '/assets/main-[^"]*\.js' | head -n 1)"
[ -n "$script" ] || fail "the page names no script"
curl -sf "$URL$script" -o /dev/null || fail "GET $script"
ok "the web UI and its script load"

# 503 until the first sweep has finished.
fleet=""
for _ in $(seq 1 30); do
  fleet="$(curl -sf "$URL/api/fleet")" && break
  sleep 2
done
[ -n "$fleet" ] || fail "GET /api/fleet: no sweep finished; see the pod's log"
printf %s "$fleet" | python3 -c '
import json, sys
name = sys.argv[1]
card = next(c for c in json.load(sys.stdin)["clusters"] if c["name"] == name)
print("     ", json.dumps(card))
assert card["failed"] == [], "tools failed: %s" % card["failed"]
assert card["gpusTotal"], "no GPUs seen, so the pod did not read the nodes"
assert card["pendingWorkloads"] is not None, "no Kueue data"
' "$CONTEXT" || fail "the pod could not read its cluster"
ok "the pod reads nodes, pods and Kueue through its service account"

if kubectl -n hpc-ops-metrics get service prometheus >/dev/null 2>&1; then
  printf %s "$fleet" | python3 -c '
import json, sys
fleet = json.load(sys.stdin)
card = next(c for c in fleet["clusters"] if c["name"] == sys.argv[1])
assert "get_gpu_utilization" not in card["notCovered"], "GPU utilisation is not covered"
' "$CONTEXT" || fail "the pod has no Prometheus setting"
  # A new job has no figure for its first minutes, and sweeps are 5 minutes apart. So call
  # the tool in the pod until every job has one.
  kubectl -n "$NAMESPACE" exec -i "deployment/$RELEASE" -- python - "$CONTEXT" <<'PY' \
    || fail "the pod did not read GPU utilisation from Prometheus"
import asyncio, json, os, sys
from hpc_ops.mcp_tools import McpTools

async def main():
    args = ["-clusters", "/etc/hpc-ops/config/clusters.yaml"]
    async with McpTools(os.environ["HPC_OPS_MCP_SERVER"], args) as tools:
        for _ in range(60):
            out = await tools.call("get_gpu_utilization", {"cluster": sys.argv[1]})
            if not out.is_error and "unmeasured" not in json.loads(out.text):
                break
            await asyncio.sleep(5)
    print("     ", out.text)
    assert not out.is_error, "the tool failed"
    usage = json.loads(out.text)
    assert "unmeasured" not in usage, "some jobs still have no figure"
    idle = {w["workload"]: w["avgUtilPercent"] for w in usage["workloads"] if w["underutilized"]}
    assert idle == {"eval-e": 12}, idle

asyncio.run(main())
PY
  ok "the pod reads GPU utilisation from Prometheus"
fi

if kubectl -n hpc-ops-metrics get service spot-evictions >/dev/null 2>&1; then
  printf %s "$fleet" | python3 -c '
import json, sys
fleet = json.load(sys.stdin)
card = next(c for c in fleet["clusters"] if c["name"] == sys.argv[1])
assert "get_spot_eviction_risk" not in card["notCovered"], "spot evictions are not covered"
details = [item["detail"] for item in fleet["attention"] if item["rule"] == "spot-risk"]
assert details == ["2 evictions across 6 nodes in the last 24 hours"], "%s; the notices last a day, so run make up again" % details
' "$CONTEXT" || fail "the pod did not read spot evictions from Prometheus"
  ok "the pod reads spot evictions from Prometheus"
fi

# No sweep reads costs, so call the tool in the pod, the way a question would.
if kubectl -n hpc-ops-metrics get service opencost >/dev/null 2>&1; then
  kubectl -n "$NAMESPACE" exec -i "deployment/$RELEASE" -- python - "$CONTEXT" <<'PY' \
    || fail "the pod did not read costs from OpenCost"
import asyncio, json, os, sys
from hpc_ops.mcp_tools import McpTools

async def main():
    args = ["-clusters", "/etc/hpc-ops/config/clusters.yaml"]
    async with McpTools(os.environ["HPC_OPS_MCP_SERVER"], args) as tools:
        for _ in range(24):  # Prometheus takes up to a minute to pick up a new history
            out = await tools.call("get_cost_summary", {"cluster": sys.argv[1]})
            if not out.is_error and json.loads(out.text)["daysWithData"] == 7:
                break
            await asyncio.sleep(5)
    print("     ", out.text)
    assert not out.is_error, "the tool failed"
    cost = json.loads(out.text)
    assert cost["daysWithData"] == 7, "less than a week of costs; run make up again"
    assert cost["gpuCost"] == 40320, "the GPU cost is not the scenario's"
    assert "estimates" in cost["note"], "no note about estimates"

asyncio.run(main())
PY
  ok "the pod reads costs from OpenCost"
fi

account="system:serviceaccount:$NAMESPACE:$RELEASE"
can() { kubectl auth can-i "$@" --all-namespaces --as "$account" 2>/dev/null || true; }
[ "$(can list pods)" = yes ] || fail "the service account cannot list pods"
for denied in "delete pods" "create pods" "patch nodes" "list secrets" "get secrets" \
  "update workloads.kueue.x-k8s.io" "create pods/exec"; do
  # shellcheck disable=SC2086  # a verb and a resource
  [ "$(can $denied)" = no ] || fail "the service account can $denied"
done
ok "the service account can only read"
