// Command server runs the hpc-ops MCP server over stdio.
package main

import (
	"context"
	"flag"
	"fmt"
	"log"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend/fake"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend/kube"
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
	source := flag.String("backend", "fake", "data source: fake (an embedded scenario) or kube (the cluster in the kubeconfig)")
	scenario := flag.String("scenario", "default", "name of the embedded scenario served by the fake backend")
	kubeconfig := flag.String("kubeconfig", "", "kubeconfig for the kube backend; empty follows kubectl ($KUBECONFIG, ~/.kube/config, in-cluster)")
	poolLabel := flag.String("pool-label", kube.DefaultPoolLabel, "node label whose value names a node's pool (kube backend)")
	clusterName := flag.String("cluster-name", "", "cluster name reported by the kube backend; empty uses the kubeconfig context name")
	flag.Parse()

	// Stop on SIGINT or SIGTERM as well as on end of input, so queued spans
	// are flushed either way.
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	b, err := newBackend(*source, *scenario, *kubeconfig, kube.Options{ClusterName: *clusterName, PoolLabel: *poolLabel})
	if err != nil {
		log.Fatal(err)
	}

	shutdown, err := telemetry.Setup(ctx, version)
	if err != nil {
		log.Fatal(err)
	}

	server := mcp.NewServer(&mcp.Implementation{Name: "hpc-ops-mcp", Version: version}, nil)
	server.AddReceivingMiddleware(telemetry.Middleware(nil))
	tools.Register(server, b)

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

// newBackend returns the data source the -backend flag names.
func newBackend(source, scenario, kubeconfig string, opts kube.Options) (backend.Backend, error) {
	switch source {
	case "fake":
		data, err := scenarios.Read(scenario)
		if err != nil {
			return nil, err
		}
		return fake.Parse(data)
	case "kube":
		return kube.NewFromKubeconfig(kubeconfig, opts)
	default:
		return nil, fmt.Errorf("unknown -backend %q: want fake or kube", source)
	}
}
