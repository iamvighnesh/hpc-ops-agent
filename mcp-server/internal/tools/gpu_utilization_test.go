package tools_test

import (
	"context"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/tools"
)

// Default scenario: 64 allocated GPUs; utilisation pretrain-a 92, pretrain-b 88,
// finetune-c 71, finetune-d 64, eval-e 12, serve-llm 35 (percent).
func TestGetGPUUtilization(t *testing.T) {
	session := connect(t, defaultBackend(t))
	res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "get_gpu_utilization", Arguments: withCluster(nil)})
	if err != nil {
		t.Fatalf("CallTool: %v", err)
	}
	if res.IsError {
		t.Fatal("IsError = true, want false")
	}
	got := decode[tools.GPUUtilizationOutput](t, res)

	// 4336 busy-percent-GPUs / 64 GPUs = 67.75; idle = 64 - 43.36 = 20.64.
	if got.AllocatedGPUs != 64 || got.AvgUtilPercent != 67.75 || got.IdleGPUEquivalents != 20.64 || got.WindowMinutes != 60 {
		t.Errorf("totals = %d gpus, %v%%, %v idle, %d min; want 64, 67.75, 20.64, 60",
			got.AllocatedGPUs, got.AvgUtilPercent, got.IdleGPUEquivalents, got.WindowMinutes)
	}

	wantOrder := []string{"eval-e", "serve-llm", "finetune-d", "finetune-c", "llm-pretrain-b", "llm-pretrain-a"}
	if len(got.Workloads) != len(wantOrder) {
		t.Fatalf("got %d workloads, want %d", len(got.Workloads), len(wantOrder))
	}
	for i, name := range wantOrder {
		if got.Workloads[i].Workload != name {
			t.Errorf("workloads[%d] = %q, want %q", i, got.Workloads[i].Workload, name)
		}
	}
	for _, w := range got.Workloads {
		if want := w.Workload == "eval-e"; w.Underutilized != want {
			t.Errorf("%s underutilized = %v, want %v", w.Workload, w.Underutilized, want)
		}
	}
}

func TestGetGPUUtilizationFilter(t *testing.T) {
	tests := []struct {
		name      string
		namespace string
		wantError bool
		wantGPUs  int
	}{
		{name: "one namespace", namespace: "team-research", wantGPUs: 32},
		{name: "unknown namespace", namespace: "team-typo", wantError: true},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			session := connect(t, defaultBackend(t))
			res, err := session.CallTool(context.Background(), &mcp.CallToolParams{
				Name:      "get_gpu_utilization",
				Arguments: withCluster(map[string]any{"namespace": tc.namespace}),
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
			got := decode[tools.GPUUtilizationOutput](t, res)
			if got.AllocatedGPUs != tc.wantGPUs {
				t.Errorf("AllocatedGPUs = %d, want %d", got.AllocatedGPUs, tc.wantGPUs)
			}
		})
	}
}

func TestGetGPUUtilizationBackendError(t *testing.T) {
	session := connect(t, failingBackend{})
	res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "get_gpu_utilization", Arguments: withCluster(nil)})
	if err != nil {
		t.Fatalf("CallTool: %v", err)
	}
	if !res.IsError {
		t.Fatal("IsError = false, want true")
	}
}
