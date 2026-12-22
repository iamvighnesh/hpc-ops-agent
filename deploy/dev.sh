#!/usr/bin/env bash
# Run the whole stack locally: build the MCP server, start the API in the
# background, and run the web UI in the foreground. Ctrl+C stops both.
# `make dev` creates the kind clusters first and then runs this script.
#
# Usage: dev.sh [CLUSTERS_FILE]
#   CLUSTERS_FILE  clusters file for `hpc-ops serve`, relative to the repo root
#                  (default mcp-server/fleet.kind.yaml)
#
# The model needs credentials: `ant auth login`, or ANTHROPIC_API_KEY. Sign-in turns
# on when the HPC_OPS_OIDC_* settings are exported (docs/sign-in.md).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CLUSTERS="${1:-mcp-server/fleet.kind.yaml}"
API="http://127.0.0.1:8000"

log() { printf '==> %s\n' "$*"; }

for tool in go uv npm curl; do
  command -v "$tool" >/dev/null || { echo "dev.sh: $tool is not installed" >&2; exit 1; }
done
[ -f "$ROOT/$CLUSTERS" ] || { echo "dev.sh: no clusters file at $CLUSTERS" >&2; exit 1; }

# Something already listening would answer the readiness check below in place of
# the new API (which then fails to bind), so the UI would talk to an old server.
for port in 8000 5173; do
  if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
    echo "dev.sh: port $port is already in use, perhaps by an earlier make dev." >&2
    echo "        Stop it first, for example: lsof -ti tcp:$port | xargs kill" >&2
    exit 1
  fi
done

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
# Stop the API however this script ends: Ctrl+C, an error, or the UI exiting.
trap 'kill "$api" 2>/dev/null || true; wait "$api" 2>/dev/null || true' EXIT
trap 'exit 130' INT TERM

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
