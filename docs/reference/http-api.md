# HTTP API

`hpc-ops serve` runs the agent behind an HTTP API, on `127.0.0.1:8000` by default. The [web UI](../../web/README.md) uses nothing else. [Command line](command-line.md) lists the flags.

```bash
cd agent
uv run hpc-ops serve --clusters ../mcp-server/fleet.example.yaml
```

## Endpoints

| Method and path | What it does |
| --- | --- |
| `GET /api/health` | Reports that the API is up, and its version. Always open |
| `GET /api/auth/config` | Tells the web UI whether sign-in is on, and if so the provider's issuer and name, the web app's client id and the scopes to ask for. Always open |
| `GET /api/settings` | Returns the run settings, whether runs are recorded, the sweep interval, sign-in, the agent commit and the SHA-256 of both prompts |
| `GET /api/fleet` | Returns the latest [fleet sweep](../fleet-sweep.md): a card for each cluster and the attention items |
| `GET /api/clusters` | Lists the clusters, as `list_clusters` reports them |
| `POST /api/ask` | Asks a question and streams the run |
| `GET /api/runs` | Lists recorded runs, newest first |
| `GET /api/runs/{runId}` | Returns one recorded run: the answer, usage, settings, provenance, and each tool call with its output |
| `DELETE /api/runs/mine` | Erases the runs that the signed-in person asked |

## Access

With [sign-in](../sign-in.md) off, `serve` listens only on its own machine. With it on, every endpoint except the two marked "always open" needs an access token in `Authorization: Bearer TOKEN`.

## Ask a question

`POST /api/ask` takes a JSON body:

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `question` | string | Yes | 1 to 4,000 characters |
| `mode` | string | No | `single` (default) or `multi` |
| `clusters` | list of strings | No | Scopes the run to these clusters. Up to 50 names, each once. Without it the run covers every cluster |

```bash
curl -N localhost:8000/api/ask -H 'content-type: application/json' \
  -d '{"question": "Why is rl-sweep-1 still pending?", "clusters": ["train-uksouth"]}'
```

The response is a stream of server-sent events:

| Event | When | Data |
| --- | --- | --- |
| `run` | First | `runId`, `mode`, `model`, `backend`, `clusters` |
| `tool_start` | When a tool call begins | `id`, `agent`, `name`, `arguments` |
| `tool` | When that call ends | `id`, `agent`, `name`, `arguments`, `isError` |
| `answer` | Last, on success | `runId`, `outcome`, `answer`, `turns`, `usage`, `recorded` |
| `error` | Last, on failure | `message` |

Closing the connection cancels the run and stops its MCP server process.

## List runs

`GET /api/runs` takes these query parameters:

| Parameter | Meaning |
| --- | --- |
| `q` | Keeps runs whose question or cluster names contain this text. Up to 200 characters |
| `limit` | Runs in a page, 50 by default |
| `before` | The `next` value of the previous page |
| `mine` | `true` keeps the runs that the signed-in person asked. Needs sign-in |

The runs come from the file that `--record` names, or from PostgreSQL when `HPC_OPS_DATABASE_URL` is set. That includes runs from `hpc-ops ask`. A malformed line in the file is skipped with a warning.

## Erase runs

`DELETE /api/runs/mine?dryRun=true` only counts the runs that match. `DELETE /api/runs/mine?confirm=erase` deletes them.

## Status codes

| Code | Meaning |
| --- | --- |
| 400 | `mine`, or erasing, without sign-in; or erasing without `confirm=erase` |
| 401 | Sign-in is on, and the token is missing, expired or not valid |
| 403 | The token is valid but lacks the required scope |
| 404 | No run has that id, or recording or the sweep is off |
| 422 | The request body or a parameter is not valid, or it names an unknown cluster. The stream has not started |
| 503 | The first sweep has not finished (with `Retry-After`), the MCP server could not list its clusters, or the provider's signing keys could not be read |
