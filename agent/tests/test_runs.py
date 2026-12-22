import json
from pathlib import Path
from typing import Any

import pytest

from hpc_ops.runs import JsonlRunStore, tool_calls


def _run(n: int, question: str, clusters: list[str] | None = None, **extra: Any) -> dict[str, Any]:
    return {
        "schemaVersion": 2,
        "runId": f"00000000-0000-0000-0000-{n:012d}",
        "startedAt": f"2026-12-21T10:{n:02d}:00+00:00",
        "agentVersion": "0.12.0",
        "mode": "single",
        "settings": {"model": "claude-opus-5-5", "clusters": clusters},
        "question": question,
        "outcome": "answered",
        "answer": f"answer {n}",
        "messages": [],
        "subagents": [],
        **extra,
    }


def _write(path: Path, *lines: Any) -> Path:
    path.write_text(
        "".join((line if isinstance(line, str) else json.dumps(line)) + "\n" for line in lines),
        encoding="utf-8",
    )
    return path


@pytest.mark.anyio
async def test_skips_lines_that_are_not_runs_and_rereads_a_changed_file(tmp_path: Path) -> None:
    path = _write(tmp_path / "runs.jsonl", _run(1, "q1"), "not json", ["a list"], '{"runId": ')
    runs = JsonlRunStore(path)
    assert len(runs.records()) == 1

    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(_run(2, "q2")) + "\n")
    assert [r["question"] for r in (await runs.page())["runs"]] == ["q2", "q1"]


def test_detail_pairs_each_tool_call_with_its_result() -> None:
    messages = [
        {"role": "user", "text": "Why?"},
        {
            "role": "assistant",
            "toolCalls": [
                {"id": "a", "name": "list_clusters", "arguments": {}},
                {"id": "b", "name": "get_job_queue", "arguments": {"cluster": "x"}},
            ],
        },
        {
            "role": "tool",
            "results": [
                {"callId": "b", "isError": True, "text": "boom"},
                {"callId": "a", "isError": False, "text": "{}"},
            ],
        },
        {"role": "assistant", "toolCalls": [{"id": "c", "name": "get_cost_summary"}]},
    ]
    calls = tool_calls(_run(1, "q", messages=messages))

    assert [(c["name"], c["isError"], c["output"]) for c in calls] == [
        ("list_clusters", False, "{}"),
        ("get_job_queue", True, "boom"),
        # The run ended before this call returned.
        ("get_cost_summary", None, None),
    ]
    assert {c["agent"] for c in calls} == {"hpc-ops"}


def test_multi_mode_lists_the_orchestrator_then_each_subagent() -> None:
    def ask(call_id: str, name: str) -> list[dict[str, Any]]:
        return [
            {"role": "assistant", "toolCalls": [{"id": call_id, "name": name, "arguments": {}}]},
            {"role": "tool", "results": [{"callId": call_id, "isError": False, "text": "ok"}]},
        ]

    record = _run(
        1,
        "q",
        mode="multi",
        messages=ask("o1", "ask_cluster_health"),
        subagents=[{"name": "cluster-health", "messages": ask("s1", "get_nodepool_status")}],
    )

    assert [(c["agent"], c["name"]) for c in tool_calls(record)] == [
        ("orchestrator", "ask_cluster_health"),
        ("cluster-health", "get_nodepool_status"),
    ]
