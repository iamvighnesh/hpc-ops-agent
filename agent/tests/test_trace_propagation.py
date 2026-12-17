"""End to end: the Go server's span joins the agent's trace."""

import gzip
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from opentelemetry import trace
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from hpc_ops.mcp_tools import McpTools, otel_environment


class _Collector(HTTPServer):
    """An OTLP/HTTP endpoint that keeps every trace export it receives."""

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _ExportHandler)
        self.exports: list[ExportTraceServiceRequest] = []


class _ExportHandler(BaseHTTPRequestHandler):
    server: _Collector

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        export = ExportTraceServiceRequest()
        export.ParseFromString(body)
        self.server.exports.append(export)
        self.send_response(200)
        self.send_header("Content-Type", "application/x-protobuf")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture
def collector(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Collector]:
    server = _Collector()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", f"http://{host!s}:{port}")
    yield server
    server.shutdown()
    server.server_close()


def test_otel_environment_keeps_only_otel_variables() -> None:
    otel = {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://x:4318", "OTEL_SDK_DISABLED": "false"}

    assert otel_environment({**otel, "HOME": "/home/me", "PATH": "/bin"}) == otel


@pytest.mark.anyio
async def test_server_span_is_a_child_of_the_mcp_client_span(
    server_binary: Path, collector: _Collector, spans: InMemorySpanExporter
) -> None:
    tracer = trace.get_tracer("test")
    with tracer.start_as_current_span("execute_tool get_job_queue"):
        async with McpTools(str(server_binary)) as tools:
            output = await tools.call("get_job_queue", {})
    assert not output.is_error

    # The mcp client SDK starts this span and injects its context into _meta.
    client_name = "MCP send tools/call get_job_queue"
    client = next(s for s in spans.get_finished_spans() if s.name == client_name)
    server_spans = [
        (resource_spans.resource, span)
        for export in collector.exports
        for resource_spans in export.resource_spans
        for scope_spans in resource_spans.scope_spans
        for span in scope_spans.spans
        if span.name == "tools/call get_job_queue"
    ]
    assert len(server_spans) == 1
    resource, server = server_spans[0]

    assert client.context is not None
    assert server.trace_id == client.context.trace_id.to_bytes(16, "big")
    assert server.parent_span_id == client.context.span_id.to_bytes(8, "big")
    service = {a.key: a.value.string_value for a in resource.attributes}
    assert service["service.name"] == "hpc-ops-mcp"
