// Package fake provides a Backend that returns fixed data from a scenario.
// It makes tool tests and eval runs deterministic.
package fake

import (
	"context"
	"errors"
	"fmt"

	"sigs.k8s.io/yaml"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
)

// Compile-time check that *Backend satisfies backend.Backend.
var _ backend.Backend = (*Backend)(nil)

// Scenario is the content of one scenario YAML file.
type Scenario struct {
	Name        string                 `json:"name"`
	Description string                 `json:"description"`
	Cluster     backend.ClusterSummary `json:"cluster"`
}

// Backend serves the data of one scenario.
type Backend struct {
	Summary backend.ClusterSummary
}

// Parse builds a Backend from scenario YAML. Unknown fields are an error,
// so a typo in a scenario file fails loudly instead of being ignored.
func Parse(data []byte) (*Backend, error) {
	var s Scenario
	if err := yaml.UnmarshalStrict(data, &s); err != nil {
		return nil, fmt.Errorf("parse scenario: %w", err)
	}
	if s.Name == "" {
		return nil, errors.New("parse scenario: name is required")
	}
	return &Backend{Summary: s.Cluster}, nil
}

// ClusterSummary implements backend.Backend.
func (b *Backend) ClusterSummary(_ context.Context) (backend.ClusterSummary, error) {
	return b.Summary, nil
}
