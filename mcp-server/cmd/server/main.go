// Command server runs the hpc-ops MCP server over stdio.
package main

import (
	"context"
	"flag"
	"log"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend/fake"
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
	scenario := flag.String("scenario", "default", "name of the embedded scenario served by the fake backend")
	flag.Parse()

	// Stop on SIGINT or SIGTERM as well as on end of input, so queued spans
	// are flushed either way.
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	data, err := scenarios.Read(*scenario)
	if err != nil {
		log.Fatal(err)
	}
	b, err := fake.Parse(data)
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
