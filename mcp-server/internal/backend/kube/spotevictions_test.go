package kube

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"testing"
	"time"

	"k8s.io/client-go/kubernetes/fake"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/prom"
)

// notice is one series of the recorder: a node, its pool and the event's time.
type notice struct{ node, pool, at string }

// evictionBackend reads a server that has these notices and minutes of
// history. The e2e test runs the same PromQL on a real Prometheus.
func evictionBackend(t *testing.T, minutes string, notices ...notice) *Backend {
	t.Helper()
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		query := r.URL.Query().Get("query")
		result := []map[string]any{}
		if strings.Contains(query, eventsMetric+"{") && minutes != "" {
			result = append(result, map[string]any{"metric": map[string]string{}, "value": []any{1797800000, minutes}})
		}
		for _, n := range notices {
			if strings.Contains(query, evictionsMetric+"{") {
				labels := map[string]string{"k8s_node_name": n.node, "k8s_event_start_time": n.at}
				if n.pool != "" { // Prometheus drops empty labels
					labels["pool"] = n.pool
				}
				result = append(result, map[string]any{"metric": labels, "value": []any{1797800000, "1"}})
			}
		}
		_ = json.NewEncoder(w).Encode(map[string]any{
			"status": "success", "data": map[string]any{"resultType": "vector", "result": result},
		})
	}))
	t.Cleanup(server.Close)
	client, err := prom.New(prom.Config{URL: server.URL})
	if err != nil {
		t.Fatal(err)
	}
	return New(fake.NewClientset(), nil, Options{
		Prometheus: client, SpotEvictions: true, Now: func() time.Time { return asOf },
	})
}

// ago is the time d before asOf, as the recorder writes it.
func ago(d time.Duration) string { return asOf.Add(-d).Format(noticeTimeLayout) }

func TestSpotEvictionsMergesNoticesAndKeepsTheWindow(t *testing.T) {
	b := evictionBackend(t, "1440",
		// Two notices for one eviction, and a second eviction of the same node later.
		notice{"spot-1", "gpu-spot", ago(5*time.Hour - 2*time.Minute)},
		notice{"spot-1", "gpu-spot", ago(5 * time.Hour)},
		notice{"spot-1", "gpu-spot", ago(time.Hour)},
		// Still in Prometheus, because the recorder repeats a notice for a day.
		notice{"spot-2", "gpu-spot", ago(25 * time.Hour)},
		// First notice before the window, second one inside: an eviction before it.
		notice{"spot-3", "gpu-spot", ago(24*time.Hour + time.Minute)},
		notice{"spot-3", "gpu-spot", ago(24*time.Hour - time.Minute)},
		notice{"no-label", "", ago(2 * time.Hour)},
	)
	got, err := b.SpotEvictions(context.Background(), asOf.Add(-24*time.Hour))
	if err != nil {
		t.Fatal(err)
	}
	want := []backend.SpotEviction{
		{Pool: "unknown", Node: "no-label", Time: asOf.Add(-2 * time.Hour)},
		{Pool: "gpu-spot", Node: "spot-1", Time: asOf.Add(-5 * time.Hour)},
		{Pool: "gpu-spot", Node: "spot-1", Time: asOf.Add(-time.Hour)},
	}
	if !slices.Equal(got, want) {
		t.Errorf("SpotEvictions() =\n%+v, want\n%+v", got, want)
	}
}

func TestSpotEvictionsRejectsAnUnreadableTime(t *testing.T) {
	b := evictionBackend(t, "60", notice{"spot-1", "gpu-spot", "yesterday"})
	if got, err := b.SpotEvictions(context.Background(), asOf.Add(-time.Hour)); err == nil {
		t.Errorf("SpotEvictions() = %+v, want an error rather than a missing eviction", got)
	}
}

func TestEvictionHistory(t *testing.T) {
	since := asOf.Add(-24 * time.Hour)
	for minutes, want := range map[string]time.Duration{"90": 90 * time.Minute, "1441": 24 * time.Hour} {
		if got, err := evictionBackend(t, minutes).EvictionHistory(context.Background(), since); err != nil || got != want {
			t.Errorf("EvictionHistory() with %s minutes = %v, error %v; want %v", minutes, got, err, want)
		}
	}
	// Without a recorder, no evictions must not look like a safe pool.
	if _, err := evictionBackend(t, "").EvictionHistory(context.Background(), since); err == nil ||
		!strings.Contains(err.Error(), "no spot eviction history") {
		t.Errorf("EvictionHistory() without history: error = %v, want one that says so", err)
	}
}

func TestSpotEvictionsNeedTheSetting(t *testing.T) {
	b := evictionBackend(t, "60")
	if got := b.Unavailable(); slices.Contains(got, backend.DataSpotEvictions) {
		t.Errorf("Unavailable() with the recorder = %v, want no %q", got, backend.DataSpotEvictions)
	}
	b.opts.SpotEvictions = false
	if got := b.Unavailable(); !slices.Contains(got, backend.DataSpotEvictions) {
		t.Errorf("Unavailable() with Prometheus alone = %v, want %q", got, backend.DataSpotEvictions)
	}
	if _, err := b.EvictionHistory(context.Background(), asOf); !errors.Is(err, ErrNotAvailable) {
		t.Errorf("EvictionHistory() error = %v, want ErrNotAvailable", err)
	}
}
