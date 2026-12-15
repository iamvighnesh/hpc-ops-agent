// Package fake provides a Backend that returns fixed data from a scenario.
// It makes tool tests and eval runs deterministic.
package fake

import (
	"context"
	"errors"
	"fmt"

	"sigs.k8s.io/yaml"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
)

// Compile-time check that *Backend satisfies backend.Backend.
var _ backend.Backend = (*Backend)(nil)

// Scenario is the content of one scenario YAML file.
type Scenario struct {
	Name        string                   `json:"name"`
	Description string                   `json:"description"`
	Cluster     backend.ClusterSummary   `json:"cluster"`
	NodePools   []backend.NodePoolStatus `json:"nodePools"`
}

// Backend serves the data of one scenario.
type Backend struct {
	Summary backend.ClusterSummary
	Pools   []backend.NodePoolStatus
}

// Parse builds a Backend from scenario YAML. Unknown fields are an error,
// so a typo in a scenario file fails loudly instead of being ignored.
func Parse(data []byte) (*Backend, error) {
	var s Scenario
	if err := yaml.UnmarshalStrict(data, &s); err != nil {
		return nil, fmt.Errorf("parse scenario: %w", err)
	}
	if s.Name == "" {
		return nil, errors.New("parse scenario: name is required")
	}
	if err := validate(s); err != nil {
		return nil, fmt.Errorf("parse scenario %q: %w", s.Name, err)
	}
	return &Backend{Summary: s.Cluster, Pools: s.NodePools}, nil
}

// ClusterSummary implements backend.Backend.
func (b *Backend) ClusterSummary(_ context.Context) (backend.ClusterSummary, error) {
	return b.Summary, nil
}

// validate checks that the summary and the detailed pool list describe
// the same cluster, so tools never contradict each other.
func validate(s Scenario) error {
	detail := make(map[string]backend.NodePoolStatus, len(s.NodePools))
	for _, p := range s.NodePools {
		if p.ReadyNodes > p.Nodes {
			return fmt.Errorf("pool %q: readyNodes %d exceeds nodes %d", p.Name, p.ReadyNodes, p.Nodes)
		}
		if p.GPUAllocated > p.GPUCapacity {
			return fmt.Errorf("pool %q: gpuAllocated %d exceeds gpuCapacity %d", p.Name, p.GPUAllocated, p.GPUCapacity)
		}
		detail[p.Name] = p
	}
	if len(detail) != len(s.Cluster.Pools) {
		return fmt.Errorf("cluster lists %d pools but nodePools lists %d", len(s.Cluster.Pools), len(detail))
	}
	for _, p := range s.Cluster.Pools {
		d, ok := detail[p.Name]
		if !ok {
			return fmt.Errorf("pool %q has no nodePools entry", p.Name)
		}
		if d.Nodes != p.NodeCount || d.GPUCapacity != p.GPUs || d.Spot != p.Spot {
			return fmt.Errorf("pool %q: nodePools entry does not match cluster summary", p.Name)
		}
	}
	return nil
}

// NodePools implements backend.Backend.
func (b *Backend) NodePools(_ context.Context) ([]backend.NodePoolStatus, error) {
	return b.Pools, nil
}
