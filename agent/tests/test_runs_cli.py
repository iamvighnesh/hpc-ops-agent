"""`hpc-ops runs export`, `import` and `erase`."""

import json
import os
from pathlib import Path
from typing import Any

import pytest
from psycopg import connect

from hpc_ops.cli import main
from hpc_ops.postgres_store import DATABASE_URL_ENV
from hpc_ops.run_record import USER_KEY_FILE_ENV, user_id, user_key

TEST_DATABASE_URL = os.environ.get("HPC_OPS_TEST_DATABASE_URL", "")
needs_database = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="HPC_OPS_TEST_DATABASE_URL is not set"
)


def _run(n: int, **extra: Any) -> dict[str, Any]:
    return {
        "schemaVersion": 2,
        "runId": f"00000000-0000-0000-0000-{n:012d}",
        "startedAt": f"2026-12-21T10:{n:02d}:00+00:00",
        "agentVersion": "0.14.0",
        "mode": "single",
        "settings": {"model": "claude-opus-5-5", "clusters": None},
        "question": f"q{n} ünïcode",
        "outcome": "answered",
        "answer": f"answer {n}",
        "messages": [],
        **extra,
    }


def _write(path: Path, records: list[dict[str, Any]], *extra_lines: str) -> Path:
    lines = [json.dumps(r, ensure_ascii=False) for r in records] + list(extra_lines)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _lines(text: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in text.splitlines()]


@pytest.fixture
def empty_database(monkeypatch: pytest.MonkeyPatch) -> str:
    with connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP TABLE IF EXISTS runs, schema_migrations")
    monkeypatch.setenv(DATABASE_URL_ENV, TEST_DATABASE_URL)
    return TEST_DATABASE_URL


def test_export_writes_the_record_file_as_json_lines(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    records = [_run(1), _run(2)]
    source = _write(tmp_path / "runs.jsonl", records)

    assert main(["runs", "export", "--record", str(source)]) == 0

    out, err = capsys.readouterr()
    assert _lines(out) == records
    assert f"exported 2 runs from {source}" in err


def test_export_creates_the_output_file_but_never_overwrites_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _write(tmp_path / "runs.jsonl", [_run(1)])
    output = tmp_path / "export.jsonl"

    assert main(["runs", "export", "--record", str(source), "--output", str(output)]) == 0
    assert _lines(output.read_text(encoding="utf-8")) == [_run(1)]

    assert main(["runs", "export", "--record", str(source), "--output", str(output)]) == 2
    assert "already exists" in capsys.readouterr().err


def test_import_needs_a_database_url(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = _write(tmp_path / "runs.jsonl", [_run(1)])

    assert main(["runs", "import", str(source)]) == 2
    assert DATABASE_URL_ENV in capsys.readouterr().err


def test_a_remote_database_url_without_tls_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(DATABASE_URL_ENV, "postgresql://app:secret@db.example.com/hpcops")

    with pytest.raises(SystemExit) as exit_info:
        main(["runs", "export"])

    assert exit_info.value.code == 2
    err = capsys.readouterr().err
    assert "without TLS" in err and "secret" not in err


@needs_database
def test_import_copies_a_file_once_and_export_gives_it_back(
    empty_database: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    records = [_run(n) for n in range(1, 4)]
    source = _write(tmp_path / "runs.jsonl", records)

    assert main(["runs", "import", str(source)]) == 0
    assert "imported 3 runs" in capsys.readouterr().err
    assert main(["runs", "import", str(source)]) == 0
    again = capsys.readouterr().err
    assert "imported 0 runs" in again and "3 were already there" in again

    assert main(["runs", "export"]) == 0
    out, err = capsys.readouterr()
    assert _lines(out) == records
    assert "exported 3 runs from PostgreSQL database" in err


@needs_database
def test_import_skips_records_the_table_cannot_hold(
    empty_database: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    no_uuid = _run(2, runId="run-2")
    no_start = _run(3)
    del no_start["startedAt"]
    vague = _run(4, startedAt="yesterday")
    no_offset = _run(5, startedAt="2026-12-21T10:05:00")
    source = _write(
        tmp_path / "runs.jsonl", [_run(1), no_uuid, no_start, vague, no_offset], "not json"
    )

    assert main(["runs", "import", str(source)]) == 0

    err = capsys.readouterr().err
    assert "skipped run 'run-2'" in err
    assert "imported 1 runs" in err and "4 skipped" in err


@needs_database
def test_a_refused_record_stops_the_import_and_adds_nothing(
    empty_database: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # jsonb cannot hold the NUL character, so PostgreSQL refuses the second record.
    source = _write(tmp_path / "runs.jsonl", [_run(1), _run(2, answer="bad \u0000 byte")])

    assert main(["runs", "import", str(source)]) == 2
    assert f"run {_run(2)['runId']} was refused" in capsys.readouterr().err

    with connect(empty_database) as conn:
        row = conn.execute("SELECT count(*) FROM runs").fetchone()
    assert row is not None and row[0] == 0


ISSUER = "https://login.microsoftonline.com/tenant/v2.0"


def test_erase_counts_first_then_deletes_one_persons_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    key = user_key(tmp_path / ".user-key")
    ada, grace = user_id(key, ISSUER, "ada"), user_id(key, ISSUER, "grace")
    source = _write(
        tmp_path / "runs.jsonl", [_run(1, userId=ada), _run(2, userId=grace), _run(3, userId=ada)]
    )
    erase = ["runs", "erase", "--record", str(source), "--issuer", ISSUER, "--subject", "ada"]

    assert main(erase) == 0
    assert "2 runs in" in capsys.readouterr().err
    assert len(_lines(source.read_text(encoding="utf-8"))) == 3

    assert main([*erase, "--yes"]) == 0
    assert f"erased 2 runs from {source}" in capsys.readouterr().err
    assert [r["userId"] for r in _lines(source.read_text(encoding="utf-8"))] == [grace]


def test_erase_reads_the_shared_key_file_and_never_creates_a_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _write(tmp_path / "runs.jsonl", [_run(1, userId="a" * 32)])
    erase = ["runs", "erase", "--record", str(source), "--issuer", ISSUER, "--subject", "ada"]

    assert main([*erase, "--yes"]) == 2
    assert "no user-id key file" in capsys.readouterr().err
    assert not (tmp_path / ".user-key").exists()

    shared = tmp_path / "secret" / "key"
    shared.parent.mkdir()
    shared.write_text("ab" * 32, encoding="utf-8")
    monkeypatch.setenv(USER_KEY_FILE_ENV, str(shared))
    _write(source, [_run(1, userId=user_id(bytes.fromhex("ab" * 32), ISSUER, "ada"))])
    assert main([*erase, "--yes"]) == 0
    assert "erased 1 runs" in capsys.readouterr().err


@needs_database
def test_erase_deletes_from_the_database(
    tmp_path: Path, empty_database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    key = user_key(tmp_path / ".user-key")
    ada = user_id(key, ISSUER, "ada")
    source = _write(tmp_path / "runs.jsonl", [_run(1, userId=ada), _run(2, userId="b" * 32)])
    assert main(["runs", "import", str(source)]) == 0
    erase = ["runs", "erase", "--record", str(source), "--issuer", ISSUER, "--subject", "ada"]

    assert main([*erase, "--yes"]) == 0

    assert "erased 1 runs" in capsys.readouterr().err
    with connect(empty_database) as conn:
        assert conn.execute("SELECT count(*) FROM runs").fetchone() == (1,)
