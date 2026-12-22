import os
import shutil
import subprocess
from pathlib import Path

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from hpc_ops.auth import OIDC_VARIABLES, RETIRED_PREFIX
from hpc_ops.postgres_store import DATABASE_URL_ENV
from hpc_ops.run_record import USER_KEY_FILE_ENV
from hpc_ops.telemetry import ENDPOINT_VARIABLES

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


@pytest.fixture
def clusters_file(tmp_path: Path) -> Path:
    """A clusters file with two simulated clusters that serve the same scenario."""
    path = tmp_path / "clusters.yaml"
    path.write_text(
        "clusters:\n"
        "  - name: scenario-default\n"
        "    backend: fake\n"
        "    scenario: default\n"
        "  - name: lab-west\n"
        "    backend: fake\n"
        "    scenario: default\n",
        encoding="utf-8",
    )
    return path


@pytest.fixture(autouse=True)
def _no_otlp_export(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ignore OTLP endpoints exported in the developer's shell.

    With one set, cli.main installs an exporting tracer provider, which would
    send test spans to a real collector and block the in-memory provider below.
    """
    for name in ENDPOINT_VARIABLES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _no_sign_in_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Drop sign-in settings a developer's shell may export, retired ones included.

    serve's --auth auto turns sign-in on when they are set, which would make the
    serve tests fetch a real IdP's keys.
    """
    retired = [name for name in os.environ if name.startswith(RETIRED_PREFIX)]
    for name in (*OIDC_VARIABLES, *retired):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _no_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ignore HPC_OPS_DATABASE_URL and HPC_OPS_USER_KEY_FILE in the developer's shell.

    Test runs then stay in tmp files and make their own throwaway keys.

    The PostgreSQL tests use HPC_OPS_TEST_DATABASE_URL instead, a database they may empty.
    """
    monkeypatch.delenv(DATABASE_URL_ENV, raising=False)
    monkeypatch.delenv(USER_KEY_FILE_ENV, raising=False)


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
