import json
from pathlib import Path
from typing import Any

import pytest

from hpc_ops import __version__, cli
from hpc_ops.cli import main
from hpc_ops.messages import AssistantMessage, ToolCall, ToolResultsMessage, Usage
from hpc_ops.model import FakeModel
from hpc_ops.postgres_store import DATABASE_URL_ENV, PostgresRunStore
from hpc_ops.run_record import USER_KEY_FILE_ENV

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


def test_server_args_pass_a_clusters_file_alone(clusters_file: Path) -> None:
    assert _server_args("--clusters", str(clusters_file)) == ["-clusters", str(clusters_file)]


@pytest.mark.parametrize(
    "flags",
    [
        ["--backend", "fake"],
        ["--scenario", "default"],
        ["--backend", "kube", "--kubeconfig", "k"],
    ],
)
def test_ask_rejects_single_cluster_flags_with_a_clusters_file(
    flags: list[str],
    clusters_file: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = tmp_path / "hpc-ops-mcp"
    server.touch()

    with pytest.raises(SystemExit) as exc:
        main(["ask", "q", "--server", str(server), "--clusters", str(clusters_file), *flags])

    assert exc.value.code == 2
    assert "cannot be combined with --clusters" in capsys.readouterr().err


def test_ask_rejects_a_missing_clusters_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    server = tmp_path / "hpc-ops-mcp"
    server.touch()

    with pytest.raises(SystemExit) as exc:
        main(["ask", "q", "--server", str(server), "--clusters", str(tmp_path / "none.yaml")])

    assert exc.value.code == 2
    assert "clusters file not found" in capsys.readouterr().err


def test_ask_scoped_to_one_cluster_sees_only_that_cluster(
    server_binary: Path,
    clusters_file: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    replies = [
        AssistantMessage(
            "",
            (
                ToolCall("call_1", "list_clusters", {}),
                ToolCall("call_2", "get_job_queue", CLUSTER),
            ),
            "tool_use",
            Usage(100, 20),
        ),
        AssistantMessage("Only lab-west is in scope.", usage=Usage(200, 40)),
    ]
    model = FakeModel(replies)
    monkeypatch.setattr(cli, "AnthropicModel", lambda *args, **kwargs: model)
    record_path = tmp_path / "runs.jsonl"

    code = main(
        [
            "ask",
            "Why?",
            "--server",
            str(server_binary),
            "--clusters",
            str(clusters_file),
            "--cluster",
            "lab-west",
            "--record",
            str(record_path),
        ]
    )

    err = capsys.readouterr().err
    assert code == 0
    assert "-> list_clusters {} [ok]" in err
    # scenario-default is in the file but outside the scope, so the server refuses it.
    assert '-> get_job_queue {"cluster": "scenario-default"} [error]' in err
    results = model.requests[1].messages[-1]
    assert isinstance(results, ToolResultsMessage)
    listed = json.loads(results.results[0].output.text)["clusters"]
    assert [cluster["name"] for cluster in listed] == ["lab-west"]
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["settings"]["backend"] == "clusters-file"
    assert record["settings"]["scenario"] is None
    assert record["settings"]["clusters"] == ["lab-west"]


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
    assert record["settings"]["promptCache"] is True
    assert record["settings"]["backend"] == "fake"
    assert record["settings"]["scenario"] == "default"
    assert record["settings"]["clusters"] is None
    assert record["agentVersion"] == "0.14.0"
    assert len(record["promptSha256"]) == 64


def test_no_prompt_cache_reaches_the_model_and_the_record(
    server_binary: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made: list[dict[str, Any]] = []

    def fake_model(*args: Any, **kwargs: Any) -> FakeModel:
        made.append(kwargs)
        return FakeModel([AssistantMessage("Quota.", usage=Usage(10, 5))])

    monkeypatch.setattr(cli, "AnthropicModel", fake_model)
    record_path = tmp_path / "runs.jsonl"

    args = ["--server", str(server_binary), "--record", str(record_path), "--no-prompt-cache"]
    code = main(["ask", "Why?", *args])

    capsys.readouterr()
    assert code == 0
    assert made[0]["prompt_cache"] is False
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["settings"]["promptCache"] is False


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


@pytest.mark.parametrize(
    ("flags", "interval"),
    [([], 300.0), (["--sweep-interval", "60"], 60.0), (["--no-sweep"], None)],
)
def test_serve_passes_the_sweep_interval_to_the_app(
    flags: list[str],
    interval: float | None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import uvicorn

    from hpc_ops import api

    server = tmp_path / "hpc-ops-mcp"
    server.touch()
    seen: dict[str, Any] = {}

    def create_app(
        config: Any,
        *,
        sweep_interval: float | None = None,
        auth: Any = None,
        verifier: Any = None,
        web_dir: Path | None = None,
    ) -> str:
        seen["sweep_interval"] = sweep_interval
        seen["web_dir"] = web_dir
        seen["auth"] = auth
        seen["verifier"] = verifier
        return "app"

    monkeypatch.setattr(api, "create_app", create_app)
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: seen.update(app=app, **kwargs))

    assert main(["serve", "--server", str(server), "--no-record", *flags]) == 0
    assert seen == {
        "sweep_interval": interval,
        "auth": None,
        "verifier": None,
        "web_dir": None,
        "app": "app",
        "host": "127.0.0.1",
        "port": 8000,
    }


def _oidc_env(monkeypatch: pytest.MonkeyPatch) -> None:
    from hpc_ops.auth import AUDIENCE_ENV, CLIENT_ENV, ISSUER_ENV

    monkeypatch.setenv(ISSUER_ENV, "https://idp.example/realms/hpc")
    monkeypatch.setenv(CLIENT_ENV, "hpc-ops-web")
    monkeypatch.setenv(AUDIENCE_ENV, "hpc-ops-api")


def _serve_auth(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *flags: str) -> dict[str, Any]:
    """Run serve with create_app and uvicorn faked; return what create_app was given."""
    import uvicorn

    from hpc_ops import api
    from hpc_ops.auth import TokenVerifier

    server = tmp_path / "hpc-ops-mcp"
    server.touch()
    seen: dict[str, Any] = {}
    monkeypatch.setattr(api, "create_app", lambda config, **kwargs: seen.update(kwargs))
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: seen.update(host=kwargs["host"]))
    monkeypatch.setattr(TokenVerifier, "load_keys", lambda self: 3)
    assert main(["serve", "--server", str(server), "--no-record", *flags]) == 0
    return seen


def test_serve_turns_sign_in_on_when_the_idp_is_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from hpc_ops.auth import OidcConfig, TokenVerifier

    assert _serve_auth(tmp_path, monkeypatch)["auth"] is None
    assert "sign-in off" in capsys.readouterr().err

    _oidc_env(monkeypatch)
    seen = _serve_auth(tmp_path, monkeypatch)
    assert seen["auth"] == OidcConfig(
        "https://idp.example/realms/hpc", "hpc-ops-web", "hpc-ops-api"
    )
    assert isinstance(seen["verifier"], TokenVerifier)
    assert "sign-in on: idp.example (https://idp.example/realms/hpc), 3 signing keys" in (
        capsys.readouterr().err
    )
    assert _serve_auth(tmp_path, monkeypatch, "--auth", "oidc")["auth"] == seen["auth"]
    # --auth off still turns it off, on this machine.
    assert _serve_auth(tmp_path, monkeypatch, "--auth", "off")["auth"] is None


def test_serve_prints_warnings_about_the_sign_in_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from hpc_ops.auth import REQUIRED_SCOPE_ENV

    _oidc_env(monkeypatch)
    monkeypatch.setenv(REQUIRED_SCOPE_ENV, "hpc-ops")
    _serve_auth(tmp_path, monkeypatch)
    assert "hpc-ops: warning: HPC_OPS_OIDC_SCOPES does not ask for" in capsys.readouterr().err


@pytest.mark.parametrize("oidc", [False, True], ids=["alone", "with oidc settings"])
def test_serve_stops_on_the_retired_entra_settings(
    oidc: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("HPC_OPS_ENTRA_TENANT_ID", "t")
    if oidc:
        _oidc_env(monkeypatch)
    server = tmp_path / "hpc-ops-mcp"
    server.touch()
    with pytest.raises(SystemExit):
        main(["serve", "--server", str(server), "--no-record"])
    assert "HPC_OPS_ENTRA_TENANT_ID is no longer read" in capsys.readouterr().err
    # --auth off says not to sign in at all, so there is nothing to stop.
    assert _serve_auth(tmp_path, monkeypatch, "--auth", "off")["auth"] is None


@pytest.mark.parametrize("flags", [[], ["--auth", "oidc"]], ids=["auto", "oidc"])
def test_serve_refuses_half_set_sign_in_settings(
    flags: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hpc_ops.auth import CLIENT_ENV

    _oidc_env(monkeypatch)
    monkeypatch.delenv(CLIENT_ENV)
    server = tmp_path / "hpc-ops-mcp"
    server.touch()
    with pytest.raises(SystemExit):
        main(["serve", "--server", str(server), "--no-record", *flags])


def test_serve_stops_when_the_signing_keys_cannot_be_fetched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import uvicorn

    from hpc_ops.auth import KeysUnavailable, TokenVerifier

    def unavailable(self: TokenVerifier) -> int:
        raise KeysUnavailable("cannot read https://idp.example/.well-known/x: offline")

    server = tmp_path / "hpc-ops-mcp"
    server.touch()
    ran: list[Any] = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: ran.append(app))
    monkeypatch.setattr(TokenVerifier, "load_keys", unavailable)
    _oidc_env(monkeypatch)

    assert main(["serve", "--server", str(server), "--no-record"]) == 2
    assert ran == []
    assert "cannot read" in capsys.readouterr().err


@pytest.mark.parametrize("flags", [[], ["--auth", "off"]], ids=["auto", "off"])
def test_serve_listens_beyond_this_machine_only_with_sign_in_on(
    flags: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = tmp_path / "hpc-ops-mcp"
    server.touch()
    with pytest.raises(SystemExit):
        main(["serve", "--server", str(server), "--no-record", "--host", "0.0.0.0", *flags])
    assert "without signing in" in capsys.readouterr().err

    _oidc_env(monkeypatch)
    if not flags:
        seen = _serve_auth(tmp_path, monkeypatch, "--host", "0.0.0.0")
        assert seen["host"] == "0.0.0.0"
        assert seen["auth"] is not None


def test_database_url_sends_runs_to_postgresql_and_keeps_the_key_by_the_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(DATABASE_URL_ENV, "postgresql://app:secret@localhost/hpcops")
    record = tmp_path / "runs" / "runs.jsonl"
    args = cli.build_parser().parse_args(["ask", "Why?", "--record", str(record)])

    config = cli.ask_config(args)

    assert isinstance(config.store, PostgresRunStore)
    assert config.store.describe() == "PostgreSQL database hpcops on localhost"
    assert config.user_key_file == tmp_path / "runs" / ".user-key"


def test_a_database_url_without_tls_to_a_remote_host_stops_the_cli(
    server_binary: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(DATABASE_URL_ENV, "postgresql://app:secret@db.example.com/hpcops")

    with pytest.raises(SystemExit) as exit_info:
        main(["ask", "Why?", "--server", str(server_binary)])

    assert exit_info.value.code == 2
    err = capsys.readouterr().err
    assert "without TLS" in err and "secret" not in err


def test_a_shared_user_key_file_is_used_and_must_exist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shared = tmp_path / "secrets" / "user-key"
    monkeypatch.setenv(USER_KEY_FILE_ENV, str(shared))
    args = cli.build_parser().parse_args(["ask", "Why?", "--record", str(tmp_path / "r.jsonl")])

    with pytest.raises(ValueError, match="no user-id key file"):
        cli.ask_config(args)

    shared.parent.mkdir()
    shared.write_text("ab" * 32, encoding="ascii")
    config = cli.ask_config(args)
    assert (config.user_key_file, config.create_user_key) == (shared, False)
