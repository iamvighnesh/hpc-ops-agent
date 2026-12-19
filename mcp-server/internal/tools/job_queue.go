package tools

import (
	"cmp"
	"context"
	"fmt"
	"slices"
	"strings"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/clusters"
)

// maxListed caps the pending and admitted lists per queue to keep
// responses small.
const maxListed = 10

// JobQueueInput optionally narrows the result to one ClusterQueue.
type JobQueueInput struct {
	ClusterArg
	ClusterQueue string `json:"clusterQueue,omitempty" jsonschema:"name of one Kueue ClusterQueue; omit to return all queues"`
}

// PendingWorkload is one workload waiting for quota. Kueue gives a pod set
// all its GPUs from one flavor, so FitsInFlavor is the first flavor, in the
// queue's order, whose free quota covers this workload alone, and
// FitsInFreeGPUs is whether there is one. Neither says whether several
// pending workloads fit together, nor whether the flavor's nodes have room.
type PendingWorkload struct {
	Name           string `json:"name"`
	WorkloadName   string `json:"workloadName"`
	Namespace      string `json:"namespace"`
	LocalQueue     string `json:"localQueue"`
	Priority       int    `json:"priority"`
	GPUs           int    `json:"gpus"`
	FitsInFreeGPUs bool   `json:"fitsInFreeGpus"`
	FitsInFlavor   string `json:"fitsInFlavor"`
	WaitMinutes    int    `json:"waitMinutes"`
}

// AdmittedWorkload is one workload holding quota.
type AdmittedWorkload struct {
	Name            string `json:"name"`
	WorkloadName    string `json:"workloadName"`
	Namespace       string `json:"namespace"`
	LocalQueue      string `json:"localQueue"`
	Priority        int    `json:"priority"`
	GPUs            int    `json:"gpus"`
	Flavor          string `json:"flavor"`
	AdmittedMinutes int    `json:"admittedMinutes"`
}

// QueueFlavorStatus is one flavor's share of a queue's quota, and the free
// GPUs on the Ready nodes the flavor maps to. GPUFreeOnReadyNodes is shared
// with every queue using the flavor, and is null when the ResourceFlavor
// object is missing.
type QueueFlavorStatus struct {
	Name                string            `json:"name"`
	GPUQuota            int               `json:"gpuQuota"`
	AdmittedGPUs        int               `json:"admittedGpus"`
	FreeGPUs            int               `json:"freeGpus"`
	NodeLabels          map[string]string `json:"nodeLabels"`
	GPUFreeOnReadyNodes *int              `json:"gpuFreeOnReadyNodes"`
}

// ClusterQueueStatus summarises one ClusterQueue.
type ClusterQueueStatus struct {
	Name                  string              `json:"name"`
	Cohort                string              `json:"cohort"`
	QueueingStrategy      string              `json:"queueingStrategy"`
	WithinQueuePreemption string              `json:"withinQueuePreemption"`
	GPUQuota              int                 `json:"gpuQuota"`
	FreeGPUs              int                 `json:"freeGpus"`
	Flavors               []QueueFlavorStatus `json:"flavors"`
	AdmittedWorkloads     int                 `json:"admittedWorkloads"`
	AdmittedGPUs          int                 `json:"admittedGpus"`
	PendingWorkloads      int                 `json:"pendingWorkloads"`
	PendingGPUs           int                 `json:"pendingGpus"`
	OldestPendingMinutes  int                 `json:"oldestPendingMinutes"`
	Pending               []PendingWorkload   `json:"pending"`
	Admitted              []AdmittedWorkload  `json:"admitted"`
}

// JobQueueOutput lists ClusterQueues in backend order.
type JobQueueOutput struct {
	ClusterField
	AsOf   time.Time            `json:"asOf"`
	Queues []ClusterQueueStatus `json:"queues"`
}

