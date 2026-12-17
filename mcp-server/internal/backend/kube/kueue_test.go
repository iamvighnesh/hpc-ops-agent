package kube

import (
	"context"
	"errors"
	"testing"
	"time"

	corev1 "k8s.io/api/core/v1"
	"k8s.io/apimachinery/pkg/api/resource"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/runtime"
	"k8s.io/client-go/kubernetes/fake"
	kueue "sigs.k8s.io/kueue/apis/kueue/v1beta2"
	kueuefake "sigs.k8s.io/kueue/client-go/clientset/versioned/fake"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
)

var (
	created  = time.Date(2026, 12, 15, 6, 0, 0, 0, time.UTC)
	admitted = time.Date(2026, 12, 15, 5, 1, 0, 0, time.UTC)
)

func gpuFlavor(name string, gpus int64) kueue.FlavorQuotas {
	return kueue.FlavorQuotas{
		Name: kueue.ResourceFlavorReference(name),
		Resources: []kueue.ResourceQuota{
			{Name: corev1.ResourceCPU, NominalQuota: resource.MustParse("512")},
			{Name: GPUResource, NominalQuota: *resource.NewQuantity(gpus, resource.DecimalSI)},
		},
	}
}

func localQueue(namespace, name, clusterQueue string) *kueue.LocalQueue {
	return &kueue.LocalQueue{
		ObjectMeta: metav1.ObjectMeta{Namespace: namespace, Name: name},
		Spec:       kueue.LocalQueueSpec{ClusterQueue: kueue.ClusterQueueReference(clusterQueue)},
	}
}

type workloadOption func(*kueue.Workload)

// workload is a Workload owned by a batch Job, with one pod set of count
// pods asking for gpusPerPod each.
func workload(namespace, job, queue string, count int32, gpusPerPod int64, opts ...workloadOption) *kueue.Workload {
	controller := true
	priority := int32(100)
	wl := &kueue.Workload{
		ObjectMeta: metav1.ObjectMeta{
			Namespace:         namespace,
			Name:              "job-" + job + "-6c1f2",
			CreationTimestamp: metav1.NewTime(created),
			OwnerReferences: []metav1.OwnerReference{{
				APIVersion: "batch/v1", Kind: "Job", Name: job, UID: "uid-" + "job", Controller: &controller,
			}},
		},
		Spec: kueue.WorkloadSpec{
			QueueName: kueue.LocalQueueName(queue),
			Priority:  &priority,
			PodSets: []kueue.PodSet{{
				Name:  "main",
				Count: count,
				Template: corev1.PodTemplateSpec{Spec: corev1.PodSpec{Containers: []corev1.Container{{
					Name: "main",
					Resources: corev1.ResourceRequirements{Requests: corev1.ResourceList{
						GPUResource: *resource.NewQuantity(gpusPerPod, resource.DecimalSI),
					}},
				}}}},
			}},
		},
	}
	for _, o := range opts {
		o(wl)
	}
	return wl
}

func condition(kind string, status metav1.ConditionStatus, at time.Time) workloadOption {
	return func(wl *kueue.Workload) {
		wl.Status.Conditions = append(wl.Status.Conditions, metav1.Condition{
			Type: kind, Status: status, Reason: "Test", LastTransitionTime: metav1.NewTime(at),
		})
	}
}

func admittedTo(clusterQueue string) workloadOption {
	return func(wl *kueue.Workload) {
		condition(kueue.WorkloadQuotaReserved, metav1.ConditionTrue, admitted)(wl)
		wl.Status.Admission = &kueue.Admission{ClusterQueue: kueue.ClusterQueueReference(clusterQueue)}
	}
}

func kueueBackend(objects ...runtime.Object) *Backend {
	return New(fake.NewClientset(), kueuefake.NewClientset(objects...), Options{})
}

