package tools_test

import (
	"context"
	"encoding/json"
	"fmt"
	"testing"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend/fake"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/tools"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/scenarios"
	"github.com/modelcontextprotocol/go-sdk/mcp"
)

// failingBackend lets a test check how the tool reports backend errors.
type failingBackend struct{}

func (failingBackend) ClusterSummary(ctx context.Context) (backend.ClusterSummary, error) {
	return backend.ClusterSummary{}, fmt.Errorf("api unavailable")
}

// connect starts a server with b and returns a client session talking to it in memory.
func connect(t *testing.T, b backend.Backend) *mcp.ClientSession {
	t.Helper()
	ctx := context.Background()
	server := mcp.NewServer(&mcp.Implementation{Name: "test", Version: "test"}, nil)
	tools.Register(server, b)

	serverT, clientT := mcp.NewInMemoryTransports()
	if _, err := server.Connect(ctx, serverT, nil); err != nil {
		t.Fatalf("server connect: %v", err)
	}
	client := mcp.NewClient(&mcp.Implementation{Name: "test-client", Version: "test"}, nil)
	session, err := client.Connect(ctx, clientT, nil)
	if err != nil {
		t.Fatalf("client connect: %v", err)
	}
	t.Cleanup(func() { session.Close() })
	return session
}

// defaultBackend loads the embedded "default" scenario.
func defaultBackend(t *testing.T) backend.Backend {
	t.Helper()
	data, err := scenarios.Read("default")
	if err != nil {
		t.Fatal(err)
	}
	b, err := fake.Parse(data)
	if err != nil {
		t.Fatal(err)
	}
	return b
}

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
			res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "get_cluster_summary"})
			if err != nil {
				t.Fatalf("CallTool: %v", err)
			}
			if res.IsError != tc.wantError {
				t.Fatalf("IsError = %v, want %v", res.IsError, tc.wantError)
			}
			if tc.wantError {
				return
			}

			raw, err := json.Marshal(res.StructuredContent)
			if err != nil {
				t.Fatalf("marshal: %v", err)
			}
			var got backend.ClusterSummary
			if err := json.Unmarshal(raw, &got); err != nil {
				t.Fatalf("unmarshal: %v", err)
			}
			if got.NodeCount != tc.wantNodes || len(got.Pools) != tc.wantPools {
				t.Errorf("got %d nodes and %d pools, want %d and %d", got.NodeCount, len(got.Pools), tc.wantNodes, tc.wantPools)
			}
		})
	}
}
