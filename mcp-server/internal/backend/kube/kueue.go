package kube

import (
	"context"
	"fmt"
	"maps"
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
		Flavors:               queueFlavors(cq),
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

// queueFlavors lists the flavors that give the queue GPU quota, in the
// order Kueue tries them, with the quota admitted workloads hold in each
// (status.flavorsReservation).
func queueFlavors(cq *kueue.ClusterQueue) []backend.QueueFlavor {
	reserved := map[string]int{}
	for _, f := range cq.Status.FlavorsReservation {
		for _, r := range f.Resources {
			if r.Name == GPUResource {
				reserved[string(f.Name)] += int(r.Total.Value())
			}
		}
	}
	out := []backend.QueueFlavor{}
	for _, group := range cq.Spec.ResourceGroups {
		for _, flavor := range group.Flavors {
			for _, r := range flavor.Resources {
				if r.Name == GPUResource {
					out = append(out, backend.QueueFlavor{
						Name:         string(flavor.Name),
						GPUQuota:     int(r.NominalQuota.Value()),
						AdmittedGPUs: reserved[string(flavor.Name)],
					})
				}
			}
		}
	}
	return out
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
				w.Flavor = gpuFlavor(wl.Status.Admission)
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

// gpuFlavor is the flavor the admission assigned to GPUs, with distinct
// flavors of different pod sets comma-separated.
func gpuFlavor(a *kueue.Admission) string {
	var flavors []string
	for _, ps := range a.PodSetAssignments {
		if f, ok := ps.Flavors[GPUResource]; ok && !slices.Contains(flavors, string(f)) {
			flavors = append(flavors, string(f))
		}
	}
	slices.Sort(flavors)
	return strings.Join(flavors, ",")
}

// ResourceFlavors implements backend.Backend. A flavor's nodes are the
// nodes that carry all of its nodeLabels; only Ready ones count.
func (b *Backend) ResourceFlavors(ctx context.Context) ([]backend.ResourceFlavor, error) {
	if b.kueue == nil {
		return nil, fmt.Errorf("Kueue resource flavors: %w", ErrNotAvailable)
	}
	flavors, err := b.kueue.KueueV1beta2().ResourceFlavors().List(ctx, metav1.ListOptions{})
	if err != nil {
		return nil, fmt.Errorf("list Kueue ResourceFlavors: %w", err)
	}
	nodes, err := b.client.CoreV1().Nodes().List(ctx, metav1.ListOptions{})
	if err != nil {
		return nil, fmt.Errorf("list nodes: %w", err)
	}
	pods, err := b.client.CoreV1().Pods(metav1.NamespaceAll).List(ctx, metav1.ListOptions{})
	if err != nil {
		return nil, fmt.Errorf("list pods: %w", err)
	}
	allocated := gpusByNode(pods.Items)

	out := make([]backend.ResourceFlavor, 0, len(flavors.Items))
	for i := range flavors.Items {
		f := &flavors.Items[i]
		rf := backend.ResourceFlavor{Name: f.Name, NodeLabels: map[string]string{}}
		maps.Copy(rf.NodeLabels, f.Spec.NodeLabels)
		for j := range nodes.Items {
			n := &nodes.Items[j]
			if ready, _, _ := readiness(n); !ready || !hasLabels(n.Labels, rf.NodeLabels) {
				continue
			}
			rf.ReadyNodes++
			rf.GPUFreeOnReadyNodes += max(nodeGPUs(n)-allocated[n.Name], 0)
		}
		out = append(out, rf)
	}
	return out, nil
}

// hasLabels reports whether labels contains every key and value of want.
func hasLabels(labels, want map[string]string) bool {
	for k, v := range want {
		if got, ok := labels[k]; !ok || got != v {
			return false
		}
	}
	return true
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
