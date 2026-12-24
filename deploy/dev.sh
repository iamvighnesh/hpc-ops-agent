#!/usr/bin/env bash
# Run the whole stack locally: build the MCP server, start the API in the
# background, and run the web UI in the foreground. Ctrl+C stops both.
# `make dev` creates the kind clusters first and then runs this script.
#
# Usage: [DB=postgres|cnpg] dev.sh [CLUSTERS_FILE]
#   CLUSTERS_FILE  clusters file for `hpc-ops serve`, relative to the repo root
#                  (default mcp-server/fleet.kind.yaml)
#   DB             where run records go (ADR 0004): unset keeps the JSONL file;
#                  postgres starts a PostgreSQL container (Docker) on 127.0.0.1:5433;
#                  cnpg runs PostgreSQL in the hpc-ops kind cluster with the
#                  CloudNativePG operator and forwards it to 127.0.0.1:5434.
#                  Both keep their data between runs; see docs/postgres-hosting.md.
#
# The model needs credentials: `ant auth login`, or ANTHROPIC_API_KEY. Sign-in turns
# on when the HPC_OPS_OIDC_* settings are exported (docs/sign-in.md).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CLUSTERS="${1:-mcp-server/fleet.kind.yaml}"
API="http://127.0.0.1:8000"
DB="${DB:-}"

log() { printf '==> %s\n' "$*"; }

for tool in go uv npm curl; do
  command -v "$tool" >/dev/null || { echo "dev.sh: $tool is not installed" >&2; exit 1; }
done
[ -f "$ROOT/$CLUSTERS" ] || { echo "dev.sh: no clusters file at $CLUSTERS" >&2; exit 1; }
case "$DB" in
  "" | postgres | cnpg) ;;
  *) echo "dev.sh: DB must be postgres or cnpg, not '$DB'" >&2; exit 1 ;;
esac
if [ -n "$DB" ] && [ -n "${HPC_OPS_DATABASE_URL:-}" ]; then
  echo "dev.sh: HPC_OPS_DATABASE_URL is already set; unset it or leave out DB=$DB" >&2
  exit 1
fi

# Something already listening would answer the readiness check below in place of
# the new API (which then fails to bind), so the UI would talk to an old server.
for port in 8000 5173; do
  if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
    echo "dev.sh: port $port is already in use, perhaps by an earlier make dev." >&2
    echo "        Stop it first, for example: lsof -ti tcp:$port | xargs kill" >&2
    exit 1
  fi
done

# Background processes to stop however this script ends: Ctrl+C, an error, or the UI exiting.
children=()
stop_children() {
  for pid in ${children[@]+"${children[@]}"}; do kill "$pid" 2>/dev/null || true; done
  for pid in ${children[@]+"${children[@]}"}; do wait "$pid" 2>/dev/null || true; done
}
trap stop_children EXIT
trap 'exit 130' INT TERM

