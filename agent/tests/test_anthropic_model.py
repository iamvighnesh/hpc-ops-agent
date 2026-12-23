import json
import os
from pathlib import Path
from typing import Any

import httpx2
import pytest
from anthropic import AnthropicError, AsyncAnthropic, OpenTelemetryOptions
from opentelemetry import trace
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from hpc_ops.anthropic_model import OPEN_TELEMETRY, AnthropicModel
from hpc_ops.mcp_tools import ToolOutput, ToolSpec
from hpc_ops.messages import (
    AssistantMessage,
    ToolResult,
    ToolResultsMessage,
    Usage,
    UserMessage,
)

TOOL = ToolSpec(
    name="get_job_queue",
    description="Return the Kueue job queue.",
    input_schema={"type": "object", "properties": {}},
)


def sse(*events: dict[str, Any]) -> bytes:
    """Encode events the way the Messages streaming API sends them."""
    return "".join(
        f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events
    ).encode()


def stream_body(blocks: list[dict[str, Any]], stop_reason: str) -> bytes:
    """A complete streamed response whose content is the given blocks."""
    events: list[dict[str, Any]] = [
        {
            "type": "message_start",
            "message": {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-opus-5-5",
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {"input_tokens": 10, "output_tokens": 0},
            },
        }
    ]
    for index, block in enumerate(blocks):
        if block["type"] == "tool_use":
            start = {**block, "input": {}}
            delta = {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
        elif block["type"] == "thinking":
            start = {**block, "thinking": "", "signature": ""}
            delta = {"type": "signature_delta", "signature": block["signature"]}
        else:
            start = {**block, "text": ""}
            delta = {"type": "text_delta", "text": block["text"]}
        events += [
            {"type": "content_block_start", "index": index, "content_block": start},
            {"type": "content_block_delta", "index": index, "delta": delta},
            {"type": "content_block_stop", "index": index},
        ]
    events += [
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop_reason, "stop_sequence": None},
            "usage": {"output_tokens": 5},
        },
        {"type": "message_stop"},
    ]
    return sse(*events)


class FakeApi:
    """An httpx transport that records requests and replays scripted stream bodies."""

    def __init__(self, *bodies: bytes) -> None:
        self.bodies = list(bodies)
        self.requests: list[dict[str, Any]] = []
        self.headers: list[httpx2.Headers] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(json.loads(request.content))
        self.headers.append(request.headers)
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=self.bodies.pop(0),
        )

    def model(
        self, open_telemetry: OpenTelemetryOptions | None = None, *, prompt_cache: bool = True
    ) -> AnthropicModel:
        client = AsyncAnthropic(
            api_key="test-key",
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(self.handle)),
            open_telemetry=open_telemetry,
        )
        return AnthropicModel(prompt_cache=prompt_cache, client=client)


THINKING = {"type": "thinking", "thinking": "", "signature": "sig-abc"}
TOOL_USE = {
    "type": "tool_use",
    "id": "toolu_1",
    "name": "get_job_queue",
    "input": {"clusterQueue": "gpu-training"},
}


@pytest.mark.anyio
async def test_sends_recommended_request_settings() -> None:
    api = FakeApi(stream_body([{"type": "text", "text": "Hello"}], "end_turn"))

    reply = await api.model().complete(
        system="You are an operator.", messages=[UserMessage("Hi")], tools=[TOOL]
    )

    sent = api.requests[0]
    assert sent["model"] == "claude-opus-5-5"
    assert sent["thinking"] == {"type": "adaptive"}
    assert sent["output_config"] == {"effort": "high"}
    assert sent["fallbacks"] == "default"
    assert sent["system"] == [
        {
            "type": "text",
            "text": "You are an operator.",
            "cache_control": {"type": "ephemeral"},
        }
    ]
    assert sent["cache_control"] == {"type": "ephemeral"}
    assert sent["messages"] == [{"role": "user", "content": "Hi"}]
    assert sent["tools"] == [
        {
            "name": "get_job_queue",
            "description": "Return the Kueue job queue.",
            "input_schema": {"type": "object", "properties": {}},
        }
    ]
    assert "tool_choice" not in sent
    assert "server-side-fallback-2026-07-01" in api.headers[0]["anthropic-beta"]
    assert reply.text == "Hello"
    assert reply.stop == "end_turn"
    assert reply.tool_calls == ()
    assert reply.usage == Usage(input_tokens=10, output_tokens=5)
    assert reply.model == "claude-opus-5-5"


@pytest.mark.anyio
async def test_prompt_cache_off_sends_no_breakpoints() -> None:
    api = FakeApi(stream_body([{"type": "text", "text": "Hello"}], "end_turn"))
    model = api.model(prompt_cache=False)

    await model.complete(system="You are an operator.", messages=[UserMessage("Hi")], tools=[TOOL])

    sent = api.requests[0]
    assert model.prompt_cache is False
    assert sent["system"] == "You are an operator."
    assert "cache_control" not in sent
    assert "cache_control" not in json.dumps(sent)