func TestClusterQueuesSumGPUQuotaAcrossFlavorsAndApplyDefaults(t *testing.T) {
	b := kueueBackend(
		&kueue.ClusterQueue{
			ObjectMeta: metav1.ObjectMeta{Name: "gpu-training"},
			Spec: kueue.ClusterQueueSpec{
				ResourceGroups: []kueue.ResourceGroup{{
					CoveredResources: []corev1.ResourceName{corev1.ResourceCPU, GPUResource},
					Flavors:          []kueue.FlavorQuotas{gpuFlavor("spot", 32), gpuFlavor("ondemand", 32)},
				}},
				CohortName:       "research",
				QueueingStrategy: kueue.StrictFIFO,
				Preemption:       &kueue.ClusterQueuePreemption{WithinClusterQueue: kueue.PreemptionPolicyLowerPriority},
			},
		},
		&kueue.ClusterQueue{
			ObjectMeta: metav1.ObjectMeta{Name: "gpu-inference"},
			Spec: kueue.ClusterQueueSpec{
				ResourceGroups: []kueue.ResourceGroup{{Flavors: []kueue.FlavorQuotas{gpuFlavor("ondemand", 16)}}},
			},
		},
	)

	got, err := b.ClusterQueues(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	want := []backend.ClusterQueue{
		{Name: "gpu-inference", GPUQuota: 16, QueueingStrategy: backend.BestEffortFIFO, WithinQueuePreemption: backend.PreemptNever},
		{
			Name: "gpu-training", GPUQuota: 64, Cohort: "research",
			QueueingStrategy: backend.StrictFIFO, WithinQueuePreemption: backend.PreemptLowerPriority,
		},
	}
	if len(got) != len(want) {
		t.Fatalf("got %+v, want %+v", got, want)
	}
	for i := range want {
		if got[i] != want[i] {
			t.Errorf("queue %d = %+v, want %+v", i, got[i], want[i])
		}
	}
}

func TestWorkloadsMapPendingAndAdmittedAndSkipFinishedOrInactive(t *testing.T) {
	inactive := false
	b := kueueBackend(
		localQueue("team-research", "research", "gpu-training"),
		localQueue("team-ml", "ml", "gpu-training"),
		workload("team-research", "rl-sweep-1", "research", 2, 8),
		workload("team-ml", "eval-e", "ml", 2, 4, admittedTo("gpu-training")),
		workload("team-ml", "done", "ml", 1, 8, admittedTo("gpu-training"),
			condition(kueue.WorkloadFinished, metav1.ConditionTrue, admitted)),
		workload("team-ml", "paused", "ml", 1, 8, func(wl *kueue.Workload) { wl.Spec.Active = &inactive }),
		workload("team-ml", "waiting", "ml", 1, 1,
			condition(kueue.WorkloadQuotaReserved, metav1.ConditionFalse, admitted)),
	)

	got, err := b.Workloads(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 3 {
		t.Fatalf("got %d workloads, want 3: %+v", len(got), got)
	}

	eval, waiting, rl := got[0], got[1], got[2]
	if eval.Name != "eval-e" || eval.WorkloadName != "job-eval-e-6c1f2" || eval.Status != backend.WorkloadAdmitted ||
		eval.GPUs != 8 || eval.ClusterQueue != "gpu-training" || eval.AdmittedAt == nil || !eval.AdmittedAt.Equal(admitted) {
		t.Errorf("eval-e = %+v", eval)
	}
	if waiting.Name != "waiting" || waiting.Status != backend.WorkloadPending || waiting.AdmittedAt != nil {
		t.Errorf("waiting = %+v", waiting)
	}
	wantRL := backend.Workload{
		Name: "rl-sweep-1", WorkloadName: "job-rl-sweep-1-6c1f2", Namespace: "team-research",
		LocalQueue: "research", ClusterQueue: "gpu-training", Priority: 100, GPUs: 16,
		Status: backend.WorkloadPending, CreatedAt: created,
	}
	if rl != wantRL {
		t.Errorf("rl-sweep-1 = %+v, want %+v", rl, wantRL)
	}
}

func TestWorkloadWithoutControllerUsesItsOwnName(t *testing.T) {
	wl := workload("ns", "x", "q", 1, 1, func(wl *kueue.Workload) { wl.OwnerReferences = nil })
	got, err := kueueBackend(wl).Workloads(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if got[0].Name != wl.Name || got[0].ClusterQueue != "" {
		t.Errorf("workload = %+v; want name %q and no cluster queue (unknown LocalQueue)", got[0], wl.Name)
	}
}

func TestKueueMethodsWithoutAKueueClientAreNotAvailable(t *testing.T) {
	b := New(fake.NewClientset(), nil, Options{})
	if _, err := b.ClusterQueues(context.Background()); !errors.Is(err, ErrNotAvailable) {
		t.Errorf("ClusterQueues error = %v, want ErrNotAvailable", err)
	}
	if _, err := b.Workloads(context.Background()); !errors.Is(err, ErrNotAvailable) {
		t.Errorf("Workloads error = %v, want ErrNotAvailable", err)
	}
}
