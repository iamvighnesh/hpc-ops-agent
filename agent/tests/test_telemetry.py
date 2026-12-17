from typing import Any

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind, StatusCode

from hpc_ops.agent import run_agent
from hpc_ops.mcp_tools import ToolOutput, ToolSpec
from hpc_ops.messages import AssistantMessage, ToolCall, Usage
from hpc_ops.model import FakeModel
from hpc_ops.telemetry import build_tracer_provider

TOOL = ToolSpec("get_job_queue", "Queue.", {"type": "object"})
CALL = ToolCall("call_1", "get_job_queue", {})


class OneTool:
    def __init__(self, output: ToolOutput) -> None:
        self.output = output

    async def list_tools(self) -> list[ToolSpec]:
        return [TOOL]

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolOutput:
        return self.output


def replies() -> list[AssistantMessage]:
    return [
        AssistantMessage(
            text="",
            tool_calls=(CALL,),
            stop="tool_use",
            usage=Usage(input_tokens=100, output_tokens=20, cache_read_input_tokens=50),
            model="fake-served",
        ),
        AssistantMessage("Done.", usage=Usage(input_tokens=200, output_tokens=40)),
    ]


@pytest.mark.anyio
async def test_run_is_one_trace_with_chat_and_tool_spans(spans: InMemorySpanExporter) -> None:
    await run_agent(
        "q", model=FakeModel(replies()), tools=OneTool(ToolOutput("{}")), run_id="run-1"
    )

    finished = spans.get_finished_spans()
    assert [span.name for span in finished] == [
        "chat fake",
        "execute_tool get_job_queue",
        "chat fake",
        "invoke_agent hpc-ops",
    ]
    agent = finished[-1]
    assert {span.context.trace_id for span in finished} == {agent.context.trace_id}
    assert all(span.parent is not None for span in finished[:-1])
    assert agent.attributes is not None
    assert agent.attributes["gen_ai.conversation.id"] == "run-1"
    assert agent.attributes["gen_ai.provider.name"] == "fake"
    assert agent.attributes["hpc_ops.outcome"] == "answered"
    assert agent.attributes["hpc_ops.turns"] == 2
    assert agent.attributes["gen_ai.usage.input_tokens"] == 300

    chat = finished[0]
    assert chat.kind is SpanKind.CLIENT
    assert chat.attributes is not None
    assert chat.attributes["gen_ai.response.model"] == "fake-served"
    assert chat.attributes["gen_ai.response.finish_reasons"] == ("tool_use",)
    assert chat.attributes["gen_ai.usage.cache_read.input_tokens"] == 50

    tool = finished[1]
    assert tool.attributes is not None
    assert tool.attributes["gen_ai.tool.call.id"] == "call_1"
    assert tool.status.status_code is StatusCode.UNSET


@pytest.mark.anyio
async def test_tool_error_marks_the_tool_span(spans: InMemorySpanExporter) -> None:
    await run_agent("q", model=FakeModel(replies()), tools=OneTool(ToolOutput("bad", True)))

    tool = next(s for s in spans.get_finished_spans() if s.name.startswith("execute_tool"))
    assert tool.status.status_code is StatusCode.ERROR
    assert tool.attributes is not None
    assert tool.attributes["error.type"] == "tool_error"


@pytest.mark.anyio
async def test_spans_carry_no_prompt_or_answer_text(spans: InMemorySpanExporter) -> None:
    await run_agent("secret question", model=FakeModel(replies()), tools=OneTool(ToolOutput("{}")))

    for span in spans.get_finished_spans():
        values = [str(v) for v in (span.attributes or {}).values()]
        assert not any("secret question" in v or "Done." in v for v in values)


def test_no_provider_without_an_endpoint() -> None:
    assert build_tracer_provider({}) is None


def test_provider_when_an_endpoint_is_set() -> None:
    provider = build_tracer_provider({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://localhost:4318"})

    assert provider is not None
    assert provider.resource.attributes["service.name"] == "hpc-ops"
    provider.shutdown()
