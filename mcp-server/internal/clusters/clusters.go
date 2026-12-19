// Package clusters holds the named clusters one MCP server can read, and the
// YAML file that lists them.
package clusters

import (
	"fmt"
	"regexp"
	"strings"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
)

// Info describes a cluster to the model, without credentials or paths.
type Info struct {
	Name string `json:"name"`
	// Source is the backend kind: "kube" or "fake".
	Source    string `json:"backend"`
	Provider  string `json:"provider,omitempty"`
	Region    string `json:"region,omitempty"`
	Simulated bool   `json:"simulated"`
}

// Cluster is one named cluster and the backend that reads it.
type Cluster struct {
	Info
	Backend backend.Backend
}

// Registry is the ordered set of clusters a server serves.
type Registry struct {
	clusters []Cluster
	byName   map[string]backend.Backend
}

// namePattern keeps names short, lowercase and safe in URLs, logs and prompts.
var namePattern = regexp.MustCompile(`^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$`)

// NewRegistry returns a registry of cs, in order. Names must be valid and unique.
func NewRegistry(cs ...Cluster) (*Registry, error) {
	if len(cs) == 0 {
		return nil, fmt.Errorf("no clusters configured")
	}
	r := &Registry{byName: make(map[string]backend.Backend, len(cs))}
	for _, c := range cs {
		if !namePattern.MatchString(c.Name) {
			return nil, fmt.Errorf("cluster name %q: want lowercase letters, digits and hyphens, at most 63 characters", c.Name)
		}
		if _, dup := r.byName[c.Name]; dup {
			return nil, fmt.Errorf("cluster %q is listed twice", c.Name)
		}
		if c.Backend == nil {
			return nil, fmt.Errorf("cluster %q has no backend", c.Name)
		}
		r.byName[c.Name] = c.Backend
		r.clusters = append(r.clusters, c)
	}
	return r, nil
}

// Get returns the backend of the named cluster. The error for an unknown
// name lists the known ones, so the model can correct its call.
func (r *Registry) Get(name string) (backend.Backend, error) {
	if b, ok := r.byName[name]; ok {
		return b, nil
	}
	return nil, fmt.Errorf("unknown cluster %q; known clusters: %s", name, strings.Join(r.Names(), ", "))
}

// Names returns the cluster names in registry order.
func (r *Registry) Names() []string {
	names := make([]string, len(r.clusters))
	for i, c := range r.clusters {
		names[i] = c.Name
	}
	return names
}

// Infos returns the description of every cluster, in registry order.
func (r *Registry) Infos() []Info {
	infos := make([]Info, len(r.clusters))
	for i, c := range r.clusters {
		infos[i] = c.Info
	}
	return infos
}

// Allow returns a registry with only the named clusters, in registry order.
// It fails on a name the registry does not have, so a typo in a question's
// scope is an error rather than a silently smaller scope.
func (r *Registry) Allow(names []string) (*Registry, error) {
	want := make(map[string]bool, len(names))
	for _, name := range names {
		if _, err := r.Get(name); err != nil {
			return nil, err
		}
		want[name] = true
	}
	var kept []Cluster
	for _, c := range r.clusters {
		if want[c.Name] {
			kept = append(kept, c)
		}
	}
	return NewRegistry(kept...)
}
