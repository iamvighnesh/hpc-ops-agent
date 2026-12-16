import json
from datetime import UTC, datetime
from pathlib import Path

from hpc_ops.agent import AgentResult
from hpc_ops.mcp_tools import ToolOutput
from hpc_ops.messages import (
    AssistantMessage,
    ToolCall,
    ToolResult,
    ToolResultsMessage,
    Usage,
    UserMessage,
)
from hpc_ops.run_record import RunSettings, append_record, build_record

CALL = ToolCall("call_1", "get_job_queue", {"clusterQueue": "gpu-training"})
RESULT = AgentResult(
    outcome="answered",
    answer="rl-sweep-1 waits on quota.",
    turns=2,
    messages=(
        UserMessage("Why is rl-sweep-1 pending?"),
        AssistantMessage(
            text="",
            tool_calls=(CALL,),
            stop="tool_use",
            usage=Usage(input_tokens=100, output_tokens=20, cache_read_input_tokens=50),
            model="claude-opus-5-5",
            provider_content=("opaque",),
        ),
        ToolResultsMessage((ToolResult("call_1", ToolOutput('{"queues": []}')),)),
        AssistantMessage(
            text="rl-sweep-1 waits on quota.",
            usage=Usage(input_tokens=200, output_tokens=40),
            model="claude-opus-5-5",
        ),
    ),
)
SETTINGS = RunSettings(model="claude-opus-5-5", effort="high", scenario="default", max_turns=10)
STARTED = datetime(2026, 12, 16, 17, 0, tzinfo=UTC)


def test_record_has_settings_outcome_usage_and_conversation() -> None:
    record = build_record(
        "Why is rl-sweep-1 pending?",
        RESULT,
        SETTINGS,
        started_at=STARTED,
        duration_seconds=12.3456,
        run_id="run-1",
    )

    assert record["schemaVersion"] == 1
    assert record["runId"] == "run-1"
    assert record["startedAt"] == "2026-12-16T17:00:00+00:00"
    assert record["durationSeconds"] == 12.346
    assert record["settings"] == {
        "model": "claude-opus-5-5",
        "effort": "high",
        "scenario": "default",
        "maxTurns": 10,
    }
    assert record["outcome"] == "answered"
    assert record["turns"] == 2
    assert record["usage"] == {
        "inputTokens": 300,
        "outputTokens": 60,
        "cacheReadInputTokens": 50,
        "cacheCreationInputTokens": 0,
    }
    assert [message["role"] for message in record["messages"]] == [
        "user",
        "assistant",
        "tool",
        "assistant",
    ]
    assert record["messages"][1]["toolCalls"] == [
        {"id": "call_1", "name": "get_job_queue", "arguments": {"clusterQueue": "gpu-training"}}
    ]
    assert record["messages"][2]["results"] == [
        {"callId": "call_1", "isError": False, "text": '{"queues": []}'}
    ]
    assert "opaque" not in json.dumps(record)


def test_append_record_writes_one_line_per_run(tmp_path: Path) -> None:
    path = tmp_path / "runs" / "runs.jsonl"

    for run_id in ("run-1", "run-2"):
        record = build_record(
            "q", RESULT, SETTINGS, started_at=STARTED, duration_seconds=1.0, run_id=run_id
        )
        append_record(path, record)

    lines = path.read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["runId"] for line in lines] == ["run-1", "run-2"]
