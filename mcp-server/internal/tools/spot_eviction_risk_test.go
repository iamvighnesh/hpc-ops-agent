package tools_test

import (
	"context"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/tools"
)

func TestGetSpotEvictionRisk(t *testing.T) {
	tests := []struct {
		name          string
		args          map[string]any
		wantError     bool
		wantWindow    int
		wantEvictions int
		wantRate      float64
		wantRisk      string
	}{
		{name: "default window", args: map[string]any{}, wantWindow: 24, wantEvictions: 2, wantRate: 0.33, wantRisk: "high"},
		{name: "one week", args: map[string]any{"windowHours": 168}, wantWindow: 168, wantEvictions: 3, wantRate: 0.5, wantRisk: "high"},
		{name: "one hour", args: map[string]any{"windowHours": 1}, wantWindow: 1, wantEvictions: 0, wantRate: 0, wantRisk: "low"},
		{name: "window too long", args: map[string]any{"windowHours": 169}, wantError: true},
		{name: "negative window", args: map[string]any{"windowHours": -1}, wantError: true},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			session := connect(t, defaultBackend(t))
			res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "get_spot_eviction_risk", Arguments: withCluster(tc.args)})
			if err != nil {
				t.Fatalf("CallTool: %v", err)
			}
			if res.IsError != tc.wantError {
				t.Fatalf("IsError = %v, want %v", res.IsError, tc.wantError)
			}
			if tc.wantError {
				return
			}
			got := decode[tools.SpotEvictionRiskOutput](t, res)
			if got.WindowHours != tc.wantWindow {
				t.Errorf("WindowHours = %d, want %d", got.WindowHours, tc.wantWindow)
			}
			if len(got.Pools) != 1 || got.Pools[0].Pool != "gpu-spot" {
				t.Fatalf("pools = %+v, want only gpu-spot", got.Pools)
			}
			p := got.Pools[0]
			if p.Evictions != tc.wantEvictions || p.EvictionRate != tc.wantRate || p.Risk != tc.wantRisk {
				t.Errorf("got %d evictions, rate %v, risk %q; want %d, %v, %q",
					p.Evictions, p.EvictionRate, p.Risk, tc.wantEvictions, tc.wantRate, tc.wantRisk)
			}
		})
	}
}

func TestGetSpotEvictionRiskBackendError(t *testing.T) {
	session := connect(t, failingBackend{})
	res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "get_spot_eviction_risk", Arguments: withCluster(nil)})
	if err != nil {
		t.Fatalf("CallTool: %v", err)
	}
	if !res.IsError {
		t.Fatal("IsError = false, want true")
	}
}
