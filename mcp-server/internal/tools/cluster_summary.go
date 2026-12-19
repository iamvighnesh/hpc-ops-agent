package tools

import (
	"context"
	"fmt"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/clusters"
)

// ClusterSummaryInput names the cluster to summarise.
type ClusterSummaryInput struct {
	ClusterArg
}

// ClusterSummaryOutput is the cluster's overview. The cluster field replaces
// the backend's own name, which for kube is only the kubeconfig context.
type ClusterSummaryOutput struct {
	ClusterField
	KubernetesVersion string             `json:"kubernetesVersion"`
	NodeCount         int                `json:"nodeCount"`
	Pools             []backend.NodePool `json:"pools"`
}

func addClusterSummary(s *mcp.Server, reg *clusters.Registry) {
	mcp.AddTool(s, &mcp.Tool{
		Name:        "get_cluster_summary",
		Description: "Return the Kubernetes version, node count and node pools (with GPU count and spot flag) of the cluster.",
		Annotations: &mcp.ToolAnnotations{ReadOnlyHint: true},
	}, forCluster(reg, clusterSummaryHandler))
}

func clusterSummaryHandler(b backend.Backend) mcp.ToolHandlerFor[ClusterSummaryInput, ClusterSummaryOutput] {
	return func(ctx context.Context, _ *mcp.CallToolRequest, _ ClusterSummaryInput) (*mcp.CallToolResult, ClusterSummaryOutput, error) {
		summary, err := b.ClusterSummary(ctx)
		if err != nil {
			return nil, ClusterSummaryOutput{}, fmt.Errorf("read cluster summary: %w", err)
		}
		return nil, ClusterSummaryOutput{
			KubernetesVersion: summary.KubernetesVersion,
			NodeCount:         summary.NodeCount,
			Pools:             summary.Pools,
		}, nil
	}
}
