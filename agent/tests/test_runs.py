import json
from pathlib import Path
from typing import Any

from hpc_ops.runs import RunFile, tool_calls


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


def test_lists_newest_first_and_pages_with_a_cursor(tmp_path: Path) -> None:
    runs = RunFile(_write(tmp_path / "runs.jsonl", *(_run(n, f"q{n}") for n in range(1, 6))))

    first = runs.page(limit=2)
    assert [r["question"] for r in first["runs"]] == ["q5", "q4"]
    second = runs.page(limit=2, before=first["next"])
    assert [r["question"] for r in second["runs"]] == ["q3", "q2"]
    last = runs.page(limit=2, before=second["next"])
    assert [r["question"] for r in last["runs"]] == ["q1"]
    assert last["next"] is None


def test_filters_by_question_or_cluster_ignoring_case(tmp_path: Path) -> None:
    runs = RunFile(
        _write(
            tmp_path / "runs.jsonl",
            _run(1, "Why is rl-sweep-1 pending?"),
            _run(2, "Where is GPU money wasted?", ["dev-uksouth"]),
        )
    )

    assert [r["runId"][-1] for r in runs.page("RL-SWEEP")["runs"]] == ["1"]
    assert [r["runId"][-1] for r in runs.page("dev-uk")["runs"]] == ["2"]
    assert runs.page("nothing")["runs"] == []


def test_skips_lines_that_are_not_runs_and_rereads_a_changed_file(tmp_path: Path) -> None:
    path = _write(tmp_path / "runs.jsonl", _run(1, "q1"), "not json", ["a list"], '{"runId": ')
    runs = RunFile(path)
    assert len(runs.records()) == 1

    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(_run(2, "q2")) + "\n")
    assert [r["question"] for r in runs.page()["runs"]] == ["q2", "q1"]


def test_a_missing_file_has_no_runs(tmp_path: Path) -> None:
    runs = RunFile(tmp_path / "none.jsonl")
    assert runs.page() == {"runs": [], "next": None}
    assert runs.get("00000000-0000-0000-0000-000000000001") is None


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


def test_a_run_says_whether_the_viewer_asked_it(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "runs.jsonl",
        _run(1, "mine", userId="a" * 32),
        _run(2, "theirs", userId="b" * 32),
        _run(3, "no sign-in", userId=None),
        _run(4, "before 0.14"),
    )
    runs = RunFile(path)

    def asked(n: int, viewer: str | None) -> Any:
        run = runs.get(f"00000000-0000-0000-0000-{n:012d}", viewer)
        assert run is not None and "userId" not in run
        return run["askedBy"]

    assert [asked(n, "a" * 32) for n in (1, 2, 3, 4)] == ["you", "other", None, None]
    assert asked(1, None) == "other"
