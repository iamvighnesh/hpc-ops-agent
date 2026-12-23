# Local development clusters and end-to-end tests. Needs Docker, kind, kubectl and Helm.

.PHONY: up down e2e dev app app-test

## up: create the kind clusters hpc-ops (default scenario) and hpc-ops-dev (quiet scenario)
up:
	bash deploy/up.sh hpc-ops deploy/cluster
	bash deploy/up.sh hpc-ops-dev deploy/cluster-dev

## down: delete both kind clusters
down:
	kind delete cluster --name hpc-ops
	kind delete cluster --name hpc-ops-dev

## dev: create the kind clusters, then run the MCP server build, the API and the web UI (Ctrl+C stops them)
##      DB=postgres keeps runs in a PostgreSQL container; DB=cnpg in CloudNativePG on kind
dev: up
	DB="$(DB)" bash deploy/dev.sh

## e2e: run the MCP server's kube backend tests against the running hpc-ops cluster
e2e:
	cd mcp-server && go test -tags e2e -count=1 ./e2e/...

## app: build the container image and install the Helm chart into the running hpc-ops cluster
##      (export ANTHROPIC_API_KEY first for questions to work); then: make app-test
app:
	bash deploy/app.sh hpc-ops

## app-test: check the installed app: web UI, API, cluster access and read-only permissions
app-test:
	bash deploy/app-test.sh hpc-ops
