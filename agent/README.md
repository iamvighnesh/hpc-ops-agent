# hpc-ops agent service

Python agent orchestrator for hpc-ops-agent. It connects to the Go MCP server in `../mcp-server` over stdio and answers HPC and GPU cluster operations questions.

## Development

```bash
uv sync
uv run ruff format --check .
uv run ruff check .
uv run pytest
```
