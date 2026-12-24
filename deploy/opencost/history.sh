# Runs inside the Prometheus pod, through deploy/opencost.sh. It takes the metrics that
# OpenCost publishes now, from standard input, and writes them to Prometheus as if they had
# been the same for the last seven whole UTC days, because OpenCost reports costs from its
# stored metrics and a new cluster has none.
set -eu

DATA="${DATA:-/prometheus}"
WORK="$DATA/history"

mkdir -p "$WORK"
trap 'rm -rf "$WORK"' EXIT
# promtool needs a temporary directory, and the pod's root file system is read-only.
export TMPDIR="$WORK"
# What OpenCost's cost queries read. promtool wants each metric's series together.
grep -E '^(container_(cpu|gpu)_allocation|container_memory_allocation_bytes|kube_pod_container_(resource_requests|status_running)|kube_node_status_capacity(_cpu_cores|_memory_bytes)?|node_(cpu|gpu|ram|total)_hourly_cost|node_gpu_count|kubecost_node_is_spot)[{]' \
  | sort >"$WORK/now"
[ -s "$WORK/now" ] || { echo "OpenCost publishes no cost metrics" >&2; exit 1; }

now="$(date +%s)"
today="$((now - now % 86400))"
for days in 7 6 5 4 3 2 1; do
  # Every five minutes, the resolution of OpenCost's queries. The sample at the next midnight
  # belongs to the following day, except on the last one, which needs it to be complete.
  awk -v start="$((today - days * 86400))" -v last="$([ "$days" = 1 ] && echo 86400 || echo 86100)" '
    { value = $NF; sub(/ [^ ]*$/, "")
      for (t = 0; t <= last; t += 300) printf "%s %s %d\n", $0, value, start + t }
    END { print "# EOF" }' "$WORK/now" >"$WORK/day"
  # Prometheus picks up the finished blocks by itself, within about a minute.
  promtool tsdb create-blocks-from openmetrics --quiet "$WORK/day" "$DATA"
done