func addJobQueue(s *mcp.Server, reg *clusters.Registry) {
	mcp.AddTool(s, &mcp.Tool{
		Name: "get_job_queue",
		Description: "Return the Kueue job queue for each ClusterQueue: GPU quota, free GPUs, admitted and pending workloads and GPUs, " +
			"and the longest pending wait in minutes. " +
			"Also returns the admission policies: cohort (empty means the queue cannot borrow or lend quota), " +
			"queueingStrategy (StrictFIFO: a head workload that does not fit blocks all behind it; BestEffortFIFO: smaller workloads behind it can still be admitted) " +
			"and withinQueuePreemption (Never, LowerPriority or LowerOrNewerEqualPriority). " +
			"flavors splits the quota by Kueue ResourceFlavor in the order Kueue tries them, each with gpuQuota, admittedGpus, freeGpus, " +
			"the nodeLabels its pods are placed by, and gpuFreeOnReadyNodes: free GPUs on the Ready nodes with those labels, shared by every queue using the flavor " +
			"(null if unknown). Kueue takes all of a workload's GPUs from one flavor, so a workload is admitted only if one flavor's freeGpus covers it, " +
			"and its pods run only if that flavor's Ready nodes have room. " +
			"Lists up to 10 pending workloads, highest priority first, then oldest first. " +
			"fitsInFlavor on a pending workload is the first flavor whose freeGpus covers that workload alone (empty if none) and fitsInFreeGpus says whether one does; " +
			"several pending workloads fit together only if the sum of their gpus fits in the flavors' freeGpus. " +
			"Also lists up to 10 admitted workloads, lowest priority first, then most recently admitted first, each with the flavor it was admitted to. " +
			"name is the owning job; workloadName is the Kueue Workload object for kubectl commands on workloads. " +
			"Pass a ClusterQueue name to get one queue.",
		Annotations: &mcp.ToolAnnotations{ReadOnlyHint: true},
	}, forCluster(reg, jobQueueHandler))
}

func jobQueueHandler(b backend.Backend) mcp.ToolHandlerFor[JobQueueInput, JobQueueOutput] {
	return func(ctx context.Context, _ *mcp.CallToolRequest, in JobQueueInput) (*mcp.CallToolResult, JobQueueOutput, error) {
		queues, err := b.ClusterQueues(ctx)
		if err != nil {
			return nil, JobQueueOutput{}, fmt.Errorf("read cluster queues: %w", err)
		}
		if in.ClusterQueue != "" {
			queues, err = pickQueue(queues, in.ClusterQueue)
			if err != nil {
				return nil, JobQueueOutput{}, err
			}
		}
		workloads, err := b.Workloads(ctx)
		if err != nil {
			return nil, JobQueueOutput{}, fmt.Errorf("read workloads: %w", err)
		}
		flavors, err := b.ResourceFlavors(ctx)
		if err != nil {
			return nil, JobQueueOutput{}, fmt.Errorf("read resource flavors: %w", err)
		}

		now := b.Now()
		out := JobQueueOutput{AsOf: now, Queues: make([]ClusterQueueStatus, 0, len(queues))}
		for _, q := range queues {
			out.Queues = append(out.Queues, summarizeQueue(q, workloads, flavors, now))
		}
		return nil, out, nil
	}
}

func pickQueue(queues []backend.ClusterQueue, name string) ([]backend.ClusterQueue, error) {
	names := make([]string, 0, len(queues))
	for _, q := range queues {
		if q.Name == name {
			return []backend.ClusterQueue{q}, nil
		}
		names = append(names, q.Name)
	}
	return nil, fmt.Errorf("clusterQueue %q not found; available queues: %s", name, strings.Join(names, ", "))
}

