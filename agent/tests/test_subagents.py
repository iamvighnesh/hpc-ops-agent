import asyncio
from typing import Any

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from hpc_ops.agent import GPU_TERMS_RULES, PLACEMENT_RULES, SYSTEM_PROMPT, TIME_WINDOW_RULES
from hpc_ops.mcp_tools import ToolOutput, ToolSpec
from hpc_ops.messages import AssistantMessage, ToolCall, ToolResultsMessage, Usage
from hpc_ops.model import FakeModel
from hpc_ops.subagents import (
    CLUSTER_HEALTH,
    MULTI_AGENT_PROMPTS,
    ORCHESTRATOR_PROMPT,
    SUBAGENTS,
    WORKLOAD_AND_COST,
    Delegates,
    ToolSubset,
    run_multi_agent,
)

ALL_TOOLS = (
    "list_clusters",
    "get_cluster_summary",
    "get_nodepool_status",
    "get_spot_eviction_risk",
    "get_job_queue",
    "get_gpu_utilization",
    "get_cost_summary",
)


class AllTools:
    """Every MCP tool name, each returning its own name as JSON; records calls."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def list_tools(self) -> list[ToolSpec]:
        return [ToolSpec(name, name, {"type": "object"}) for name in ALL_TOOLS]

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolOutput:
        self.calls.append(name)
        return ToolOutput(f'{{"tool": "{name}"}}')


def tool_turn(*calls: ToolCall) -> AssistantMessage:
    return AssistantMessage(text="", tool_calls=calls, stop="tool_use", usage=Usage(10, 1))


def test_each_cluster_tool_belongs_to_exactly_one_subagent() -> None:
    # list_clusters is the exception: both specialists need the cluster names.
    owned = [name for agent in SUBAGENTS for name in agent.tools if name != "list_clusters"]
    assert sorted(owned) == sorted(name for name in ALL_TOOLS if name != "list_clusters")
    assert all("list_clusters" in agent.tools for agent in SUBAGENTS)
    assert "get_gpu_utilization" in WORKLOAD_AND_COST.tools


def test_multi_agent_prompts_cover_every_prompt_and_differ_from_single() -> None:
    assert ORCHESTRATOR_PROMPT in MULTI_AGENT_PROMPTS
    assert all(agent.system in MULTI_AGENT_PROMPTS for agent in SUBAGENTS)
    assert SYSTEM_PROMPT not in MULTI_AGENT_PROMPTS


@pytest.mark.anyio
async def test_tool_subset_lists_and_allows_only_its_tools() -> None:
    tools = AllTools()
    subset = ToolSubset(tools, CLUSTER_HEALTH.tools)

    assert {spec.name for spec in await subset.list_tools()} == CLUSTER_HEALTH.tools
    refused = await subset.call("get_job_queue", {})
    assert refused.is_error
    assert tools.calls == []


@pytest.mark.anyio
async def test_delegates_reject_a_missing_question() -> None:
    delegates = Delegates(FakeModel([]), AllTools())

    output = await delegates.call("ask_cluster_health", {"question": "  "})

    assert output.is_error
    assert delegates.runs == []


@pytest.mark.anyio
async def test_orchestrator_delegates_and_answers_from_the_report(
    spans: InMemorySpanExporter,
) -> None:
    ask = ToolCall("o1", "ask_workload_and_cost", {"question": "Why is rl-sweep-1 pending?"})
    queue = ToolCall("s1", "get_job_queue", {})
    # One scripted model serves all three agents, in the order they call it.
    model = FakeModel(
        [
            tool_turn(ask),  # orchestrator asks the specialist
            tool_turn(queue),  # specialist calls its tool
            AssistantMessage("Quota: 8 free, needs 16.", usage=Usage(20, 4)),  # report
            AssistantMessage("rl-sweep-1 waits for quota.", usage=Usage(30, 6)),  # answer
        ]
    )
    tools = AllTools()
    seen: list[tuple[str, str]] = []

    multi = await run_multi_agent(
        "Why is rl-sweep-1 still pending?",
        model=model,
        tools=tools,
        on_tool_call=lambda agent, call, output: seen.append((agent, call.name)),
        run_id="run-1",
    )

    assert multi.result.outcome == "answered"
    assert multi.result.answer == "rl-sweep-1 waits for quota."
    assert tools.calls == ["get_job_queue"]
    assert seen == [("workload-and-cost", "get_job_queue"), ("orchestrator", ask.name)]
    [run] = multi.subagents
    assert run.name == "workload-and-cost"
    assert run.question == "Why is rl-sweep-1 pending?"
    assert run.result.answer == "Quota: 8 free, needs 16."
    assert multi.usage.input_tokens == 70

    orchestrator_call, specialist_call, _, last = model.requests
    assert orchestrator_call.system == ORCHESTRATOR_PROMPT
    assert {t.name for t in orchestrator_call.tools} == {a.tool_name for a in SUBAGENTS}
    assert specialist_call.system == WORKLOAD_AND_COST.system
    assert {t.name for t in specialist_call.tools} == WORKLOAD_AND_COST.tools
    report = last.messages[-1]
    assert isinstance(report, ToolResultsMessage)
    assert report.results[0].output.text == "Quota: 8 free, needs 16."

    names = [span.name for span in spans.get_finished_spans()]
    assert names[-1] == "invoke_agent orchestrator"
    assert "invoke_agent workload-and-cost" in names
    by_name = {span.name: span for span in spans.get_finished_spans()}
    sub = by_name["invoke_agent workload-and-cost"]
    parent = by_name["execute_tool ask_workload_and_cost"]
    assert sub.parent is not None and parent.context is not None
    assert sub.parent.span_id == parent.context.span_id
    assert sub.attributes is not None
    assert sub.attributes["gen_ai.conversation.id"] == "run-1"


class SystemRoutedModel:
    """Answers each sub-agent at once from its system prompt; the first sub-agent
    to ask is held back so it finishes after the second."""

    model = "fake"
    provider = "fake"

    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, *, system: str, messages: Any, tools: Any) -> AssistantMessage:
        self.calls += 1
        if self.calls == 1:
            await asyncio.sleep(0.05)
        name = next(a.name for a in SUBAGENTS if a.system == system)
        return AssistantMessage(f"report from {name}", usage=Usage(1, 1))


@pytest.mark.anyio
async def test_delegates_keep_runs_in_call_order_when_they_finish_out_of_order() -> None:
    delegates = Delegates(model=SystemRoutedModel(), tools=AllTools())

    reports = await asyncio.gather(
        delegates.call(CLUSTER_HEALTH.tool_name, {"question": "nodes?"}),
        delegates.call(WORKLOAD_AND_COST.tool_name, {"question": "queue?"}),
    )

    assert [r.text for r in reports] == [
        f"report from {CLUSTER_HEALTH.name}",
        f"report from {WORKLOAD_AND_COST.name}",
    ]
    assert [run.name for run in delegates.runs] == [CLUSTER_HEALTH.name, WORKLOAD_AND_COST.name]


@pytest.mark.anyio
async def test_a_subagent_that_stops_is_reported_as_a_tool_error() -> None:
    ask = ToolCall("o1", "ask_cluster_health", {"question": "Pool health?"})
    model = FakeModel(
        [
            tool_turn(ask),
            AssistantMessage("", stop="refusal"),  # the specialist refuses
            AssistantMessage("The cluster-health check failed."),
        ]
    )

    multi = await run_multi_agent("q", model=model, tools=AllTools())

    [run] = multi.subagents
    assert run.result.outcome == "refused"
    last = model.requests[-1].messages[-1]
    assert isinstance(last, ToolResultsMessage)
    assert last.results[0].output.is_error


def test_prompts_that_see_cost_and_utilisation_carry_the_time_window_rules() -> None:
    assert TIME_WINDOW_RULES in SYSTEM_PROMPT
    assert TIME_WINDOW_RULES in ORCHESTRATOR_PROMPT
    assert TIME_WINDOW_RULES in WORKLOAD_AND_COST.system
    assert "(since)" in CLUSTER_HEALTH.system


def test_prompts_that_discuss_pending_workloads_carry_the_placement_rules() -> None:
    assert PLACEMENT_RULES in SYSTEM_PROMPT
    assert PLACEMENT_RULES in ORCHESTRATOR_PROMPT
    assert PLACEMENT_RULES in WORKLOAD_AND_COST.system


def test_every_prompt_carries_the_gpu_terms_rules() -> None:
    for prompt in (SYSTEM_PROMPT, ORCHESTRATOR_PROMPT, *(agent.system for agent in SUBAGENTS)):
        assert prompt.count(GPU_TERMS_RULES) == 1
