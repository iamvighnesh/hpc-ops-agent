// Package kube provides a Backend that reads a live Kubernetes cluster.
//
// It reads nodes and pods with client-go, and Kueue ClusterQueues, LocalQueues
// and Workloads with Kueue's typed client. Node pools are the values of one
// node label, by default Karpenter's karpenter.sh/nodepool. GPU usage comes
// from Prometheus when Options.Prometheus is set, spot evictions too when
// Options.SpotEvictions is, and costs from OpenCost when Options.OpenCost is
// set. A method without its source returns ErrNotAvailable, so tools report an
// error instead of mixing real and simulated data.
package kube

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"strings"
	"time"

	corev1 "k8s.io/api/core/v1"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/client-go/kubernetes"
	kueueclient "sigs.k8s.io/kueue/client-go/clientset/versioned"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/opencost"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/prom"
)

// Compile-time checks of the interfaces *Backend satisfies.
var (
	_ backend.Backend          = (*Backend)(nil)
	_ backend.CostEstimator    = (*Backend)(nil)
	_ backend.EvictionRecorder = (*Backend)(nil)
)

// DefaultPoolLabel is the node label that names a node's pool unless
// Options.PoolLabel says otherwise.
const DefaultPoolLabel = "karpenter.sh/nodepool"

// GPUResource is the extended resource the NVIDIA device plugin advertises.
const GPUResource corev1.ResourceName = "nvidia.com/gpu"

// Labels that mark a node as spot capacity: Karpenter's, and AKS's for
// spot node pools.
const (
	capacityTypeLabel      = "karpenter.sh/capacity-type"
	scaleSetPriorityLabel  = "kubernetes.azure.com/scalesetpriority"
	instanceTypeLabel      = corev1.LabelInstanceTypeStable
	spotValue              = "spot"
	noReadyConditionReason = "NoReadyCondition"
)

// ErrNotAvailable is returned by methods whose data source the kube backend
// does not read yet.
var ErrNotAvailable = errors.New("not available from the kube backend yet")

// Options configure a Backend.
type Options struct {
	// ClusterName is reported by ClusterSummary; Kubernetes has no cluster
	// name of its own, so it usually comes from the kubeconfig context.
	ClusterName string
	// PoolLabel is the node label whose value names the node's pool. Nodes
	// without it are counted in the cluster's node count but in no pool.
	PoolLabel string
	// Prometheus holds the cluster's dcgm-exporter metrics. Nil makes
	// GPUUsage return ErrNotAvailable.
	Prometheus *prom.Client
	// SpotEvictions says that Prometheus also holds the series of the spot
	// eviction recorder. Without it SpotEvictions returns ErrNotAvailable.
	SpotEvictions bool
	// OpenCost holds the cluster's costs. Nil makes CostAllocations return
	// ErrNotAvailable.
	OpenCost *opencost.Client
	// Now returns the current time; nil means time.Now.
	Now func() time.Time
}

// Backend reads cluster state through a Kubernetes client.
type Backend struct {
	client kubernetes.Interface
	kueue  kueueclient.Interface
	opts   Options
}

// New returns a Backend that reads core objects through client and Kueue
// objects through kueue. A nil kueue client, for a cluster without Kueue,
// makes ClusterQueues and Workloads return ErrNotAvailable.
func New(client kubernetes.Interface, kueue kueueclient.Interface, opts Options) *Backend {
	if opts.PoolLabel == "" {
		opts.PoolLabel = DefaultPoolLabel
	}
	if opts.Now == nil {
		opts.Now = time.Now
	}
	return &Backend{client: client, kueue: kueue, opts: opts}
}

// ClusterName returns the name ClusterSummary reports: opts.ClusterName, or
// the kubeconfig context name when that was empty.
func (b *Backend) ClusterName() string {
	return b.opts.ClusterName
}