@pytest.mark.anyio
async def test_each_turn_sends_the_same_cached_prefix() -> None:
    api = FakeApi(
        stream_body([TOOL_USE], "tool_use"),
        stream_body([{"type": "text", "text": "Done."}], "end_turn"),
    )
    model = api.model()
    first = await model.complete(
        system="You are an operator.", messages=[UserMessage("Hi")], tools=[TOOL]
    )
    result = ToolResult("toolu_1", ToolOutput("{}"))

    await model.complete(
        system="You are an operator.",
        messages=[UserMessage("Hi"), first, ToolResultsMessage((result,))],
        tools=[TOOL],
    )

    # The cache only hits when tools and system are byte-identical between turns.
    one, two = api.requests
    assert one["tools"] == two["tools"]
    assert one["system"] == two["system"]
    assert two["messages"][: len(one["messages"])] == one["messages"]


@pytest.mark.anyio
async def test_parses_tool_calls_and_replays_blocks_unchanged() -> None:
    api = FakeApi(
        stream_body([THINKING, TOOL_USE], "tool_use"),
        stream_body([{"type": "text", "text": "rl-sweep-1 is blocked."}], "end_turn"),
    )
    model = api.model()

    first = await model.complete(system="s", messages=[UserMessage("Why?")], tools=[TOOL])

    assert first.stop == "tool_use"
    assert [(call.id, call.name, call.arguments) for call in first.tool_calls] == [
        ("toolu_1", "get_job_queue", {"clusterQueue": "gpu-training"})
    ]

    results = ToolResultsMessage(
        (ToolResult("toolu_1", ToolOutput('{"queues": []}', is_error=False)),)
    )
    await model.complete(system="s", messages=[UserMessage("Why?"), first, results], tools=[TOOL])

    assistant, tool_results = api.requests[1]["messages"][1:]
    assert assistant["role"] == "assistant"
    assert [block["type"] for block in assistant["content"]] == ["thinking", "tool_use"]
    assert assistant["content"][0]["signature"] == "sig-abc"
    assert assistant["content"][1]["input"] == {"clusterQueue": "gpu-training"}
    assert tool_results == {
        "role": "user",
        "content": [
            {
                "type": "tool_result",
                "tool_use_id": "toolu_1",
                "content": '{"queues": []}',
                "is_error": False,
            }
        ],
    }


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("api_reason", "expected"),
    [
        ("end_turn", "end_turn"),
        ("max_tokens", "max_tokens"),
        ("refusal", "refusal"),
        ("pause_turn", "other"),
    ],
)
async def test_maps_stop_reasons(api_reason: str, expected: str) -> None:
    api = FakeApi(stream_body([{"type": "text", "text": "x"}], api_reason))

    reply = await api.model().complete(system="s", messages=[UserMessage("q")], tools=[])

    assert reply.stop == expected


@pytest.mark.anyio
async def test_rejects_assistant_message_from_another_provider() -> None:
    api = FakeApi()

    with pytest.raises(ValueError, match="not produced by AnthropicModel"):
        await api.model().complete(
            system="s",
            messages=[UserMessage("q"), AssistantMessage(text="from elsewhere")],
            tools=[],
        )


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("option", "sends_traceparent"),
    [(OPEN_TELEMETRY, False), (None, True)],
    ids=["our option", "sdk default"],
)
async def test_sdk_span_is_kept_but_trace_context_is_not_sent(
    option: OpenTelemetryOptions | None, sends_traceparent: bool, spans: InMemorySpanExporter
) -> None:
    api = FakeApi(stream_body([{"type": "text", "text": "x"}], "end_turn"))

    with trace.get_tracer("test").start_as_current_span("chat"):
        await api.model(option).complete(system="s", messages=[UserMessage("q")], tools=[])

    assert ("traceparent" in api.headers[0]) is sends_traceparent
    sdk_spans = [s for s in spans.get_finished_spans() if s.name != "chat"]
    assert len(sdk_spans) == 1


@pytest.mark.anyio
async def test_missing_credentials_say_how_to_set_them(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for name in [name for name in os.environ if name.startswith("ANTHROPIC_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", str(tmp_path))  # no profile from `ant auth login`
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)

    with pytest.raises(AnthropicError, match="set ANTHROPIC_API_KEY"):
        await AnthropicModel().complete(system="s", messages=[UserMessage("q")], tools=[])


def test_default_client_uses_the_open_telemetry_option(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("ANTHROPIC_OPEN_TELEMETRY_TRACES_CONTENT_MODE", "content")

    resolved = AnthropicModel()._client.open_telemetry

    assert resolved["propagation"] is False
    assert resolved["traces"]["enabled"] is True
    assert resolved["traces"]["content_mode"] == "metadata_only"
