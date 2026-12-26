package clusters

import (
	"slices"
	"strings"
	"testing"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend/fake"
)

func cluster(name string) Cluster {
	return Cluster{Info: Info{Name: name, Source: "fake", Simulated: true}, Backend: &fake.Backend{}}
}

func TestNewRegistryRejectsBadSets(t *testing.T) {
	tests := map[string][]Cluster{
		"no clusters":     nil,
		"duplicate name":  {cluster("a"), cluster("a")},
		"uppercase name":  {cluster("Prod")},
		"name with colon": {cluster("arn:aws:eks")},
		"no backend":      {{Info: Info{Name: "a"}}},
	}
	for name, cs := range tests {
		t.Run(name, func(t *testing.T) {
			if _, err := NewRegistry(cs...); err == nil {
				t.Error("want an error")
			}
		})
	}
}

func TestGetNamesTheKnownClustersOnAMiss(t *testing.T) {
	r, err := NewRegistry(cluster("aks-uksouth-train"), cluster("scenario-default"))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := r.Get("aks-uksouth-train"); err != nil {
		t.Errorf("Get known cluster: %v", err)
	}
	_, err = r.Get("aks-eastus")
	if err == nil || !strings.Contains(err.Error(), "aks-uksouth-train, scenario-default") {
		t.Errorf("Get unknown cluster error = %v, want it to list both names", err)
	}
}

func TestAllowKeepsRegistryOrderAndRejectsUnknownNames(t *testing.T) {
	r, err := NewRegistry(cluster("a"), cluster("b"), cluster("c"))
	if err != nil {
		t.Fatal(err)
	}
	allowed, err := r.Allow([]string{"c", "a"})
	if err != nil {
		t.Fatal(err)
	}
	if got := allowed.Names(); !slices.Equal(got, []string{"a", "c"}) {
		t.Errorf("Names() = %v, want [a c]", got)
	}
	if _, err := allowed.Get("b"); err == nil {
		t.Error("b is still served after Allow(c, a)")
	}
	if _, err := r.Allow([]string{"a", "typo"}); err == nil {
		t.Error("Allow with an unknown name succeeded, want an error")
	}
}

func TestSelectKeepsFileOrderAndRejectsUnknownNames(t *testing.T) {
	entries := []Entry{{Name: "a"}, {Name: "b"}, {Name: "c"}}
	got, err := Select(entries, []string{"c", "a"})
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 2 || got[0].Name != "a" || got[1].Name != "c" {
		t.Errorf("Select(c, a) = %+v, want entries a and c in file order", got)
	}
	_, err = Select(entries, []string{"a", "typo"})
	if err == nil || !strings.Contains(err.Error(), "known clusters: a, b, c") {
		t.Errorf("Select with an unknown name error = %v, want it to list the known names", err)
	}
}

func TestParse(t *testing.T) {
	good := `clusters:
  - name: aks-uksouth-train
    backend: kube
    kubeconfigContext: aks-uksouth-train
    poolLabel: kubernetes.azure.com/agentpool
    prometheus:
      url: https://prometheus.example.com
      labels: {cluster: aks-uksouth-train}
      spotEvictions: true
    opencost:
      url: http://opencost.opencost.svc:9003
      cluster: aks-uksouth-train
    provider: Azure
    region: UK South
  - name: scenario-default
    backend: fake
    scenario: default
`
	entries, err := Parse([]byte(good))
	if err != nil {
		t.Fatal(err)
	}
	if len(entries) != 2 || entries[0].KubeconfigContext != "aks-uksouth-train" || entries[1].Scenario != "default" {
		t.Fatalf("entries = %+v", entries)
	}
	if p := entries[0].Prometheus; p == nil || p.Labels["cluster"] != "aks-uksouth-train" || !p.SpotEvictions {
		t.Errorf("prometheus = %+v, want the cluster label and spot evictions", p)
	}
	if o := entries[0].OpenCost; o == nil || o.Cluster != "aks-uksouth-train" {
		t.Errorf("opencost = %+v, want the cluster", o)
	}
	wantInfo := Info{Name: "scenario-default", Source: "fake", Simulated: true}
	if entries[1].Info() != wantInfo {
		t.Errorf("Info() = %+v, want %+v", entries[1].Info(), wantInfo)
	}

	bad := map[string]string{
		"empty":                 "clusters: []\n",
		"unknown field":         "clusters:\n  - name: a\n    backend: fake\n    scenario: default\n    colour: blue\n",
		"unknown backend":       "clusters:\n  - name: a\n    backend: slurm\n",
		"fake without scenario": "clusters:\n  - name: a\n    backend: fake\n",
		"fake with kube field":  "clusters:\n  - name: a\n    backend: fake\n    scenario: default\n    kubeconfigContext: x\n",
		"fake with prometheus":  "clusters:\n  - name: a\n    backend: fake\n    scenario: default\n    prometheus: {url: http://p:9090}\n",
		"bad prometheus url":    "clusters:\n  - name: a\n    backend: kube\n    prometheus: {url: p:9090}\n",
		"fake with opencost":    "clusters:\n  - name: a\n    backend: fake\n    scenario: default\n    opencost: {url: http://o:9003}\n",
		"bad opencost url":      "clusters:\n  - name: a\n    backend: kube\n    opencost: {url: o:9003}\n",
		"kube with scenario":    "clusters:\n  - name: a\n    backend: kube\n    scenario: default\n",
	}
	for name, data := range bad {
		t.Run(name, func(t *testing.T) {
			if _, err := Parse([]byte(data)); err == nil {
				t.Error("want an error")
			}
		})
	}
}

// The clusters files shipped in mcp-server/ must load, so a typo shows up in
// CI rather than when someone starts the server.
func TestShippedClustersFilesLoad(t *testing.T) {
	for _, file := range []string{"clusters.example.yaml", "fleet.example.yaml", "fleet.kind.yaml"} {
		t.Run(file, func(t *testing.T) {
			entries, err := Load("../../" + file)
			if err != nil {
				t.Fatal(err)
			}
			if len(entries) == 0 {
				t.Error("no clusters")
			}
		})
	}
}
