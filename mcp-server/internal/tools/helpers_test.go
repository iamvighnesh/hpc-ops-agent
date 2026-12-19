package tools_test

import (
	"context"
	"encoding/json"
	"errors"
	"testing"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend/fake"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/clusters"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/tools"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/scenarios"
)

// failingBackend lets a test check how the tool reports backend errors.
type failingBackend struct{}

var errUnavailable = errors.New("api unavailable")

func (failingBackend) ClusterSummary(context.Context) (backend.ClusterSummary, error) {
	return backend.ClusterSummary{}, errUnavailable
}

func (failingBackend) NodePools(context.Context) ([]backend.NodePoolStatus, error) {
	return nil, errUnavailable
}

func (failingBackend) Now() time.Time { return time.Time{} }

func (failingBackend) SpotEvictions(context.Context, time.Time) ([]backend.SpotEviction, error) {
	return nil, errUnavailable
}

func (failingBackend) ClusterQueues(context.Context) ([]backend.ClusterQueue, error) {
	return nil, errUnavailable
}

func (failingBackend) Workloads(context.Context) ([]backend.Workload, error) {
	return nil, errUnavailable
}

func (failingBackend) ResourceFlavors(context.Context) ([]backend.ResourceFlavor, error) {
	return nil, errUnavailable
}

func (failingBackend) CostAllocations(context.Context, time.Time, time.Time) ([]backend.CostAllocation, error) {
	return nil, errUnavailable
}

func (failingBackend) GPUUsage(context.Context) ([]backend.GPUUsage, error) {
	return nil, errUnavailable
}

// testCluster is the name connect gives the one cluster it serves.
const testCluster = "test-cluster"

// withCluster returns args plus the cluster argument every cluster tool needs.
func withCluster(args map[string]any) map[string]any {
	out := map[string]any{"cluster": testCluster}
	for k, v := range args {
		out[k] = v
	}
	return out
}

// connect starts a server with one cluster, testCluster, read through b,
// and returns a client session talking to it in memory.
func connect(t *testing.T, b backend.Backend) *mcp.ClientSession {
	t.Helper()
	reg, err := clusters.NewRegistry(clusters.Cluster{Info: clusters.Info{Name: testCluster, Source: "fake", Simulated: true}, Backend: b})
	if err != nil {
		t.Fatal(err)
	}
	return connectRegistry(t, reg)
}

// connectRegistry starts a server with reg and returns a client session
// talking to it in memory.
func connectRegistry(t *testing.T, reg *clusters.Registry) *mcp.ClientSession {
	t.Helper()
	ctx := context.Background()
	server := mcp.NewServer(&mcp.Implementation{Name: "test", Version: "test"}, nil)
	tools.Register(server, reg)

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

// decode converts a tool's structured output into a typed value.
func decode[T any](t *testing.T, res *mcp.CallToolResult) T {
	t.Helper()
	var out T
	raw, err := json.Marshal(res.StructuredContent)
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	if err := json.Unmarshal(raw, &out); err != nil {
		t.Fatalf("unmarshal: %v", err)
	}
	return out
}
