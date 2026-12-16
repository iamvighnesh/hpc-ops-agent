package tools_test

import (
	"context"
	"encoding/json"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

// TestToolMetadata guards what the model reads: every tool needs a
// description, the read-only hint, and a description on every parameter.
// A mistyped struct tag (for example jsonSchema) drops the parameter
// description silently, and only a test like this notices.
func TestToolMetadata(t *testing.T) {
	session := connect(t, defaultBackend(t))
	res, err := session.ListTools(context.Background(), nil)
	if err != nil {
		t.Fatalf("ListTools: %v", err)
	}
	if len(res.Tools) == 0 {
		t.Fatal("no tools registered")
	}
	for _, tool := range res.Tools {
		t.Run(tool.Name, func(t *testing.T) {
			if tool.Description == "" {
				t.Error("tool has no description")
			}
			if tool.Annotations == nil || !tool.Annotations.ReadOnlyHint {
				t.Error("tool is not marked read-only")
			}
			var schema struct {
				Properties map[string]struct {
					Description string `json:"description"`
				} `json:"properties"`
			}
			raw, err := json.Marshal(tool.InputSchema)
			if err != nil {
				t.Fatalf("marshal input schema: %v", err)
			}
			if err := json.Unmarshal(raw, &schema); err != nil {
				t.Fatalf("unmarshal input schema: %v", err)
			}
			for name, p := range schema.Properties {
				if p.Description == "" {
					t.Errorf("parameter %q has no description", name)
				}
			}
		})
	}
}

// TestToolsCallableWithoutArguments checks that every parameter is optional.
// A missing omitempty makes a parameter required, and the SDK then rejects
// a call without it before the handler runs.
func TestToolsCallableWithoutArguments(t *testing.T) {
	session := connect(t, defaultBackend(t))
	res, err := session.ListTools(context.Background(), nil)
	if err != nil {
		t.Fatalf("ListTools: %v", err)
	}
	for _, tool := range res.Tools {
		t.Run(tool.Name, func(t *testing.T) {
			got, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: tool.Name})
			if err != nil {
				t.Fatalf("CallTool: %v", err)
			}
			if got.IsError {
				t.Error("IsError = true, want false; is a parameter missing omitempty?")
			}
		})
	}
}
