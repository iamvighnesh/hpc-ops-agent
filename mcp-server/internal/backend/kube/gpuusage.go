package kube

import (
	"cmp"
	"context"
	"errors"
	"fmt"
	"math"
	"slices"
	"strings"
	"sync"
	"time"

	corev1 "k8s.io/api/core/v1"
	apierrors "k8s.io/apimachinery/pkg/api/errors"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	kueue "sigs.k8s.io/kueue/apis/kueue/v1beta2"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/prom"
)

// dcgmMetrics names the metrics GPUUsage reads. dcgm-exporter 4.9 renamed its
// default metrics and changed their units, and a cluster can run both
// versions during an upgrade, so both sets are always read.
type dcgmMetrics struct {
	util, memoryUsed, memoryFree string
	// utilScale turns a util sample into a percentage. Memory needs none:
	// used / (used + free) is the same in MiB and in bytes.
	utilScale float64
}

// dcgmVersions is ordered newest first; the first one with data for a pod wins.
var dcgmVersions = []dcgmMetrics{
	{
		util:       "DCGM_FI_DEV_GPU_UTIL_RATIO",
		memoryUsed: "DCGM_FI_DEV_FB_USED_BYTES",
		memoryFree: "DCGM_FI_DEV_FB_FREE_BYTES",
		utilScale:  100,
	},
	{
		util:       "DCGM_FI_DEV_GPU_UTIL",
		memoryUsed: "DCGM_FI_DEV_FB_USED",
		memoryFree: "DCGM_FI_DEV_FB_FREE",
		utilScale:  1,
	},
}

// podLabels names the two labels that identify the pod using a GPU.
type podLabels struct{ namespace, pod string }

// podLabelStyles are the labels a workload's pod ends up in. Prometheus sets
// namespace and pod to the exporter's own and moves the exporter's labels to
// exported_*, unless the scrape config honours the exporter's labels.
var podLabelStyles = []podLabels{
	{"exported_namespace", "exported_pod"},
	{"namespace", "pod"},
}

type podKey struct{ namespace, name string }

// settleTime is left out at the start of every pod. An exporter reads GPUs at
// intervals (30 seconds by default), so a new pod first gets the last reading
// of the pod that held the GPU before it: an idle job can look fully busy.
const settleTime = 2 * time.Minute

// justStartedAge is how long a pod may have no average before that needs
// another explanation than its age: settleTime, plus a minute for the query's
// steps and time for the first scrape.
const justStartedAge = 5 * time.Minute

// errNoGPUMetrics means that no pod at all has an average.
var errNoGPUMetrics = errors.New("Prometheus has no DCGM GPU metrics from the last hour; check that it scrapes dcgm-exporter")

// podUsage is one pod's average over the window, in percent.
type podUsage struct{ util, memory float64 }

// GPUUsage implements backend.Backend. The API server says which pods hold
// GPUs and Prometheus how busy those GPUs were, so a pod without metrics is
// reported as unmeasured rather than missed or taken for idle.
func (b *Backend) GPUUsage(ctx context.Context) ([]backend.GPUUsage, error) {
	if b.opts.Prometheus == nil {
		return nil, fmt.Errorf("GPU usage needs a prometheus setting: %w", ErrNotAvailable)
	}
	pods, err := b.client.CoreV1().Pods(metav1.NamespaceAll).List(ctx, metav1.ListOptions{})
	if err != nil {
		return nil, fmt.Errorf("list pods: %w", err)
	}
	holders := slices.DeleteFunc(pods.Items, func(p corev1.Pod) bool { return !holdsGPUs(&p) })
	if len(holders) == 0 {
		return []backend.GPUUsage{}, nil
	}
	nodes, err := b.client.CoreV1().Nodes().List(ctx, metav1.ListOptions{})
	if err != nil {
		return nil, fmt.Errorf("list nodes: %w", err)
	}
	poolOf := make(map[string]string, len(nodes.Items))
	for _, n := range nodes.Items {
		poolOf[n.Name] = n.Labels[b.opts.PoolLabel]
	}
	owners, err := b.workloadOwners(ctx)
	if err != nil {
		return nil, err
	}
	now := b.Now()
	usage, err := readPodUsage(ctx, b.opts.Prometheus)
	// On a cluster whose GPU pods are all new, no average yet is no failure.
	allNew := !slices.ContainsFunc(holders, func(p corev1.Pod) bool { return !startedWithin(&p, now, justStartedAge) })
	if err != nil && !(allNew && errors.Is(err, errNoGPUMetrics)) {
		return nil, err
	}
	return groupUsage(holders, poolOf, owners, usage, now), nil
}

