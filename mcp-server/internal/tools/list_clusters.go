package tools

import (
	"context"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/clusters"
)

// ListClustersInput is empty: the tool lists every cluster this server serves.
type ListClustersInput struct{}

// ListClustersOutput lists the clusters other tools accept.
type ListClustersOutput struct {
	Clusters []clusters.Info `json:"clusters"`
}

func addListClusters(s *mcp.Server, reg *clusters.Registry) {
	mcp.AddTool(s, &mcp.Tool{
		Name:        "list_clusters",
		Description: "List the clusters the other tools can read, with each cluster's backend, provider, region and whether its data is simulated. Every other tool takes one of these names as its cluster argument.",
		Annotations: &mcp.ToolAnnotations{ReadOnlyHint: true},
	}, func(context.Context, *mcp.CallToolRequest, ListClustersInput) (*mcp.CallToolResult, ListClustersOutput, error) {
		return nil, ListClustersOutput{Clusters: reg.Infos()}, nil
	})
}