// Unavailable implements backend.Partial: spot evictions need the recorder's
// series in Prometheus, cost needs OpenCost, GPU usage Prometheus and Kueue
// data a Kueue client.
func (b *Backend) Unavailable() []backend.Data {
	var missing []backend.Data
	if !b.recordsEvictions() {
		missing = append(missing, backend.DataSpotEvictions)
	}
	if b.opts.OpenCost == nil {
		missing = append(missing, backend.DataCost)
	}
	if b.opts.Prometheus == nil {
		missing = append(missing, backend.DataGPUUsage)
	}
	if b.kueue == nil {
		missing = append(missing, backend.DataKueue)
	}
	return missing
}

// Now implements backend.Backend.
func (b *Backend) Now() time.Time {
	return b.opts.Now().UTC()
}

// ClusterSummary implements backend.Backend.
func (b *Backend) ClusterSummary(ctx context.Context) (backend.ClusterSummary, error) {
	version, err := b.client.Discovery().ServerVersion()
	if err != nil {
		return backend.ClusterSummary{}, fmt.Errorf("read server version: %w", err)
	}
	nodes, err := b.client.CoreV1().Nodes().List(ctx, metav1.ListOptions{})
	if err != nil {
		return backend.ClusterSummary{}, fmt.Errorf("list nodes: %w", err)
	}
	pools := b.groupNodes(nodes.Items)
	summary := backend.ClusterSummary{
		Name:              b.opts.ClusterName,
		KubernetesVersion: version.GitVersion,
		NodeCount:         len(nodes.Items),
		Pools:             make([]backend.NodePool, 0, len(pools)),
	}
	for _, p := range pools {
		summary.Pools = append(summary.Pools, backend.NodePool{
			Name:      p.name,
			NodeCount: len(p.nodes),
			GPUs:      p.gpuCapacity(),
			Spot:      p.spot(),
		})
	}
	return summary, nil
}

// NodePools implements backend.Backend.
func (b *Backend) NodePools(ctx context.Context) ([]backend.NodePoolStatus, error) {
	nodes, err := b.client.CoreV1().Nodes().List(ctx, metav1.ListOptions{})
	if err != nil {
		return nil, fmt.Errorf("list nodes: %w", err)
	}
	// Pods in every namespace, because GPU requests count wherever they are.
	pods, err := b.client.CoreV1().Pods(metav1.NamespaceAll).List(ctx, metav1.ListOptions{})
	if err != nil {
		return nil, fmt.Errorf("list pods: %w", err)
	}
	allocated := gpusByNode(pods.Items)

	pools := b.groupNodes(nodes.Items)
	out := make([]backend.NodePoolStatus, 0, len(pools))
	for _, p := range pools {
		status := backend.NodePoolStatus{
			Name:          p.name,
			InstanceType:  p.instanceTypes(),
			Spot:          p.spot(),
			Nodes:         len(p.nodes),
			GPUCapacity:   p.gpuCapacity(),
			NotReadyNodes: []backend.NotReadyNode{},
		}
		for _, n := range p.nodes {
			used := allocated[n.Name]
			status.GPUAllocated += used
			ready, reason, since := readiness(n)
			if ready {
				status.ReadyNodes++
				continue
			}
			status.NotReadyNodes = append(status.NotReadyNodes, backend.NotReadyNode{
				Name:         n.Name,
				Reason:       reason,
				Since:        since,
				GPUCapacity:  nodeGPUs(n),
				GPUAllocated: used,
			})
		}
		out = append(out, status)
	}
	return out, nil
}

// CostAllocations implements backend.Backend.
func (b *Backend) CostAllocations(ctx context.Context, from, to time.Time) ([]backend.CostAllocation, error) {
	if b.opts.OpenCost == nil {
		return nil, fmt.Errorf("costs, without an opencost setting for this cluster: %w", ErrNotAvailable)
	}
	return b.opts.OpenCost.Allocations(ctx, from, to)
}

// CostNote implements backend.CostEstimator.
func (b *Backend) CostNote() string {
	return "OpenCost estimates: resource use times the prices OpenCost is set up with, not the cloud bill. " +
		"Negotiated discounts, reservations and actual GPU prices may not be included."
}

// pool is the nodes that share one pool label value.
type pool struct {
	name  string
	nodes []*corev1.Node
}

