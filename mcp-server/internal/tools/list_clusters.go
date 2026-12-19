package tools

import (
	"context"
	"slices"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/clusters"
)

// ListClustersInput is empty: the tool lists every cluster this server serves.
type ListClustersInput struct{}

// ListClustersOutput lists the clusters other tools accept.
type ListClustersOutput struct {
	Clusters []ClusterInfo `json:"clusters"`
}

// ClusterInfo describes one cluster and the tools that have no data for it.
type ClusterInfo struct {
	clusters.Info
	// UnavailableTools lists tools that return an error for this cluster
	// because its backend does not read their data yet. Empty means all.
	UnavailableTools []string `json:"unavailableTools,omitempty"`
}

// toolData is the data each tool needs beyond nodes and pools.
var toolData = map[string][]backend.Data{
	"get_spot_eviction_risk": {backend.DataSpotEvictions},
	"get_job_queue":          {backend.DataKueue},
	"get_cost_summary":       {backend.DataCost},
	"get_gpu_utilization":    {backend.DataGPUUsage},
}

func addListClusters(s *mcp.Server, reg *clusters.Registry) {
	mcp.AddTool(s, &mcp.Tool{
		Name:        "list_clusters",
		Description: "List the clusters the other tools can read, with each cluster's backend, provider, region, whether its data is simulated, and unavailableTools: tools that have no data for that cluster yet. Every other tool takes one of these names as its cluster argument.",
		Annotations: &mcp.ToolAnnotations{ReadOnlyHint: true},
	}, func(context.Context, *mcp.CallToolRequest, ListClustersInput) (*mcp.CallToolResult, ListClustersOutput, error) {
		infos := reg.Infos()
		out := ListClustersOutput{Clusters: make([]ClusterInfo, len(infos))}
		for i, info := range infos {
			b, err := reg.Get(info.Name)
			if err != nil {
				return nil, ListClustersOutput{}, err
			}
			out.Clusters[i] = ClusterInfo{Info: info, UnavailableTools: unavailableTools(b)}
		}
		return nil, out, nil
	})
}

// unavailableTools returns, sorted, the tools whose data b does not read.
func unavailableTools(b backend.Backend) []string {
	partial, ok := b.(backend.Partial)
	if !ok {
		return nil
	}
	missing := partial.Unavailable()
	var names []string
	for tool, needs := range toolData {
		if slices.ContainsFunc(needs, func(d backend.Data) bool { return slices.Contains(missing, d) }) {
			names = append(names, tool)
		}
	}
	slices.Sort(names)
	return names
}
