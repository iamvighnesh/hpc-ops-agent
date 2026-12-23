import asyncio
import json
from pathlib import Path
from typing import Any

import anyio
import pytest

from hpc_ops.agent import CHART_RULES, SCOPE_RULES, SYSTEM_PROMPT, run_agent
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
from hpc_ops.subagents import ORCHESTRATOR_PROMPT, SUBAGENTS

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


QUEUE_CALL = ToolCall(
    "call_1", "get_job_queue", {"cluster": "scenario-default", "clusterQueue": "gpu-training"}
)
COST_CALL = ToolCall("call_2", "get_cost_summary", {"cluster": "scenario-default"})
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
    assert tools.calls == [("get_job_queue", QUEUE_CALL.arguments)]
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


class BarrierTools:
    """Tools whose calls all wait until every expected call has started.

    Sequential calls would never get past the first one, so the test times out
    unless the agent runs the calls of one turn concurrently. The first call is
    also held back longest, so it finishes last.
    """

    def __init__(self, expected: int) -> None:
        self.expected = expected
        self.started = 0
        self.all_started = asyncio.Event()

    async def list_tools(self) -> list[ToolSpec]:
        return [
            ToolSpec(name, name, {"type": "object"})
            for name in ("get_job_queue", "get_cost_summary")
        ]

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolOutput:
        self.started += 1
        order = self.started
        if self.started == self.expected:
            self.all_started.set()
        await self.all_started.wait()
        if order == 1:
            await asyncio.sleep(0.05)
        return ToolOutput(name)


@pytest.mark.anyio
async def test_runs_the_tool_calls_of_one_turn_concurrently_and_keeps_their_order() -> None:
    model = FakeModel([tool_turn(QUEUE_CALL, COST_CALL), AssistantMessage("done")])
    seen: list[str] = []

    with anyio.fail_after(2):
        result = await run_agent(
            "q",
            model=model,
            tools=BarrierTools(expected=2),
            on_tool_call=lambda call, _: seen.append(f"end {call.name}"),
            on_tool_start=lambda call: seen.append(f"start {call.name}"),
        )

    assert result.outcome == "answered"
    # Starts come in call order before any tool runs; ends come as calls finish, and
    # the held-back first call ends last.
    assert seen == [
        "start get_job_queue",
        "start get_cost_summary",
        "end get_cost_summary",
        "end get_job_queue",
    ]
    # The model sees results in the order it made the calls.
    tool_results = model.requests[1].messages[-1]
    assert isinstance(tool_results, ToolResultsMessage)
    assert [r.call_id for r in tool_results.results] == ["call_1", "call_2"]
    assert [r.output.text for r in tool_results.results] == ["get_job_queue", "get_cost_summary"]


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


def test_chart_rules_example_is_valid_chart_json() -> None:
    # The web UI draws only blocks that pass web/src/chart.ts; the prompt's own
    # example must be one of them.
    example = CHART_RULES[CHART_RULES.index('{"type"') : CHART_RULES.index("}]}") + 3]
    chart = json.loads(" ".join(example.split()))
    assert chart["type"] in ("bar", "stacked", "line")
    assert 1 <= len(chart["series"]) <= 4
    assert all(
        chart["x"] in row and all(isinstance(row[s], int | float) for s in chart["series"])
        for row in chart["rows"]
    )
    assert CHART_RULES in SYSTEM_PROMPT
    assert CHART_RULES in ORCHESTRATOR_PROMPT
    assert "xychart" not in SYSTEM_PROMPT + ORCHESTRATOR_PROMPT


def test_scope_rules_lead_the_operator_facing_prompts() -> None:
    # The single agent and the orchestrator talk to the operator, so both decline
    # off-topic questions; the specialists only see the orchestrator's questions.
    for prompt in (SYSTEM_PROMPT, ORCHESTRATOR_PROMPT):
        assert prompt.count(SCOPE_RULES) == 1
        assert prompt.index(SCOPE_RULES) < prompt.index("Base every claim")
    for agent in SUBAGENTS:
        assert SCOPE_RULES not in agent.system
