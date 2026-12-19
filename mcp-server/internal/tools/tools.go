// Package tools registers the MCP tools exposed by the server.
// Each tool lives in its own file; Register is the single list of them.
package tools

import (
	"context"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/clusters"
)

// Register adds every tool to the server. Each cluster tool reads the
// cluster its cluster argument names.
func Register(s *mcp.Server, reg *clusters.Registry) {
	addListClusters(s, reg)
	addClusterSummary(s, reg)
	addNodePoolStatus(s, reg)
	addSpotEvictionRisk(s, reg)
	addJobQueue(s, reg)
	addCostSummary(s, reg)
	addGPUUtilization(s, reg)
}

// ClusterArg is the required argument every cluster tool takes. Tool inputs
// embed it, so the JSON schema lists it next to the tool's own parameters.
type ClusterArg struct {
	Cluster string `json:"cluster" jsonschema:"name of the cluster to read, as list_clusters returns it"`
}

func (a ClusterArg) clusterName() string { return a.Cluster }

// ClusterField names the cluster in every cluster tool's output, so each
// fact can be attributed to its cluster.
type ClusterField struct {
	Cluster string `json:"cluster"`
}

func (f *ClusterField) setCluster(name string) { f.Cluster = name }

// singleClusterHandler builds a tool handler for one cluster's backend.
type singleClusterHandler[In, Out any] func(backend.Backend) mcp.ToolHandlerFor[In, Out]

// forCluster turns a single-cluster handler into one that looks up the
// cluster the input names, runs on its backend, and names the cluster in
// the output.
func forCluster[In interface{ clusterName() string }, Out any, PO interface {
	*Out
	setCluster(string)
}](reg *clusters.Registry, h singleClusterHandler[In, Out]) mcp.ToolHandlerFor[In, Out] {
	return func(ctx context.Context, req *mcp.CallToolRequest, in In) (*mcp.CallToolResult, Out, error) {
		b, err := reg.Get(in.clusterName())
		if err != nil {
			var zero Out
			return nil, zero, err
		}
		res, out, err := h(b)(ctx, req, in)
		if err == nil {
			PO(&out).setCluster(in.clusterName())
		}
		return res, out, err
	}
}
