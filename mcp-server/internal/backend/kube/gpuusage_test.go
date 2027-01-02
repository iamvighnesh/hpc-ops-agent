package kube

import (
	"context"
	"encoding/json"
	"fmt"
	"math"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"testing"
	"time"

	corev1 "k8s.io/api/core/v1"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/runtime"
	"k8s.io/client-go/kubernetes/fake"
	kueue "sigs.k8s.io/kueue/apis/kueue/v1beta2"
	kueuefake "sigs.k8s.io/kueue/client-go/clientset/versioned/fake"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/prom"
)

// podMetrics is one pod's averages as one dcgm-exporter version and one
// scrape config report them.
type podMetrics struct {
	metrics          dcgmMetrics
	labels           podLabels
	namespace, pod   string
	util, used, free float64
}

var (
	current, legacy = dcgmVersions[0], dcgmVersions[1]
	exported, honor = podLabelStyles[0], podLabelStyles[1]
)

// promServer answers the queries podAverages sends, by metric name and
// grouping labels. The e2e test runs the same PromQL on a real Prometheus.
func promServer(t *testing.T, data ...podMetrics) *prom.Client {
	t.Helper()
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		query := r.URL.Query().Get("query")
		result := []map[string]any{}
		for _, d := range data {
			for metric, value := range map[string]float64{
				d.metrics.util: d.util, d.metrics.memoryUsed: d.used, d.metrics.memoryFree: d.free,
			} {
				if math.IsInf(value, 0) || !strings.Contains(query, metric+"{") ||
					!strings.Contains(query, fmt.Sprintf("by (%s, %s)", d.labels.namespace, d.labels.pod)) {
					continue
				}
				result = append(result, map[string]any{
					"metric": map[string]string{d.labels.namespace: d.namespace, d.labels.pod: d.pod},
					"value":  []any{1797800000, fmt.Sprint(value)},
				})
			}
		}
		_ = json.NewEncoder(w).Encode(map[string]any{
			"status": "success", "data": map[string]any{"resultType": "vector", "result": result},
		})
	}))
	t.Cleanup(server.Close)
	client, err := prom.New(prom.Config{URL: server.URL})
	if err != nil {
		t.Fatal(err)
	}
	return client
}

func usageBackend(client *prom.Client, workloads []runtime.Object, objects ...runtime.Object) *Backend {
	objects = append(objects,
		node("spot-1", poolLabels("gpu-spot", nil), 8),
		node("ondemand-1", poolLabels("gpu-ondemand", nil), 8))
	return New(fake.NewClientset(objects...), kueuefake.NewClientset(workloads...), Options{Prometheus: client})
}

// ownedPod is a running GPU pod with a controller.
func ownedPod(name, nodeName string, gpus int64, kind, owner string) *corev1.Pod {
	p := gpuPod(name, nodeName, corev1.PodRunning, gpus)
	controller := true
	p.OwnerReferences = []metav1.OwnerReference{{Kind: kind, Name: owner, Controller: &controller}}
	return p
}

