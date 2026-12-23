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

Each run is appended as one JSON line to `runs/runs.jsonl` (change with `--record`, turn off with `--no-record`). A record holds the settings, mode, outcome, answer, token usage, and every model turn and tool call. In multi mode it also lists each sub-agent run with its question, answer, usage and messages, and the top-level usage is the total for all agents. The `runs/` folder is not committed.

To keep runs in PostgreSQL instead, so that several API replicas share one history, set `HPC_OPS_DATABASE_URL` to a standard connection URI, for example `postgresql://hpcops:PASSWORD@db.example.com:5432/hpcops?sslmode=verify-full`. Any supported PostgreSQL version works, managed or self-hosted (CI tests 18): the store uses only core SQL and `jsonb` ([ADR 0004](../docs/adr/0004-run-storage.md)). A remote host without `sslmode=require`, `verify-ca` or `verify-full` is refused. On start the agent applies the numbered SQL files in `src/hpc_ops/migrations/` that the database has not seen, recorded in `schema_migrations`. The user-id key stays in the folder of `--record` unless `HPC_OPS_USER_KEY_FILE` names a key file that every replica mounts from one secret. [docs/postgres-hosting.md](../docs/postgres-hosting.md) covers managed and self-hosted PostgreSQL and the shared key.

To move existing runs into PostgreSQL, import the JSONL file once. Runs already in the database are skipped, so the import can be repeated, and if the database refuses any record, nothing is added:

```bash
HPC_OPS_DATABASE_URL=postgresql://... uv run hpc-ops runs import runs/runs.jsonl
```

`hpc-ops runs export` writes every run as JSON Lines, oldest first, from the store in use: PostgreSQL when `HPC_OPS_DATABASE_URL` is set, otherwise `--record`. agent-evals grades the output the same way as `runs.jsonl`. Records exported from PostgreSQL hold the same values, but their keys come back in a different order, because `jsonb` does not keep key order.

```bash
uv run hpc-ops runs export --output runs-export.jsonl
```

With sign-in on, each run records an opaque `userId`, and a signed-in user can erase their own runs from Settings in the UI. To erase someone's runs for them, give their OIDC issuer (the `iss` claim of their token) and subject: the `oid` claim when the token has one, as Microsoft Entra ID tokens do, otherwise `sub`. The API uses the same claims. The command finds their `userId` with the same key the API uses, from `HPC_OPS_USER_KEY_FILE` or beside `--record`, and never creates a key. Without `--yes` it only counts the runs:

```bash
uv run hpc-ops runs erase --issuer https://login.microsoftonline.com/TENANT_ID/v2.0 --subject SUBJECT
uv run hpc-ops runs erase --issuer https://login.microsoftonline.com/TENANT_ID/v2.0 --subject SUBJECT --yes
```

Erasing deletes the stored runs only. Exports, eval fixtures and database backups taken earlier keep their copies.

The PostgreSQL tests run when `HPC_OPS_TEST_DATABASE_URL` names a database they may empty:

```bash
docker run -d --name hpcops-test-db -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=hpcops_test -p 5432:5432 postgres:18
HPC_OPS_TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/hpcops_test uv run pytest
```

## Prompt caching

Prompt caching is on by default. Each model request marks two cache breakpoints with the 5-minute TTL: one on the system prompt, which caches the tool definitions and the system prompt together, and the request-level automatic breakpoint, which caches the conversation so far. Later turns of the same question then read that prefix from the cache instead of paying full input price for it. In multi mode each agent has its own system prompt, so each gets its own cache entry. `--no-prompt-cache` sends requests without breakpoints, on `ask` and on `serve`.

The run record's `settings.promptCache` says which way a run went, and its usage, like the `chat` spans, has `cacheReadInputTokens` and `cacheCreationInputTokens`. A cache write costs 1.25 times the input price and a read a fraction of it, so a question that ends after a single model call costs slightly more with caching on.

## HTTP API

