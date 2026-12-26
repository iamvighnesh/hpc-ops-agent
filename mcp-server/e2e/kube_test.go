//go:build e2e

// Package e2e runs the kube backend and the MCP tools against the local
// cluster that `make up` creates. Run it with `make e2e`; plain `go test`
// skips it, because the build tag leaves the file out.
package e2e

import (
	"bufio"
	"context"
	"encoding/json"
	"maps"
	"math"
	"os"
	"os/exec"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend/fake"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend/kube"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/clusters"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/opencost"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/prom"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/tools"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/scenarios"
)

// newBackend reads the hpc-ops cluster that `make up` creates. It names the
// context because `make up` creates more than one cluster.
func newBackend(t *testing.T) *kube.Backend {
	t.Helper()
	return backendFor(t, "kind-hpc-ops")
}

func backendFor(t *testing.T, kubeContext string) *kube.Backend {
	t.Helper()
	b, err := kube.NewFromKubeconfig("", kubeContext, kube.Options{})
	if err != nil {
		t.Fatal(err)
	}
	return b
}

func TestNodePoolsMatchTheDefaultScenario(t *testing.T) {
	pools, err := newBackend(t).NodePools(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	byName := map[string]backend.NodePoolStatus{}
	for _, p := range pools {
		byName[p.Name] = p
	}

	want := map[string]struct {
		nodes, ready, capacity, allocated int
		spot                              bool
	}{
		"system":       {nodes: 2, ready: 2},
		"gpu-ondemand": {nodes: 4, ready: 4, capacity: 32, allocated: 24},
		"gpu-spot":     {nodes: 6, ready: 5, capacity: 48, allocated: 40, spot: true},
	}
	for name, w := range want {
		p, ok := byName[name]
		if !ok {
			t.Errorf("pool %s missing; got %v", name, pools)
			continue
		}
		if p.Nodes != w.nodes || p.ReadyNodes != w.ready || p.GPUCapacity != w.capacity ||
			p.GPUAllocated != w.allocated || p.Spot != w.spot {
			t.Errorf("pool %s = %+v, want %+v", name, p, w)
		}
	}
	if spot := byName["gpu-spot"]; len(spot.NotReadyNodes) != 1 || spot.NotReadyNodes[0].Name != "gpu-spot-6" {
		t.Errorf("gpu-spot NotReadyNodes = %+v, want gpu-spot-6 only", spot.NotReadyNodes)
	}
}

// jobQueue calls get_job_queue through an in-memory MCP session, the same
// path the agent uses over stdio.
func jobQueue(t *testing.T, b backend.Backend) tools.JobQueueOutput {
	t.Helper()
	ctx := context.Background()
	server := mcp.NewServer(&mcp.Implementation{Name: "e2e", Version: "e2e"}, nil)
	reg, err := clusters.NewRegistry(clusters.Cluster{Info: clusters.Info{Name: "kind-hpc-ops", Source: "kube"}, Backend: b})
	if err != nil {
		t.Fatal(err)
	}
	tools.Register(server, reg)
	serverT, clientT := mcp.NewInMemoryTransports()
	if _, err := server.Connect(ctx, serverT, nil); err != nil {
		t.Fatal(err)
	}
	client := mcp.NewClient(&mcp.Implementation{Name: "e2e-client", Version: "e2e"}, nil)
	session, err := client.Connect(ctx, clientT, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer session.Close()

	res, err := session.CallTool(ctx, &mcp.CallToolParams{Name: "get_job_queue", Arguments: map[string]any{"cluster": "kind-hpc-ops"}})
	if err != nil {
		t.Fatal(err)
	}
	if res.IsError {
		t.Fatalf("get_job_queue returned a tool error: %+v", res.Content)
	}
	data, err := json.Marshal(res.StructuredContent)
	if err != nil {
		t.Fatal(err)
	}
	var out tools.JobQueueOutput
	if err := json.Unmarshal(data, &out); err != nil {
		t.Fatal(err)
	}
	return out
}

func TestJobQueueMatchesTheDefaultScenario(t *testing.T) {
	out := jobQueue(t, newBackend(t))
	byName := map[string]tools.ClusterQueueStatus{}
	for _, q := range out.Queues {
		byName[q.Name] = q
	}

	training := byName["gpu-training"]
	if training.GPUQuota != 64 || training.AdmittedGPUs != 56 || training.FreeGPUs != 8 ||
		training.QueueingStrategy != backend.StrictFIFO || training.Cohort != "" {
		t.Errorf("gpu-training = %+v", training)
	}
	var pending []string
	for _, w := range training.Pending {
		pending = append(pending, w.Name)
	}
	wantPending := []string{"rl-sweep-1", "finetune-f", "eval-g", "notebook-h"}
	if len(pending) != len(wantPending) {
		t.Fatalf("gpu-training pending = %v, want %v", pending, wantPending)
	}
	for i := range wantPending {
		if pending[i] != wantPending[i] {
			t.Errorf("gpu-training pending = %v, want %v", pending, wantPending)
			break
		}
	}
	if head := training.Pending[0]; head.GPUs != 16 || head.FitsInFreeGPUs || head.FitsInFlavor != "" || head.Priority != 100 {
		t.Errorf("rl-sweep-1 = %+v, want 16 GPUs, priority 100, fitting no flavor", head)
	}
	if next := training.Pending[1]; next.FitsInFlavor != "spot" {
		t.Errorf("finetune-f fitsInFlavor = %q, want spot", next.FitsInFlavor)
	}

	// Kueue fills on-demand first, so its quota is full and the 8 free GPUs
	// are spot quota. The 8 free on-demand GPUs on Ready nodes belong to
	// gpu-inference's on-demand quota; no Ready spot node has a free GPU.
	wantFlavors := map[string][4]int{ // quota, admitted, free, free on ready nodes
		"ondemand": {24, 24, 0, 8},
		"spot":     {40, 32, 8, 0},
	}
	if len(training.Flavors) != 2 || training.Flavors[0].Name != "ondemand" {
		t.Fatalf("gpu-training flavors = %+v, want ondemand then spot", training.Flavors)
	}
	for _, f := range training.Flavors {
		free := -1
		if f.GPUFreeOnReadyNodes != nil {
			free = *f.GPUFreeOnReadyNodes
		}
		if got := [4]int{f.GPUQuota, f.AdmittedGPUs, f.FreeGPUs, free}; got != wantFlavors[f.Name] {
			t.Errorf("gpu-training flavor %s = %v, want %v", f.Name, got, wantFlavors[f.Name])
		}
	}
	for _, w := range training.Admitted {
		if w.Name == "eval-e" && w.Flavor != "spot" {
			t.Errorf("eval-e flavor = %q, want spot", w.Flavor)
		}
	}

	inference := byName["gpu-inference"]
	if inference.GPUQuota != 16 || inference.AdmittedGPUs != 8 || inference.PendingWorkloads != 0 {
		t.Errorf("gpu-inference = %+v", inference)
	}
}

// forward runs kubectl port-forward to a service in hpc-ops-metrics for the
// length of the test and returns its local URL.
func forward(t *testing.T, kubeContext, service, port string) string {
	t.Helper()
	ctx, cancel := context.WithCancel(context.Background())
	cmd := exec.CommandContext(ctx, "kubectl", "--context", kubeContext, "-n", "hpc-ops-metrics",
		"port-forward", "svc/"+service, ":"+port)
	cmd.Stderr = os.Stderr
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		cancel()
		_ = cmd.Wait() // killed, so it always fails
	})
	// The first line is: Forwarding from 127.0.0.1:LOCAL -> PORT
	line, err := bufio.NewReader(stdout).ReadString('\n')
	if err != nil {
		t.Fatalf("kubectl port-forward: %v", err)
	}
	fields := strings.Fields(line)
	if len(fields) < 3 {
		t.Fatalf("kubectl port-forward printed %q", line)
	}
	return "http://" + fields[2]
}

