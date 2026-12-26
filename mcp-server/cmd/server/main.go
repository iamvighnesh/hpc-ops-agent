// Command server runs the hpc-ops MCP server over stdio.
package main

import (
	"context"
	"flag"
	"fmt"
	"log"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend/fake"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend/kube"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/clusters"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/opencost"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/prom"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/telemetry"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/tools"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/scenarios"
)

var version = "dev"

// flushTimeout bounds the final span export. The Python stdio client kills
// the server 2 seconds after closing its stdin, so the flush must finish
// before then.
const flushTimeout = 1500 * time.Millisecond

func main() {
	clustersFile := flag.String("clusters", "", "YAML file listing the clusters to serve; when set, the single-cluster flags below are not allowed")
	allow := flag.String("allow-clusters", "", "comma-separated cluster names to serve; empty serves every cluster")
	source := flag.String("backend", "fake", "data source: fake (an embedded scenario) or kube (the cluster in the kubeconfig)")
	scenario := flag.String("scenario", "default", "name of the embedded scenario served by the fake backend")
	kubeconfig := flag.String("kubeconfig", "", "kubeconfig for the kube backend; empty follows kubectl ($KUBECONFIG, ~/.kube/config, in-cluster)")
	poolLabel := flag.String("pool-label", kube.DefaultPoolLabel, "node label whose value names a node's pool (kube backend)")
	clusterName := flag.String("cluster-name", "", "cluster name reported by the kube backend; empty uses the kubeconfig context name")
	flag.Parse()
	set := map[string]bool{}
	flag.Visit(func(f *flag.Flag) { set[f.Name] = true })

	// Stop on SIGINT or SIGTERM as well as on end of input, so queued spans
	// are flushed either way.
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	var reg *clusters.Registry
	var err error
	if *clustersFile != "" {
		for _, name := range []string{"backend", "scenario", "kubeconfig", "pool-label", "cluster-name"} {
			if set[name] {
				log.Fatalf("-%s cannot be combined with -clusters; set it in the clusters file", name)
			}
		}
		reg, err = registryFromFile(*clustersFile, *allow)
	} else {
		reg, err = singleCluster(*source, *scenario, *kubeconfig, kube.Options{ClusterName: *clusterName, PoolLabel: *poolLabel})
		if err == nil && *allow != "" {
			if reg, err = reg.Allow(strings.Split(*allow, ",")); err != nil {
				err = fmt.Errorf("-allow-clusters: %w", err)
			}
		}
	}
	if err != nil {
		log.Fatal(err)
	}

	shutdown, err := telemetry.Setup(ctx, version)
	if err != nil {
		log.Fatal(err)
	}

	server := mcp.NewServer(&mcp.Implementation{Name: "hpc-ops-mcp", Version: version}, nil)
	server.AddReceivingMiddleware(telemetry.Middleware(nil))
	tools.Register(server, reg)

	runErr := server.Run(ctx, &mcp.StdioTransport{})

	flushCtx, cancel := context.WithTimeout(context.Background(), flushTimeout)
	defer cancel()
	if err := shutdown(flushCtx); err != nil {
		log.Printf("flush traces: %v", err)
	}
	if runErr != nil && ctx.Err() == nil {
		log.Fatal(runErr)
	}
}

// singleCluster returns a registry with the one cluster the single-cluster
// flags describe. A fake cluster is named after its scenario, such as
// scenario-default; a kube cluster after -cluster-name or the kubeconfig
// context.
func singleCluster(source, scenario, kubeconfig string, opts kube.Options) (*clusters.Registry, error) {
	switch source {
	case "fake":
		b, err := fakeBackend(scenario)
		if err != nil {
			return nil, err
		}
		info := clusters.Info{Name: "scenario-" + scenario, Source: source, Simulated: true}
		return clusters.NewRegistry(clusters.Cluster{Info: info, Backend: b})
	case "kube":
		b, err := kube.NewFromKubeconfig(kubeconfig, "", opts)
		if err != nil {
			return nil, err
		}
		name := b.ClusterName()
		if name == "" {
			name = "in-cluster"
		}
		reg, err := clusters.NewRegistry(clusters.Cluster{Info: clusters.Info{Name: name, Source: source}, Backend: b})
		if err != nil {
			return nil, fmt.Errorf("%w; set -cluster-name to a valid name", err)
		}
		return reg, nil
	default:
		return nil, fmt.Errorf("unknown -backend %q: want fake or kube", source)
	}
}

// registryFromFile builds a backend for every cluster in a clusters file, or
// only for the clusters in allow (comma-separated) when it is not empty, so a
// scoped server never loads credentials for a cluster outside its scope.
func registryFromFile(path, allow string) (*clusters.Registry, error) {
	entries, err := clusters.Load(path)
	if err != nil {
		return nil, err
	}
	if allow != "" {
		if entries, err = clusters.Select(entries, strings.Split(allow, ",")); err != nil {
			return nil, fmt.Errorf("-allow-clusters: %w", err)
		}
	}
	cs := make([]clusters.Cluster, 0, len(entries))
	for _, e := range entries {
		var b backend.Backend
		if e.Backend == "fake" {
			b, err = fakeBackend(e.Scenario)
		} else {
			b, err = kubeBackend(e)
		}
		if err != nil {
			return nil, fmt.Errorf("cluster %q: %w", e.Name, err)
		}
		cs = append(cs, clusters.Cluster{Info: e.Info(), Backend: b})
	}
	return clusters.NewRegistry(cs...)
}

func kubeBackend(e clusters.Entry) (backend.Backend, error) {
	opts := kube.Options{ClusterName: e.Name, PoolLabel: e.PoolLabel}
	if e.Prometheus != nil {
		client, err := prom.New(*e.Prometheus)
		if err != nil {
			return nil, err
		}
		opts.Prometheus = client
		opts.SpotEvictions = e.Prometheus.SpotEvictions
	}
	if e.OpenCost != nil {
		client, err := opencost.New(*e.OpenCost)
		if err != nil {
			return nil, err
		}
		opts.OpenCost = client
	}
	return kube.NewFromKubeconfig(e.Kubeconfig, e.KubeconfigContext, opts)
}

func fakeBackend(scenario string) (backend.Backend, error) {
	data, err := scenarios.Read(scenario)
	if err != nil {
		return nil, err
	}
	return fake.Parse(data)
}
