package tools_test

import (
	"context"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend/fake"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/tools"
)

func TestGetClusterSummary(t *testing.T) {
	tests := []struct {
		name      string
		backend   backend.Backend
		wantError bool
		wantNodes int
		wantPools int
	}{
		{name: "default scenario", backend: defaultBackend(t), wantNodes: 12, wantPools: 3},
		{name: "empty cluster", backend: &fake.Backend{}, wantNodes: 0, wantPools: 0},
		{name: "backend error", backend: failingBackend{}, wantError: true},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			session := connect(t, tc.backend)
			res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "get_cluster_summary", Arguments: withCluster(nil)})
			if err != nil {
				t.Fatalf("CallTool: %v", err)
			}
			if res.IsError != tc.wantError {
				t.Fatalf("IsError = %v, want %v", res.IsError, tc.wantError)
			}
			if tc.wantError {
				return
			}

			got := decode[tools.ClusterSummaryOutput](t, res)
			if got.Cluster != testCluster {
				t.Errorf("cluster = %q, want %q", got.Cluster, testCluster)
			}
			if got.NodeCount != tc.wantNodes || len(got.Pools) != tc.wantPools {
				t.Errorf("got %d nodes and %d pools, want %d and %d", got.NodeCount, len(got.Pools), tc.wantNodes, tc.wantPools)
			}
		})
	}
}
