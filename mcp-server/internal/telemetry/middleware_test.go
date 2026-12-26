package telemetry_test

import (
	"context"
	"errors"
	"slices"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/jsonrpc"
	"github.com/modelcontextprotocol/go-sdk/mcp"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/codes"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
	"go.opentelemetry.io/otel/sdk/trace/tracetest"
	"go.opentelemetry.io/otel/trace"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/telemetry"
)

const (
	traceID     = "0af7651916cd43dd8448eb211c80319c"
	parentID    = "00f067aa0ba902b7"
	traceparent = "00-" + traceID + "-" + parentID + "-01"
)

type echoInput struct {
	Fail bool `json:"fail,omitempty" jsonschema:"return a tool error"`
}

type echoOutput struct {
	OK bool `json:"ok"`
}

// connect serves one test tool through the tracing middleware and returns
// a client session and the recorder that collects the server's spans.
func connect(t *testing.T) (*mcp.ClientSession, *tracetest.SpanRecorder) {
	t.Helper()
	ctx := context.Background()
	recorder := tracetest.NewSpanRecorder()
	tp := sdktrace.NewTracerProvider(sdktrace.WithSpanProcessor(recorder))

	server := mcp.NewServer(&mcp.Implementation{Name: "test", Version: "test"}, nil)
	server.AddReceivingMiddleware(telemetry.Middleware(tp))
	mcp.AddTool(server, &mcp.Tool{Name: "echo", Description: "test tool"},
		func(_ context.Context, _ *mcp.CallToolRequest, in echoInput) (*mcp.CallToolResult, echoOutput, error) {
			if in.Fail {
				return &mcp.CallToolResult{
					IsError: true,
					Content: []mcp.Content{&mcp.TextContent{Text: "failed"}},
				}, echoOutput{}, nil
			}
			return nil, echoOutput{OK: true}, nil
		})

	serverT, clientT := mcp.NewInMemoryTransports()
	if _, err := server.Connect(ctx, serverT, nil); err != nil {
		t.Fatalf("server connect: %v", err)
	}
	client := mcp.NewClient(&mcp.Implementation{Name: "test-client", Version: "test"}, nil)
	session, err := client.Connect(ctx, clientT, nil)
	if err != nil {
		t.Fatalf("client connect: %v", err)
	}
	t.Cleanup(func() { session.Close() })
	return session, recorder
}

// toolSpan returns the one span recorded for a tools/call request.
func toolSpan(t *testing.T, recorder *tracetest.SpanRecorder) sdktrace.ReadOnlySpan {
	t.Helper()
	var found []sdktrace.ReadOnlySpan
	for _, s := range recorder.Ended() {
		if s.Name() == "tools/call echo" {
			found = append(found, s)
		}
	}
	if len(found) != 1 {
		t.Fatalf("got %d tools/call echo spans, want 1", len(found))
	}
	return found[0]
}

func attrs(s sdktrace.ReadOnlySpan) map[attribute.Key]string {
	m := make(map[attribute.Key]string)
	for _, kv := range s.Attributes() {
		m[kv.Key] = kv.Value.Emit()
	}
	return m
}

func TestToolCallSpanJoinsTheCallersTrace(t *testing.T) {
	session, recorder := connect(t)
	_, err := session.CallTool(context.Background(), &mcp.CallToolParams{
		Meta: mcp.Meta{"traceparent": traceparent},
		Name: "echo",
	})
	if err != nil {
		t.Fatalf("CallTool: %v", err)
	}

	span := toolSpan(t, recorder)
	if span.SpanKind() != trace.SpanKindServer {
		t.Errorf("kind = %v, want server", span.SpanKind())
	}
	if got := span.SpanContext().TraceID().String(); got != traceID {
		t.Errorf("trace id = %s, want %s from traceparent", got, traceID)
	}
	if got := span.Parent().SpanID().String(); got != parentID || !span.Parent().IsRemote() {
		t.Errorf("parent = %s (remote %v), want remote %s", got, span.Parent().IsRemote(), parentID)
	}
	want := map[attribute.Key]string{
		telemetry.MethodName:       "tools/call",
		telemetry.ToolName:         "echo",
		telemetry.OperationName:    "execute_tool",
		telemetry.NetworkTransport: "pipe",
	}
	got := attrs(span)
	for k, v := range want {
		if got[k] != v {
			t.Errorf("%s = %q, want %q", k, got[k], v)
		}
	}
	if got[telemetry.RequestID] == "" || got[telemetry.ProtocolVersion] == "" {
		t.Errorf("request id %q and protocol version %q should both be set", got[telemetry.RequestID], got[telemetry.ProtocolVersion])
	}
	if span.Status().Code == codes.Error {
		t.Errorf("status = %v, want unset", span.Status())
	}
}

func TestToolCallWithoutTraceparentStartsANewTrace(t *testing.T) {
	session, recorder := connect(t)
	if _, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "echo"}); err != nil {
		t.Fatalf("CallTool: %v", err)
	}
	span := toolSpan(t, recorder)
	if span.Parent().IsValid() {
		t.Errorf("parent = %v, want none", span.Parent())
	}
	if !span.SpanContext().IsValid() {
		t.Error("span context is not valid")
	}
}

