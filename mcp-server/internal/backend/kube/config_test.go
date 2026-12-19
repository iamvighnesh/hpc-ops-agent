package kube

import (
	"os"
	"path/filepath"
	"testing"
)

const kubeconfig = `apiVersion: v1
kind: Config
current-context: kind-hpc-ops
clusters:
- name: kind-hpc-ops
  cluster:
    server: https://127.0.0.1:6443
contexts:
- name: kind-hpc-ops
  context:
    cluster: kind-hpc-ops
    user: kind-hpc-ops
- name: aks-uksouth-train
  context:
    cluster: kind-hpc-ops
    user: kind-hpc-ops
users:
- name: kind-hpc-ops
  user:
    token: test
`

func writeKubeconfig(t *testing.T) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "config")
	if err := os.WriteFile(path, []byte(kubeconfig), 0o600); err != nil {
		t.Fatal(err)
	}
	return path
}

func TestNewFromKubeconfigNamesTheClusterAfterTheContext(t *testing.T) {
	b, err := NewFromKubeconfig(writeKubeconfig(t), "", Options{})
	if err != nil {
		t.Fatal(err)
	}
	if b.opts.ClusterName != "kind-hpc-ops" || b.opts.PoolLabel != DefaultPoolLabel {
		t.Errorf("opts = %+v", b.opts)
	}
}

func TestNewFromKubeconfigKeepsAnExplicitClusterName(t *testing.T) {
	b, err := NewFromKubeconfig(writeKubeconfig(t), "", Options{ClusterName: "lab"})
	if err != nil {
		t.Fatal(err)
	}
	if b.opts.ClusterName != "lab" {
		t.Errorf("ClusterName = %q, want lab", b.opts.ClusterName)
	}
}

func TestNewFromKubeconfigUsesTheNamedContext(t *testing.T) {
	b, err := NewFromKubeconfig(writeKubeconfig(t), "aks-uksouth-train", Options{})
	if err != nil {
		t.Fatal(err)
	}
	if b.ClusterName() != "aks-uksouth-train" {
		t.Errorf("ClusterName() = %q, want aks-uksouth-train", b.ClusterName())
	}
}

func TestNewFromKubeconfigFailsOnAnUnknownContext(t *testing.T) {
	if _, err := NewFromKubeconfig(writeKubeconfig(t), "no-such-context", Options{}); err == nil {
		t.Error("want an error for an unknown context")
	}
}

func TestNewFromKubeconfigFailsOnAMissingFile(t *testing.T) {
	if _, err := NewFromKubeconfig(filepath.Join(t.TempDir(), "missing"), "", Options{}); err == nil {
		t.Error("want an error for a missing kubeconfig")
	}
}
