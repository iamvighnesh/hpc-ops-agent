package telemetry

import (
	"context"
	"errors"
	"fmt"
	"strconv"

	"github.com/modelcontextprotocol/go-sdk/jsonrpc"
	"github.com/modelcontextprotocol/go-sdk/mcp"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/codes"
	"go.opentelemetry.io/otel/propagation"
	"go.opentelemetry.io/otel/trace"
)

// Attribute names from the OpenTelemetry semantic conventions for MCP.
// They are defined here because the conventions are still in development.
const (
	MethodName           = "mcp.method.name"
	ProtocolVersion      = "mcp.protocol.version"
	RequestID            = "jsonrpc.request.id"
	ToolName             = "gen_ai.tool.name"
	OperationName        = "gen_ai.operation.name"
	NetworkTransport     = "network.transport"
	ErrorType            = "error.type"
	StatusCode           = "rpc.status_code"
	toolError            = "_OTHER"
	executeToolOperation = "execute_tool"
)

// Middleware returns receiving middleware that wraps each MCP request in a
// SERVER span named "{method} {tool}" or "{method}". The span's parent is
// the W3C trace context the client put in the request's _meta (SEP-414), so
// the server's spans join the agent's trace. A span already in the
// handler's context, if any, is added as a link, as the MCP conventions
// recommend. Pass nil to use the global tracer provider.
func Middleware(tp trace.TracerProvider) mcp.Middleware {
	if tp == nil {
		tp = otel.GetTracerProvider()
	}
	tracer := tp.Tracer("github.com/iamvighnesh/hpc-ops-agent/mcp-server")
	// SEP-414 fixes the _meta keys to W3C Trace Context and Baggage, so the
	// propagator is not configurable.
	propagator := propagation.NewCompositeTextMapPropagator(propagation.TraceContext{}, propagation.Baggage{})
	return func(next mcp.MethodHandler) mcp.MethodHandler {
		return func(ctx context.Context, method string, req mcp.Request) (mcp.Result, error) {
			var meta map[string]any
			if mcp.HasParams(req) {
				meta = req.GetParams().GetMeta()
			}
			ambient := trace.SpanContextFromContext(ctx)
			ctx = propagator.Extract(ctx, metaCarrier(meta))

			attrs := []attribute.KeyValue{
				attribute.String(MethodName, method),
				attribute.String(NetworkTransport, "pipe"),
			}
			name := method
			if p, ok := req.GetParams().(*mcp.CallToolParamsRaw); ok && p != nil {
				name = method + " " + p.Name
				attrs = append(attrs,
					attribute.String(ToolName, p.Name),
					attribute.String(OperationName, executeToolOperation),
				)
			}
			if id := req.GetID(); id.IsValid() {
				attrs = append(attrs, attribute.String(RequestID, fmt.Sprint(id.Raw())))
			}
			if r, ok := req.(interface{ ProtocolVersion() string }); ok {
				if v := r.ProtocolVersion(); v != "" {
					attrs = append(attrs, attribute.String(ProtocolVersion, v))
				}
			}

			opts := []trace.SpanStartOption{
				trace.WithSpanKind(trace.SpanKindServer),
				trace.WithAttributes(attrs...),
			}
			if ambient.IsValid() && !ambient.Equal(trace.SpanContextFromContext(ctx)) {
				opts = append(opts, trace.WithLinks(trace.Link{SpanContext: ambient}))
			}
			ctx, span := tracer.Start(ctx, name, opts...)
			defer span.End()

			result, err := next(ctx, method, req)
			recordOutcome(span, result, err)
			return result, err
		}
	}
}

// callerErrors are the JSON-RPC codes for a request the server could not
// serve. The MCP conventions record them in rpc.status_code but do not count
// them as server errors.
var callerErrors = map[int64]bool{
	jsonrpc.CodeParseError:     true,
	jsonrpc.CodeInvalidRequest: true,
	jsonrpc.CodeMethodNotFound: true,
	jsonrpc.CodeInvalidParams:  true,
	-32002:                     true, // resource not found, before SEP-2164
}

// recordOutcome sets rpc.status_code for a JSON-RPC error, and marks the
// span as failed for a server error, any other Go error, or a tool result
// with isError set.
func recordOutcome(span trace.Span, result mcp.Result, err error) {
	if err != nil {
		var rpcErr *jsonrpc.Error
		if !errors.As(err, &rpcErr) {
			span.SetAttributes(attribute.String(ErrorType, fmt.Sprintf("%T", err)))
			span.SetStatus(codes.Error, err.Error())
			return
		}
		code := strconv.FormatInt(rpcErr.Code, 10)
		span.SetAttributes(attribute.String(StatusCode, code))
		if !callerErrors[rpcErr.Code] {
			span.SetAttributes(attribute.String(ErrorType, code))
			span.SetStatus(codes.Error, rpcErr.Message)
		}
		return
	}
	if r, ok := result.(*mcp.CallToolResult); ok && r != nil && r.IsError {
		span.SetAttributes(attribute.String(ErrorType, toolError))
		span.SetStatus(codes.Error, toolError)
	}
}

// metaCarrier reads W3C trace context keys from a request's _meta.
// _meta values are JSON values, so only strings are used.
type metaCarrier map[string]any

var _ propagation.TextMapCarrier = metaCarrier(nil)

func (c metaCarrier) Get(key string) string {
	s, _ := c[key].(string)
	return s
}

// Set is never called: the server only extracts trace context.
func (c metaCarrier) Set(string, string) {}

func (c metaCarrier) Keys() []string {
	keys := make([]string, 0, len(c))
	for k := range c {
		keys = append(keys, k)
	}
	return keys
}
