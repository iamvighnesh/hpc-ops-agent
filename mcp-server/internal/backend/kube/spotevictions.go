package kube

import (
	"cmp"
	"context"
	"errors"
	"fmt"
	"slices"
	"strings"
	"time"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
)

// Metrics of the recorder in deploy/spot-evictions/collector.yaml, which turns
// Kubernetes events into Prometheus series before the API server drops them.
const (
	// evictionsMetric has one series per notice. Its labels say it all: the
	// value only counts how often the notice was repeated.
	evictionsMetric = "hpc_ops_spot_evictions_total"
	// eventsMetric counts events of every kind, so it has samples whenever
	// the recorder was watching, also when nothing was evicted.
	eventsMetric = "hpc_ops_events_total"
)

// noticeTimeLayout is how the recorder writes an event's creation time.
const noticeTimeLayout = "2006-01-02 15:04:05 -0700 MST"

// repeatedNotice is how close two notices for one node must be to mean one
// eviction. A node can get several, for example from its cloud's agent and
// from Karpenter.
const repeatedNotice = 10 * time.Minute

// unknownPool is the pool of an evicted node without the pool label.
const unknownPool = "unknown"

// SpotEvictions implements backend.Backend. It counts eviction notices, so a
// node that its provider took without one is missed.
func (b *Backend) SpotEvictions(ctx context.Context, since time.Time) ([]backend.SpotEviction, error) {
	if !b.recordsEvictions() {
		return nil, fmt.Errorf("spot evictions, without prometheus.spotEvictions for this cluster: %w", ErrNotAvailable)
	}
	samples, err := b.opts.Prometheus.Query(ctx, fmt.Sprintf(
		"group by (k8s_node_name, pool, k8s_event_start_time) (last_over_time(%s[%dm]))",
		b.opts.Prometheus.Selector(evictionsMetric), minutesSince(b.Now(), since)))
	if err != nil {
		return nil, fmt.Errorf("read spot evictions: %w", err)
	}
	notices := make([]backend.SpotEviction, 0, len(samples))
	for _, s := range samples {
		at, err := time.Parse(noticeTimeLayout, s.Labels["k8s_event_start_time"])
		if err != nil {
			return nil, fmt.Errorf("read spot evictions: time of a notice: %w", err)
		}
		notices = append(notices, backend.SpotEviction{
			Pool: cmp.Or(s.Labels["pool"], unknownPool), Node: s.Labels["k8s_node_name"], Time: at.UTC(),
		})
	}
	// The recorder repeats a notice for a day, so some are older than since.
	return slices.DeleteFunc(mergeNotices(notices), func(e backend.SpotEviction) bool { return !e.Time.After(since) }), nil
}

// mergeNotices returns one eviction, at the time of the first notice, for each
// run of notices for a node, sorted by node and time.
func mergeNotices(notices []backend.SpotEviction) []backend.SpotEviction {
	slices.SortFunc(notices, func(x, y backend.SpotEviction) int {
		return cmp.Or(strings.Compare(x.Node, y.Node), x.Time.Compare(y.Time))
	})
	evictions := []backend.SpotEviction{}
	for i, n := range notices {
		if i > 0 && notices[i-1].Node == n.Node && n.Time.Sub(notices[i-1].Time) < repeatedNotice {
			continue
		}
		evictions = append(evictions, n)
	}
	return evictions
}

// EvictionHistory implements backend.EvictionRecorder: the minutes since then
// in which the recorder was being scraped.
func (b *Backend) EvictionHistory(ctx context.Context, since time.Time) (time.Duration, error) {
	if !b.recordsEvictions() {
		return 0, fmt.Errorf("spot evictions, without prometheus.spotEvictions for this cluster: %w", ErrNotAvailable)
	}
	window := minutesSince(b.Now(), since)
	samples, err := b.opts.Prometheus.Query(ctx, fmt.Sprintf(
		"count_over_time(group(%s)[%dm:1m])", b.opts.Prometheus.Selector(eventsMetric), window))
	if err != nil {
		return 0, fmt.Errorf("read spot eviction history: %w", err)
	}
	if len(samples) == 0 {
		return 0, errors.New("Prometheus has no spot eviction history for this window; " +
			"check that the recorder runs and that Prometheus scrapes it")
	}
	return time.Duration(min(int(samples[0].Value), window)) * time.Minute, nil
}

func (b *Backend) recordsEvictions() bool {
	return b.opts.Prometheus != nil && b.opts.SpotEvictions
}

func minutesSince(now, since time.Time) int {
	return max(1, int(now.Sub(since).Minutes()))
}