func TestToolErrorMarksTheSpan(t *testing.T) {
	session, recorder := connect(t)
	res, err := session.CallTool(context.Background(), &mcp.CallToolParams{
		Name:      "echo",
		Arguments: map[string]any{"fail": true},
	})
	if err != nil {
		t.Fatalf("CallTool: %v", err)
	}
	if !res.IsError {
		t.Fatal("IsError = false, want true")
	}
	span := toolSpan(t, recorder)
	if got := attrs(span)[telemetry.ErrorType]; got != "_OTHER" {
		t.Errorf("error.type = %q, want _OTHER", got)
	}
	if span.Status().Code != codes.Error {
		t.Errorf("status = %v, want error", span.Status())
	}
}

// An unknown tool is the caller's mistake (-32602): the MCP conventions
// record the code but do not count it as a server error.
func TestCallerErrorIsRecordedButNotFailed(t *testing.T) {
	session, recorder := connect(t)
	if _, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "missing"}); err == nil {
		t.Fatal("CallTool of an unknown tool succeeded, want an error")
	}
	var span sdktrace.ReadOnlySpan
	for _, s := range recorder.Ended() {
		if s.Name() == "tools/call missing" {
			span = s
		}
	}
	if span == nil {
		t.Fatal("no tools/call missing span")
	}
	got := attrs(span)
	if got[telemetry.StatusCode] != "-32602" {
		t.Errorf("rpc.status_code = %q, want -32602", got[telemetry.StatusCode])
	}
	if _, ok := got[telemetry.ErrorType]; ok {
		t.Errorf("error.type = %q, want unset", got[telemetry.ErrorType])
	}
	if span.Status().Code == codes.Error {
		t.Errorf("status = %v, want unset", span.Status())
	}
}

// serve runs one request through the middleware with a handler that
// returns err, and returns the span it recorded.
func serve(t *testing.T, ctx context.Context, err error) sdktrace.ReadOnlySpan {
	t.Helper()
	recorder := tracetest.NewSpanRecorder()
	tp := sdktrace.NewTracerProvider(sdktrace.WithSpanProcessor(recorder))
	handler := telemetry.Middleware(tp)(func(context.Context, string, mcp.Request) (mcp.Result, error) {
		return nil, err
	})
	req := &mcp.CallToolRequest{Params: &mcp.CallToolParamsRaw{
		Meta: mcp.Meta{"traceparent": traceparent},
		Name: "echo",
	}}
	_, _ = handler(ctx, "tools/call", req)
	ended := recorder.Ended()
	if len(ended) != 1 {
		t.Fatalf("got %d spans, want 1", len(ended))
	}
	return ended[0]
}

func TestServerErrorMarksTheSpan(t *testing.T) {
	span := serve(t, context.Background(), &jsonrpc.Error{Code: jsonrpc.CodeInternalError, Message: "backend unavailable"})
	got := attrs(span)
	if got[telemetry.StatusCode] != "-32603" || got[telemetry.ErrorType] != "-32603" {
		t.Errorf("rpc.status_code %q and error.type %q, want both -32603", got[telemetry.StatusCode], got[telemetry.ErrorType])
	}
	if span.Status().Code != codes.Error || span.Status().Description != "backend unavailable" {
		t.Errorf("status = %v, want error with the JSON-RPC message", span.Status())
	}
}

func TestGoErrorMarksTheSpan(t *testing.T) {
	span := serve(t, context.Background(), errors.New("boom"))
	if got := attrs(span)[telemetry.ErrorType]; got != "*errors.errorString" {
		t.Errorf("error.type = %q, want *errors.errorString", got)
	}
	if _, ok := attrs(span)[telemetry.StatusCode]; ok {
		t.Error("rpc.status_code is set for an error without a JSON-RPC code")
	}
	if span.Status().Code != codes.Error {
		t.Errorf("status = %v, want error", span.Status())
	}
}

func TestAmbientSpanIsLinked(t *testing.T) {
	ambient := trace.NewSpanContext(trace.SpanContextConfig{
		TraceID: trace.TraceID{1},
		SpanID:  trace.SpanID{2},
	})
	ctx := trace.ContextWithSpanContext(context.Background(), ambient)
	span := serve(t, ctx, nil)
	if got := span.Parent().SpanID().String(); got != parentID {
		t.Errorf("parent = %s, want %s from traceparent", got, parentID)
	}
	links := span.Links()
	if len(links) != 1 || !links[0].SpanContext.Equal(ambient) {
		t.Errorf("links = %v, want one to the ambient span", links)
	}
}

func TestNoLinkWithoutAnAmbientSpan(t *testing.T) {
	if links := serve(t, context.Background(), nil).Links(); len(links) != 0 {
		t.Errorf("links = %v, want none", links)
	}
}

func TestEveryRequestIsTraced(t *testing.T) {
	session, recorder := connect(t)
	if _, err := session.ListTools(context.Background(), nil); err != nil {
		t.Fatalf("ListTools: %v", err)
	}
	var names []string
	for _, s := range recorder.Ended() {
		names = append(names, s.Name())
	}
	if !slices.Contains(names, "tools/list") {
		t.Errorf("spans = %v, want one named tools/list", names)
	}
}
