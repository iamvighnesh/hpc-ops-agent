package telemetry_test

import (
	"context"
	"testing"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/telemetry"
)

func TestSetupIsANoOpWithoutAnEndpoint(t *testing.T) {
	for _, name := range telemetry.EndpointVariables {
		t.Setenv(name, "")
	}
	if telemetry.Enabled() {
		t.Fatal("Enabled() = true with no endpoint set")
	}
	shutdown, err := telemetry.Setup(context.Background(), "test")
	if err != nil {
		t.Fatalf("Setup: %v", err)
	}
	if err := shutdown(context.Background()); err != nil {
		t.Errorf("shutdown: %v", err)
	}
}

func TestEnabledByEitherEndpointVariable(t *testing.T) {
	for _, name := range telemetry.EndpointVariables {
		t.Run(name, func(t *testing.T) {
			for _, other := range telemetry.EndpointVariables {
				t.Setenv(other, "")
			}
			t.Setenv(name, "http://localhost:4318")
			if !telemetry.Enabled() {
				t.Errorf("Enabled() = false with %s set", name)
			}
		})
	}
}
