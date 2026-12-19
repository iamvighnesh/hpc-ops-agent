package tools_test

import (
	"context"
	"encoding/json"
	"reflect"
	"slices"
	"strings"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"
	k8sfake "k8s.io/client-go/kubernetes/fake"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend/fake"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend/kube"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/clusters"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/tools"
)

// TestToolMetadata guards what the model reads: every tool needs a
// description, the read-only hint, and a description on every parameter.
// A mistyped struct tag (for example jsonSchema) drops the parameter
// description silently, and only a test like this notices.
func TestToolMetadata(t *testing.T) {
	session := connect(t, defaultBackend(t))
	res, err := session.ListTools(context.Background(), nil)
	if err != nil {
		t.Fatalf("ListTools: %v", err)
	}
	if len(res.Tools) == 0 {
		t.Fatal("no tools registered")
	}
	for _, tool := range res.Tools {
		t.Run(tool.Name, func(t *testing.T) {
			if tool.Description == "" {
				t.Error("tool has no description")
			}
			if tool.Annotations == nil || !tool.Annotations.ReadOnlyHint {
				t.Error("tool is not marked read-only")
			}
			var schema struct {
				Properties map[string]struct {
					Description string `json:"description"`
				} `json:"properties"`
			}
			raw, err := json.Marshal(tool.InputSchema)
			if err != nil {
				t.Fatalf("marshal input schema: %v", err)
			}
			if err := json.Unmarshal(raw, &schema); err != nil {
				t.Fatalf("unmarshal input schema: %v", err)
			}
			for name, p := range schema.Properties {
				if p.Description == "" {
					t.Errorf("parameter %q has no description", name)
				}
			}
		})
	}
}

// TestToolsCallableWithOnlyCluster checks that cluster is the only required
// parameter. A missing omitempty makes another parameter required, and the
// SDK then rejects a call without it before the handler runs.
func TestToolsCallableWithOnlyCluster(t *testing.T) {
	session := connect(t, defaultBackend(t))
	res, err := session.ListTools(context.Background(), nil)
	if err != nil {
		t.Fatalf("ListTools: %v", err)
	}
	for _, tool := range res.Tools {
		t.Run(tool.Name, func(t *testing.T) {
			args := withCluster(nil)
			if tool.Name == "list_clusters" {
				args = nil
			}
			got, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: tool.Name, Arguments: args})
			if err != nil {
				t.Fatalf("CallTool: %v", err)
			}
			if got.IsError {
				t.Error("IsError = true, want false; is a parameter missing omitempty?")
			}
		})
	}
}

// TestClusterToolsNeedACluster checks that every tool but list_clusters
// rejects a call without a cluster, and names the known clusters when the
// cluster is unknown.
func TestClusterToolsNeedACluster(t *testing.T) {
	session := connect(t, defaultBackend(t))
	res, err := session.ListTools(context.Background(), nil)
	if err != nil {
		t.Fatalf("ListTools: %v", err)
	}
	for _, tool := range res.Tools {
		if tool.Name == "list_clusters" {
			continue
		}
		t.Run(tool.Name, func(t *testing.T) {
			missing, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: tool.Name})
			if err == nil && !missing.IsError {
				t.Error("call without cluster succeeded, want an error")
			}
			unknown, err := session.CallTool(context.Background(), &mcp.CallToolParams{
				Name:      tool.Name,
				Arguments: map[string]any{"cluster": "no-such-cluster"},
			})
			if err != nil {
				t.Fatalf("CallTool: %v", err)
			}
			if !unknown.IsError || !strings.Contains(text(t, unknown), testCluster) {
				t.Errorf("unknown cluster: IsError = %v, text %q; want an error naming %s", unknown.IsError, text(t, unknown), testCluster)
			}
		})
	}
}

