package tools_test

import (
	"context"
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
		Name: "gpu-training", GPUQuota: 64,
		AdmittedWorkloads: 5, AdmittedGPUs: 56,
		PendingWorkloads: 4, PendingGPUs: 29,
		OldestPendingMinutes: 180,
	}
	if training.Name != want.Name || training.GPUQuota != want.GPUQuota ||
		training.AdmittedWorkloads != want.AdmittedWorkloads || training.AdmittedGPUs != want.AdmittedGPUs ||
		training.PendingWorkloads != want.PendingWorkloads || training.PendingGPUs != want.PendingGPUs ||
		training.OldestPendingMinutes != want.OldestPendingMinutes {
		t.Errorf("gpu-training = %+v, want counts %+v", training, want)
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
