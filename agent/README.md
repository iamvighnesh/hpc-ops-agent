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

Each run is appended as one JSON line to `runs/runs.jsonl` (change with `--record`, turn off with `--no-record`). A record holds the settings, outcome, answer, token usage, and every model turn and tool call. The `runs/` folder is not committed.
