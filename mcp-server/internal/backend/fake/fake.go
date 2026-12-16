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
	ClusterQueues []backend.ClusterQueue   `json:"clusterQueues"`
	Workloads     []backend.Workload       `json:"workloads"`
	Costs         []backend.CostAllocation `json:"costs"`
}

// Backend serves the data of one scenario.
type Backend struct {
	AsOf      time.Time
	Summary   backend.ClusterSummary
	Pools     []backend.NodePoolStatus
	Evictions []backend.SpotEviction
	Queues    []backend.ClusterQueue
	Jobs      []backend.Workload
	Costs     []backend.CostAllocation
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
		Queues:    s.ClusterQueues,
		Jobs:      s.Workloads,
		Costs:     s.Costs,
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

	if err := validateQueues(s); err != nil {
		return err
	}
	return validateCosts(s)
}

// validateCosts checks that each allocation is a whole UTC day no later
// than asOf, has no negative amounts, and appears once per namespace.
func validateCosts(s Scenario) error {
	type key struct {
		namespace string
		date      time.Time
	}

	seen := make(map[key]bool, len(s.Costs))
	for i, c := range s.Costs {
		if c.Namespace == "" {
			return fmt.Errorf("costs[%d]: namespace is required", i)
		}
		if c.Date.IsZero() || !c.Date.Equal(c.Date.UTC().Truncate(24*time.Hour)) || c.Date.After(s.AsOf) {
			return fmt.Errorf("costs[%d]: date must be midnight UTC and not after asOf", i)
		}
		if c.GPUCost < 0 || c.CPUCost < 0 || c.RAMCost < 0 || c.StorageCost < 0 || c.NetworkCost < 0 {
			return fmt.Errorf("costs[%d]: costs must not be negative", i)
		}
		k := key{c.Namespace, c.Date.UTC()}
		if seen[k] {
			return fmt.Errorf("costs[%d]: duplicate entry for %q on %s", i, c.Namespace, c.Date.Format(time.DateOnly))
		}
		seen[k] = true
	}
	return nil
}

// validateQueues checks that every workload points at a known ClusterQueue,
// has consistent timestamps, and that admitted work fits within quota.
func validateQueues(s Scenario) error {
	quota := make(map[string]int, len(s.ClusterQueues))
	for _, q := range s.ClusterQueues {
		if q.GPUQuota < 0 {
			return fmt.Errorf("clusterQueue %q: gpuQuota must not be negative", q.Name)
		}
		quota[q.Name] = q.GPUQuota
	}
	admitted := make(map[string]int, len(quota))
	for i, w := range s.Workloads {
		if _, ok := quota[w.ClusterQueue]; !ok {
			return fmt.Errorf("workloads[%d]: unknown clusterQueue %q", i, w.ClusterQueue)
		}
		if w.GPUs < 0 {
			return fmt.Errorf("workloads[%d]: gpus must not be negative", i)
		}
		if w.CreatedAt.IsZero() || w.CreatedAt.After(s.AsOf) {
			return fmt.Errorf("workloads[%d]: createdAt must be set and not after asOf", i)
		}
		switch w.Status {
		case backend.WorkloadPending:
			if w.AdmittedAt != nil {
				return fmt.Errorf("workloads[%d]: pending workload must not have admittedAt", i)
			}
		case backend.WorkloadAdmitted:
			if w.AdmittedAt == nil || w.AdmittedAt.Before(w.CreatedAt) || w.AdmittedAt.After(s.AsOf) {
				return fmt.Errorf("workloads[%d]: admittedAt must be between createdAt and asOf", i)
			}
			admitted[w.ClusterQueue] += w.GPUs
		default:
			return fmt.Errorf("workloads[%d]: status %q must be %q or %q", i, w.Status, backend.WorkloadPending, backend.WorkloadAdmitted)
		}
	}
	for name, used := range admitted {
		if used > quota[name] {
			return fmt.Errorf("clusterQueue %q: admitted gpus %d exceed gpuQuota %d", name, used, quota[name])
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

// ClusterQueues implements backend.Backend.
func (b *Backend) ClusterQueues(_ context.Context) ([]backend.ClusterQueue, error) {
	return b.Queues, nil
}

// Workloads implements backend.Backend.
func (b *Backend) Workloads(_ context.Context) ([]backend.Workload, error) {
	return b.Jobs, nil
}

// CostAllocations implements backend.Backend.
func (b *Backend) CostAllocations(_ context.Context, from, to time.Time) ([]backend.CostAllocation, error) {
	var out []backend.CostAllocation
	for _, c := range b.Costs {
		if !c.Date.Before(from) && c.Date.Before(to) {
			out = append(out, c)
		}
	}
	return out, nil
}
