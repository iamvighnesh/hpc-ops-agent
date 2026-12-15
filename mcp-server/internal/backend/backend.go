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
	ClusterSummary(ctx context.Context) (ClusterSummary, error)
	NodePools(ctx context.Context) ([]NodePoolStatus, error)
	// SpotEvictions returns evictions after since, up to Now.
	SpotEvictions(ctx context.Context, since time.Time) ([]SpotEviction, error)
}

// SpotEviction records one spot node reclaimed by the cloud provider.
type SpotEviction struct {
	Pool string    `json:"pool"`
	Node string    `json:"node"`
	Time time.Time `json:"time"`
}
