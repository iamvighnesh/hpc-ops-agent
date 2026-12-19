package clusters

import (
	"fmt"
	"os"

	"sigs.k8s.io/yaml"
)

// File is the YAML file passed with -clusters.
type File struct {
	Clusters []Entry `json:"clusters"`
}

// Entry configures one cluster. Kubeconfig paths and contexts stay on the
// server; only Info reaches the model.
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

func (e Entry) validate() error {
	switch e.Backend {
	case "fake":
		if e.Scenario == "" {
			return fmt.Errorf("fake backend needs scenario")
		}
		if e.Kubeconfig != "" || e.KubeconfigContext != "" || e.PoolLabel != "" {
			return fmt.Errorf("kubeconfig, kubeconfigContext and poolLabel apply to the kube backend only")
		}
	case "kube":
		if e.Scenario != "" {
			return fmt.Errorf("scenario applies to the fake backend only")
		}
	default:
		return fmt.Errorf("unknown backend %q: want fake or kube", e.Backend)
	}
	return nil
}
