package tools_test

import (
	"context"
	"reflect"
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
			res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "get_nodepool_status", Arguments: withCluster(tc.args)})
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

// TestGetNodePoolStatusNotReady checks that gpu-spot's 8 free GPUs, all on
// NotReady gpu-spot-6, do not count as usable.
func TestGetNodePoolStatusNotReady(t *testing.T) {
	session := connect(t, defaultBackend(t))
	res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "get_nodepool_status", Arguments: withCluster(nil)})
	if err != nil {
		t.Fatalf("CallTool: %v", err)
	}
	got := decode[tools.NodePoolStatusOutput](t, res)
	free := map[string]int{}
	for _, p := range got.Pools {
		free[p.Name] = p.GPUFreeOnReadyNodes
	}
	if want := map[string]int{"system": 0, "gpu-ondemand": 8, "gpu-spot": 0}; !reflect.DeepEqual(free, want) {
		t.Errorf("gpuFreeOnReadyNodes = %v, want %v", free, want)
	}

	spot := got.Pools[2]
	if len(spot.NotReadyNodes) != 1 || spot.NotReadyNodes[0].Name != "gpu-spot-6" {
		t.Fatalf("gpu-spot notReadyNodes = %+v, want only gpu-spot-6", spot.NotReadyNodes)
	}
	if ondemand := got.Pools[1]; ondemand.NotReadyNodes == nil {
		t.Error("gpu-ondemand notReadyNodes is nil, want an empty list")
	}
}

func TestGetNodePoolStatusBackendError(t *testing.T) {
	session := connect(t, failingBackend{})
	res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "get_nodepool_status", Arguments: withCluster(nil)})
	if err != nil {
		t.Fatalf("CallTool: %v", err)
	}
	if !res.IsError {
		t.Fatal("IsError = false, want true")
	}
}
