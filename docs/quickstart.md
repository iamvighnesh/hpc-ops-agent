# Quickstart

Run the API and the web UI on a laptop against five simulated clusters. This needs no cloud account, Docker or GPU.

## Before starting

| Needed | Why |
| --- | --- |
| [Go](https://go.dev/dl/), the version in `mcp-server/go.mod` | Builds the MCP server |
| [uv](https://docs.astral.sh/uv/) | Runs the Python agent and API |
| [Node.js](https://nodejs.org/) 22 with npm | Runs the web UI |
| Model credentials | `ant auth login`, or `ANTHROPIC_API_KEY`. The fleet view works without them, but questions fail |

## Start it

```bash
git clone https://github.com/iamvighnesh/hpc-ops-agent
cd hpc-ops-agent
bash deploy/dev.sh mcp-server/fleet.example.yaml
```

The script builds the MCP server, starts the API on port 8000, waits until it answers, and runs the web UI. Ctrl+C stops everything.

The web UI is at <http://localhost:5173>. The fleet cards appear after the first sweep.

## Ask a question

On the `train-uksouth` card, one job has waited for three hours. **Investigate** on that finding asks about it, or the same question can be typed:

```text
Why is rl-sweep-1 still pending?
```

Each tool call shows up while the agent works, and the answer follows. Every question is a real agent run, so it calls the Claude API and costs tokens.

## Ask from the command line

```bash
(cd mcp-server && go build -o bin/hpc-ops-mcp ./cmd/server)
export HPC_OPS_MCP_SERVER="$PWD/mcp-server/bin/hpc-ops-mcp"
cd agent
uv run hpc-ops ask "Why is rl-sweep-1 still pending?"
```

The answer goes to standard output, and tool calls and token usage go to standard error. With no other flags, the data comes from the simulated `default` scenario.

## Next steps

- [Asking questions](asking-questions.md) shows how to scope a question and what the agent refuses.
- [Local clusters with kind](local-clusters.md) swaps the simulated files for real Kubernetes API servers.
- [Install with Helm](deployment.md) puts the app on a cluster.
