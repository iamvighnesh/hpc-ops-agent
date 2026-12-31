# Development

How to build and test each part. [Quickstart](quickstart.md) runs the whole stack.

## Layout

| Folder | Language | What it holds |
| --- | --- | --- |
| [`mcp-server`](../mcp-server) | Go | The seven tools, the `fake` and `kube` backends, and the simulated scenarios |
| [`agent`](../agent) | Python | The agent loop, the `hpc-ops` command, the HTTP API, the sweep and the run store |
| [`web`](../web) | TypeScript | The web UI ([README](../web/README.md)) |
| [`deploy`](../deploy) | YAML, shell | The Helm chart, the local clusters and the AKS trial |
| [`docs`](.) | Markdown | These pages, the only source of the documentation site |
| [`site`](../site) | JavaScript | What turns `docs` into the site ([README](../site/README.md)) |

## MCP server

```bash
cd mcp-server
go test -race ./...
go build -o bin/hpc-ops-mcp ./cmd/server
```

The server speaks MCP over standard input and output, so another MCP client can use it too. It serves the simulated `default` scenario unless told otherwise:

| Flag | Meaning |
| --- | --- |
| `-clusters FILE` | [Clusters file](reference/clusters-file.md) to serve. The single-cluster flags below are then not allowed |
| `-allow-clusters a,b` | Serve only these clusters. The others are not loaded and need no credentials |
| `-backend fake` or `kube` | A simulated scenario, or the cluster in the kubeconfig |
| `-scenario NAME` | `default`, `backlog`, `spot-storm`, `inference` or `quiet` |
| `-kubeconfig FILE` | Kubeconfig for `kube`. Empty follows kubectl |
| `-pool-label LABEL` | Node label that names a node's pool. `karpenter.sh/nodepool` by default |
| `-cluster-name NAME` | Name to report. The kubeconfig context by default |

On a real cluster, GPUs are the `nvidia.com/gpu` resource, and the job queue comes from Kueue's `v1beta2` objects. A tool without its data returns an error, and `list_clusters` names it in the cluster's `unavailableTools`.

## Agent

```bash
cd agent
uv sync
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run pytest
```

The tests build the Go server and use a scripted model, so they need Go but no API key. The PostgreSQL tests run when `HPC_OPS_TEST_DATABASE_URL` names a database they may empty:

```bash
docker run -d --name hpcops-test-db -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=hpcops_test -p 5432:5432 postgres:18
HPC_OPS_TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/hpcops_test uv run pytest
```

## Web UI

```bash
cd web
npm ci
npm run typecheck
npm test
npm run build
```

## Kube backend against a real API server

```bash
make up
make e2e
```

[Local clusters with kind](local-clusters.md) describes what `make up` creates.

## Documentation

```bash
cd site
npm ci
npm run dev
```

The pages under [Tools](reference/tools/list-clusters.md), [Command line](reference/command-line.md) and [Chart values](reference/chart-values.md) are generated from the code. After a change to a tool, a flag or `values.yaml`, this writes them again, and CI fails when they are out of date:

```bash
(cd mcp-server && go build -o bin/hpc-ops-mcp ./cmd/server)
uv run --project agent python site/scripts/reference.py
```
