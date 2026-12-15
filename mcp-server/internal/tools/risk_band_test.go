package tools

import "testing"

// An internal test (package tools, not tools_test) can reach unexported
// helpers, which is the simplest way to pin the exact band edges.
func TestRiskBand(t *testing.T) {
	tests := []struct {
		rate float64
		want string
	}{ 
		{0, "low"},
		{0.0999, "low"},
		{0.10, "medium"},
		{0.2999, "medium"},
		{0.30, "high"},
		{1.5, "high"},
	}
	for _, tc := range tests {
		if got := riskBand(tc.rate); got != tc.want {
			t.Errorf("riskBand(%v) = %q, want %q", tc.rate, got, tc.want)
		}
	}
}

func TestEvictionRate(t *testing.T) {
	tests := []struct {
		evictions, nodes int
		want             float64
	}{
		{0, 6, 0},
		{3, 6, 0.5},
		{0, 0, 0},
		{2, 0, 1},
	}
	for _, tc := range tests {
		if got := evictionRate(tc.evictions, tc.nodes); got != tc.want {
			t.Errorf("evictionRate(%d, %d) = %v, want %v", tc.evictions, tc.nodes, got, tc.want)
		}
	}
}
