import os
import shutil
import subprocess
from pathlib import Path

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

MCP_SERVER_DIR = Path(__file__).resolve().parents[2] / "mcp-server"


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session")
def server_binary(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build the Go MCP server once per test session."""
    go = shutil.which("go")
    if go is None:
        if os.environ.get("CI"):
            pytest.fail("Go must be installed in CI to build the MCP server")
        pytest.skip("Go is not installed; cannot build the MCP server")
    binary = tmp_path_factory.mktemp("bin") / "hpc-ops-mcp"
    subprocess.run(
        [go, "build", "-o", str(binary), "./cmd/server"],
        cwd=MCP_SERVER_DIR,
        check=True,
    )
    return binary


@pytest.fixture(scope="session")
def _span_exporter() -> InMemorySpanExporter:
    """Install an in-memory tracer provider once: the global provider can be set only once."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    return exporter


@pytest.fixture
def spans(_span_exporter: InMemorySpanExporter) -> InMemorySpanExporter:
    """The spans finished during one test."""
    _span_exporter.clear()
    return _span_exporter
