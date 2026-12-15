// Package fake provides a Backend that returns fixed data from a scenario.
// It makes tool tests and eval runs deterministic.
package fake

import (
	"context"
	"errors"
	"fmt"
	"time"

	"sigs.k8s.io/yaml"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
)

// Compile-time check that *Backend satisfies backend.Backend.
var _ backend.Backend = (*Backend)(nil)

// Scenario is the content of one scenario YAML file.
type Scenario struct {
	Name          string                   `json:"name"`
	Description   string                   `json:"description"`
	AsOf          time.Time                `json:"asOf"`
	Cluster       backend.ClusterSummary   `json:"cluster"`
	NodePools     []backend.NodePoolStatus `json:"nodePools"`
	SpotEvictions []backend.SpotEviction   `json:"spotEvictions"`
}

// Backend serves the data of one scenario.
type Backend struct {
	AsOf      time.Time
	Summary   backend.ClusterSummary
	Pools     []backend.NodePoolStatus
	Evictions []backend.SpotEviction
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
	return &Backend{
		AsOf:      s.AsOf,
		Summary:   s.Cluster,
		Pools:     s.NodePools,
		Evictions: s.SpotEvictions,
	}, nil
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

	if s.AsOf.IsZero() {
		return errors.New("asOf is required")
	}

	for i, e := range s.SpotEvictions {
		d, ok := detail[e.Pool]
		if !ok {
			return fmt.Errorf("spotEvictions[%d]: unknown pool %q", i, e.Pool)
		}
		if !d.Spot {
			return fmt.Errorf("spotEvictions[%d]: pool %q is not a spot pool", i, e.Pool)
		}
		if e.Node == "" {
			return fmt.Errorf("spotEvictions[%d]: node is required", i)
		}
		if e.Time.IsZero() || e.Time.After(s.AsOf) {
			return fmt.Errorf("spotEvictions[%d]: time must be set and not after asOf", i)
		}
	}

	return nil
}

// NodePools implements backend.Backend.
func (b *Backend) NodePools(_ context.Context) ([]backend.NodePoolStatus, error) {
	return b.Pools, nil
}

// Now implements backend.Backend. It returns the scenario's fixed asOf time.
func (b *Backend) Now() time.Time {
	return b.AsOf
}

// SpotEvictions implements backend.Backend.
func (b *Backend) SpotEvictions(_ context.Context, since time.Time) ([]backend.SpotEviction, error) {
	var out []backend.SpotEviction
	for _, e := range b.Evictions {
		if e.Time.After(since) {
			out = append(out, e)
		}
	}
	return out, nil
}
