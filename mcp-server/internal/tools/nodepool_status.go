package tools

import (
	"context"
	"fmt"
	"strings"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
)

// NodePoolStatusInput optionally narrows the result to one pool.
type NodePoolStatusInput struct {
	Pool string `json:"pool,omitempty" jsonschema:"name of one node pool; omit to return all pools"`
}

// NodePoolStatusOutput wraps the list, because MCP structured output must be a JSON object.
type NodePoolStatusOutput struct {
	Pools []backend.NodePoolStatus `json:"pools"`
}

func addNodePoolStatus(s *mcp.Server, b backend.Backend) {
	mcp.AddTool(s, &mcp.Tool{
		Name:        "get_nodepool_status",
		Description: "Return detailed status for node pools: instance type, spot or on-demand, total and ready nodes, and GPU capacity versus GPUs allocated to pods. Pass a pool name to get one pool.",
		Annotations: &mcp.ToolAnnotations{ReadOnlyHint: true},
	}, nodePoolStatusHandler(b))
}

func nodePoolStatusHandler(b backend.Backend) mcp.ToolHandlerFor[NodePoolStatusInput, NodePoolStatusOutput] {
	return func(ctx context.Context, _ *mcp.CallToolRequest, in NodePoolStatusInput) (*mcp.CallToolResult, NodePoolStatusOutput, error) {
		pools, err := b.NodePools(ctx)
		if err != nil {
			return nil, NodePoolStatusOutput{}, fmt.Errorf("read node pools: %w", err)
		}
		if in.Pool == "" {
			return nil, NodePoolStatusOutput{Pools: pools}, nil
		}
		names := make([]string, 0, len(pools))
		for _, p := range pools {
			if p.Name == in.Pool {
				return nil, NodePoolStatusOutput{Pools: []backend.NodePoolStatus{p}}, nil
			}
			names = append(names, p.Name)
		}
		return nil, NodePoolStatusOutput{}, fmt.Errorf("pool %q not found; available pools: %s", in.Pool, strings.Join(names, ", "))
	}
}
