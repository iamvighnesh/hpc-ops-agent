// Package backend defines how the MCP tools read cluster state.
// Tools depend only on this interface, never on a concrete source,
// so the same tool code runs against a live cluster or fixed test data.
package backend

import (
	"context"
	"time"
)

// NodePool groups nodes that share a pool label.
type NodePool struct {
	Name      string `json:"name"`
	NodeCount int    `json:"nodeCount"`
	GPUs      int    `json:"gpus"`
	Spot      bool   `json:"spot"`
}

// ClusterSummary is a point-in-time overview of one cluster.
type ClusterSummary struct {
	Name              string     `json:"name"`
	KubernetesVersion string     `json:"kubernetesVersion"`
	NodeCount         int        `json:"nodeCount"`
	Pools             []NodePool `json:"pools"`
}

// NodePoolStatus is the detailed state of one node pool.
type NodePoolStatus struct {
	Name         string `json:"name"`
	InstanceType string `json:"instanceType"`
	Spot         bool   `json:"spot"`
	Nodes        int    `json:"nodes"`
	ReadyNodes   int    `json:"readyNodes"`
	GPUCapacity  int    `json:"gpuCapacity"`
	GPUAllocated int    `json:"gpuAllocated"`
}

// Backend is the read-only data source behind every tool.
type Backend interface {
	// Now is the backend's current time. Tools use it instead of time.Now,
	// so fixed test data gives the same answer on every run.
	Now() time.Time
	// ClusterSummary returns a point-in-time overview of the cluster.
	ClusterSummary(ctx context.Context) (ClusterSummary, error)
	// NodePools returns the detailed state of all node pools.
	NodePools(ctx context.Context) ([]NodePoolStatus, error)
	// SpotEvictions returns evictions after since, up to Now.
	SpotEvictions(ctx context.Context, since time.Time) ([]SpotEviction, error)
	// ClusterQueues returns the state of all cluster queues.
	ClusterQueues(ctx context.Context) ([]ClusterQueue, error)
	// Workloads returns pending and admitted workloads; finished ones are left out.
	Workloads(ctx context.Context) ([]Workload, error)
	// CostAllocations returns daily allocations dated in [from, to).
	CostAllocations(ctx context.Context, from, to time.Time) ([]CostAllocation, error)
	// GPUUsage returns each workload's average GPU use over the last hour.
	GPUUsage(ctx context.Context) ([]GPUUsage, error)
}

// SpotEviction records one spot node reclaimed by the cloud provider.
type SpotEviction struct {
	Pool string    `json:"pool"`
	Node string    `json:"node"`
	Time time.Time `json:"time"`
}

// Workload states, as reported by Kueue.
const (
	WorkloadPending  = "pending"
	WorkloadAdmitted = "admitted"
)

// ClusterQueue is a Kueue ClusterQueue and its GPU quota.
type ClusterQueue struct {
	Name     string `json:"name"`
	GPUQuota int    `json:"gpuQuota"`
}

// Workload is one Kueue Workload: a job waiting for, or holding, quota.
type Workload struct {
	Name         string     `json:"name"`
	Namespace    string     `json:"namespace"`
	LocalQueue   string     `json:"localQueue"`
	ClusterQueue string     `json:"clusterQueue"`
	Priority     int        `json:"priority"`
	GPUs         int        `json:"gpus"`
	Status       string     `json:"status"`
	CreatedAt    time.Time  `json:"createdAt"`
	AdmittedAt   *time.Time `json:"admittedAt,omitempty"`
}

// IdleNamespace is the OpenCost name for capacity no workload requested.
const IdleNamespace = "__idle__"

// CostAllocation is one namespace's cost for one UTC day, split the way
// OpenCost reports it. Amounts are in USD.
type CostAllocation struct {
	Date        time.Time `json:"date"`
	Namespace   string    `json:"namespace"`
	GPUCost     float64   `json:"gpuCost"`
	CPUCost     float64   `json:"cpuCost"`
	RAMCost     float64   `json:"ramCost"`
	StorageCost float64   `json:"storageCost"`
	NetworkCost float64   `json:"networkCost"`
}

// GPUUsageWindow is the period GPUUsage averages over. Prometheus does the
// averaging server-side, for example avg_over_time(...[1h]).
const GPUUsageWindow = time.Hour

// GPUUsage is one workload's average GPU use, from NVIDIA DCGM exporter
// metrics in Prometheus: GPU utilisation and framebuffer memory used.
type GPUUsage struct {
	Namespace            string  `json:"namespace"`
	Workload             string  `json:"workload"`
	Pool                 string  `json:"pool"`
	GPUs                 int     `json:"gpus"`
	AvgUtilPercent       float64 `json:"avgUtilPercent"`
	AvgMemoryUsedPercent float64 `json:"avgMemoryUsedPercent"`
}
