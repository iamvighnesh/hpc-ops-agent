// Package tools registers the MCP tools exposed by the server.
// Each tool lives in its own file; Register is the single list of them.
package tools

import (
	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
)

// Register adds every tool to the server, all backed by b.
func Register(s *mcp.Server, b backend.Backend) {
	addClusterSummary(s, b)
	addNodePoolStatus(s, b)
	addSpotEvictionRisk(s, b)
	addJobQueue(s, b)
	addCostSummary(s, b)
	addGPUUtilization(s, b)
}
