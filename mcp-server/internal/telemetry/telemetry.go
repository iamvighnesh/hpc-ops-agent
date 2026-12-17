// Package telemetry traces MCP requests with OpenTelemetry.
//
// Tracing is off unless an OTLP endpoint is set in the standard
// OTEL_EXPORTER_OTLP_ENDPOINT or OTEL_EXPORTER_OTLP_TRACES_ENDPOINT
// variable. Spans go to that endpoint over OTLP/HTTP, which the exporter
// configures from the standard OTEL_EXPORTER_OTLP_* variables itself.
package telemetry

import (
	"context"
	"os"

	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/exporters/otlp/otlptrace/otlptracehttp"
	"go.opentelemetry.io/otel/sdk/resource"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
)

// ServiceName is the service.name resource attribute of the server's spans.
const ServiceName = "hpc-ops-mcp"

// EndpointVariables turn tracing on when either is set.
var EndpointVariables = []string{"OTEL_EXPORTER_OTLP_ENDPOINT", "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"}

// Enabled reports whether an OTLP endpoint is set in the environment.
func Enabled() bool {
	for _, name := range EndpointVariables {
		if os.Getenv(name) != "" {
			return true
		}
	}
	return false
}

// Setup installs a global tracer provider that exports to the OTLP
// endpoint. The returned shutdown function flushes spans that are still
// queued; call it before the process exits. Setup does nothing when
// tracing is off.
func Setup(ctx context.Context, version string) (shutdown func(context.Context) error, err error) {
	if !Enabled() {
		return func(context.Context) error { return nil }, nil
	}
	exporter, err := otlptracehttp.New(ctx)
	if err != nil {
		return nil, err
	}
	res := resource.NewSchemaless(
		attribute.String("service.name", ServiceName),
		attribute.String("service.version", version),
	)
	provider := sdktrace.NewTracerProvider(
		sdktrace.WithBatcher(exporter),
		sdktrace.WithResource(res),
	)
	otel.SetTracerProvider(provider)
	return provider.Shutdown, nil
}