`hpc-ops serve` runs the same agent behind an HTTP API for the web UI. It takes the same flags as `ask`, plus `--host` (default `127.0.0.1`) and `--port` (default `8000`). Every request uses the settings the server was started with; a request chooses only its question and mode.

```bash
uv run hpc-ops serve
curl -N http://127.0.0.1:8000/api/ask -H 'content-type: application/json' -d '{"question": "Why is rl-sweep-1 still pending?"}'
```

`--web-dir DIR` (or `HPC_OPS_WEB_DIR`) also serves the built web UI, `web/dist` after `npm run build`, on the same port, which is how the [container image](../docs/deployment.md) runs. `GET /api/health` reports only that the API is up, and its version. `POST /api/ask` takes `{"question": "...", "mode": "single"}` (questions of 1 to 4,000 characters; mode `single` or `multi`) and streams server-sent events:

| Event | When | Data |
| --- | --- | --- |
| `run` | First | `runId`, `mode`, `model`, `backend` |
| `tool` | After each tool call | `agent`, `name`, `arguments`, `isError` |
| `answer` | Last, on success | `runId`, `outcome`, `answer`, `turns`, `usage`, `recorded` |
| `error` | Last, on failure | `message` |

Runs are recorded exactly as with `ask`. Closing the connection cancels the run and stops its MCP server process. Without sign-in ([docs/sign-in.md](../docs/sign-in.md)) the API refuses to listen anywhere but this machine.

## Tracing

Runs are traced with OpenTelemetry when an OTLP endpoint is set; otherwise nothing is exported. Each run is one trace: an `invoke_agent hpc-ops` span, a `chat <model>` span per model call with token usage, and an `execute_tool <name>` span per tool call, named after the [GenAI semantic conventions](https://github.com/open-telemetry/semantic-conventions-genai). In multi mode, the run span is `invoke_agent orchestrator`, and each sub-agent adds its own `invoke_agent <name>` span under the orchestrator's `execute_tool ask_<name>` span. Prompts and answers are not put on spans; the agent span's `gen_ai.conversation.id` is the run record's `runId`. Under each `chat` span, the `anthropic` SDK adds its own `anthropic.messages.create` span with retries and HTTP status but no content. The agent turns off the SDK's trace propagation, so no trace ids are sent to the Anthropic API.

The trace continues into the MCP server. Under each `execute_tool` span, the `mcp` client library adds an `MCP send tools/call <name>` span and puts its W3C `traceparent` in the request's `_meta`, as [SEP-414](https://modelcontextprotocol.io/seps/414-request-meta) describes. The server, service `hpc-ops-mcp`, reads it and adds a `tools/call <name>` span as its child. The agent passes its `OTEL_*` variables on to the server process, so one `export` traces both.

To view traces locally, run the [Grafana LGTM](https://grafana.com/docs/opentelemetry/docker-lgtm/) development image and point the agent at it. The `export` lasts only for the current terminal session.

```bash
docker run -d --name lgtm -p 3000:3000 -p 4317:4317 -p 4318:4318 grafana/otel-lgtm
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318
uv run hpc-ops ask "Why is rl-sweep-1 still pending?"
```

The stack takes up to a minute to start; `docker ps --filter name=lgtm` shows `healthy` when it is ready, and `docker logs lgtm` shows why if it is not.

To find a run's trace in Grafana:

1. Open http://localhost:3000/explore and sign in as `admin` / `admin`.
2. Choose the **Tempo** data source; Explore may open on another one.
3. Use the **TraceQL** query type with `{ resource.service.name = "hpc-ops" }`, or `{ span.gen_ai.conversation.id = "<runId>" }` for one run, and a time range that covers the run.
4. Open a trace to see the `invoke_agent` span with its `chat` and `execute_tool` spans, and the server's `tools/call` spans below them; token counts are under span attributes. `{ resource.service.name = "hpc-ops-mcp" }` finds the server's spans.

The image is for development only. Stop and remove it with `docker rm -f lgtm`; its data is not kept.
