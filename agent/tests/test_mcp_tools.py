import json
from pathlib import Path

import pytest

from hpc_ops.mcp_tools import McpTools

EXPECTED_TOOLS = {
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
        output = await tools.call("get_job_queue", {"clusterQueue": "gpu-training"})

    assert not output.is_error
    queues = json.loads(output.text)["queues"]
    assert [queue["name"] for queue in queues] == ["gpu-training"]
    assert queues[0]["pending"][0]["name"] == "rl-sweep-1"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("name", "arguments", "message"),
    [
        ("get_job_queue", {"clusterQueue": "no-such-queue"}, "no-such-queue"),
        ("get_cost_summary", {"namespace": "team-ml"}, "unexpected additional properties"),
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
