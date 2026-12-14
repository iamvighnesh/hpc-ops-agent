// Package fake provides a Backend that returns fixed data.
// It makes tool tests and eval runs deterministic.
package fake

import (
	"context"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
)

// Compile-time check that *Backend satisfies backend.Backend.
var _ backend.Backend = (*Backend)(nil)

// Backend returns the summary it was built with.
type Backend struct {
	Summary backend.ClusterSummary
}

// New returns a fake backend with a small default GPU cluster.
func New() *Backend {
	return &Backend{Summary: backend.ClusterSummary{
		Name:              "kind-hpc-ops",
		KubernetesVersion: "v1.33.1",
		NodeCount:         12,
		Pools: []backend.NodePool{
			{Name: "system", NodeCount: 2},
			{Name: "gpu-ondemand", NodeCount: 4, GPUs: 32},
			{Name: "gpu-spot", NodeCount: 6, GPUs: 48, Spot: true},
		},
	}}
}

// ClusterSummary implements backend.Backend.
func (b *Backend) ClusterSummary(_ context.Context) (backend.ClusterSummary, error) {
	return b.Summary, nil
}
