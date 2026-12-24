package kube

import (
	"context"
	"errors"
	"slices"
	"testing"
	"time"

	corev1 "k8s.io/api/core/v1"
	"k8s.io/apimachinery/pkg/api/resource"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/runtime"
	"k8s.io/apimachinery/pkg/version"
	fakediscovery "k8s.io/client-go/discovery/fake"
	"k8s.io/client-go/kubernetes/fake"
	kueuefake "sigs.k8s.io/kueue/client-go/clientset/versioned/fake"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/opencost"
)

var (
	asOf     = time.Date(2026, 12, 15, 9, 0, 0, 0, time.UTC)
	notReady = time.Date(2026, 12, 15, 8, 20, 0, 0, time.UTC)
)

type nodeOption func(*corev1.Node)

func node(name string, labels map[string]string, gpus int64, opts ...nodeOption) *corev1.Node {
	n := &corev1.Node{
		ObjectMeta: metav1.ObjectMeta{Name: name, Labels: labels},
		Status: corev1.NodeStatus{
			Allocatable: corev1.ResourceList{},
			Conditions: []corev1.NodeCondition{
				{Type: corev1.NodeReady, Status: corev1.ConditionTrue},
			},
		},
	}
	if gpus > 0 {
		n.Status.Allocatable[GPUResource] = *resource.NewQuantity(gpus, resource.DecimalSI)
	}
	for _, o := range opts {
		o(n)
	}
	return n
}

func notReadySince(since time.Time) nodeOption {
	return func(n *corev1.Node) {
		n.Status.Conditions = []corev1.NodeCondition{{
			Type:               corev1.NodeReady,
			Status:             corev1.ConditionUnknown,
			Reason:             "NodeStatusUnknown",
			LastTransitionTime: metav1.NewTime(since),
		}}
	}
}

func gpuPod(name, nodeName string, phase corev1.PodPhase, gpus int64) *corev1.Pod {
	return &corev1.Pod{
		ObjectMeta: metav1.ObjectMeta{Name: name, Namespace: "team-ml"},
		Spec: corev1.PodSpec{
			NodeName: nodeName,
			Containers: []corev1.Container{{
				Name: "main",
				Resources: corev1.ResourceRequirements{
					Limits: corev1.ResourceList{GPUResource: *resource.NewQuantity(gpus, resource.DecimalSI)},
				},
			}},
		},
		Status: corev1.PodStatus{Phase: phase},
	}
}

func poolLabels(name string, extra map[string]string) map[string]string {
	labels := map[string]string{DefaultPoolLabel: name}
	for k, v := range extra {
		labels[k] = v
	}
	return labels
}

func newBackend(t *testing.T, objects ...runtime.Object) *Backend {
	t.Helper()
	client := fake.NewClientset(objects...)
	disco, ok := client.Discovery().(*fakediscovery.FakeDiscovery)
	if !ok {
		t.Fatal("fake clientset has no FakeDiscovery")
	}
	disco.FakedServerVersion = &version.Info{GitVersion: "v1.36.1"}
	return New(client, nil, Options{ClusterName: "kind-hpc-ops", Now: func() time.Time { return asOf }})
}

func cluster(t *testing.T) *Backend {
	t.Helper()
	spot := map[string]string{
		capacityTypeLabel: "spot",
		instanceTypeLabel: "Standard_NC24ads_A100_v4",
	}
	ondemand := map[string]string{
		capacityTypeLabel: "on-demand",
		instanceTypeLabel: "Standard_ND96isr_H100_v5",
	}
	return newBackend(t,
		node("spot-1", poolLabels("gpu-spot", spot), 8),
		node("spot-2", poolLabels("gpu-spot", spot), 8, notReadySince(notReady)),
		node("ondemand-1", poolLabels("gpu-ondemand", ondemand), 8),
		node("system-1", nil, 0),
		gpuPod("train-a", "spot-1", corev1.PodRunning, 4),
		gpuPod("train-b", "spot-1", corev1.PodPending, 2),
		gpuPod("done", "spot-1", corev1.PodSucceeded, 2),
		gpuPod("unscheduled", "", corev1.PodPending, 8),
		gpuPod("serve", "ondemand-1", corev1.PodRunning, 8),
	)
}