// groupNodes groups labelled nodes by pool, sorted by pool name then node
// name, so output does not depend on list order.
func (b *Backend) groupNodes(nodes []corev1.Node) []pool {
	byName := map[string]*pool{}
	for i := range nodes {
		n := &nodes[i]
		name := n.Labels[b.opts.PoolLabel]
		if name == "" {
			continue
		}
		p, ok := byName[name]
		if !ok {
			p = &pool{name: name}
			byName[name] = p
		}
		p.nodes = append(p.nodes, n)
	}
	out := make([]pool, 0, len(byName))
	for _, p := range byName {
		slices.SortFunc(p.nodes, func(x, y *corev1.Node) int { return strings.Compare(x.Name, y.Name) })
		out = append(out, *p)
	}
	slices.SortFunc(out, func(x, y pool) int { return strings.Compare(x.name, y.name) })
	return out
}

func (p pool) gpuCapacity() int {
	total := 0
	for _, n := range p.nodes {
		total += nodeGPUs(n)
	}
	return total
}

// spot reports whether any node in the pool is spot capacity. Pools are
// normally all spot or all on-demand.
func (p pool) spot() bool {
	return slices.ContainsFunc(p.nodes, func(n *corev1.Node) bool {
		return n.Labels[capacityTypeLabel] == spotValue || strings.EqualFold(n.Labels[scaleSetPriorityLabel], spotValue)
	})
}

// instanceTypes returns the pool's instance types, sorted and joined with
// commas when a pool mixes types, as Karpenter pools may.
func (p pool) instanceTypes() string {
	var types []string
	for _, n := range p.nodes {
		if t := n.Labels[instanceTypeLabel]; t != "" && !slices.Contains(types, t) {
			types = append(types, t)
		}
	}
	slices.Sort(types)
	return strings.Join(types, ",")
}

// nodeGPUs is the node's allocatable GPUs: what the scheduler can hand out.
func nodeGPUs(n *corev1.Node) int {
	q, ok := n.Status.Allocatable[GPUResource]
	if !ok {
		return 0
	}
	return int(q.Value())
}

// readiness reports whether the node's Ready condition is True and, if not,
// why and since when.
func readiness(n *corev1.Node) (ready bool, reason string, since time.Time) {
	for _, c := range n.Status.Conditions {
		if c.Type != corev1.NodeReady {
			continue
		}
		if c.Status == corev1.ConditionTrue {
			return true, "", time.Time{}
		}
		return false, c.Reason, c.LastTransitionTime.UTC()
	}
	return false, noReadyConditionReason, n.CreationTimestamp.UTC()
}

// gpusByNode sums the GPU requests of pods that hold their node's GPUs:
// scheduled pods that have not finished.
func gpusByNode(pods []corev1.Pod) map[string]int {
	out := map[string]int{}
	for i := range pods {
		if p := &pods[i]; holdsGPUs(p) {
			out[p.Spec.NodeName] += podGPUs(&p.Spec)
		}
	}
	return out
}

// holdsGPUs reports whether a pod takes GPUs on a node: it asks for some, is
// scheduled and has not finished.
func holdsGPUs(p *corev1.Pod) bool {
	return p.Spec.NodeName != "" && p.Status.Phase != corev1.PodSucceeded && p.Status.Phase != corev1.PodFailed &&
		podGPUs(&p.Spec) > 0
}

// podGPUs is a pod's effective GPU request, as the scheduler computes it:
// the larger of the sum over containers and the largest init container.
func podGPUs(spec *corev1.PodSpec) int {
	sum := 0
	for _, c := range spec.Containers {
		sum += containerGPUs(c)
	}
	for _, c := range spec.InitContainers {
		sum = max(sum, containerGPUs(c))
	}
	return sum
}

func containerGPUs(c corev1.Container) int {
	if q, ok := c.Resources.Requests[GPUResource]; ok {
		return int(q.Value())
	}
	// Extended resources may set only a limit; the request then defaults to it.
	if q, ok := c.Resources.Limits[GPUResource]; ok {
		return int(q.Value())
	}
	return 0
}