func summarizeQueue(
	q backend.ClusterQueue, workloads []backend.Workload, flavors []backend.ResourceFlavor, now time.Time,
) ClusterQueueStatus {
	st := ClusterQueueStatus{
		Name:                  q.Name,
		Cohort:                q.Cohort,
		QueueingStrategy:      q.QueueingStrategy,
		WithinQueuePreemption: q.WithinQueuePreemption,
		GPUQuota:              q.GPUQuota,
		Flavors:               queueFlavors(q.Flavors, flavors),
		Pending:               []PendingWorkload{},
		Admitted:              []AdmittedWorkload{},
	}
	var pending, admitted []backend.Workload
	for _, w := range workloads {
		if w.ClusterQueue != q.Name {
			continue
		}
		switch w.Status {
		case backend.WorkloadAdmitted:
			admitted = append(admitted, w)
			st.AdmittedGPUs += w.GPUs
		case backend.WorkloadPending:
			pending = append(pending, w)
			st.PendingGPUs += w.GPUs
		}
	}
	st.AdmittedWorkloads = len(admitted)
	st.PendingWorkloads = len(pending)
	st.FreeGPUs = max(q.GPUQuota-st.AdmittedGPUs, 0)

	// Highest priority first, then oldest first: a simplified view of
	// Kueue's StrictFIFO ordering.
	slices.SortStableFunc(pending, func(a, b backend.Workload) int {
		if c := cmp.Compare(b.Priority, a.Priority); c != 0 {
			return c
		}
		return a.CreatedAt.Compare(b.CreatedAt)
	})
	for i, w := range pending {
		wait := int(now.Sub(w.CreatedAt).Minutes())
		st.OldestPendingMinutes = max(st.OldestPendingMinutes, wait)
		if i < maxListed {
			flavor := firstFittingFlavor(st.Flavors, w.GPUs)
			st.Pending = append(st.Pending, PendingWorkload{
				Name:           w.Name,
				WorkloadName:   w.WorkloadName,
				Namespace:      w.Namespace,
				LocalQueue:     w.LocalQueue,
				Priority:       w.Priority,
				GPUs:           w.GPUs,
				FitsInFreeGPUs: flavor != "",
				FitsInFlavor:   flavor,
				WaitMinutes:    wait,
			})
		}
	}

	// Lowest priority first, then most recently admitted first: roughly
	// the order in which Kueue picks preemption candidates.
	slices.SortStableFunc(admitted, func(a, b backend.Workload) int {
		if c := cmp.Compare(a.Priority, b.Priority); c != 0 {
			return c
		}
		return admittedAt(b).Compare(admittedAt(a))
	})
	for _, w := range admitted[:min(len(admitted), maxListed)] {
		st.Admitted = append(st.Admitted, AdmittedWorkload{
			Name:            w.Name,
			WorkloadName:    w.WorkloadName,
			Namespace:       w.Namespace,
			LocalQueue:      w.LocalQueue,
			Priority:        w.Priority,
			GPUs:            w.GPUs,
			Flavor:          w.Flavor,
			AdmittedMinutes: int(now.Sub(admittedAt(w)).Minutes()),
		})
	}
	return st
}

// queueFlavors joins a queue's flavor quotas with the ResourceFlavors they
// name, keeping the queue's flavor order.
func queueFlavors(quotas []backend.QueueFlavor, flavors []backend.ResourceFlavor) []QueueFlavorStatus {
	out := make([]QueueFlavorStatus, 0, len(quotas))
	for _, f := range quotas {
		st := QueueFlavorStatus{
			Name:         f.Name,
			GPUQuota:     f.GPUQuota,
			AdmittedGPUs: f.AdmittedGPUs,
			FreeGPUs:     max(f.GPUQuota-f.AdmittedGPUs, 0),
			NodeLabels:   map[string]string{},
		}
		if i := slices.IndexFunc(flavors, func(rf backend.ResourceFlavor) bool { return rf.Name == f.Name }); i >= 0 {
			st.NodeLabels = flavors[i].NodeLabels
			free := flavors[i].GPUFreeOnReadyNodes
			st.GPUFreeOnReadyNodes = &free
		}
		out = append(out, st)
	}
	return out
}

// firstFittingFlavor is the first flavor, in Kueue's order, with free quota
// for gpus, or "" if none has.
func firstFittingFlavor(flavors []QueueFlavorStatus, gpus int) string {
	for _, f := range flavors {
		if gpus <= f.FreeGPUs {
			return f.Name
		}
	}
	return ""
}

// admittedAt returns when w was admitted, or its creation time if the
// backend did not report an admission time.
func admittedAt(w backend.Workload) time.Time {
	if w.AdmittedAt == nil {
		return w.CreatedAt
	}
	return *w.AdmittedAt
}
