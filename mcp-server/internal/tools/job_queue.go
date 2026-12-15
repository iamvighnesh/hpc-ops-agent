package tools

import (
	"cmp"
	"context"
	"fmt"
	"slices"
	"strings"
	"time"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/modelcontextprotocol/go-sdk/mcp"
)

// maxPendingListed caps the pending list per queue to keep responses small.
const maxPendingListed = 10

// JobQueueInput optionally narrows the result to one ClusterQueue.
type JobQueueInput struct {
	ClusterQueue string `json:"clusterQueue,omitempty" jsonschema:"name of one Kueue ClusterQueue; omit to return all queues"`
}

// PendingWorkload is one workload waiting for quota.
type PendingWorkload struct {
	Name        string `json:"name"`
	Namespace   string `json:"namespace"`
	LocalQueue  string `json:"localQueue"`
	Priority    int    `json:"priority"`
	GPUs        int    `json:"gpus"`
	WaitMinutes int    `json:"waitMinutes"`
}

// ClusterQueueStatus summarises one ClusterQueue
type ClusterQueueStatus struct {
	Name                 string            `json:"name"`
	GPUQuota             int               `json:"gpuQuota"`
	AdmittedWorkloads    int               `json:"admittedWorkloads"`
	AdmittedGPUs         int               `json:"admittedGPUs"`
	PendingWorkloads     int               `json:"pendingWorkloads"`
	PendingGPUs          int               `json:"pendingGPUs"`
	OldestPendingMinutes int               `json:"oldestPendingMinutes"`
	Pending              []PendingWorkload `json:"pendingWorkloadsList"`
}

// JobQueueOutput lists ClusterQueues in backend order
type JobQueueOutput struct {
	AsOf   time.Time            `json:"asOf"`
	Queues []ClusterQueueStatus `json:"queues"`
}

func addJobQueue(s *mcp.Server, b backend.Backend) {
	mcp.AddTool(s, &mcp.Tool{
		Name: "get_job_queue",
		Description: "Return the Kueue job queue for each ClusterQueue: GPU quota, admitted and pending workloads and GPUs, " +
			"the longest pending wait in minutes, and up to 10 pending workloads ordered by priority (highest first), then oldest first. " +
			"Pass a ClusterQueue name to get one queue.",
		Annotations: &mcp.ToolAnnotations{ReadOnlyHint: true},
	}, jobQueueHandler(b))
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

		now := b.Now()
		out := JobQueueOutput{AsOf: now, Queues: make([]ClusterQueueStatus, 0, len(queues))}
		for _, q := range queues {
			out.Queues = append(out.Queues, summarizeQueue(q, workloads, now))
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

func summarizeQueue(q backend.ClusterQueue, workloads []backend.Workload, now time.Time) ClusterQueueStatus {
	st := ClusterQueueStatus{Name: q.Name, GPUQuota: q.GPUQuota, Pending: []PendingWorkload{}}
	var pending []backend.Workload
	for _, w := range workloads {
		if w.ClusterQueue != q.Name {
			continue
		}
		switch w.Status {
		case backend.WorkloadAdmitted:
			st.AdmittedWorkloads++
			st.AdmittedGPUs += w.GPUs
		case backend.WorkloadPending:
			pending = append(pending, w)
			st.PendingGPUs += w.GPUs
		}
	}
	st.PendingWorkloads = len(pending)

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
		if i < maxPendingListed {
			st.Pending = append(st.Pending, PendingWorkload{
				Name:        w.Name,
				Namespace:   w.Namespace,
				LocalQueue:  w.LocalQueue,
				Priority:    w.Priority,
				GPUs:        w.GPUs,
				WaitMinutes: wait,
			})
		}
	}
	return st
}
