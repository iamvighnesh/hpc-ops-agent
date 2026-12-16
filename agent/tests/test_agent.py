import json
from pathlib import Path
from typing import Any

import pytest

from hpc_ops.agent import SYSTEM_PROMPT, run_agent
from hpc_ops.mcp_tools import McpTools, ToolOutput, ToolSpec
from hpc_ops.messages import (
    AssistantMessage,
    StopReason,
    ToolCall,
    ToolResult,
    ToolResultsMessage,
    Usage,
    UserMessage,
)
from hpc_ops.model import FakeModel

QUEUE_TOOL = ToolSpec("get_job_queue", "Queue.", {"type": "object"})
COST_TOOL = ToolSpec("get_cost_summary", "Cost.", {"type": "object"})


class FakeTools:
    """Returns canned output per tool name and records every call."""

    def __init__(self, outputs: dict[str, ToolOutput]) -> None:
        self.outputs = outputs
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def list_tools(self) -> list[ToolSpec]:
        return [QUEUE_TOOL, COST_TOOL]

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolOutput:
        self.calls.append((name, arguments))
        return self.outputs[name]


def tool_turn(*calls: ToolCall, stop: StopReason = "tool_use") -> AssistantMessage:
    return AssistantMessage(text="", tool_calls=calls, stop=stop)


QUEUE_CALL = ToolCall("call_1", "get_job_queue", {"clusterQueue": "gpu-training"})
COST_CALL = ToolCall("call_2", "get_cost_summary", {})
QUEUE_OUTPUT = ToolOutput('{"queues": []}')
COST_OUTPUT = ToolOutput('{"totals": {}}')


@pytest.mark.anyio
async def test_runs_tools_then_returns_the_answer() -> None:
    model = FakeModel([tool_turn(QUEUE_CALL), AssistantMessage("rl-sweep-1 waits on quota.")])
    tools = FakeTools({"get_job_queue": QUEUE_OUTPUT})
    observed: list[tuple[ToolCall, ToolOutput]] = []

    result = await run_agent(
        "Why is rl-sweep-1 pending?",
        model=model,
        tools=tools,
        on_tool_call=lambda call, output: observed.append((call, output)),
    )

    assert result.outcome == "answered"
    assert result.answer == "rl-sweep-1 waits on quota."
    assert result.turns == 2
    assert tools.calls == [("get_job_queue", {"clusterQueue": "gpu-training"})]
    assert observed == [(QUEUE_CALL, QUEUE_OUTPUT)]
    second = model.requests[1]
    assert second.system == SYSTEM_PROMPT
    assert second.tools == (QUEUE_TOOL, COST_TOOL)
    assert second.messages[-1] == ToolResultsMessage((ToolResult("call_1", QUEUE_OUTPUT),))


@pytest.mark.anyio
async def test_returns_all_results_of_one_turn_in_one_message_in_order() -> None:
    model = FakeModel([tool_turn(QUEUE_CALL, COST_CALL), AssistantMessage("done")])
    tools = FakeTools({"get_job_queue": QUEUE_OUTPUT, "get_cost_summary": COST_OUTPUT})

    result = await run_agent("q", model=model, tools=tools)

    assert result.messages[2] == ToolResultsMessage(
        (ToolResult("call_1", QUEUE_OUTPUT), ToolResult("call_2", COST_OUTPUT))
    )
    assert [type(message) for message in result.messages] == [
        UserMessage,
        AssistantMessage,
        ToolResultsMessage,
        AssistantMessage,
    ]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("stop", "outcome"),
    [("refusal", "refused"), ("max_tokens", "max_tokens"), ("other", "other")],
)
async def test_never_runs_tools_from_an_unfinished_turn(stop: StopReason, outcome: str) -> None:
    model = FakeModel([tool_turn(QUEUE_CALL, stop=stop)])
    tools = FakeTools({"get_job_queue": QUEUE_OUTPUT})

    result = await run_agent("q", model=model, tools=tools)

    assert result.outcome == outcome
    assert result.turns == 1
    assert tools.calls == []


@pytest.mark.anyio
async def test_stops_at_the_turn_limit() -> None:
    model = FakeModel([tool_turn(QUEUE_CALL) for _ in range(3)])
    tools = FakeTools({"get_job_queue": QUEUE_OUTPUT})

    result = await run_agent("q", model=model, tools=tools, max_turns=3)

    assert result.outcome == "turn_limit"
    assert result.turns == 3
    assert len(tools.calls) == 3


@pytest.mark.anyio
async def test_sums_token_usage_across_model_calls() -> None:
    first = AssistantMessage("", (QUEUE_CALL,), "tool_use", Usage(100, 20, 50, 0))
    model = FakeModel([first, AssistantMessage("done", usage=Usage(200, 40, 0, 10))])
    tools = FakeTools({"get_job_queue": QUEUE_OUTPUT})

    result = await run_agent("q", model=model, tools=tools)

    assert result.usage == Usage(300, 60, 50, 10)


@pytest.mark.anyio
async def test_feeds_real_server_output_back_to_the_model(server_binary: Path) -> None:
    model = FakeModel([tool_turn(QUEUE_CALL), AssistantMessage("done")])

    async with McpTools(str(server_binary)) as tools:
        result = await run_agent("Why is rl-sweep-1 pending?", model=model, tools=tools)

    assert result.outcome == "answered"
    assert {spec.name for spec in model.requests[0].tools} >= {"get_job_queue"}
    tool_results = model.requests[1].messages[-1]
    assert isinstance(tool_results, ToolResultsMessage)
    output = tool_results.results[0].output
    assert not output.is_error
    assert json.loads(output.text)["queues"][0]["pending"][0]["name"] == "rl-sweep-1"
