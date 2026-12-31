# Tracing

Runs are traced with OpenTelemetry when an OTLP endpoint is set. Without one, nothing is exported.

## Turn it on

```bash
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318
```

The agent passes its `OTEL_*` variables on to the MCP server process, so one `export` traces both. In the Helm chart the variable goes into `extraEnv`:

```yaml
extraEnv:
  - name: OTEL_EXPORTER_OTLP_ENDPOINT
    value: http://otel-collector.monitoring.svc:4318
```

The export uses OTLP over HTTP, port 4318 by default.

## What a trace holds

Each run is one trace across both processes, named after the [GenAI semantic conventions](https://github.com/open-telemetry/semantic-conventions-genai):

| Span | Service | One for each |
| --- | --- | --- |
| `invoke_agent hpc-ops` | `hpc-ops` | Run. In multi mode it is `invoke_agent orchestrator`, with one `invoke_agent <name>` span for each specialist |
| `chat <model>` | `hpc-ops` | Model call, with token usage |
| `anthropic.messages.create` | `hpc-ops` | Request to the Anthropic API, with retries and HTTP status |
| `execute_tool <name>` | `hpc-ops` | Tool call |
| `MCP send tools/call <name>` | `hpc-ops` | Request from the MCP client |
| `tools/call <name>` | `hpc-ops-mcp` | Request that the MCP server handles |

- **No content:** prompts and answers are not put on spans. The [run record](reference/run-record.md) holds them, and `gen_ai.conversation.id` on the agent span is the record's `runId`.
- **Across processes:** the MCP client puts its W3C `traceparent` in the request's `_meta`, as [SEP-414](https://modelcontextprotocol.io/seps/414-request-meta) describes, and the server starts its span as a child.
- **Not to Anthropic:** the agent turns off the SDK's trace propagation, so no trace ids are sent to the Anthropic API.

## View traces locally

The [Grafana LGTM](https://grafana.com/docs/opentelemetry/docker-lgtm/) development image collects and shows traces in one container. The `export` lasts only for the current terminal session.

```bash
docker run -d --name lgtm -p 3000:3000 -p 4317:4317 -p 4318:4318 grafana/otel-lgtm
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318
cd agent
uv run hpc-ops ask "Why is rl-sweep-1 still pending?"
```

The stack takes up to a minute to start. `docker ps --filter name=lgtm` shows `healthy` when it is ready, and `docker logs lgtm` shows why if it is not.

To find a run's trace in Grafana:

1. Open <http://localhost:3000/explore> and sign in as `admin` / `admin`.
2. Choose the **Tempo** data source. Explore may open on another one.
3. Use the **TraceQL** query type with `{ resource.service.name = "hpc-ops" }`, or `{ span.gen_ai.conversation.id = "<runId>" }` for one run, and a time range that covers the run.
4. Open a trace to see the spans of the agent, with the server's `tools/call` spans below them. Token counts are under span attributes.

The image is for development only. `docker rm -f lgtm` stops and removes it, and its data is not kept.
