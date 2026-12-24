package opencost

import (
	"cmp"
	"context"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
)

var (
	day1 = time.Date(2026, 12, 21, 0, 0, 0, 0, time.UTC)
	day2 = day1.AddDate(0, 0, 1)
	end  = day1.AddDate(0, 0, 2)
)

// serve answers every request with status and body, and records the last one.
func serve(t *testing.T, status int, body string) (address string, last *http.Request) {
	t.Helper()
	last = &http.Request{}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		*last = *r
		w.WriteHeader(status)
		_, _ = w.Write([]byte(body))
	}))
	t.Cleanup(server.Close)
	return server.URL, last
}

func allocations(t *testing.T, c Config) ([]backend.CostAllocation, error) {
	t.Helper()
	client, err := New(c)
	if err != nil {
		t.Fatal(err)
	}
	return client.Allocations(context.Background(), day1, end)
}

// The shape of an OpenCost 1.122 response, with the fields that are not read
// left out. The first day has an empty idle entry, as it does before the first
// data, and the cluster ID is an EKS ARN with a slash.
const twoDays = `{"code": 200, "data": [
  {"__idle__": {"name": "__idle__", "properties": {"cluster": "arn:aws:eks:x:1:cluster/a"},
    "window": {"start": "2026-12-21T00:00:00Z", "end": "2026-12-22T00:00:00Z"}, "gpuCost": 0, "cpuCost": 0}},
  {"__idle__": {"name": "__idle__", "properties": {"cluster": "arn:aws:eks:x:1:cluster/a"},
    "window": {"start": "2026-12-22T00:00:00Z", "end": "2026-12-23T00:00:00Z"}, "gpuCost": 1152, "cpuCost": 40, "ramCost": 20},
   "arn:aws:eks:x:1:cluster/a/team-ml": {"name": "arn:aws:eks:x:1:cluster/a/team-ml",
    "properties": {"cluster": "arn:aws:eks:x:1:cluster/a", "namespace": "team-ml"},
    "window": {"start": "2026-12-22T00:00:00Z", "end": "2026-12-23T00:00:00Z"},
    "gpuCost": 2304, "gpuCostAdjustment": -304, "cpuCost": 120, "ramCost": 60, "pvCost": 14,
    "networkCost": 3, "loadBalancerCost": 1, "sharedCost": 0, "externalCost": 0, "totalCost": 2198}}
]}`

func TestAllocationsSplitsCostByDayAndNamespace(t *testing.T) {
	address, last := serve(t, http.StatusOK, twoDays)
	token := filepath.Join(t.TempDir(), "token")
	if err := os.WriteFile(token, []byte("secret\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	got, err := allocations(t, Config{URL: address + "/opencost/", TokenFile: token, Cluster: "arn:aws:eks:x:1:cluster/a"})
	if err != nil {
		t.Fatal(err)
	}
	slices.SortFunc(got, func(a, b backend.CostAllocation) int { return cmp.Compare(a.Namespace, b.Namespace) })
	want := []backend.CostAllocation{
		{Date: day2, Namespace: backend.IdleNamespace, GPUCost: 1152, CPUCost: 40, RAMCost: 20},
		{Date: day2, Namespace: "team-ml", GPUCost: 2000, CPUCost: 120, RAMCost: 60, StorageCost: 14, NetworkCost: 4},
	}
	if !slices.Equal(got, want) {
		t.Errorf("Allocations() =\n%+v, want\n%+v", got, want)
	}

	if last.URL.Path != "/opencost/allocation" || last.Header.Get("Authorization") != "Bearer secret" {
		t.Errorf("request to %s with Authorization %q", last.URL.Path, last.Header.Get("Authorization"))
	}
	wantQuery := url.Values{
		"window":      {"2026-12-21T00:00:00Z,2026-12-23T00:00:00Z"},
		"step":        {"24h"},
		"aggregate":   {"cluster,namespace"},
		"includeIdle": {"true"},
		"filter":      {`cluster:"arn:aws:eks:x:1:cluster/a"`},
	}
	if got := last.URL.Query().Encode(); got != wantQuery.Encode() {
		t.Errorf("query = %s, want %s", got, wantQuery.Encode())
	}
}

func TestAllocationsErrors(t *testing.T) {
	entry := func(cluster, cost string) string {
		return `"` + cluster + `/ns": {"name": "` + cluster + `/ns", "properties": {"cluster": "` + cluster +
			`"}, "window": {"start": "2026-12-22T00:00:00Z"}, "gpuCost": ` + cost + `}`
	}
	tests := []struct {
		name, body, want string
		status           int
	}{
		{name: "no data yet", status: 200, body: `{"code": 200, "data": [{}, {}]}`, want: "no costs for these days"},
		{name: "several clusters", status: 200, body: `{"code": 200, "data": [{` + entry("b", "1") + "," + entry("a", "1") + `}]}`,
			want: "several clusters (a, b)"},
		{name: "cost that is not a number", status: 200, body: `{"code": 200, "data": [{` + entry("a", "null") + `}]}`,
			want: "could not work out"},
		{name: "the UI's port", status: 200, body: "<html>OpenCost</html>", want: "not an allocation API response"},
		{name: "Prometheus down", status: 500, body: `{"code": 500, "message": "Post \"http://prometheus.internal:9090\""}`,
			want: "HTTP 500 Internal Server Error"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			address, _ := serve(t, tt.status, tt.body)
			_, err := allocations(t, Config{URL: address})
			if err == nil || !strings.Contains(err.Error(), tt.want) {
				t.Fatalf("Allocations() error = %v, want one with %q", err, tt.want)
			}
			if strings.Contains(err.Error(), "prometheus.internal") {
				t.Errorf("Allocations() error names an internal address: %v", err)
			}
		})
	}
}

func TestValidateRefusesATokenOverHTTP(t *testing.T) {
	err := Config{URL: "http://opencost.example.com", TokenFile: "token"}.Validate()
	if err == nil || !strings.Contains(err.Error(), "opencost tokenFile needs an https url") {
		t.Errorf("Validate() = %v, want an error about https", err)
	}
}
