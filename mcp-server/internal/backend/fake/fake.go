// Package fake provides a Backend that returns fixed data from a scenario.
// It makes tool tests and eval runs deterministic.
package fake

import (
	"context"
	"errors"
	"fmt"
	"slices"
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
	Flavors       []Flavor                 `json:"resourceFlavors"`
	Workloads     []backend.Workload       `json:"workloads"`
	Costs         []backend.CostAllocation `json:"costs"`
	GPUUsage      []backend.GPUUsage       `json:"gpuUsage"`
}

// Flavor is a scenario's ResourceFlavor. A scenario has no nodes, only
// pools, so NodePools names the pools whose nodes carry NodeLabels; the
// flavor's free GPUs on Ready nodes are computed from those pools.
type Flavor struct {
	Name       string            `json:"name"`
	NodeLabels map[string]string `json:"nodeLabels"`
	NodePools  []string          `json:"nodePools"`
}

// Backend serves the data of one scenario.
type Backend struct {
	AsOf      time.Time
	Summary   backend.ClusterSummary
	Pools     []backend.NodePoolStatus
	Evictions []backend.SpotEviction
	Queues    []backend.ClusterQueue
	Flavors   []backend.ResourceFlavor
	Jobs      []backend.Workload
	Costs     []backend.CostAllocation
	Usage     []backend.GPUUsage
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
	applyQueueDefaults(s.ClusterQueues)
	if err := validate(s); err != nil {
		return nil, fmt.Errorf("parse scenario %q: %w", s.Name, err)
	}
	countFlavorUsage(s.ClusterQueues, s.Workloads)
	return &Backend{
		AsOf:      s.AsOf,
		Summary:   s.Cluster,
		Pools:     s.NodePools,
		Evictions: s.SpotEvictions,
		Queues:    s.ClusterQueues,
		Flavors:   resourceFlavors(s.Flavors, s.NodePools),
		Jobs:      s.Workloads,
		Costs:     s.Costs,
		Usage:     s.GPUUsage,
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
		if err := validateNotReady(p, s.AsOf); err != nil {
			return err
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
	if err := validateFlavors(s); err != nil {
		return err
	}
	if err := validateWorkloadNames(s.Workloads); err != nil {
		return err
	}

	if err := validateCosts(s); err != nil {
		return err
	}
	if err := validateUsage(s); err != nil {
		return err
	}
	return validateUsageFlavors(s)
}

// validateUsage checks that GPU usage describes admitted workloads only,
// with matching GPU counts, and never more GPUs in a pool than it allocates.
func validateUsage(s Scenario) error {
	type key struct{ namespace, name string }
	admitted := make(map[key]int)
	for _, w := range s.Workloads {
		if w.Status == backend.WorkloadAdmitted {
			admitted[key{w.Namespace, w.Name}] = w.GPUs
		}
	}
	allocated := make(map[string]int, len(s.NodePools))
	for _, p := range s.NodePools {
		allocated[p.Name] = p.GPUAllocated
	}

	used := make(map[string]int)
	seen := make(map[key]bool)
	for i, u := range s.GPUUsage {
		k := key{u.Namespace, u.Workload}
		gpus, ok := admitted[k]
		if !ok {
			return fmt.Errorf("gpuUsage[%d]: %s/%s is not an admitted workload", i, u.Namespace, u.Workload)
		}
		if seen[k] {
			return fmt.Errorf("gpuUsage[%d]: duplicate entry for %s/%s", i, u.Namespace, u.Workload)
		}
		seen[k] = true
		if u.GPUs != gpus {
			return fmt.Errorf("gpuUsage[%d]: gpus %d do not match workload's %d", i, u.GPUs, gpus)
		}
		if _, ok := allocated[u.Pool]; !ok {
			return fmt.Errorf("gpuUsage[%d]: unknown pool %q", i, u.Pool)
		}
		if !validPercent(u.AvgUtilPercent) || !validPercent(u.AvgMemoryUsedPercent) {
			return fmt.Errorf("gpuUsage[%d]: percentages must be between 0 and 100", i)
		}
		used[u.Pool] += u.GPUs
	}
	for pool, n := range used {
		if n > allocated[pool] {
			return fmt.Errorf("pool %q: gpuUsage covers %d gpus but only %d are allocated", pool, n, allocated[pool])
		}
	}
	return nil
}

func validPercent(p float64) bool {
	return p >= 0 && p <= 100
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

// applyQueueDefaults fills in the policies a scenario leaves out with
// Kueue's own defaults, so scenarios only spell out what differs.
func applyQueueDefaults(queues []backend.ClusterQueue) {
	for i := range queues {
		if queues[i].QueueingStrategy == "" {
			queues[i].QueueingStrategy = backend.BestEffortFIFO
		}
		if queues[i].WithinQueuePreemption == "" {
			queues[i].WithinQueuePreemption = backend.PreemptNever
		}
	}
}

// validateNotReady checks that a pool lists exactly its not-ready nodes,
// and that their GPUs fit within the pool's totals.
func validateNotReady(p backend.NodePoolStatus, asOf time.Time) error {
	if got, want := len(p.NotReadyNodes), p.Nodes-p.ReadyNodes; got != want {
		return fmt.Errorf("pool %q: notReadyNodes lists %d nodes, want nodes - readyNodes = %d", p.Name, got, want)
	}
	var capacity, allocated int
	for i, n := range p.NotReadyNodes {
		if n.Name == "" || n.Reason == "" {
			return fmt.Errorf("pool %q: notReadyNodes[%d]: name and reason are required", p.Name, i)
		}
		if n.Since.IsZero() || n.Since.After(asOf) {
			return fmt.Errorf("pool %q: notReadyNodes[%d]: since must be set and not after asOf", p.Name, i)
		}
		if n.GPUAllocated < 0 || n.GPUAllocated > n.GPUCapacity {
			return fmt.Errorf("pool %q: notReadyNodes[%d]: gpuAllocated must be between 0 and gpuCapacity", p.Name, i)
		}
		capacity += n.GPUCapacity
		allocated += n.GPUAllocated
	}
	if capacity > p.GPUCapacity || allocated > p.GPUAllocated {
		return fmt.Errorf("pool %q: notReadyNodes GPUs exceed the pool's totals", p.Name)
	}
	return nil
}

// validateQueues checks queue policies, that every workload points at a
// known ClusterQueue, has consistent timestamps, and that admitted work
// fits within quota.
func validateQueues(s Scenario) error {
	quota := make(map[string]int, len(s.ClusterQueues))
	for _, q := range s.ClusterQueues {
		if q.GPUQuota < 0 {
			return fmt.Errorf("clusterQueue %q: gpuQuota must not be negative", q.Name)
		}
		switch q.QueueingStrategy {
		case backend.StrictFIFO, backend.BestEffortFIFO:
		default:
			return fmt.Errorf("clusterQueue %q: queueingStrategy %q must be %q or %q",
				q.Name, q.QueueingStrategy, backend.StrictFIFO, backend.BestEffortFIFO)
		}
		switch q.WithinQueuePreemption {
		case backend.PreemptNever, backend.PreemptLowerPriority, backend.PreemptLowerOrNewerEqualPriority:
		default:
			return fmt.Errorf("clusterQueue %q: withinQueuePreemption %q must be %q, %q or %q",
				q.Name, q.WithinQueuePreemption,
				backend.PreemptNever, backend.PreemptLowerPriority, backend.PreemptLowerOrNewerEqualPriority)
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

// validateWorkloadNames checks that every workload names its Kueue Workload
// object, and that no two workloads in a namespace share that name.
func validateWorkloadNames(workloads []backend.Workload) error {
	type key struct{ namespace, name string }
	seen := make(map[key]bool, len(workloads))
	for i, w := range workloads {
		if w.WorkloadName == "" {
			return fmt.Errorf("workloads[%d]: workloadName is required", i)
		}
		k := key{w.Namespace, w.WorkloadName}
		if seen[k] {
			return fmt.Errorf("workloads[%d]: duplicate workloadName %q in namespace %q", i, w.WorkloadName, w.Namespace)
		}
		seen[k] = true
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

// validateFlavors checks the ResourceFlavors, each queue's split of its quota
// across them, and the flavor of every workload.
func validateFlavors(s Scenario) error {
	pools := make(map[string]bool, len(s.NodePools))
	for _, p := range s.NodePools {
		pools[p.Name] = true
	}
	flavors := make(map[string]bool, len(s.Flavors))
	for i, f := range s.Flavors {
		if f.Name == "" || flavors[f.Name] {
			return fmt.Errorf("resourceFlavors[%d]: name must be set and unique", i)
		}
		for _, p := range f.NodePools {
			if !pools[p] {
				return fmt.Errorf("resourceFlavor %q: unknown node pool %q", f.Name, p)
			}
		}
		flavors[f.Name] = true
	}

	queueFlavors := make(map[string]map[string]int, len(s.ClusterQueues))
	for _, q := range s.ClusterQueues {
		if len(q.Flavors) == 0 {
			return fmt.Errorf("clusterQueue %q: flavors are required", q.Name)
		}
		quotas := make(map[string]int, len(q.Flavors))
		total := 0
		for _, f := range q.Flavors {
			if !flavors[f.Name] {
				return fmt.Errorf("clusterQueue %q: unknown flavor %q", q.Name, f.Name)
			}
			if _, dup := quotas[f.Name]; dup {
				return fmt.Errorf("clusterQueue %q: flavor %q listed twice", q.Name, f.Name)
			}
			if f.GPUQuota < 0 {
				return fmt.Errorf("clusterQueue %q: flavor %q: gpuQuota must not be negative", q.Name, f.Name)
			}
			if f.AdmittedGPUs != 0 {
				return fmt.Errorf("clusterQueue %q: flavor %q: admittedGpus is computed from workloads, leave it out", q.Name, f.Name)
			}
			quotas[f.Name] = f.GPUQuota
			total += f.GPUQuota
		}
		if total != q.GPUQuota {
			return fmt.Errorf("clusterQueue %q: flavor quotas add up to %d, not gpuQuota %d", q.Name, total, q.GPUQuota)
		}
		queueFlavors[q.Name] = quotas
	}

	type key struct{ queue, flavor string }
	admitted := make(map[key]int)
	for i, w := range s.Workloads {
		quotas := queueFlavors[w.ClusterQueue]
		switch w.Status {
		case backend.WorkloadAdmitted:
			if _, ok := quotas[w.Flavor]; !ok {
				return fmt.Errorf("workloads[%d]: admitted workload needs a flavor of clusterQueue %q", i, w.ClusterQueue)
			}
			admitted[key{w.ClusterQueue, w.Flavor}] += w.GPUs
		case backend.WorkloadPending:
			if w.Flavor != "" {
				return fmt.Errorf("workloads[%d]: pending workload must not have a flavor", i)
			}
		}
	}
	for k, used := range admitted {
		if quota := queueFlavors[k.queue][k.flavor]; used > quota {
			return fmt.Errorf("clusterQueue %q: flavor %q: admitted gpus %d exceed its gpuQuota %d", k.queue, k.flavor, used, quota)
		}
	}
	return nil
}

// validateUsageFlavors checks that a workload's GPU usage is reported on a
// pool its flavor maps to, so the queue and utilisation tools agree on
// where it runs.
func validateUsageFlavors(s Scenario) error {
	flavorPools := make(map[string][]string, len(s.Flavors))
	for _, f := range s.Flavors {
		flavorPools[f.Name] = f.NodePools
	}
	type key struct{ namespace, name string }
	flavorOf := make(map[key]string, len(s.Workloads))
	for _, w := range s.Workloads {
		flavorOf[key{w.Namespace, w.Name}] = w.Flavor
	}
	for i, u := range s.GPUUsage {
		flavor := flavorOf[key{u.Namespace, u.Workload}]
		if !slices.Contains(flavorPools[flavor], u.Pool) {
			return fmt.Errorf("gpuUsage[%d]: pool %q is not a node pool of flavor %q", i, u.Pool, flavor)
		}
	}
	return nil
}

// countFlavorUsage fills in each queue flavor's admitted GPUs from the
// admitted workloads.
func countFlavorUsage(queues []backend.ClusterQueue, workloads []backend.Workload) {
	for i := range queues {
		for j := range queues[i].Flavors {
			f := &queues[i].Flavors[j]
			for _, w := range workloads {
				if w.Status == backend.WorkloadAdmitted && w.ClusterQueue == queues[i].Name && w.Flavor == f.Name {
					f.AdmittedGPUs += w.GPUs
				}
			}
		}
	}
}

// resourceFlavors computes each flavor's Ready nodes and free GPUs on them
// from the pools it maps to: a pool's free GPUs minus those on its
// not-ready nodes.
func resourceFlavors(flavors []Flavor, pools []backend.NodePoolStatus) []backend.ResourceFlavor {
	byName := make(map[string]backend.NodePoolStatus, len(pools))
	for _, p := range pools {
		byName[p.Name] = p
	}
	out := make([]backend.ResourceFlavor, 0, len(flavors))
	for _, f := range flavors {
		rf := backend.ResourceFlavor{Name: f.Name, NodeLabels: f.NodeLabels}
		if rf.NodeLabels == nil {
			rf.NodeLabels = map[string]string{}
		}
		for _, name := range f.NodePools {
			p := byName[name]
			rf.ReadyNodes += p.ReadyNodes
			rf.GPUFreeOnReadyNodes += p.GPUCapacity - p.GPUAllocated
			for _, n := range p.NotReadyNodes {
				rf.GPUFreeOnReadyNodes -= n.GPUCapacity - n.GPUAllocated
			}
		}
		out = append(out, rf)
	}
	return out
}

// ResourceFlavors implements backend.Backend.
func (b *Backend) ResourceFlavors(_ context.Context) ([]backend.ResourceFlavor, error) {
	return b.Flavors, nil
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

// GPUUsage implements backend.Backend.
func (b *Backend) GPUUsage(_ context.Context) ([]backend.GPUUsage, error) {
	return b.Usage, nil
}
