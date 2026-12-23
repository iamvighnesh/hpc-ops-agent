import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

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
from hpc_ops.run_record import (
    BUILD_COMMIT_ENV,
    Provenance,
    RunSettings,
    append_record,
    build_record,
    current_provenance,
    user_id,
    user_key,
)
from hpc_ops.subagents import SubAgentRun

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
PROVENANCE = Provenance(commit="abc1234", dirty=False, prompt_sha256="0" * 64)


def test_record_has_settings_outcome_usage_and_conversation() -> None:
    record = build_record(
        "Why is rl-sweep-1 pending?",
        RESULT,
        SETTINGS,
        provenance=PROVENANCE,
        started_at=STARTED,
        duration_seconds=12.3456,
        run_id="run-1",
    )

    assert record["schemaVersion"] == 2
    assert record["mode"] == "single"
    assert record["subagents"] == []
    assert record["runId"] == "run-1"
    assert record["startedAt"] == "2026-12-16T17:00:00+00:00"
    assert record["durationSeconds"] == 12.346
    assert record["agentCommit"] == "abc1234"
    assert record["agentDirty"] is False
    assert record["promptSha256"] == "0" * 64
    assert record["userId"] is None
    assert record["settings"] == {
        "model": "claude-opus-5-5",
        "effort": "high",
        "promptCache": True,
        "backend": "fake",
        "scenario": "default",
        "clusterName": None,
        "clusters": None,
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


def test_multi_mode_record_lists_subagent_runs_and_totals_usage() -> None:
    orchestrator = AgentResult(
        outcome="answered",
        answer="Quota.",
        turns=1,
        messages=(UserMessage("q"), AssistantMessage("Quota.", usage=Usage(10, 5))),
    )
    sub = SubAgentRun("workload-and-cost", "Why is rl-sweep-1 pending?", RESULT)

    record = build_record(
        "q",
        orchestrator,
        SETTINGS,
        provenance=PROVENANCE,
        started_at=STARTED,
        duration_seconds=1.0,
        mode="multi",
        subagents=[sub],
    )

    assert record["mode"] == "multi"
    assert record["usage"]["inputTokens"] == 310
    assert record["usage"]["outputTokens"] == 65
    [entry] = record["subagents"]
    assert entry["name"] == "workload-and-cost"
    assert entry["question"] == "Why is rl-sweep-1 pending?"
    assert entry["outcome"] == "answered"
    assert entry["usage"]["inputTokens"] == 300
    assert [m["role"] for m in entry["messages"]] == ["user", "assistant", "tool", "assistant"]


def test_append_record_writes_one_line_per_run(tmp_path: Path) -> None:
    path = tmp_path / "runs" / "runs.jsonl"

    for run_id in ("run-1", "run-2"):
        record = build_record(
            "q",
            RESULT,
            SETTINGS,
            provenance=PROVENANCE,
            started_at=STARTED,
            duration_seconds=1.0,
            run_id=run_id,
        )
        append_record(path, record)

    lines = path.read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["runId"] for line in lines] == ["run-1", "run-2"]


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.com",
            *args,
        ],
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A git repository with one committed file."""
    _git(tmp_path, "init", "-q")
    (tmp_path / "a.txt").write_text("one\n", encoding="utf-8")
    _git(tmp_path, "add", "a.txt")
    _git(tmp_path, "commit", "-q", "-m", "init")
    return tmp_path


def test_provenance_hashes_the_prompt(tmp_path: Path) -> None:
    provenance = current_provenance("You are an agent.", tmp_path)

    assert provenance.prompt_sha256 == hashlib.sha256(b"You are an agent.").hexdigest()


def test_provenance_outside_a_repository_is_unknown(tmp_path: Path) -> None:
    provenance = current_provenance("p", tmp_path)

    assert provenance.commit is None
    assert provenance.dirty is None


def test_provenance_in_an_image_is_the_commit_it_was_built_from(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(BUILD_COMMIT_ENV, "9443ceb")

    provenance = current_provenance("p", tmp_path)

    assert provenance.commit == "9443ceb"
    assert provenance.dirty is None


def test_provenance_reports_commit_and_clean_tree(repo: Path) -> None:
    provenance = current_provenance("p", repo)

    assert provenance.commit is not None
    assert len(provenance.commit) >= 7
    assert provenance.dirty is False


def test_provenance_reports_uncommitted_changes(repo: Path) -> None:
    (repo / "a.txt").write_text("two\n", encoding="utf-8")
    (repo / "untracked.txt").write_text("ignored\n", encoding="utf-8")

    assert current_provenance("p", repo).dirty is True


def test_kube_run_records_backend_and_cluster_name_without_a_scenario() -> None:
    settings = RunSettings(
        model="claude-opus-5-5",
        effort="high",
        max_turns=10,
        backend="kube",
        scenario=None,
        cluster_name="kind-hpc-ops",
    )

    record = build_record(
        "Why is rl-sweep-1 pending?",
        RESULT,
        settings,
        provenance=PROVENANCE,
        started_at=STARTED,
        duration_seconds=1.0,
    )

    assert record["schemaVersion"] == 2
    assert record["settings"] == {
        "model": "claude-opus-5-5",
        "effort": "high",
        "promptCache": True,
        "backend": "kube",
        "scenario": None,
        "clusterName": "kind-hpc-ops",
        "clusters": None,
        "maxTurns": 10,
    }


def test_user_key_is_made_once_and_kept_private(tmp_path: Path) -> None:
    path = tmp_path / "runs" / ".user-key"
    key = user_key(path)

    assert len(key) == 32
    assert path.stat().st_mode & 0o777 == 0o600
    assert user_key(path) == key


def test_a_damaged_user_key_is_refused(tmp_path: Path) -> None:
    (tmp_path / ".user-key").write_bytes(b"short")
    with pytest.raises(ValueError, match="delete it"):
        user_key(tmp_path / ".user-key")


def test_a_shared_user_key_is_read_as_raw_bytes_or_hex_but_never_made(tmp_path: Path) -> None:
    key = bytes(range(32))
    (tmp_path / "raw").write_bytes(key)
    (tmp_path / "hex").write_text(key.hex() + "\n", encoding="ascii")

    assert user_key(tmp_path / "raw", create=False) == key
    assert user_key(tmp_path / "hex", create=False) == key
    with pytest.raises(ValueError, match="no user-id key file"):
        user_key(tmp_path / "missing", create=False)
    assert not (tmp_path / "missing").exists()


def test_user_id_is_stable_per_person_and_reveals_nothing() -> None:
    key = bytes(32)
    ada = user_id(key, "https://idp.example", "ada-subject")

    assert len(ada) == 32 and int(ada, 16) >= 0
    assert user_id(key, "https://idp.example", "ada-subject") == ada
    assert "ada" not in ada
    assert user_id(key, "https://idp.example", "grace-subject") != ada
    # The same subject from another issuer is another person.
    assert user_id(key, "https://other.example", "ada-subject") != ada
    assert user_id(bytes([1]) * 32, "https://idp.example", "ada-subject") != ada


def test_record_names_the_asker_by_user_id() -> None:
    record = build_record(
        "Why?",
        RESULT,
        SETTINGS,
        provenance=PROVENANCE,
        started_at=STARTED,
        duration_seconds=1,
        user="0123456789abcdef0123456789abcdef",
    )
    assert record["userId"] == "0123456789abcdef0123456789abcdef"
