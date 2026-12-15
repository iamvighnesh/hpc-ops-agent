package tools_test

import (
	"context"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/tools"
)

func TestGetNodePoolStatus(t *testing.T) {
	tests := []struct {
		name      string
		args      map[string]any
		wantError bool
		wantPools []string
	}{
		{name: "all pools", args: map[string]any{}, wantPools: []string{"system", "gpu-ondemand", "gpu-spot"}},
		{name: "one pool", args: map[string]any{"pool": "gpu-spot"}, wantPools: []string{"gpu-spot"}},
		{name: "unknown pool", args: map[string]any{"pool": "gpu-typo"}, wantError: true},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			session := connect(t, defaultBackend(t))
			res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "get_nodepool_status", Arguments: tc.args})
			if err != nil {
				t.Fatalf("CallTool: %v", err)
			}
			if res.IsError != tc.wantError {
				t.Fatalf("IsError = %v, want %v", res.IsError, tc.wantError)
			}
			if tc.wantError {
				return
			}
			got := decode[tools.NodePoolStatusOutput](t, res)
			if len(got.Pools) != len(tc.wantPools) {
				t.Fatalf("got %d pools, want %d", len(got.Pools), len(tc.wantPools))
			}
			for i, want := range tc.wantPools {
				if got.Pools[i].Name != want {
					t.Errorf("pool %d = %q, want %q", i, got.Pools[i].Name, want)
				}
			}
		})
	}
}

func TestGetNodePoolStatusBackendError(t *testing.T) {
	session := connect(t, failingBackend{})
	res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "get_nodepool_status"})
	if err != nil {
		t.Fatalf("CallTool: %v", err)
	}
	if !res.IsError {
		t.Fatal("IsError = false, want true")
	}
}
