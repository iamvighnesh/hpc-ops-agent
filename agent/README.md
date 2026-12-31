# hpc-ops agent service

Python agent orchestrator for hpc-ops-agent. It connects to the Go MCP server in `../mcp-server` over stdio and answers HPC and GPU cluster operations questions.

## Development

```bash
uv sync
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run pytest
```

## Usage

Each question calls the Claude API and is billed to the signed-in account.

```bash
(cd ../mcp-server && go build -o bin/hpc-ops-mcp ./cmd/server)
ant auth login   # or set ANTHROPIC_API_KEY
export HPC_OPS_MCP_SERVER="$PWD/../mcp-server/bin/hpc-ops-mcp"
uv run hpc-ops ask "Why is rl-sweep-1 still pending?"
```

Tool calls and token usage are printed to stderr and the answer to stdout. The cluster data comes from the simulated `default` scenario; choose another with `--scenario`.

By default one agent with all seven tools answers. Its prompt tells it to call `list_clusters` first and to name the cluster next to every figure. With `--mode multi`, an orchestrator with no tools of its own delegates to two sub-agents and writes the answer from their reports: `cluster-health` (cluster summary, node pools, spot eviction risk) and `workload-and-cost` (job queue, GPU utilisation, cost). Both also get `list_clusters`. Each sub-agent gets its own `--max-turns` budget, and stderr names the agent that made each tool call.

```bash
uv run hpc-ops ask --mode multi "Why is rl-sweep-1 still pending?"
```

Each run is appended as one JSON line to `runs/runs.jsonl`, or kept in PostgreSQL when `HPC_OPS_DATABASE_URL` is set. The `runs/` folder is not committed.

## More

| Topic | Where |
| --- | --- |
| Every command and flag | [Command line](../docs/reference/command-line.md) |
| `hpc-ops serve` and its endpoints | [HTTP API](../docs/reference/http-api.md) |
| What a run record holds; exporting, importing and erasing runs | [Run record](../docs/reference/run-record.md) |
| Running PostgreSQL for the records | [Run records in PostgreSQL](../docs/postgres-hosting.md) |
| The two modes and prompt caching | [Single and multi-agent](../docs/agent-modes.md) |
| OpenTelemetry traces | [Tracing](../docs/tracing.md) |
| The PostgreSQL tests | [Development](../docs/development.md#agent) |
