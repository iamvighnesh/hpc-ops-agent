package tools

import (
	"context"
	"fmt"
	"strings"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/clusters"
)

// NodePoolStatusInput optionally narrows the result to one pool.
type NodePoolStatusInput struct {
	ClusterArg
	Pool string `json:"pool,omitempty" jsonschema:"name of one node pool; omit to return all pools"`
}

// PoolStatus is one pool's state plus the free GPUs the scheduler can use.
type PoolStatus struct {
	backend.NodePoolStatus
	// GPUFreeOnReadyNodes is free capacity on Ready nodes only. Free GPUs
	// on a NotReady node count in gpuCapacity but cannot take new pods.
	GPUFreeOnReadyNodes int `json:"gpuFreeOnReadyNodes"`
}

// NodePoolStatusOutput wraps the list, because MCP structured output must be a JSON object.
type NodePoolStatusOutput struct {
	ClusterField
	AsOf  time.Time    `json:"asOf"`
	Pools []PoolStatus `json:"pools"`
}

func addNodePoolStatus(s *mcp.Server, reg *clusters.Registry) {
	mcp.AddTool(s, &mcp.Tool{
		Name: "get_nodepool_status",
		Description: "Return detailed status for node pools: instance type, spot or on-demand, total and ready nodes, " +
			"GPU capacity versus GPUs allocated to pods, and gpuFreeOnReadyNodes, the free GPUs the scheduler can actually use. " +
			"notReadyNodes lists each node that is not Ready, with its reason, since when, and its GPUs; " +
			"free GPUs on those nodes are not usable. Pass a pool name to get one pool.",
		Annotations: &mcp.ToolAnnotations{ReadOnlyHint: true},
	}, forCluster(reg, nodePoolStatusHandler))
}

func nodePoolStatusHandler(b backend.Backend) mcp.ToolHandlerFor[NodePoolStatusInput, NodePoolStatusOutput] {
	return func(ctx context.Context, _ *mcp.CallToolRequest, in NodePoolStatusInput) (*mcp.CallToolResult, NodePoolStatusOutput, error) {
		pools, err := b.NodePools(ctx)
		if err != nil {
			return nil, NodePoolStatusOutput{}, fmt.Errorf("read node pools: %w", err)
		}
		if in.Pool != "" {
			pools, err = pickPool(pools, in.Pool)
			if err != nil {
				return nil, NodePoolStatusOutput{}, err
			}
		}
		out := NodePoolStatusOutput{AsOf: b.Now(), Pools: make([]PoolStatus, 0, len(pools))}
		for _, p := range pools {
			out.Pools = append(out.Pools, poolStatus(p))
		}
		return nil, out, nil
	}
}

func pickPool(pools []backend.NodePoolStatus, name string) ([]backend.NodePoolStatus, error) {
	names := make([]string, 0, len(pools))
	for _, p := range pools {
		if p.Name == name {
			return []backend.NodePoolStatus{p}, nil
		}
		names = append(names, p.Name)
	}
	return nil, fmt.Errorf("pool %q not found; available pools: %s", name, strings.Join(names, ", "))
}

// poolStatus subtracts the free GPUs on NotReady nodes from the pool's
// free GPUs, and always returns a list, so an empty one reads as "none".
func poolStatus(p backend.NodePoolStatus) PoolStatus {
	free := p.GPUCapacity - p.GPUAllocated
	for _, n := range p.NotReadyNodes {
		free -= n.GPUCapacity - n.GPUAllocated
	}
	if p.NotReadyNodes == nil {
		p.NotReadyNodes = []backend.NotReadyNode{}
	}
	return PoolStatus{NodePoolStatus: p, GPUFreeOnReadyNodes: max(free, 0)}
}