func gpuUsage(t *testing.T, b *Backend) []backend.GPUUsage {
	t.Helper()
	got, err := b.GPUUsage(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	for i := range got {
		got[i].AvgUtilPercent = math.Round(got[i].AvgUtilPercent*100) / 100
		got[i].AvgMemoryUsedPercent = math.Round(got[i].AvgMemoryUsedPercent*100) / 100
	}
	return got
}

func assertUsage(t *testing.T, got, want []backend.GPUUsage) {
	t.Helper()
	if !slices.Equal(got, want) {
		t.Errorf("GPUUsage() =\n%+v, want\n%+v", got, want)
	}
}

func TestGPUUsageReadsBothDCGMVersionsAndLabelStyles(t *testing.T) {
	client := promServer(t,
		podMetrics{current, exported, "team-ml", "a", 0.92, 60e9, 20e9},
		podMetrics{current, honor, "team-ml", "b", 0.5, 20e9, 60e9},
		podMetrics{legacy, exported, "team-ml", "c", 40, 1000, 3000},
		podMetrics{legacy, honor, "team-ml", "d", 12, 2000, 2000},
		// Halfway through an upgrade a pod has both names: the current ones win.
		podMetrics{legacy, honor, "team-ml", "b", 99, 1, 1},
	)
	b := usageBackend(client, nil,
		ownedPod("a", "spot-1", 2, "Job", "job-a"),
		ownedPod("b", "spot-1", 2, "Job", "job-b"),
		ownedPod("c", "spot-1", 2, "Job", "job-c"),
		ownedPod("d", "ondemand-1", 2, "Job", "job-d"))
	assertUsage(t, gpuUsage(t, b), []backend.GPUUsage{
		{Namespace: "team-ml", Workload: "job-a", Pool: "gpu-spot", GPUs: 2, AvgUtilPercent: 92, AvgMemoryUsedPercent: 75},
		{Namespace: "team-ml", Workload: "job-b", Pool: "gpu-spot", GPUs: 2, AvgUtilPercent: 50, AvgMemoryUsedPercent: 25},
		{Namespace: "team-ml", Workload: "job-c", Pool: "gpu-spot", GPUs: 2, AvgUtilPercent: 40, AvgMemoryUsedPercent: 25},
		{Namespace: "team-ml", Workload: "job-d", Pool: "gpu-ondemand", GPUs: 2, AvgUtilPercent: 12, AvgMemoryUsedPercent: 50},
	})
}

func TestGPUUsageWeighsAWorkloadsPodsByGPUs(t *testing.T) {
	client := promServer(t,
		podMetrics{current, exported, "team-ml", "big", 0.8, 3, 1},
		podMetrics{current, exported, "team-ml", "small", 0.4, 1, 3},
	)
	b := usageBackend(client, nil,
		ownedPod("big", "spot-1", 6, "Job", "train"), ownedPod("small", "spot-1", 2, "Job", "train"))
	assertUsage(t, gpuUsage(t, b), []backend.GPUUsage{
		// (6 x 80 + 2 x 40) / 8 and (6 x 75 + 2 x 25) / 8
		{Namespace: "team-ml", Workload: "train", Pool: "gpu-spot", GPUs: 8, AvgUtilPercent: 70, AvgMemoryUsedPercent: 62.5},
	})
}

func TestGPUUsageMarksGPUsWithoutMetrics(t *testing.T) {
	none := math.Inf(1) // leaves the metric out
	client := promServer(t,
		podMetrics{current, exported, "team-ml", "half-1", 0.8, 1, 1},
		podMetrics{current, exported, "team-ml", "no-memory", 0.8, none, none},
		// A pod that has since finished holds no GPUs, so it is left out.
		podMetrics{current, exported, "team-ml", "gone", 0.8, 1, 1},
	)
	b := usageBackend(client, nil,
		ownedPod("half-1", "spot-1", 4, "Job", "half"), ownedPod("half-2", "spot-1", 2, "Job", "half"),
		ownedPod("no-memory", "ondemand-1", 1, "Job", "partial"),
		gpuPod("gone", "spot-1", corev1.PodSucceeded, 1))
	assertUsage(t, gpuUsage(t, b), []backend.GPUUsage{
		{Namespace: "team-ml", Workload: "half", Pool: "gpu-spot", GPUs: 4, AvgUtilPercent: 80, AvgMemoryUsedPercent: 50},
		{Namespace: "team-ml", Workload: "half", Pool: "gpu-spot", GPUs: 2, Unmeasured: true},
		{Namespace: "team-ml", Workload: "partial", Pool: "gpu-ondemand", GPUs: 1, Unmeasured: true},
	})
}

// startedAgo sets how long before asOf a pod started.
func startedAgo(p *corev1.Pod, age time.Duration) *corev1.Pod {
	start := metav1.NewTime(asOf.Add(-age))
	p.Status.StartTime = &start
	return p
}

func TestGPUUsageSetsNewPodsApart(t *testing.T) {
	client := promServer(t,
		podMetrics{current, exported, "team-ml", "old", 0.8, 1, 1},
		// A new pod with the name of an earlier one, so with its metrics.
		podMetrics{current, exported, "team-ml", "again-0", 1, 1, 1},
		podMetrics{current, exported, "team-ml", "settled", 0.1, 1, 1},
	)
	b := usageBackend(client, nil,
		startedAgo(ownedPod("old", "spot-1", 1, "Job", "train"), time.Hour),
		startedAgo(ownedPod("new", "spot-1", 1, "Job", "train"), time.Minute),
		startedAgo(ownedPod("again-0", "spot-1", 1, "StatefulSet", "again"), time.Minute),
		startedAgo(ownedPod("settled", "spot-1", 1, "Job", "settled"), 4*time.Minute),
		startedAgo(ownedPod("silent", "spot-1", 1, "Job", "silent"), 5*time.Minute))
	b.opts.Now = func() time.Time { return asOf }
	assertUsage(t, gpuUsage(t, b), []backend.GPUUsage{
		{Namespace: "team-ml", Workload: "again", Pool: "gpu-spot", GPUs: 1, Unmeasured: true, JustStarted: true},
		{Namespace: "team-ml", Workload: "settled", Pool: "gpu-spot", GPUs: 1, AvgUtilPercent: 10, AvgMemoryUsedPercent: 50},
		{Namespace: "team-ml", Workload: "silent", Pool: "gpu-spot", GPUs: 1, Unmeasured: true},
		{Namespace: "team-ml", Workload: "train", Pool: "gpu-spot", GPUs: 1, AvgUtilPercent: 80, AvgMemoryUsedPercent: 50},
		{Namespace: "team-ml", Workload: "train", Pool: "gpu-spot", GPUs: 1, Unmeasured: true, JustStarted: true},
	})
}

func TestGPUUsageOnAClusterWithOnlyNewPods(t *testing.T) {
	b := usageBackend(promServer(t), nil, startedAgo(gpuPod("a", "spot-1", corev1.PodRunning, 1), time.Minute))
	b.opts.Now = func() time.Time { return asOf }
	assertUsage(t, gpuUsage(t, b), []backend.GPUUsage{
		{Namespace: "team-ml", Workload: "a", Pool: "gpu-spot", GPUs: 1, Unmeasured: true, JustStarted: true},
	})
}

func TestGPUUsageNamesWorkloadsLikeTheJobQueue(t *testing.T) {
	// A JobSet's pods belong to a child Job; Kueue's annotation leads to the JobSet.
	child := ownedPod("sweep-w-0-0", "spot-1", 1, "Job", "sweep-w-0")
	child.Annotations = map[string]string{kueue.WorkloadAnnotation: "job-sweep-6c1f2"}
	deployment := ownedPod("serve-7d9f-x2x", "spot-1", 1, "ReplicaSet", "serve-7d9f")
	deployment.Labels = map[string]string{"pod-template-hash": "7d9f"}
	b := usageBackend(promServer(t, podMetrics{current, exported, "x", "x", 1, 1, 1}),
		[]runtime.Object{workload("team-ml", "sweep", "ml", 1, 1)},
		child, deployment, gpuPod("bare", "spot-1", corev1.PodRunning, 1))
	var names []string
	for _, u := range gpuUsage(t, b) {
		names = append(names, u.Workload)
	}
	if want := []string{"bare", "serve", "sweep"}; !slices.Equal(names, want) {
		t.Errorf("workloads = %v, want %v", names, want)
	}
}

func TestGPUUsageFailsWithoutAnyDCGMMetrics(t *testing.T) {
	b := usageBackend(promServer(t), nil, gpuPod("a", "spot-1", corev1.PodRunning, 1))
	if _, err := b.GPUUsage(context.Background()); err == nil || !strings.Contains(err.Error(), "no DCGM GPU metrics") {
		t.Errorf("GPUUsage() error = %v, want one that says there are no DCGM metrics", err)
	}
	// With no GPU in use there is nothing to measure, so that is not a failure.
	if got := gpuUsage(t, usageBackend(promServer(t), nil)); len(got) != 0 {
		t.Errorf("GPUUsage() on an idle cluster = %+v, want none", got)
	}
}

func TestPrometheusMakesGPUUsageAvailable(t *testing.T) {
	if got := usageBackend(promServer(t), nil).Unavailable(); slices.Contains(got, backend.DataGPUUsage) {
		t.Errorf("Unavailable() with Prometheus = %v, want no %q", got, backend.DataGPUUsage)
	}
}
