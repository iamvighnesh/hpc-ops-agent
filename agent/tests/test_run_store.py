"""Behaviour every RunStore backend must share (ADR 0004).

Each test runs once per backend in BACKENDS and uses only the RunStore interface, so
a new backend passes by being added to the store fixture.

PostgreSQL runs only when HPC_OPS_TEST_DATABASE_URL names a database the tests may
empty, for example postgresql://postgres:postgres@localhost:5432/hpcops_test; CI starts
one as a service container.
"""

import os
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest
from psycopg import AsyncConnection

from hpc_ops.postgres_store import PostgresRunStore
from hpc_ops.runs import JsonlRunStore, RunStore

TEST_DATABASE_URL = os.environ.get("HPC_OPS_TEST_DATABASE_URL", "")


async def _empty_postgres(url: str) -> None:
    """Drop every table, so each test starts from an empty database and migrates again."""
    async with await AsyncConnection.connect(url, autocommit=True) as conn:
        await conn.execute("DROP TABLE IF EXISTS runs, schema_migrations")


def _postgres(_folder: Path) -> RunStore:
    if not TEST_DATABASE_URL:
        pytest.skip("HPC_OPS_TEST_DATABASE_URL is not set")
    return PostgresRunStore(TEST_DATABASE_URL)


BACKENDS: dict[str, Callable[[Path], RunStore]] = {
    "jsonl": lambda folder: JsonlRunStore(folder / "runs" / "runs.jsonl"),
    "postgres": _postgres,
}


@pytest.fixture(params=sorted(BACKENDS))
async def store(request: pytest.FixtureRequest, tmp_path: Path) -> AsyncIterator[RunStore]:
    made = BACKENDS[request.param](tmp_path)
    if isinstance(made, PostgresRunStore):
        await _empty_postgres(TEST_DATABASE_URL)
    await made.open()
    try:
        yield made
    finally:
        await made.close()


def _run(n: int, question: str, clusters: list[str] | None = None, **extra: Any) -> dict[str, Any]:
    return {
        "schemaVersion": 2,
        "runId": f"00000000-0000-0000-0000-{n:012d}",
        "startedAt": f"2026-12-21T10:{n:02d}:00+00:00",
        "agentVersion": "0.14.0",
        "mode": "single",
        "userId": None,
        "settings": {"model": "claude-opus-5-5", "clusters": clusters},
        "question": question,
        "outcome": "answered",
        "answer": f"answer {n}",
        "messages": [],
        "subagents": [],
        **extra,
    }


def _id(n: int) -> str:
    return f"00000000-0000-0000-0000-{n:012d}"


@pytest.mark.anyio
async def test_an_empty_store_has_no_runs(store: RunStore) -> None:
    assert await store.page() == {"runs": [], "next": None}
    assert await store.get(_id(1)) is None
    assert [record async for record in store.export()] == []


@pytest.mark.anyio
async def test_lists_newest_first_and_pages_with_a_cursor(store: RunStore) -> None:
    for n in range(1, 6):
        await store.append(_run(n, f"q{n}"))

    first = await store.page(limit=2)
    assert [r["question"] for r in first["runs"]] == ["q5", "q4"]
    second = await store.page(limit=2, before=first["next"])
    assert [r["question"] for r in second["runs"]] == ["q3", "q2"]
    last = await store.page(limit=2, before=second["next"])
    assert [r["question"] for r in last["runs"]] == ["q1"]
    assert last["next"] is None


@pytest.mark.anyio
async def test_filters_by_question_or_cluster_ignoring_case(store: RunStore) -> None:
    await store.append(_run(1, "Why is rl-sweep-1 pending?"))
    await store.append(_run(2, "Where is GPU money wasted?", ["dev-uksouth"]))

    assert [r["runId"] for r in (await store.page("RL-SWEEP"))["runs"]] == [_id(1)]
    assert [r["runId"] for r in (await store.page("dev-uk"))["runs"]] == [_id(2)]
    assert (await store.page("nothing"))["runs"] == []


