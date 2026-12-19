import json
from pathlib import Path

import pytest

from hpc_ops import __version__, cli
from hpc_ops.cli import main
from hpc_ops.messages import AssistantMessage, ToolCall, Usage
from hpc_ops.model import FakeModel

# The one cluster the server serves when started with -backend fake -scenario default.
CLUSTER = {"cluster": "scenario-default"}


def test_version_flag_prints_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])

    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"hpc-ops {__version__}"


def test_no_arguments_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "usage: hpc-ops" in capsys.readouterr().out


def test_ask_without_server_binary_explains_how_to_build_it(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("HPC_OPS_MCP_SERVER", raising=False)

    with pytest.raises(SystemExit) as exc:
        main(["ask", "Why is rl-sweep-1 pending?"])

    assert exc.value.code == 2
    assert "go build -o bin/hpc-ops-mcp ./cmd/server" in capsys.readouterr().err


def test_ask_rejects_a_turn_limit_below_one(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["ask", "q", "--server", "unused", "--max-turns", "0"])

    assert exc.value.code == 2
    assert "must be at least 1" in capsys.readouterr().err


def _server_args(*flags: str) -> list[str]:
    return cli.server_args(cli.build_parser().parse_args(["ask", "q", *flags]))


def test_server_args_default_to_the_fake_backend_and_default_scenario() -> None:
    assert _server_args() == ["-backend", "fake", "-scenario", "default"]
    assert _server_args("--scenario", "busy") == ["-backend", "fake", "-scenario", "busy"]


def test_server_args_pass_kube_flags_through_only_when_given() -> None:
    assert _server_args("--backend", "kube") == ["-backend", "kube"]
    assert _server_args(
        "--backend",
        "kube",
        "--kubeconfig",
        "/tmp/kind.yaml",
        "--cluster-name",
        "kind-hpc-ops",
        "--pool-label",
        "kubernetes.azure.com/agentpool",
    ) == [
        "-backend",
        "kube",
        "-kubeconfig",
        "/tmp/kind.yaml",
        "-cluster-name",
        "kind-hpc-ops",
        "-pool-label",
        "kubernetes.azure.com/agentpool",
    ]


@pytest.mark.parametrize(
    ("flags", "message"),
    [
        (["--kubeconfig", "k"], "--kubeconfig needs --backend kube"),
        (["--cluster-name", "c", "--pool-label", "p"], "--cluster-name, --pool-label needs"),
        (["--backend", "kube", "--scenario", "default"], "--scenario needs --backend fake"),
    ],
)
def test_ask_rejects_flags_of_the_other_backend(
    flags: list[str], message: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    server = tmp_path / "hpc-ops-mcp"
    server.touch()

    with pytest.raises(SystemExit) as exc:
        main(["ask", "q", "--server", str(server), *flags])

    assert exc.value.code == 2
    assert message in capsys.readouterr().err


def test_ask_prints_the_answer_and_records_the_run(
    server_binary: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    call = ToolCall("call_1", "get_job_queue", CLUSTER)
    replies = [
        AssistantMessage("", (call,), "tool_use", Usage(100, 20)),
        AssistantMessage("rl-sweep-1 waits on quota.", usage=Usage(200, 40)),
    ]
    monkeypatch.setattr(cli, "AnthropicModel", lambda *args, **kwargs: FakeModel(replies))
    record_path = tmp_path / "runs.jsonl"

    code = main(["ask", "Why?", "--server", str(server_binary), "--record", str(record_path)])

    out, err = capsys.readouterr()
    assert code == 0
    assert out == "rl-sweep-1 waits on quota.\n"
    assert '-> get_job_queue {"cluster": "scenario-default"} [ok]' in err
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["outcome"] == "answered"
    assert record["usage"]["inputTokens"] == 300
    assert record["settings"]["effort"] == "high"
    assert record["settings"]["backend"] == "fake"
    assert record["settings"]["scenario"] == "default"
    assert record["agentVersion"] == "0.9.0"
    assert len(record["promptSha256"]) == 64


def test_ask_in_multi_mode_delegates_to_a_subagent_and_records_it(
    server_binary: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    delegate = ToolCall(
        "call_1", "ask_workload_and_cost", {"question": "Why is rl-sweep-1 pending?"}
    )
    queue = ToolCall("call_2", "get_job_queue", CLUSTER)
    replies = [
        AssistantMessage("", (delegate,), "tool_use", Usage(100, 20)),
        AssistantMessage("", (queue,), "tool_use", Usage(50, 10)),
        AssistantMessage("gpu-training quota is full.", usage=Usage(60, 10)),
        AssistantMessage("rl-sweep-1 waits on quota.", usage=Usage(200, 40)),
    ]
    monkeypatch.setattr(cli, "AnthropicModel", lambda *args, **kwargs: FakeModel(replies))
    record_path = tmp_path / "runs.jsonl"

    code = main(
        [
            "ask",
            "Why?",
            "--mode",
            "multi",
            "--server",
            str(server_binary),
            "--record",
            str(record_path),
        ]
    )

    out, err = capsys.readouterr()
    assert code == 0
    assert out == "rl-sweep-1 waits on quota.\n"
    assert '-> [workload-and-cost] get_job_queue {"cluster": "scenario-default"} [ok]' in err
    assert "-> [orchestrator] ask_workload_and_cost" in err
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["mode"] == "multi"
    assert record["usage"]["inputTokens"] == 410
    assert [run["name"] for run in record["subagents"]] == ["workload-and-cost"]
    assert record["subagents"][0]["outcome"] == "answered"
