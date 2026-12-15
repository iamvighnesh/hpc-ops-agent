package fake_test

import (
	"context"
	"strings"
	"testing"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend/fake"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/scenarios"
)

func TestParse(t *testing.T) {
	tests := []struct {
		name    string
		yaml    string
		wantErr string
	}{
		{name: "minimal valid", yaml: "name: tiny\ncluster:\n  nodeCount: 1\n"},
		{name: "missing name", yaml: "cluster:\n  nodeCount: 1\n", wantErr: "name is required"},
		{name: "unknown field", yaml: "name: x\ncluster:\n  nodeCuont: 1\n", wantErr: "unknown field"},
		{name: "wrong type", yaml: "name: x\ncluster:\n  nodeCount: many\n", wantErr: "parse scenario"},
		{
			name:    "pool missing from nodePools",
			yaml:    "name: x\ncluster:\n  pools:\n  - name: gpu\n    nodeCount: 2\n",
			wantErr: "cluster lists 1 pools but nodePools lists 0",
		},
		{
			name:    "summary and detail disagree",
			yaml:    "name: x\ncluster:\n  pools:\n  - name: gpu\n    nodeCount: 2\nnodePools:\n- name: gpu\n  nodes: 3\n  readyNodes: 3\n",
			wantErr: "does not match cluster summary",
		},
		{
			name:    "more ready nodes than nodes",
			yaml:    "name: x\ncluster:\n  pools:\n  - name: gpu\n    nodeCount: 2\nnodePools:\n- name: gpu\n  nodes: 2\n  readyNodes: 3\n",
			wantErr: "readyNodes 3 exceeds nodes 2",
		},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			_, err := fake.Parse([]byte(tc.yaml))
			if tc.wantErr == "" {
				if err != nil {
					t.Fatalf("unexpected error: %v", err)
				}
				return
			}
			if err == nil || !strings.Contains(err.Error(), tc.wantErr) {
				t.Fatalf("error = %v, want it to contain %q", err, tc.wantErr)
			}
		})
	}
}

// TestEmbeddedScenariosParse guards every scenario file shipped in the binary.
func TestEmbeddedScenariosParse(t *testing.T) {
	names := scenarios.Names()
	if len(names) == 0 {
		t.Fatal("no embedded scenarios found")
	}
	for _, name := range names {
		t.Run(name, func(t *testing.T) {
			data, err := scenarios.Read(name)
			if err != nil {
				t.Fatal(err)
			}
			b, err := fake.Parse(data)
			if err != nil {
				t.Fatal(err)
			}
			summary, err := b.ClusterSummary(context.Background())
			if err != nil {
				t.Fatal(err)
			}
			if summary.NodeCount == 0 {
				t.Errorf("scenario %q has no nodes", name)
			}
		})
	}
}