// TestToolsReadTheNamedCluster serves two clusters with different data and
// checks that each call reads, and names, the cluster it asked for.
func TestToolsReadTheNamedCluster(t *testing.T) {
	reg, err := clusters.NewRegistry(
		clusters.Cluster{Info: clusters.Info{Name: "busy", Source: "fake", Simulated: true}, Backend: defaultBackend(t)},
		clusters.Cluster{Info: clusters.Info{Name: "empty", Source: "fake", Simulated: true}, Backend: &fake.Backend{}},
	)
	if err != nil {
		t.Fatal(err)
	}
	session := connectRegistry(t, reg)
	for name, wantNodes := range map[string]int{"busy": 12, "empty": 0} {
		res, err := session.CallTool(context.Background(), &mcp.CallToolParams{
			Name:      "get_cluster_summary",
			Arguments: map[string]any{"cluster": name},
		})
		if err != nil || res.IsError {
			t.Fatalf("%s: CallTool err %v, IsError %v", name, err, res != nil && res.IsError)
		}
		got := decode[tools.ClusterSummaryOutput](t, res)
		if got.Cluster != name || got.NodeCount != wantNodes {
			t.Errorf("got cluster %q with %d nodes, want %q with %d", got.Cluster, got.NodeCount, name, wantNodes)
		}
	}
}

func TestListClusters(t *testing.T) {
	session := connect(t, defaultBackend(t))
	res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "list_clusters"})
	if err != nil || res.IsError {
		t.Fatalf("CallTool err %v, IsError %v", err, res != nil && res.IsError)
	}
	got := decode[tools.ListClustersOutput](t, res)
	want := []tools.ClusterInfo{{Info: clusters.Info{Name: testCluster, Source: "fake", Simulated: true}}}
	if !reflect.DeepEqual(got.Clusters, want) {
		t.Errorf("clusters = %+v, want %+v", got.Clusters, want)
	}
}

// TestUnavailableToolsMatchWhatTheBackendServes checks list_clusters against
// real calls: on a kube backend without Kueue, every tool it lists as
// unavailable fails with a not-available error, and every other tool works.
func TestUnavailableToolsMatchWhatTheBackendServes(t *testing.T) {
	ctx := context.Background()
	session := connect(t, kube.New(k8sfake.NewClientset(), nil, kube.Options{}))
	res, err := session.CallTool(ctx, &mcp.CallToolParams{Name: "list_clusters"})
	if err != nil || res.IsError {
		t.Fatalf("CallTool err %v, IsError %v", err, res != nil && res.IsError)
	}
	got := decode[tools.ListClustersOutput](t, res).Clusters[0].UnavailableTools
	want := []string{"get_cost_summary", "get_gpu_utilization", "get_job_queue", "get_spot_eviction_risk"}
	if !slices.Equal(got, want) {
		t.Fatalf("unavailableTools = %v, want %v", got, want)
	}

	listed, err := session.ListTools(ctx, nil)
	if err != nil {
		t.Fatalf("ListTools: %v", err)
	}
	for _, tool := range listed.Tools {
		if tool.Name == "list_clusters" {
			continue
		}
		t.Run(tool.Name, func(t *testing.T) {
			res, err := session.CallTool(ctx, &mcp.CallToolParams{Name: tool.Name, Arguments: withCluster(nil)})
			if err != nil {
				t.Fatalf("CallTool: %v", err)
			}
			unavailable := slices.Contains(got, tool.Name)
			if res.IsError != unavailable {
				t.Fatalf("IsError = %v, want %v (%s)", res.IsError, unavailable, text(t, res))
			}
			if unavailable && !strings.Contains(text(t, res), kube.ErrNotAvailable.Error()) {
				t.Errorf("error %q does not say the data is not available", text(t, res))
			}
		})
	}
}

// text returns the text content of a tool result.
func text(t *testing.T, res *mcp.CallToolResult) string {
	t.Helper()
	var b strings.Builder
	for _, c := range res.Content {
		if tc, ok := c.(*mcp.TextContent); ok {
			b.WriteString(tc.Text)
		}
	}
	return b.String()
}
