// Package backend defines how the MCP tools read cluster state.
// Tools depend only on this interface, never on a concrete source,
// so the same tool code runs against a live cluster or fixed test data.
package backend

import "context"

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

// Backend is the read-only data source behind every tool.
type Backend interface {
	ClusterSummary(ctx context.Context) (ClusterSummary, error)
}
