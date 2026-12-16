import pytest

from hpc_ops import __version__
from hpc_ops.cli import main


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