func TestClusterSummaryGroupsLabelledNodesIntoPools(t *testing.T) {
	got, err := cluster(t).ClusterSummary(context.Background())
	if err != nil {
		t.Fatal(err)
	}

	if got.Name != "kind-hpc-ops" || got.KubernetesVersion != "v1.36.1" {
		t.Errorf("name, version = %q, %q", got.Name, got.KubernetesVersion)
	}
	// system-1 has no pool label: it counts as a node but belongs to no pool.
	if got.NodeCount != 4 {
		t.Errorf("NodeCount = %d, want 4", got.NodeCount)
	}
	want := []backend.NodePool{
		{Name: "gpu-ondemand", NodeCount: 1, GPUs: 8, Spot: false},
		{Name: "gpu-spot", NodeCount: 2, GPUs: 16, Spot: true},
	}
	if len(got.Pools) != len(want) {
		t.Fatalf("Pools = %+v, want %+v", got.Pools, want)
	}
	for i := range want {
		if got.Pools[i] != want[i] {
			t.Errorf("Pools[%d] = %+v, want %+v", i, got.Pools[i], want[i])
		}
	}
}

func TestNodePoolsCountsAllocatedGPUsAndNotReadyNodes(t *testing.T) {
	got, err := cluster(t).NodePools(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 2 {
		t.Fatalf("got %d pools, want 2", len(got))
	}

	ondemand, spot := got[0], got[1]
	if ondemand.Name != "gpu-ondemand" || ondemand.GPUAllocated != 8 || ondemand.ReadyNodes != 1 {
		t.Errorf("gpu-ondemand = %+v", ondemand)
	}
	if ondemand.NotReadyNodes == nil || len(ondemand.NotReadyNodes) != 0 {
		t.Errorf("gpu-ondemand NotReadyNodes = %#v, want empty non-nil list", ondemand.NotReadyNodes)
	}

	// Running and pending pods on spot-1 hold 6 GPUs; the finished and the
	// unscheduled pod hold none.
	if spot.GPUAllocated != 6 || spot.GPUCapacity != 16 {
		t.Errorf("gpu-spot allocated, capacity = %d, %d; want 6, 16", spot.GPUAllocated, spot.GPUCapacity)
	}
	if !spot.Spot || spot.InstanceType != "Standard_NC24ads_A100_v4" {
		t.Errorf("gpu-spot spot, instance type = %v, %q", spot.Spot, spot.InstanceType)
	}
	if spot.Nodes != 2 || spot.ReadyNodes != 1 {
		t.Errorf("gpu-spot nodes, ready = %d, %d; want 2, 1", spot.Nodes, spot.ReadyNodes)
	}
	wantNotReady := backend.NotReadyNode{
		Name: "spot-2", Reason: "NodeStatusUnknown", Since: notReady, GPUCapacity: 8, GPUAllocated: 0,
	}
	if len(spot.NotReadyNodes) != 1 || spot.NotReadyNodes[0] != wantNotReady {
		t.Errorf("gpu-spot NotReadyNodes = %+v, want [%+v]", spot.NotReadyNodes, wantNotReady)
	}
}

func TestPoolLabelOption(t *testing.T) {
	label := "kubernetes.azure.com/agentpool"
	client := fake.NewClientset(
		node("aks-1", map[string]string{label: "gpunp", scaleSetPriorityLabel: "Spot"}, 4),
		node("karpenter-1", poolLabels("ignored", nil), 4),
	)
	b := New(client, nil, Options{PoolLabel: label})

	got, err := b.NodePools(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 1 || got[0].Name != "gpunp" || !got[0].Spot {
		t.Errorf("pools = %+v, want one spot pool gpunp", got)
	}
}

func TestPoolMixingInstanceTypesListsEachOnce(t *testing.T) {
	b := newBackend(t,
		node("a", poolLabels("mixed", map[string]string{instanceTypeLabel: "B"}), 1),
		node("b", poolLabels("mixed", map[string]string{instanceTypeLabel: "A"}), 1),
		node("c", poolLabels("mixed", map[string]string{instanceTypeLabel: "B"}), 1),
	)

	got, err := b.NodePools(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if got[0].InstanceType != "A,B" {
		t.Errorf("InstanceType = %q, want A,B", got[0].InstanceType)
	}
}

func TestNodeWithoutReadyConditionIsNotReadySinceCreation(t *testing.T) {
	created := asOf.Add(-time.Minute)
	b := newBackend(t, node("new", poolLabels("p", nil), 2, func(n *corev1.Node) {
		n.Status.Conditions = nil
		n.CreationTimestamp = metav1.NewTime(created)
	}))

	got, err := b.NodePools(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	nr := got[0].NotReadyNodes
	if len(nr) != 1 || nr[0].Reason != noReadyConditionReason || !nr[0].Since.Equal(created) {
		t.Errorf("NotReadyNodes = %+v", nr)
	}
}

func TestPodGPUsUsesTheLargerOfContainersAndInitContainers(t *testing.T) {
	gpus := func(n int64) corev1.ResourceRequirements {
		return corev1.ResourceRequirements{
			Requests: corev1.ResourceList{GPUResource: *resource.NewQuantity(n, resource.DecimalSI)},
		}
	}
	tests := []struct {
		name       string
		init, main []int64
		want       int
	}{
		{"containers sum", nil, []int64{1, 2}, 3},
		{"init larger", []int64{4}, []int64{1, 2}, 4},
		{"no gpus", nil, []int64{0}, 0},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			var p corev1.Pod
			for _, n := range tt.init {
				p.Spec.InitContainers = append(p.Spec.InitContainers, corev1.Container{Resources: gpus(n)})
			}
			for _, n := range tt.main {
				p.Spec.Containers = append(p.Spec.Containers, corev1.Container{Resources: gpus(n)})
			}
			if got := podGPUs(&p.Spec); got != tt.want {
				t.Errorf("podGPUs = %d, want %d", got, tt.want)
			}
		})
	}
}

func TestSourcesOutsideTheAPIServerAreNotAvailable(t *testing.T) {
	b := cluster(t)
	ctx := context.Background()
	errs := map[string]error{}
	_, errs["SpotEvictions"] = b.SpotEvictions(ctx, asOf)
	_, errs["CostAllocations"] = b.CostAllocations(ctx, asOf, asOf)
	_, errs["GPUUsage"] = b.GPUUsage(ctx)

	for name, err := range errs {
		if !errors.Is(err, ErrNotAvailable) {
			t.Errorf("%s error = %v, want ErrNotAvailable", name, err)
		}
	}
}

func TestUnavailableListsWhatTheBackendDoesNotRead(t *testing.T) {
	withoutKueue := []backend.Data{backend.DataSpotEvictions, backend.DataCost, backend.DataGPUUsage, backend.DataKueue}
	if got := New(fake.NewClientset(), nil, Options{}).Unavailable(); !slices.Equal(got, withoutKueue) {
		t.Errorf("Unavailable() without Kueue = %v, want %v", got, withoutKueue)
	}
	withKueue := New(fake.NewClientset(), kueuefake.NewClientset(), Options{}).Unavailable()
	if slices.Contains(withKueue, backend.DataKueue) {
		t.Errorf("Unavailable() with a Kueue client = %v, want no %q", withKueue, backend.DataKueue)
	}
}

func TestOpenCostMakesCostAvailable(t *testing.T) {
	client, err := opencost.New(opencost.Config{URL: "http://opencost.opencost.svc:9003"})
	if err != nil {
		t.Fatal(err)
	}
	got := New(fake.NewClientset(), nil, Options{OpenCost: client}).Unavailable()
	if slices.Contains(got, backend.DataCost) {
		t.Errorf("Unavailable() with OpenCost = %v, want no %q", got, backend.DataCost)
	}
}

func TestNowIsUTC(t *testing.T) {
	local := time.FixedZone("UTC+1", 3600)
	b := New(fake.NewClientset(), nil, Options{Now: func() time.Time { return asOf.In(local) }})
	if got := b.Now(); got.Location() != time.UTC || !got.Equal(asOf) {
		t.Errorf("Now() = %v, want %v in UTC", got, asOf)
	}
}
