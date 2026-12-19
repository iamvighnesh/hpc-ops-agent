package tools_test

import (
	"context"
	"reflect"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/tools"
)

func TestGetJobQueue(t *testing.T) {
	session := connect(t, defaultBackend(t))
	res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "get_job_queue", Arguments: withCluster(nil)})
	if err != nil {
		t.Fatalf("CallTool: %v", err)
	}
	if res.IsError {
		t.Fatal("IsError = true, want false")
	}
	got := decode[tools.JobQueueOutput](t, res)
	if len(got.Queues) != 2 {
		t.Fatalf("got %d queues, want 2", len(got.Queues))
	}

	training := got.Queues[0]
	want := tools.ClusterQueueStatus{
		Name: "gpu-training", Cohort: "",
		QueueingStrategy: "StrictFIFO", WithinQueuePreemption: "Never",
		GPUQuota: 64, FreeGPUs: 8,
		AdmittedWorkloads: 5, AdmittedGPUs: 56,
		PendingWorkloads: 4, PendingGPUs: 29,
		OldestPendingMinutes: 180,
	}
	counts := training
	counts.Pending, counts.Admitted, counts.Flavors = nil, nil, nil
	if !reflect.DeepEqual(counts, want) {
		t.Errorf("gpu-training = %+v, want %+v", counts, want)
	}

	// On-demand quota is full; the 8 free GPUs are all spot quota, and no
	// Ready spot node has a free GPU (gpu-spot-6 is NotReady).
	wantFlavors := []tools.QueueFlavorStatus{
		{
			Name: "ondemand", GPUQuota: 24, AdmittedGPUs: 24, FreeGPUs: 0,
			NodeLabels: map[string]string{"karpenter.sh/capacity-type": "on-demand"}, GPUFreeOnReadyNodes: ptr(8),
		},
		{
			Name: "spot", GPUQuota: 40, AdmittedGPUs: 32, FreeGPUs: 8,
			NodeLabels: map[string]string{"karpenter.sh/capacity-type": "spot"}, GPUFreeOnReadyNodes: ptr(0),
		},
	}
	if !reflect.DeepEqual(training.Flavors, wantFlavors) {
		t.Errorf("gpu-training flavors = %+v, want %+v", training.Flavors, wantFlavors)
	}

	// Priority first, then oldest: eval-g (08:30) before notebook-h (08:50).
	wantOrder := []string{"rl-sweep-1", "finetune-f", "eval-g", "notebook-h"}
	if len(training.Pending) != len(wantOrder) {
		t.Fatalf("got %d pending, want %d", len(training.Pending), len(wantOrder))
	}
	for i, name := range wantOrder {
		if training.Pending[i].Name != name {
			t.Errorf("pending[%d] = %q, want %q", i, training.Pending[i].Name, name)
		}
	}
	// Each workload is compared alone with each flavor's free GPUs:
	// rl-sweep-1 (16) fits in no flavor; finetune-f, eval-g and notebook-h
	// each fit in spot's 8, but together they need 13.
	wantFits := []string{"", "spot", "spot", "spot"}
	for i, want := range wantFits {
		p := training.Pending[i]
		if p.FitsInFlavor != want || p.FitsInFreeGPUs != (want != "") {
			t.Errorf("pending[%d] %s fitsInFlavor = %q, fitsInFreeGpus = %v; want %q", i, p.Name, p.FitsInFlavor, p.FitsInFreeGPUs, want)
		}
	}
	if got := training.Pending[0].WorkloadName; got != "job-rl-sweep-1-6c1f2" {
		t.Errorf("pending[0].workloadName = %q, want job-rl-sweep-1-6c1f2", got)
	}

	// Lowest priority first, then most recently admitted: finetune-d
	// (03:31) before finetune-c (01:00), llm-pretrain-b before -a.
	wantAdmitted := []string{"eval-e", "finetune-d", "finetune-c", "llm-pretrain-b", "llm-pretrain-a"}
	if len(training.Admitted) != len(wantAdmitted) {
		t.Fatalf("got %d admitted, want %d", len(training.Admitted), len(wantAdmitted))
	}
	for i, name := range wantAdmitted {
		if training.Admitted[i].Name != name {
			t.Errorf("admitted[%d] = %q, want %q", i, training.Admitted[i].Name, name)
		}
	}
	evalE := training.Admitted[0]
	if evalE.WorkloadName != "job-eval-e-73c9a" || evalE.AdmittedMinutes != 239 || evalE.Flavor != "spot" {
		t.Errorf("eval-e = %+v, want workloadName job-eval-e-73c9a, 239 admitted minutes and flavor spot", evalE)
	}

	inference := got.Queues[1]
	if inference.PendingWorkloads != 0 || inference.Pending == nil {
		t.Errorf("gpu-inference pending = %d (list nil: %v), want 0 and an empty list", inference.PendingWorkloads, inference.Pending == nil)
	}
}

// noFlavorsBackend is the default scenario with its ResourceFlavor objects
// missing, as when a queue names a flavor that does not exist.
type noFlavorsBackend struct{ backend.Backend }

func (noFlavorsBackend) ResourceFlavors(context.Context) ([]backend.ResourceFlavor, error) {
	return nil, nil
}

func TestGetJobQueueUnknownResourceFlavorHasNoNodeFacts(t *testing.T) {
	session := connect(t, noFlavorsBackend{defaultBackend(t)})
	res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "get_job_queue", Arguments: withCluster(nil)})
	if err != nil {
		t.Fatalf("CallTool: %v", err)
	}
	got := decode[tools.JobQueueOutput](t, res)
	for _, f := range got.Queues[0].Flavors {
		if f.GPUFreeOnReadyNodes != nil || len(f.NodeLabels) != 0 {
			t.Errorf("flavor %+v, want null gpuFreeOnReadyNodes and no node labels", f)
		}
	}
	// Quota facts do not depend on the ResourceFlavor objects.
	if f := got.Queues[0].Flavors[1]; f.Name != "spot" || f.FreeGPUs != 8 {
		t.Errorf("spot flavor = %+v, want 8 free", f)
	}
}

func ptr(n int) *int { return &n }

func TestGetJobQueueFilter(t *testing.T) {
	tests := []struct {
		name      string
		queue     string
		wantError bool
	}{
		{name: "one queue", queue: "gpu-inference"},
		{name: "unknown queue", queue: "gpu-typo", wantError: true},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			session := connect(t, defaultBackend(t))
			res, err := session.CallTool(context.Background(), &mcp.CallToolParams{
				Name:      "get_job_queue",
				Arguments: withCluster(map[string]any{"clusterQueue": tc.queue}),
			})
			if err != nil {
				t.Fatalf("CallTool: %v", err)
			}
			if res.IsError != tc.wantError {
				t.Fatalf("IsError = %v, want %v", res.IsError, tc.wantError)
			}
			if tc.wantError {
				return
			}
			got := decode[tools.JobQueueOutput](t, res)
			if len(got.Queues) != 1 || got.Queues[0].Name != tc.queue {
				t.Errorf("queues = %+v, want only %q", got.Queues, tc.queue)
			}
		})
	}
}

func TestGetJobQueueBackendError(t *testing.T) {
	session := connect(t, failingBackend{})
	res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "get_job_queue", Arguments: withCluster(nil)})
	if err != nil {
		t.Fatalf("CallTool: %v", err)
	}
	if !res.IsError {
		t.Fatal("IsError = false, want true")
	}
}
