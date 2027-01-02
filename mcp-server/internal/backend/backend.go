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
	// NotReadyNodes lists every node in the pool that is not Ready, so
	// tools can tell how much free capacity the scheduler can actually use.
	NotReadyNodes []NotReadyNode `json:"notReadyNodes"`
}

// NotReadyNode is one node whose Ready condition is not True. The
// scheduler places no new pods on it, so its free GPUs are not usable.
type NotReadyNode struct {
	Name         string    `json:"name"`
	Reason       string    `json:"reason"`
	Since        time.Time `json:"since"`
	GPUCapacity  int       `json:"gpuCapacity"`
	GPUAllocated int       `json:"gpuAllocated"`
}

// Data names a kind of data that a backend might not read yet.
type Data string

// The kinds of data a backend can lack. Node and pool data is always read.
const (
	DataSpotEvictions Data = "spotEvictions"
	// DataKueue covers ClusterQueues, ResourceFlavors and Workloads.
	DataKueue    Data = "kueue"
	DataCost     Data = "cost"
	DataGPUUsage Data = "gpuUsage"
)

// Partial is implemented by a Backend that cannot read every kind of data
// yet. Its methods for the kinds Unavailable lists return an error.
type Partial interface {
	Unavailable() []Data
}

// CostEstimator is implemented by a Backend whose costs are not billed amounts.
type CostEstimator interface {
	// CostNote says where the costs come from and what they can miss.
	CostNote() string
}

// EvictionRecorder is implemented by a Backend whose eviction history starts
// when something began to record it, and can have gaps.
type EvictionRecorder interface {
	// EvictionHistory returns how much of the time from since to Now was
	// recorded. It fails when none was.
	EvictionHistory(ctx context.Context, since time.Time) (time.Duration, error)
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
	// ResourceFlavors returns every ResourceFlavor and the free GPUs on the
	// Ready nodes it maps to.
	ResourceFlavors(ctx context.Context) ([]ResourceFlavor, error)
	// Workloads returns pending and admitted workloads; finished ones are left out.
	Workloads(ctx context.Context) ([]Workload, error)
	// CostAllocations returns daily allocations dated in [from, to).
	CostAllocations(ctx context.Context, from, to time.Time) ([]CostAllocation, error)
	// GPUUsage returns the average GPU use over the last hour of each workload
	// that holds GPUs now.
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

// Queueing strategies of a Kueue ClusterQueue.
const (
	// StrictFIFO admits workloads strictly in order: a head workload that
	// does not fit blocks every workload behind it, even ones that would fit.
	StrictFIFO = "StrictFIFO"
	// BestEffortFIFO skips a workload that does not fit and tries the next.
	BestEffortFIFO = "BestEffortFIFO"
)

// Within-queue preemption policies of a Kueue ClusterQueue.
const (
	// PreemptNever never evicts admitted workloads to admit a pending one.
	PreemptNever = "Never"
	// PreemptLowerPriority evicts lower-priority workloads in the same queue.
	PreemptLowerPriority = "LowerPriority"
	// PreemptLowerOrNewerEqualPriority also evicts newer workloads of equal priority.
	PreemptLowerOrNewerEqualPriority = "LowerOrNewerEqualPriority"
)

// ClusterQueue is a Kueue ClusterQueue: its GPU quota and the policies that
// decide which pending workload is admitted next.
type ClusterQueue struct {
	Name     string `json:"name"`
	GPUQuota int    `json:"gpuQuota"`
	// Flavors splits GPUQuota by ResourceFlavor, in the order Kueue tries
	// them. Kueue gives each pod set of a workload one flavor, so a workload
	// fits only if a single flavor has room for it.
	Flavors []QueueFlavor `json:"flavors"`
	// Cohort is empty when the queue belongs to no cohort, so it can
	// neither borrow unused quota from other queues nor lend its own.
	Cohort                string `json:"cohort,omitempty"`
	QueueingStrategy      string `json:"queueingStrategy"`
	WithinQueuePreemption string `json:"withinQueuePreemption"`
}

// QueueFlavor is one ResourceFlavor's share of a ClusterQueue's GPU quota.
type QueueFlavor struct {
	Name     string `json:"name"`
	GPUQuota int    `json:"gpuQuota"`
	// AdmittedGPUs is the quota of this flavor held by admitted workloads.
	AdmittedGPUs int `json:"admittedGpus"`
}

// ResourceFlavor is a Kueue ResourceFlavor: the nodes a flavor's quota maps
// to, and how many GPUs are free on those of them that are Ready.
type ResourceFlavor struct {
	Name string `json:"name"`
	// NodeLabels are the labels a node needs to run pods admitted with this
	// flavor. Empty matches every node.
	NodeLabels map[string]string `json:"nodeLabels"`
	// ReadyNodes counts the Ready nodes that match NodeLabels.
	ReadyNodes int `json:"readyNodes"`
	// GPUFreeOnReadyNodes is GPU capacity minus GPUs requested by pods,
	// summed over the Ready matching nodes. Every queue that uses the flavor
	// shares these GPUs, and a pod still needs one node with enough room.
	GPUFreeOnReadyNodes int `json:"gpuFreeOnReadyNodes"`
}

// Workload is one Kueue Workload: a job waiting for, or holding, quota.
type Workload struct {
	// Name is the name of the job that owns the workload.
	Name string `json:"name"`
	// WorkloadName is the name of the Kueue Workload object itself, which
	// kubectl commands on workloads need. Kueue derives it from the owner's
	// kind and name plus a hash, for example job-rl-sweep-1-6c1f2.
	WorkloadName string `json:"workloadName"`
	Namespace    string `json:"namespace"`
	LocalQueue   string `json:"localQueue"`
	ClusterQueue string `json:"clusterQueue"`
	Priority     int    `json:"priority"`
	GPUs         int    `json:"gpus"`
	Status       string `json:"status"`
	// Flavor is the ResourceFlavor an admitted workload's GPUs were assigned
	// to, empty while pending. Pod sets with different flavors are listed
	// comma-separated.
	Flavor     string     `json:"flavor,omitempty"`
	CreatedAt  time.Time  `json:"createdAt"`
	AdmittedAt *time.Time `json:"admittedAt,omitempty"`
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
	Namespace string `json:"namespace"`
	Workload  string `json:"workload"`
	Pool      string `json:"pool"`
	GPUs      int    `json:"gpus"`
	// Unmeasured marks GPUs that are held but have no metrics. Their averages
	// are zero and mean nothing: the GPUs may be busy.
	Unmeasured bool `json:"unmeasured,omitempty"`
	// JustStarted says why GPUs are unmeasured: their pods are too new.
	JustStarted          bool    `json:"justStarted,omitempty"`
	AvgUtilPercent       float64 `json:"avgUtilPercent"`
	AvgMemoryUsedPercent float64 `json:"avgMemoryUsedPercent"`
}
