package clusters

import (
	"fmt"
	"os"
	"strings"

	"sigs.k8s.io/yaml"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/opencost"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/prom"
)

// File is the YAML file passed with -clusters.
type File struct {
	Clusters []Entry `json:"clusters"`
}

// Entry configures one cluster. Kubeconfig paths, contexts and the
// Prometheus and OpenCost addresses stay on the server; only Info reaches the
// model.
type Entry struct {
	Name     string `json:"name"`
	Backend  string `json:"backend"`
	Provider string `json:"provider,omitempty"`
	Region   string `json:"region,omitempty"`
	// Fake backend: the embedded scenario to serve.
	Scenario string `json:"scenario,omitempty"`
	// Kube backend: empty Kubeconfig follows kubectl; empty
	// KubeconfigContext uses the file's current context.
	Kubeconfig        string `json:"kubeconfig,omitempty"`
	KubeconfigContext string `json:"kubeconfigContext,omitempty"`
	PoolLabel         string `json:"poolLabel,omitempty"`
	// Prometheus holds the cluster's GPU metrics and, when it says so, spot
	// evictions; nil leaves both out.
	Prometheus *prom.Config `json:"prometheus,omitempty"`
	// OpenCost holds the cluster's costs; nil leaves cost out.
	OpenCost *opencost.Config `json:"opencost,omitempty"`
}

// Info returns what the model may see about the entry.
func (e Entry) Info() Info {
	return Info{Name: e.Name, Source: e.Backend, Provider: e.Provider, Region: e.Region, Simulated: e.Backend == "fake"}
}

// Load reads and checks a clusters file.
func Load(path string) ([]Entry, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("read clusters file: %w", err)
	}
	return Parse(data)
}

// Parse decodes a clusters file, rejecting unknown fields and fields that
// belong to the other backend.
func Parse(data []byte) ([]Entry, error) {
	var f File
	if err := yaml.UnmarshalStrict(data, &f); err != nil {
		return nil, fmt.Errorf("parse clusters file: %w", err)
	}
	if len(f.Clusters) == 0 {
		return nil, fmt.Errorf("clusters file lists no clusters")
	}
	for _, e := range f.Clusters {
		if err := e.validate(); err != nil {
			return nil, fmt.Errorf("cluster %q: %w", e.Name, err)
		}
	}
	return f.Clusters, nil
}

// Select returns the entries named in names, in file order. It fails on a
// name the file does not list, so a typo in a scope is an error rather than
// a silently smaller scope. The server builds backends only for the selected
// entries, so a cluster outside the scope never needs credentials.
func Select(entries []Entry, names []string) ([]Entry, error) {
	known := make(map[string]bool, len(entries))
	all := make([]string, len(entries))
	for i, e := range entries {
		known[e.Name] = true
		all[i] = e.Name
	}
	want := make(map[string]bool, len(names))
	for _, name := range names {
		if !known[name] {
			return nil, fmt.Errorf("unknown cluster %q; known clusters: %s", name, strings.Join(all, ", "))
		}
		want[name] = true
	}
	var kept []Entry
	for _, e := range entries {
		if want[e.Name] {
			kept = append(kept, e)
		}
	}
	return kept, nil
}

func (e Entry) validate() error {
	switch e.Backend {
	case "fake":
		if e.Scenario == "" {
			return fmt.Errorf("fake backend needs scenario")
		}
		if e.Kubeconfig != "" || e.KubeconfigContext != "" || e.PoolLabel != "" || e.Prometheus != nil || e.OpenCost != nil {
			return fmt.Errorf("kubeconfig, kubeconfigContext, poolLabel, prometheus and opencost apply to the kube backend only")
		}
	case "kube":
		if e.Scenario != "" {
			return fmt.Errorf("scenario applies to the fake backend only")
		}
		if e.Prometheus != nil {
			if err := e.Prometheus.Validate(); err != nil {
				return err
			}
		}
		if e.OpenCost != nil {
			return e.OpenCost.Validate()
		}
	default:
		return fmt.Errorf("unknown backend %q: want fake or kube", e.Backend)
	}
	return nil
}
