package tools_test

import (
	"context"
	"reflect"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/tools"
)

func TestGetJobQueue(t *testing.T) {
	session := connect(t, defaultBackend(t))
	res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "get_job_queue"})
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
	counts.Pending, counts.Admitted = nil, nil
	if !reflect.DeepEqual(counts, want) {
		t.Errorf("gpu-training = %+v, want %+v", counts, want)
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
	// Each workload is compared alone with the 8 free GPUs: finetune-f,
	// eval-g and notebook-h each fit, but together they need 13.
	wantFits := []bool{false, true, true, true}
	for i, want := range wantFits {
		if got := training.Pending[i].FitsInFreeGPUs; got != want {
			t.Errorf("pending[%d] %s fitsInFreeGpus = %v, want %v", i, training.Pending[i].Name, got, want)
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
	if evalE.WorkloadName != "job-eval-e-73c9a" || evalE.AdmittedMinutes != 239 {
		t.Errorf("eval-e = %+v, want workloadName job-eval-e-73c9a and 239 admitted minutes", evalE)
	}

	inference := got.Queues[1]
	if inference.PendingWorkloads != 0 || inference.Pending == nil {
		t.Errorf("gpu-inference pending = %d (list nil: %v), want 0 and an empty list", inference.PendingWorkloads, inference.Pending == nil)
	}
}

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
				Arguments: map[string]any{"clusterQueue": tc.queue},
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
	res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "get_job_queue"})
	if err != nil {
		t.Fatalf("CallTool: %v", err)
	}
	if !res.IsError {
		t.Fatal("IsError = false, want true")
	}
}
