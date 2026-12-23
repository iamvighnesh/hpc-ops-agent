import asyncio
import json
from pathlib import Path

import pytest

from hpc_ops.mcp_tools import McpTools, ServerStartError, server_environment

# The one cluster the server serves when started with -backend fake -scenario default.
CLUSTER = {"cluster": "scenario-default"}

EXPECTED_TOOLS = {
    "list_clusters",
    "get_cluster_summary",
    "get_cost_summary",
    "get_gpu_utilization",
    "get_job_queue",
    "get_nodepool_status",
    "get_spot_eviction_risk",
}


@pytest.mark.anyio
async def test_lists_all_tools_with_descriptions(server_binary: Path) -> None:
    async with McpTools(str(server_binary)) as tools:
        specs = await tools.list_tools()

    assert {spec.name for spec in specs} == EXPECTED_TOOLS
    for spec in specs:
        assert spec.description, f"{spec.name} has no description"
        assert spec.input_schema["type"] == "object"


@pytest.mark.anyio
async def test_call_returns_tool_json(server_binary: Path) -> None:
    async with McpTools(str(server_binary)) as tools:
        output = await tools.call("get_job_queue", {**CLUSTER, "clusterQueue": "gpu-training"})

    assert not output.is_error
    queues = json.loads(output.text)["queues"]
    assert [queue["name"] for queue in queues] == ["gpu-training"]
    assert queues[0]["pending"][0]["name"] == "rl-sweep-1"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("name", "arguments", "message"),
    [
        ("get_job_queue", {**CLUSTER, "clusterQueue": "no-such-queue"}, "no-such-queue"),
        (
            "get_cost_summary",
            {**CLUSTER, "namespace": "team-ml"},
            "unexpected additional properties",
        ),
        ("get_job_queue", {}, "missing properties"),
        ("get_job_queue", {"cluster": "no-such-cluster"}, "known clusters: scenario-default"),
        ("no_such_tool", {}, "unknown tool"),
    ],
)
async def test_errors_are_returned_not_raised(
    server_binary: Path, name: str, arguments: dict[str, str], message: str
) -> None:
    async with McpTools(str(server_binary)) as tools:
        output = await tools.call(name, arguments)

    assert output.is_error
    assert message in output.text


def test_server_environment_passes_only_otel_and_kubernetes_variables() -> None:
    passed = {
        "OTEL_EXPORTER_OTLP_ENDPOINT": "http://x:4318",
        "OTEL_SDK_DISABLED": "false",
        "KUBECONFIG": "/home/me/.kube/kind",
        "KUBERNETES_SERVICE_HOST": "10.96.0.1",
        "KUBERNETES_SERVICE_PORT": "443",
    }
    others = {"HOME": "/home/me", "PATH": "/bin", "KUBECONFIG_EXTRA": "x", "ANTHROPIC_API_KEY": "k"}

    assert server_environment({**passed, **others}) == passed


@pytest.mark.anyio
async def test_a_server_that_exits_at_start_raises_server_start_error(
    server_binary: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("KUBECONFIG", str(tmp_path / "missing"))

    with pytest.raises(ServerStartError):
        async with McpTools(str(server_binary), ["-backend", "kube"]):
            pass


@pytest.mark.anyio
async def test_concurrent_calls_share_one_server_session(server_binary: Path) -> None:
    async with McpTools(str(server_binary)) as tools:
        queue, pools = await asyncio.gather(
            tools.call("get_job_queue", CLUSTER),
            tools.call("get_nodepool_status", CLUSTER),
        )

    assert not queue.is_error and not pools.is_error
    assert "queues" in json.loads(queue.text)
    assert "pools" in json.loads(pools.text)


@pytest.mark.anyio
async def test_an_error_inside_the_block_is_raised_unwrapped(server_binary: Path) -> None:
    class ModelDown(Exception):
        pass

    # Without the unwrap, the client's task groups raise an ExceptionGroup, and an
    # `except ModelDown` in the caller would not catch it.
    with pytest.raises(ModelDown):
        async with McpTools(str(server_binary)):
            raise ModelDown
