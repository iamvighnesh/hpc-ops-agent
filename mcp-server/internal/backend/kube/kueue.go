package kube

import (
	"context"
	"fmt"
	"slices"
	"strings"

	"k8s.io/apimachinery/pkg/api/meta"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	kueue "sigs.k8s.io/kueue/apis/kueue/v1beta2"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
)

// ClusterQueues implements backend.Backend. A queue's GPU quota is the sum
// of the nominal nvidia.com/gpu quota over all its flavors. Fields Kueue
// leaves empty get Kueue's defaults: BestEffortFIFO and Never.
func (b *Backend) ClusterQueues(ctx context.Context) ([]backend.ClusterQueue, error) {
	if b.kueue == nil {
		return nil, fmt.Errorf("Kueue cluster queues: %w", ErrNotAvailable)
	}
	list, err := b.kueue.KueueV1beta2().ClusterQueues().List(ctx, metav1.ListOptions{})
	if err != nil {
		return nil, fmt.Errorf("list Kueue ClusterQueues: %w", err)
	}
	out := make([]backend.ClusterQueue, 0, len(list.Items))
	for i := range list.Items {
		out = append(out, clusterQueue(&list.Items[i]))
	}
	slices.SortFunc(out, func(x, y backend.ClusterQueue) int { return strings.Compare(x.Name, y.Name) })
	return out, nil
}

func clusterQueue(cq *kueue.ClusterQueue) backend.ClusterQueue {
	out := backend.ClusterQueue{
		Name:                  cq.Name,
		GPUQuota:              gpuQuota(cq),
		Cohort:                string(cq.Spec.CohortName),
		QueueingStrategy:      string(cq.Spec.QueueingStrategy),
		WithinQueuePreemption: backend.PreemptNever,
	}
	if out.QueueingStrategy == "" {
		out.QueueingStrategy = backend.BestEffortFIFO
	}
	if p := cq.Spec.Preemption; p != nil && p.WithinClusterQueue != "" {
		out.WithinQueuePreemption = string(p.WithinClusterQueue)
	}
	return out
}

func gpuQuota(cq *kueue.ClusterQueue) int {
	total := 0
	for _, group := range cq.Spec.ResourceGroups {
		for _, flavor := range group.Flavors {
			for _, r := range flavor.Resources {
				if r.Name == GPUResource {
					total += int(r.NominalQuota.Value())
				}
			}
		}
	}
	return total
}

// Workloads implements backend.Backend. A workload that holds quota
// (QuotaReserved is True) is admitted; it may still wait on admission checks,
// but its GPUs already count against the queue. Finished workloads and those
// deactivated with spec.active=false are left out: they neither hold nor
// wait for quota.
func (b *Backend) Workloads(ctx context.Context) ([]backend.Workload, error) {
	if b.kueue == nil {
		return nil, fmt.Errorf("Kueue workloads: %w", ErrNotAvailable)
	}
	client := b.kueue.KueueV1beta2()
	workloads, err := client.Workloads(metav1.NamespaceAll).List(ctx, metav1.ListOptions{})
	if err != nil {
		return nil, fmt.Errorf("list Kueue Workloads: %w", err)
	}
	// A pending workload names only its LocalQueue; the LocalQueue names the
	// ClusterQueue it feeds.
	localQueues, err := client.LocalQueues(metav1.NamespaceAll).List(ctx, metav1.ListOptions{})
	if err != nil {
		return nil, fmt.Errorf("list Kueue LocalQueues: %w", err)
	}
	clusterQueueOf := map[string]string{}
	for _, lq := range localQueues.Items {
		clusterQueueOf[lq.Namespace+"/"+lq.Name] = string(lq.Spec.ClusterQueue)
	}

	out := make([]backend.Workload, 0, len(workloads.Items))
	for i := range workloads.Items {
		wl := &workloads.Items[i]
		if meta.IsStatusConditionTrue(wl.Status.Conditions, kueue.WorkloadFinished) {
			continue
		}
		if wl.Spec.Active != nil && !*wl.Spec.Active {
			continue
		}
		w := backend.Workload{
			Name:         ownerName(wl),
			WorkloadName: wl.Name,
			Namespace:    wl.Namespace,
			LocalQueue:   string(wl.Spec.QueueName),
			ClusterQueue: clusterQueueOf[wl.Namespace+"/"+string(wl.Spec.QueueName)],
			GPUs:         workloadGPUs(wl),
			Status:       backend.WorkloadPending,
			CreatedAt:    wl.CreationTimestamp.UTC(),
		}
		if wl.Spec.Priority != nil {
			w.Priority = int(*wl.Spec.Priority)
		}
		if reserved := meta.FindStatusCondition(wl.Status.Conditions, kueue.WorkloadQuotaReserved); reserved != nil &&
			reserved.Status == metav1.ConditionTrue {
			w.Status = backend.WorkloadAdmitted
			at := reserved.LastTransitionTime.UTC()
			w.AdmittedAt = &at
			if wl.Status.Admission != nil {
				w.ClusterQueue = string(wl.Status.Admission.ClusterQueue)
			}
		}
		out = append(out, w)
	}
	slices.SortFunc(out, func(x, y backend.Workload) int {
		if c := strings.Compare(x.Namespace, y.Namespace); c != 0 {
			return c
		}
		return strings.Compare(x.WorkloadName, y.WorkloadName)
	})
	return out, nil
}

// ownerName is the name of the job that owns the workload, or the
// workload's own name when it has no controller.
func ownerName(wl *kueue.Workload) string {
	if owner := metav1.GetControllerOf(wl); owner != nil {
		return owner.Name
	}
	return wl.Name
}

// workloadGPUs is the GPUs the workload asks for: each pod set's effective
// per-pod request times its pod count.
func workloadGPUs(wl *kueue.Workload) int {
	total := 0
	for i := range wl.Spec.PodSets {
		ps := &wl.Spec.PodSets[i]
		total += podGPUs(&ps.Template.Spec) * int(ps.Count)
	}
	return total
}