// startedWithin says whether a pod is younger than d. A pod without a start
// time does not count as new.
func startedWithin(p *corev1.Pod, now time.Time, d time.Duration) bool {
	return p.Status.StartTime != nil && now.Sub(p.Status.StartTime.Time) < d
}

// groupUsage sums pods into workloads. A workload with pods in two pools, or
// with averages for only some of its pods, gets one entry for each part.
func groupUsage(
	pods []corev1.Pod, poolOf map[string]string, owners map[podKey]string, usage map[podKey]podUsage, now time.Time,
) []backend.GPUUsage {
	type group struct {
		namespace, workload, pool string
		unmeasured, justStarted   bool
	}
	groups := map[group]*backend.GPUUsage{}
	for i := range pods {
		p := &pods[i]
		u, measured := usage[podKey{p.Namespace, p.Name}]
		if startedWithin(p, now, settleTime) {
			// The average is from an earlier pod with the same name.
			u, measured = podUsage{}, false
		}
		g := group{
			p.Namespace, workloadName(p, owners), poolOf[p.Spec.NodeName],
			!measured, !measured && startedWithin(p, now, justStartedAge),
		}
		out, ok := groups[g]
		if !ok {
			out = &backend.GPUUsage{
				Namespace: g.namespace, Workload: g.workload, Pool: g.pool,
				Unmeasured: g.unmeasured, JustStarted: g.justStarted,
			}
			groups[g] = out
		}
		gpus := podGPUs(&p.Spec)
		// Running averages, weighted by GPUs.
		share := float64(gpus) / float64(out.GPUs+gpus)
		out.AvgUtilPercent += (u.util - out.AvgUtilPercent) * share
		out.AvgMemoryUsedPercent += (u.memory - out.AvgMemoryUsedPercent) * share
		out.GPUs += gpus
	}
	out := make([]backend.GPUUsage, 0, len(groups))
	for _, u := range groups {
		out = append(out, *u)
	}
	slices.SortFunc(out, func(x, y backend.GPUUsage) int {
		return cmp.Or(
			strings.Compare(x.Namespace, y.Namespace),
			strings.Compare(x.Workload, y.Workload),
			strings.Compare(x.Pool, y.Pool),
			// The measured part first, then the one without metrics.
			compareBool(x.Unmeasured, y.Unmeasured),
			compareBool(x.JustStarted, y.JustStarted),
		)
	})
	return out
}

// compareBool orders false before true.
func compareBool(x, y bool) int {
	switch {
	case x == y:
		return 0
	case y:
		return -1
	default:
		return 1
	}
}

// workloadOwners maps each Kueue Workload to the job that owns it, so that
// GPUUsage and Workloads name a job the same way. It is empty for a cluster
// without Kueue.
func (b *Backend) workloadOwners(ctx context.Context) (map[podKey]string, error) {
	owners := map[podKey]string{}
	if b.kueue == nil {
		return owners, nil
	}
	list, err := b.kueue.KueueV1beta2().Workloads(metav1.NamespaceAll).List(ctx, metav1.ListOptions{})
	if apierrors.IsNotFound(err) {
		return owners, nil // the cluster has no Kueue
	}
	if err != nil {
		return nil, fmt.Errorf("list Kueue Workloads: %w", err)
	}
	for i := range list.Items {
		wl := &list.Items[i]
		owners[podKey{wl.Namespace, wl.Name}] = ownerName(wl)
	}
	return owners, nil
}

