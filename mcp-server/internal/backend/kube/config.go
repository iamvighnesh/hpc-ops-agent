package kube

import (
	"fmt"

	"k8s.io/client-go/kubernetes"
	"k8s.io/client-go/tools/clientcmd"
	kueueclient "sigs.k8s.io/kueue/client-go/clientset/versioned"
)

// NewFromKubeconfig returns a Backend for a context of a kubeconfig; an
// empty contextName uses the current context. An empty path follows
// kubectl's rules: $KUBECONFIG, then ~/.kube/config, then the in-cluster
// service account. When opts.ClusterName is empty, the context name is
// used, for example kind-hpc-ops.
func NewFromKubeconfig(path, contextName string, opts Options) (*Backend, error) {
	rules := clientcmd.NewDefaultClientConfigLoadingRules()
	rules.ExplicitPath = path
	config := clientcmd.NewNonInteractiveDeferredLoadingClientConfig(rules, &clientcmd.ConfigOverrides{CurrentContext: contextName})

	rest, err := config.ClientConfig()
	if err != nil {
		return nil, fmt.Errorf("load kubeconfig: %w", err)
	}
	if opts.ClusterName == "" {
		// In-cluster config has no kubeconfig, so no context name.
		if contextName != "" {
			opts.ClusterName = contextName
		} else if raw, err := config.RawConfig(); err == nil {
			opts.ClusterName = raw.CurrentContext
		}
	}
	client, err := kubernetes.NewForConfig(rest)
	if err != nil {
		return nil, fmt.Errorf("create Kubernetes client: %w", err)
	}
	kueue, err := kueueclient.NewForConfig(rest)
	if err != nil {
		return nil, fmt.Errorf("create Kueue client: %w", err)
	}
	return New(client, kueue, opts), nil
}
