# Local development cluster and end-to-end tests. Needs Docker, kind and kubectl.

CLUSTER := hpc-ops

.PHONY: up down e2e

## up: create the kind cluster with KWOK GPU nodes, Kueue and scenario jobs
up:
	bash deploy/up.sh

## down: delete the kind cluster
down:
	kind delete cluster --name $(CLUSTER)

## e2e: run the MCP server's kube backend tests against the running cluster
e2e:
	cd mcp-server && go test -tags e2e -count=1 ./e2e/...
