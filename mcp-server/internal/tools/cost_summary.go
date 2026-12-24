package tools

import (
	"cmp"
	"context"
	"fmt"
	"math"
	"slices"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/clusters"
)

const (
	defaultWindowDays = 7
	maxWindowDays     = 30
)

// CostBreakdown splits a cost the way OpenCost reports it. It is embedded
// in both the totals and each namespace, so the two always have the same fields.
type CostBreakdown struct {
	GPUCost     float64 `json:"gpuCost"`
	CPUCost     float64 `json:"cpuCost"`
	RAMCost     float64 `json:"ramCost"`
	StorageCost float64 `json:"storageCost"`
	NetworkCost float64 `json:"networkCost"`
	TotalCost   float64 `json:"totalCost"`
}

// add sums a daily allocation into the breakdown and updates the total.
func (c *CostBreakdown) add(gpu, cpu, ram, storage, network float64) {
	c.GPUCost += gpu
	c.CPUCost += cpu
	c.RAMCost += ram
	c.StorageCost += storage
	c.NetworkCost += network
	c.TotalCost += gpu + cpu + ram + storage + network
}

// rounded returns a copy with every amount rounded to cents.
func (c CostBreakdown) rounded() CostBreakdown {
	return CostBreakdown{
		GPUCost:     round2(c.GPUCost),
		CPUCost:     round2(c.CPUCost),
		RAMCost:     round2(c.RAMCost),
		StorageCost: round2(c.StorageCost),
		NetworkCost: round2(c.NetworkCost),
		TotalCost:   round2(c.TotalCost),
	}
}

// CostSummaryInput sets how many whole days to sum.
type CostSummaryInput struct {
	ClusterArg
	WindowDays int `json:"windowDays,omitempty" jsonschema:"number of whole UTC days before today to sum, 1 to 30; omit for 7"`
}

// NamespaceCost is one namespace's cost over the specified window of days.
type NamespaceCost struct {
	Namespace string `json:"namespace"`
	CostBreakdown
	Share float64 `json:"share"`
}

// CostSummaryOutput totals the cost over the window, highest namespace first.
type CostSummaryOutput struct {
	ClusterField
	Currency     string    `json:"currency"`
	From         time.Time `json:"from"`
	To           time.Time `json:"to"`
	WindowDays   int       `json:"windowDays"`
	DaysWithData int       `json:"daysWithData"`
	CostBreakdown
	IdleCost   float64         `json:"idleCost"`
	IdleShare  float64         `json:"idleShare"`
	Namespaces []NamespaceCost `json:"namespaces"`
	// Note is set when the costs are estimates rather than billed amounts.
	Note string `json:"note,omitempty"`
}

func addCostSummary(s *mcp.Server, reg *clusters.Registry) {
	mcp.AddTool(s, &mcp.Tool{
		Name: "get_cost_summary",
		Description: "Summarise cluster cost in USD over whole UTC days, from OpenCost-style allocations: " +
			"total cost split into GPU, CPU, RAM, storage and network, the cost of idle capacity (namespace __idle__) and its share of the total, " +
			"and each namespace's cost split into GPU, CPU, RAM, storage and network, highest first. " +
			"daysWithData can be lower than windowDays if history is short. " +
			"note, when present, says what the figures do not include; pass it on with them. Window defaults to 7 days.",
		Annotations: &mcp.ToolAnnotations{ReadOnlyHint: true},
	}, forCluster(reg, costSummaryHandler))
}

func costSummaryHandler(b backend.Backend) mcp.ToolHandlerFor[CostSummaryInput, CostSummaryOutput] {
	return func(ctx context.Context, _ *mcp.CallToolRequest, in CostSummaryInput) (*mcp.CallToolResult, CostSummaryOutput, error) {
		days := in.WindowDays
		if days == 0 {
			days = defaultWindowDays
		}
		if days < 1 || days > maxWindowDays {
			return nil, CostSummaryOutput{}, fmt.Errorf("windowDays must be between 1 and %d, got %d", maxWindowDays, in.WindowDays)
		}

		// Whole days only: today is still accruing, so the window ends at
		// the start of today and reaches back the requested number of days.
		now := b.Now().UTC()
		to := time.Date(now.Year(), now.Month(), now.Day(), 0, 0, 0, 0, time.UTC)
		from := to.AddDate(0, 0, -days)

		allocs, err := b.CostAllocations(ctx, from, to)
		if err != nil {
			return nil, CostSummaryOutput{}, fmt.Errorf("read cost allocations: %w", err)
		}

		out := CostSummaryOutput{Currency: "USD", From: from, To: to, WindowDays: days, Namespaces: []NamespaceCost{}}
		if e, ok := b.(backend.CostEstimator); ok {
			out.Note = e.CostNote()
		}
		byNS := make(map[string]*NamespaceCost)
		dates := make(map[time.Time]bool)
		for _, a := range allocs {
			n, ok := byNS[a.Namespace]
			if !ok {
				n = &NamespaceCost{Namespace: a.Namespace}
				byNS[a.Namespace] = n
			}
			n.add(a.GPUCost, a.CPUCost, a.RAMCost, a.StorageCost, a.NetworkCost)
			out.add(a.GPUCost, a.CPUCost, a.RAMCost, a.StorageCost, a.NetworkCost)
			dates[a.Date.UTC()] = true
		}
		out.DaysWithData = len(dates)

		for _, n := range byNS {
			if n.Namespace == backend.IdleNamespace {
				out.IdleCost = n.TotalCost
			}
			n.Share = ratio(n.TotalCost, out.TotalCost)
			n.CostBreakdown = n.rounded()
			out.Namespaces = append(out.Namespaces, *n)
		}
		out.IdleShare = ratio(out.IdleCost, out.TotalCost)

		// Map order is random, so sort for stable output: cost, then name.
		slices.SortFunc(out.Namespaces, func(a, b NamespaceCost) int {
			if c := cmp.Compare(b.TotalCost, a.TotalCost); c != 0 {
				return c
			}
			return cmp.Compare(a.Namespace, b.Namespace)
		})
		out.CostBreakdown = out.rounded()
		out.IdleCost = round2(out.IdleCost)
		return nil, out, nil
	}
}

// ratio returns part/whole rounded to two decimal places, or 0 when whole
// is 0, because JSON cannot encode the NaN or Inf a division by zero gives.
func ratio(part, whole float64) float64 {
	if whole == 0 {
		return 0
	}
	return round2(part / whole)
}

// round2 rounds a float64 to two decimal places.
func round2(x float64) float64 {
	return math.Round(x*100) / 100
}