# wait_for_port waits up to 30 s for something to listen on 127.0.0.1:PORT.
wait_for_port() {
  for _ in $(seq 1 30); do
    (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null && return
    sleep 1
  done
  echo "dev.sh: nothing is listening on port $1" >&2
  return 1
}

if [ "$DB" = postgres ]; then
  command -v docker >/dev/null || { echo "dev.sh: docker is not installed" >&2; exit 1; }
  # A named volume keeps the runs when the container is removed; data is local only.
  if [ -z "$(docker ps -aq --filter name=^hpcops-dev-db$)" ]; then
    log "creating the PostgreSQL container hpcops-dev-db on 127.0.0.1:5433"
    docker run -d --name hpcops-dev-db -p 127.0.0.1:5433:5432 \
      -e POSTGRES_USER=hpcops -e POSTGRES_PASSWORD=hpcops -e POSTGRES_DB=hpcops \
      -v hpcops-dev-db-data:/var/lib/postgresql postgres:18 >/dev/null
  else
    log "starting the PostgreSQL container hpcops-dev-db"
    docker start hpcops-dev-db >/dev/null
  fi
  for _ in $(seq 1 30); do
    docker exec hpcops-dev-db pg_isready -q -U hpcops -d hpcops && break
    sleep 1
  done
  docker exec hpcops-dev-db pg_isready -q -U hpcops -d hpcops \
    || { echo "dev.sh: PostgreSQL did not start; see docker logs hpcops-dev-db" >&2; exit 1; }
  export HPC_OPS_DATABASE_URL="postgresql://hpcops:hpcops@127.0.0.1:5433/hpcops"
fi

if [ "$DB" = cnpg ]; then
  command -v kubectl >/dev/null || { echo "dev.sh: kubectl is not installed" >&2; exit 1; }
  if (exec 3<>"/dev/tcp/127.0.0.1/5434") 2>/dev/null; then
    echo "dev.sh: port 5434 is already in use; stop the old port-forward first" >&2
    exit 1
  fi
  bash "$ROOT/deploy/cnpg.sh" hpc-ops
  # CloudNativePG keeps the generated password in the hpcops-db-app Secret. libpq reads
  # PGPASSWORD, so it stays out of the URL that the API prints and logs.
  PGPASSWORD="$(kubectl --context kind-hpc-ops -n hpc-ops-db get secret hpcops-db-app \
    -o jsonpath='{.data.password}' | base64 --decode)"
  export PGPASSWORD
  log "forwarding PostgreSQL to 127.0.0.1:5434"
  kubectl --context kind-hpc-ops -n hpc-ops-db port-forward svc/hpcops-db-rw 5434:5432 >/dev/null &
  children+=($!)
  wait_for_port 5434
  export HPC_OPS_DATABASE_URL="postgresql://hpcops@127.0.0.1:5434/hpcops?sslmode=require"
fi

# forward_metrics makes a service of the hpc-ops cluster reachable on LOCAL_PORT, when the
# clusters file reads that port. fleet.kind.yaml does, for GPU metrics and costs.
forward_metrics() {
  local service="$1" local_port="$2" port="$3"
  grep -q "127\.0\.0\.1:$local_port" "$ROOT/$CLUSTERS" || return 0
  command -v kubectl >/dev/null || { echo "dev.sh: kubectl is not installed" >&2; exit 1; }
  if (exec 3<>"/dev/tcp/127.0.0.1/$local_port") 2>/dev/null; then
    echo "dev.sh: port $local_port is already in use; stop the old port-forward first" >&2
    exit 1
  fi
  log "forwarding $service to 127.0.0.1:$local_port"
  kubectl --context kind-hpc-ops -n hpc-ops-metrics port-forward "svc/$service" "$local_port:$port" >/dev/null &
  children+=($!)
  wait_for_port "$local_port"
}
forward_metrics prometheus 9091 9090
forward_metrics opencost 9003 9003

log "building the MCP server"
(cd "$ROOT/mcp-server" && go build -o bin/hpc-ops-mcp ./cmd/server)
export HPC_OPS_MCP_SERVER="$ROOT/mcp-server/bin/hpc-ops-mcp"

if [ ! -d "$ROOT/web/node_modules" ]; then
  log "installing web dependencies"
  (cd "$ROOT/web" && npm ci)
fi

log "starting the API on $API with $CLUSTERS"
(cd "$ROOT/agent" && exec uv run hpc-ops serve --clusters "$ROOT/$CLUSTERS") &
api=$!
children+=("$api")

# /api/health stays open when sign-in is on, unlike every other endpoint.
for _ in $(seq 1 60); do
  curl -sf "$API/api/health" >/dev/null && break
  kill -0 "$api" 2>/dev/null || { echo "dev.sh: the API exited; see its output above" >&2; exit 1; }
  sleep 1
done
curl -sf "$API/api/health" >/dev/null || { echo "dev.sh: the API did not answer within 60 s" >&2; exit 1; }

log "starting the web UI"
cd "$ROOT/web"
npm run dev