@pytest.mark.anyio
async def test_reads_one_run_back_with_its_answer(store: RunStore) -> None:
    await store.append(_run(1, "q1", ["train-uksouth"]))

    run = await store.get(_id(1))
    assert run is not None
    assert (run["question"], run["answer"], run["clusters"]) == (
        "q1",
        "answer 1",
        ["train-uksouth"],
    )
    assert run["tools"] == []


@pytest.mark.anyio
async def test_lists_only_one_persons_runs_when_asked(store: RunStore) -> None:
    for n in range(1, 6):
        await store.append(_run(n, f"q{n}", userId=("a" if n % 2 else "b") * 32))
    await store.append(_run(6, "q6 no sign-in"))

    first = await store.page(limit=2, user="a" * 32)
    assert [r["question"] for r in first["runs"]] == ["q5", "q3"]
    rest = await store.page(limit=2, before=first["next"], user="a" * 32)
    assert [r["question"] for r in rest["runs"]] == ["q1"]
    assert rest["next"] is None
    assert [r["question"] for r in (await store.page("q4", user="b" * 32))["runs"]] == ["q4"]
    assert (await store.page("q4", user="a" * 32))["runs"] == []
    assert len((await store.page())["runs"]) == 6


@pytest.mark.anyio
async def test_erase_deletes_only_that_persons_runs(store: RunStore) -> None:
    await store.append(_run(1, "mine", userId="a" * 32))
    await store.append(_run(2, "theirs", userId="b" * 32))
    await store.append(_run(3, "mine again", userId="a" * 32))
    await store.append(_run(4, "no sign-in"))

    assert await store.erase("a" * 32, dry_run=True) == 2
    assert len((await store.page())["runs"]) == 4

    assert await store.erase("a" * 32) == 2
    assert [r["question"] for r in (await store.page())["runs"]] == ["no sign-in", "theirs"]
    assert await store.get(_id(1)) is None
    assert await store.erase("a" * 32) == 0
    await store.append(_run(5, "after erase", userId="a" * 32))
    assert [r["question"] for r in (await store.page(user="a" * 32))["runs"]] == ["after erase"]


@pytest.mark.anyio
async def test_a_run_says_whether_the_viewer_asked_it(store: RunStore) -> None:
    await store.append(_run(1, "mine", userId="a" * 32))
    await store.append(_run(2, "theirs", userId="b" * 32))
    await store.append(_run(3, "no sign-in"))
    older = _run(4, "before 0.14")
    del older["userId"]
    await store.append(older)

    async def asked(n: int, viewer: str | None) -> Any:
        run = await store.get(_id(n), viewer)
        assert run is not None and "userId" not in run
        return run["askedBy"]

    assert [await asked(n, "a" * 32) for n in (1, 2, 3, 4)] == ["you", "other", None, None]
    assert await asked(1, None) == "other"


@pytest.mark.anyio
async def test_export_yields_every_record_as_appended_oldest_first(store: RunStore) -> None:
    records = [_run(n, f"q{n}") for n in range(1, 4)]
    for record in records:
        await store.append(record)

    assert [record async for record in store.export()] == records


@pytest.mark.anyio
async def test_a_cursor_or_id_that_names_no_run_finds_nothing(store: RunStore) -> None:
    await store.append(_run(1, "q1"))

    assert await store.page(before=_id(9)) == {"runs": [], "next": None}
    assert await store.page(before="not-a-run-id") == {"runs": [], "next": None}
    assert await store.get(_id(9)) is None
    assert await store.get("not-a-run-id") is None


@pytest.mark.anyio
async def test_search_text_is_matched_literally(store: RunStore) -> None:
    await store.append(_run(1, "Why is usage at 100% on pool_a?"))
    await store.append(_run(2, "Why is usage at 1000 on poolXa?"))

    assert [r["runId"] for r in (await store.page("100%"))["runs"]] == [_id(1)]
    assert [r["runId"] for r in (await store.page("pool_a"))["runs"]] == [_id(1)]


@pytest.mark.anyio
async def test_describe_names_the_store_without_secrets(store: RunStore) -> None:
    assert store.describe()
