# Local development clusters and end-to-end tests. Needs Docker, kind and kubectl.

.PHONY: up down e2e

## up: create the kind clusters hpc-ops (default scenario) and hpc-ops-dev (quiet scenario)
up:
	bash deploy/up.sh hpc-ops deploy/cluster
	bash deploy/up.sh hpc-ops-dev deploy/cluster-dev

## down: delete both kind clusters
down:
	kind delete cluster --name hpc-ops
	kind delete cluster --name hpc-ops-dev

## e2e: run the MCP server's kube backend tests against the running hpc-ops cluster
e2e:
	cd mcp-server && go test -tags e2e -count=1 ./e2e/...