// defaultScenario is the scenario that the hpc-ops cluster mirrors.
func defaultScenario(t *testing.T) *fake.Backend {
	t.Helper()
	data, err := scenarios.Read("default")
	if err != nil {
		t.Fatal(err)
	}
	scenario, err := fake.Parse(data)
	if err != nil {
		t.Fatal(err)
	}
	return scenario
}

// Pod annotations in deploy/cluster/jobs repeat the scenario's numbers, and
// fake-gpu-operator turns them into dcgm-exporter metrics.
func TestGPUUsageMatchesTheDefaultScenario(t *testing.T) {
	want, err := defaultScenario(t).GPUUsage(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	client, err := prom.New(prom.Config{URL: forward(t, "kind-hpc-ops", "prometheus", "9090")})
	if err != nil {
		t.Fatal(err)
	}
	b, err := kube.NewFromKubeconfig("", "kind-hpc-ops", kube.Options{Prometheus: client})
	if err != nil {
		t.Fatal(err)
	}

	// Right after make up, Prometheus may not have scraped every pod yet.
	var got []backend.GPUUsage
	for deadline := time.Now().Add(2 * time.Minute); ; time.Sleep(5 * time.Second) {
		got, err = b.GPUUsage(context.Background())
		if err == nil && !slices.ContainsFunc(got, func(u backend.GPUUsage) bool { return u.Unmeasured }) {
			break
		}
		if time.Now().After(deadline) {
			t.Fatalf("GPU metrics are still missing: %+v, error %v", got, err)
		}
	}
	for i := range got {
		got[i].AvgUtilPercent = math.Round(got[i].AvgUtilPercent*100) / 100
		got[i].AvgMemoryUsedPercent = math.Round(got[i].AvgMemoryUsedPercent*100) / 100
	}
	byName := func(x, y backend.GPUUsage) int {
		return strings.Compare(x.Namespace+"/"+x.Workload, y.Namespace+"/"+y.Workload)
	}
	slices.SortFunc(got, byName)
	want = slices.SortedFunc(slices.Values(want), byName)
	if !slices.Equal(got, want) {
		t.Errorf("GPUUsage() =\n%+v, want\n%+v", got, want)
	}
}

// deploy/spot-evictions.sh posts eviction events for the nodes that the
// scenario lost in its last day. The times differ: the events are new.
func TestSpotEvictionsMatchTheDefaultScenario(t *testing.T) {
	nodes := func(b backend.Backend) ([]string, error) {
		evictions, err := b.SpotEvictions(context.Background(), b.Now().Add(-24*time.Hour))
		names := []string{}
		for _, e := range evictions {
			names = append(names, e.Pool+"/"+e.Node)
		}
		slices.Sort(names)
		return names, err
	}
	want, err := nodes(defaultScenario(t))
	if err != nil {
		t.Fatal(err)
	}
	client, err := prom.New(prom.Config{URL: forward(t, "kind-hpc-ops", "prometheus", "9090")})
	if err != nil {
		t.Fatal(err)
	}
	b, err := kube.NewFromKubeconfig("", "kind-hpc-ops", kube.Options{Prometheus: client, SpotEvictions: true})
	if err != nil {
		t.Fatal(err)
	}

	// Right after make up, Prometheus may not have scraped the recorder yet.
	for deadline := time.Now().Add(2 * time.Minute); ; time.Sleep(5 * time.Second) {
		got, err := nodes(b)
		var history time.Duration
		if err == nil {
			history, err = b.EvictionHistory(context.Background(), b.Now().Add(-24*time.Hour))
		}
		if err == nil && history > 0 && slices.Equal(got, want) {
			return
		}
		if time.Now().After(deadline) {
			t.Fatalf("evictions = %v over %v of history, error %v; want %v. make up posts the notices, so run it again after a day", got, history, err, want)
		}
	}
}

// gpuCosts sums the GPU cost of a week per namespace, in cents, and counts the days.
func gpuCosts(t *testing.T, b backend.Backend) (map[string]float64, int, error) {
	t.Helper()
	to := b.Now().Truncate(24 * time.Hour)
	allocs, err := b.CostAllocations(context.Background(), to.AddDate(0, 0, -7), to)
	costs, days := map[string]float64{}, map[time.Time]bool{}
	for _, a := range allocs {
		costs[a.Namespace] += a.GPUCost
		days[a.Date] = true
	}
	for ns, cost := range costs {
		costs[ns] = math.Round(cost*100) / 100
		if costs[ns] == 0 {
			delete(costs, ns) // system namespaces, which use no GPUs
		}
	}
	return costs, len(days), err
}

// OpenCost prices the simulated GPUs at the scenario's rate, over a history
// that deploy/opencost.sh writes. CPU and memory differ from the scenario: the
// jobs request none, so their whole cost is idle.
func TestGPUCostsMatchTheDefaultScenario(t *testing.T) {
	want, _, err := gpuCosts(t, defaultScenario(t))
	if err != nil {
		t.Fatal(err)
	}
	client, err := opencost.New(opencost.Config{URL: forward(t, "kind-hpc-ops", "opencost", "9003")})
	if err != nil {
		t.Fatal(err)
	}
	b, err := kube.NewFromKubeconfig("", "kind-hpc-ops", kube.Options{OpenCost: client})
	if err != nil {
		t.Fatal(err)
	}

	// Prometheus takes up to a minute to pick up the history.
	for deadline := time.Now().Add(2 * time.Minute); ; time.Sleep(5 * time.Second) {
		got, days, err := gpuCosts(t, b)
		if err == nil && days == 7 && maps.Equal(got, want) {
			return
		}
		if time.Now().After(deadline) {
			t.Fatalf("GPU costs = %v over %d days, error %v; want %v over 7 days. make up writes the history, so run it again after a day", got, days, err, want)
		}
	}
}

func TestDevClusterMatchesTheQuietScenario(t *testing.T) {
	b := backendFor(t, "kind-hpc-ops-dev")
	pools, err := b.NodePools(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	byName := map[string]backend.NodePoolStatus{}
	for _, p := range pools {
		byName[p.Name] = p
	}
	if got := byName["gpu-ondemand"]; got.Nodes != 2 || got.ReadyNodes != 2 || got.GPUCapacity != 16 || got.GPUAllocated != 12 {
		t.Errorf("gpu-ondemand = %+v, want 2 nodes, 2 ready, 16 GPUs, 12 allocated", got)
	}

	queues, err := b.ClusterQueues(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if len(queues) != 1 || queues[0].Name != "dev" || queues[0].GPUQuota != 16 {
		t.Fatalf("queues = %+v, want only dev with 16 GPUs", queues)
	}
	workloads, err := b.Workloads(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	for _, w := range workloads {
		if w.Status != backend.WorkloadAdmitted {
			t.Errorf("%s is %s, want every workload admitted", w.Name, w.Status)
		}
	}
	if len(workloads) != 2 {
		t.Errorf("got %d workloads, want 2", len(workloads))
	}
}
