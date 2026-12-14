// Package tools registers the MCP tools exposed by the server.
package tools

import (
	"context"
	"fmt"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
)

// ClusterSummaryInput is empty: the tool reads the cluster the server is connected to.
type ClusterSummaryInput struct{}

// Register adds every tool to the server, all backed by b.
func Register(s *mcp.Server, b backend.Backend) {
	mcp.AddTool(s, &mcp.Tool{
		Name:        "get_cluster_summary",
		Description: "Return the Kubernetes version, node count and node pools (with GPU count and spot flag) of the cluster.",
		Annotations: &mcp.ToolAnnotations{ReadOnlyHint: true},
	}, clusterSummaryHandler(b))
}

func clusterSummaryHandler(b backend.Backend) mcp.ToolHandlerFor[ClusterSummaryInput, backend.ClusterSummary] {
	return func(ctx context.Context, _ *mcp.CallToolRequest, _ ClusterSummaryInput) (*mcp.CallToolResult, backend.ClusterSummary, error) {
		summary, err := b.ClusterSummary(ctx)
		if err != nil {
			return nil, backend.ClusterSummary{}, fmt.Errorf("read cluster summary: %w", err)
		}
		return nil, summary, nil
	}
}
