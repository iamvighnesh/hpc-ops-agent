package tools

import (
	"context"
	"fmt"
	"maps"
	"slices"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/clusters"
)

const (
	defaultWindowHours = 24
	maxWindowHours     = 168 // one week

	// Risk bands on evictions per node in the window. These are judgement
	// calls for this demo, not industry figures; tune them per cluster.
	mediumRiskRate = 0.10
	highRiskRate   = 0.30
)

// SpotEvictionRiskInput sets the look-back window.
type SpotEvictionRiskInput struct {
	ClusterArg
	WindowHours int `json:"windowHours,omitempty" jsonschema:"look-back window in hours, 1 to 168; omit for 24"`
}

// SpotPoolRisk is the eviction risk of one spot pool.
type SpotPoolRisk struct {
	Pool         string  `json:"pool"`
	Nodes        int     `json:"nodes"`
	Evictions    int     `json:"evictions"`
	EvictionRate float64 `json:"evictionRate"`
	Risk         string  `json:"risk"`
}

// SpotEvictionRiskOutput lists every spot pool with its risk.
type SpotEvictionRiskOutput struct {
	ClusterField
	AsOf        time.Time `json:"asOf"`
	WindowHours int       `json:"windowHours"`
	// HoursWithData is set when evictions are recorded by something that may
	// not have run for the whole window.
	HoursWithData *float64       `json:"hoursWithData,omitempty"`
	Pools         []SpotPoolRisk `json:"pools"`
}

func addSpotEvictionRisk(s *mcp.Server, reg *clusters.Registry) {
	mcp.AddTool(s, &mcp.Tool{
		Name: "get_spot_eviction_risk",
		Description: "Estimate eviction risk for each spot node pool from recent evictions. " +
			"Returns evictions in the window, evictions per node (evictionRate) and a risk band: " +
			"low below 0.10, medium below 0.30, high otherwise. " +
			"hoursWithData, when present, is how much of the window was recorded; " +
			"when it is well below windowHours, say so, because evictions may be missing. Window defaults to 24 hours.",
		Annotations: &mcp.ToolAnnotations{ReadOnlyHint: true},
	}, forCluster(reg, spotEvictionRiskHandler))
}

func spotEvictionRiskHandler(b backend.Backend) mcp.ToolHandlerFor[SpotEvictionRiskInput, SpotEvictionRiskOutput] {
	return func(ctx context.Context, _ *mcp.CallToolRequest, in SpotEvictionRiskInput) (*mcp.CallToolResult, SpotEvictionRiskOutput, error) {
		window := in.WindowHours
		if window == 0 {
			window = defaultWindowHours
		}
		if window < 1 || window > maxWindowHours {
			return nil, SpotEvictionRiskOutput{}, fmt.Errorf("windowHours must be between 1 and %d, got %d", maxWindowHours, in.WindowHours)
		}

		pools, err := b.NodePools(ctx)
		if err != nil {
			return nil, SpotEvictionRiskOutput{}, fmt.Errorf("read node pools: %w", err)
		}
		now := b.Now()
		since := now.Add(-time.Duration(window) * time.Hour)
		events, err := b.SpotEvictions(ctx, since)
		if err != nil {
			return nil, SpotEvictionRiskOutput{}, fmt.Errorf("read spot evictions: %w", err)
		}
		out := SpotEvictionRiskOutput{AsOf: now, WindowHours: window, Pools: []SpotPoolRisk{}}
		if r, ok := b.(backend.EvictionRecorder); ok {
			recorded, err := r.EvictionHistory(ctx, since)
			if err != nil {
				return nil, SpotEvictionRiskOutput{}, fmt.Errorf("read spot eviction history: %w", err)
			}
			hours := round2(recorded.Hours())
			out.HoursWithData = &hours
		}

		counts := make(map[string]int)
		for _, e := range events {
			counts[e.Pool]++
		}

		// A live cluster knows a pool only by its nodes: one that lost them all
		// is not listed, and a mixed one that lost its spot nodes is not spot.
		for _, name := range slices.Sorted(maps.Keys(counts)) {
			if !slices.ContainsFunc(pools, func(p backend.NodePoolStatus) bool { return p.Name == name }) {
				pools = append(pools, backend.NodePoolStatus{Name: name, Spot: true})
			}
		}
		for _, p := range pools {
			if !p.Spot && counts[p.Name] == 0 {
				continue
			}
			rate := evictionRate(counts[p.Name], p.Nodes)
			out.Pools = append(out.Pools, SpotPoolRisk{
				Pool:         p.Name,
				Nodes:        p.Nodes,
				Evictions:    counts[p.Name],
				EvictionRate: round2(rate),
				Risk:         riskBand(rate),
			})
		}
		return nil, out, nil
	}
}

// evictionRate is evictions per node. A pool with no nodes left but recent
// evictions counts as fully evicted.
func evictionRate(evictions, nodes int) float64 {
	if nodes == 0 {
		if evictions > 0 {
			return 1
		}
		return 0
	}
	return float64(evictions) / float64(nodes)
}

func riskBand(rate float64) string {
	switch {
	case rate >= highRiskRate:
		return "high"
	case rate >= mediumRiskRate:
		return "medium"
	default:
		return "low"
	}
}
