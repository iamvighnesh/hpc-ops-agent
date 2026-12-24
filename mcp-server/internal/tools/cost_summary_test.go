package tools_test

import (
	"context"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/tools"
)

// Daily costs in the default scenario (USD):
// team-ml 2502, team-research 2460, __idle__ 1212; GPU 5760; storage 23; total 6174.
func TestGetCostSummary(t *testing.T) {
	tests := []struct {
		name      string
		args      map[string]any
		wantError bool
		wantDays  int
		wantTotal float64
		wantGPU   float64
		wantIdle  float64
		wantStore float64
	}{
		{name: "default week", args: map[string]any{}, wantDays: 7, wantTotal: 43218, wantGPU: 40320, wantIdle: 8484, wantStore: 161},
		{name: "yesterday only", args: map[string]any{"windowDays": 1}, wantDays: 1, wantTotal: 6174, wantGPU: 5760, wantIdle: 1212, wantStore: 23},
		{name: "longer than history", args: map[string]any{"windowDays": 30}, wantDays: 7, wantTotal: 43218, wantGPU: 40320, wantIdle: 8484, wantStore: 161},
		{name: "window too long", args: map[string]any{"windowDays": 31}, wantError: true},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			session := connect(t, defaultBackend(t))
			res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "get_cost_summary", Arguments: withCluster(tc.args)})
			if err != nil {
				t.Fatalf("CallTool: %v", err)
			}
			if res.IsError != tc.wantError {
				t.Fatalf("IsError = %v, want %v", res.IsError, tc.wantError)
			}
			if tc.wantError {
				return
			}
			got := decode[tools.CostSummaryOutput](t, res)
			if got.DaysWithData != tc.wantDays || got.TotalCost != tc.wantTotal || got.GPUCost != tc.wantGPU || got.IdleCost != tc.wantIdle {
				t.Errorf("got days %d, total %v, gpu %v, idle %v; want %d, %v, %v, %v",
					got.DaysWithData, got.TotalCost, got.GPUCost, got.IdleCost, tc.wantDays, tc.wantTotal, tc.wantGPU, tc.wantIdle)
			}
			if got.StorageCost != tc.wantStore {
				t.Errorf("StorageCost = %v, want %v", got.StorageCost, tc.wantStore)
			}
			if got.Note != "" {
				t.Errorf("Note = %q, want none for scenario costs", got.Note)
			}
			if got.IdleShare != 0.2 {
				t.Errorf("IdleShare = %v, want 0.2", got.IdleShare)
			}
			wantOrder := []string{"team-ml", "team-research", "__idle__"}
			if len(got.Namespaces) != len(wantOrder) {
				t.Fatalf("got %d namespaces, want %d", len(got.Namespaces), len(wantOrder))
			}
			for i, ns := range wantOrder {
				if got.Namespaces[i].Namespace != ns {
					t.Errorf("namespaces[%d] = %q, want %q", i, got.Namespaces[i].Namespace, ns)
				}
			}
		})
	}
}

// estimatedCosts is a backend whose costs are estimates, like OpenCost's.
type estimatedCosts struct{ backend.Backend }

func (estimatedCosts) CostNote() string { return "list prices" }

func TestGetCostSummaryPassesOnTheCostNote(t *testing.T) {
	session := connect(t, estimatedCosts{defaultBackend(t)})
	res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "get_cost_summary", Arguments: withCluster(nil)})
	if err != nil {
		t.Fatalf("CallTool: %v", err)
	}
	if got := decode[tools.CostSummaryOutput](t, res).Note; got != "list prices" {
		t.Errorf("Note = %q, want the backend's", got)
	}
}

func TestGetCostSummaryBackendError(t *testing.T) {
	session := connect(t, failingBackend{})
	res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "get_cost_summary", Arguments: withCluster(nil)})
	if err != nil {
		t.Fatalf("CallTool: %v", err)
	}
	if !res.IsError {
		t.Fatal("IsError = false, want true")
	}
}