// workloadName is the job a pod belongs to: the owner of the Kueue Workload
// that Kueue names on the pod, or else the pod's controller. A Deployment's
// pods are controlled by a ReplicaSet, whose name is the Deployment's plus a
// hash that the pod also carries as a label.
func workloadName(p *corev1.Pod, owners map[podKey]string) string {
	if name := owners[podKey{p.Namespace, p.Annotations[kueue.WorkloadAnnotation]}]; name != "" {
		return name
	}
	owner := metav1.GetControllerOf(p)
	if owner == nil {
		return p.Name
	}
	if hash := p.Labels["pod-template-hash"]; owner.Kind == "ReplicaSet" && hash != "" {
		return strings.TrimSuffix(owner.Name, "-"+hash)
	}
	return owner.Name
}

// readPodUsage returns every pod's average GPU use over the window. A pod
// counts only when utilisation and both memory metrics are there.
func readPodUsage(ctx context.Context, client *prom.Client) (map[podKey]podUsage, error) {
	type source struct {
		metrics dcgmMetrics
		labels  podLabels
	}
	var sources []source
	for _, labels := range podLabelStyles {
		for _, metrics := range dcgmVersions {
			sources = append(sources, source{metrics, labels})
		}
	}
	// One query per metric, because some managed services allow only one
	// metric name in a query. They run at once and fail together.
	results := make([][3]map[podKey]float64, len(sources))
	errs := make([]error, len(sources)*3)
	var wg sync.WaitGroup
	for i, s := range sources {
		for j, metric := range []string{s.metrics.util, s.metrics.memoryUsed, s.metrics.memoryFree} {
			wg.Go(func() {
				results[i][j], errs[i*3+j] = podAverages(ctx, client, metric, s.labels)
			})
		}
	}
	wg.Wait()
	for _, err := range errs {
		if err != nil {
			return nil, err // the queries differ only in names, so one error says it all
		}
	}

	out := map[podKey]podUsage{}
	found := false
	for i, s := range sources {
		util, used, free := results[i][0], results[i][1], results[i][2]
		found = found || len(util) > 0
		for pod, u := range util {
			usedAvg, hasUsed := used[pod]
			freeAvg, hasFree := free[pod]
			if _, done := out[pod]; done || !hasUsed || !hasFree || usedAvg+freeAvg <= 0 {
				continue
			}
			out[pod] = podUsage{util: u * s.metrics.utilScale, memory: 100 * usedAvg / (usedAvg + freeAvg)}
		}
	}
	if !found {
		return nil, errNoGPUMetrics
	}
	return out, nil
}

// podAverages returns the average of a metric per pod over the window. Each
// minute is averaged across the pod's GPUs first and the minutes after that.
// Averaging per series instead would give a series that started two minutes
// ago, after an exporter restart, the same weight as the 58 minutes before.
// A minute counts only if the pod had the metric settleTime earlier too.
func podAverages(ctx context.Context, client *prom.Client, metric string, labels podLabels) (map[podKey]float64, error) {
	selector := client.Selector(metric, labels.pod+`!=""`)
	if labels.pod == "pod" {
		// With exported_pod present, pod is the exporter's.
		selector = client.Selector(metric, `pod!=""`, `exported_pod=""`)
	}
	byPod := fmt.Sprintf("avg by (%s, %s)", labels.namespace, labels.pod)
	query := fmt.Sprintf("avg_over_time((%s (%s) and %s (%s offset %dm))[%dm:1m])",
		byPod, selector, byPod, selector, int(settleTime.Minutes()), int(backend.GPUUsageWindow.Minutes()))
	samples, err := client.Query(ctx, query)
	if err != nil {
		return nil, fmt.Errorf("read %s: %w", metric, err)
	}
	out := make(map[podKey]float64, len(samples))
	for _, s := range samples {
		if !math.IsNaN(s.Value) {
			out[podKey{s.Labels[labels.namespace], s.Labels[labels.pod]}] = s.Value
		}
	}
	return out, nil
}
