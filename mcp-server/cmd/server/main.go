// Command server runs the hpc-ops MCP server over stdio.
package main

import (
	"context"
	"flag"
	"log"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend/fake"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/tools"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/scenarios"
)

var version = "dev"

func main() {
	scenario := flag.String("scenario", "default", "name of the embedded scenario served by the fake backend")
	flag.Parse()

	data, err := scenarios.Read(*scenario)
	if err != nil {
		log.Fatal(err)
	}
	b, err := fake.Parse(data)
	if err != nil {
		log.Fatal(err)
	}

	server := mcp.NewServer(&mcp.Implementation{Name: "hpc-ops-mcp", Version: version}, nil)
	tools.Register(server, b)

	if err := server.Run(context.Background(), &mcp.StdioTransport{}); err != nil {
		log.Fatal(err)
	}
}
