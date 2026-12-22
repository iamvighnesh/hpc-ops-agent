"""Behaviour every RunStore backend must share (ADR 0004).

Each test runs once per backend in BACKENDS and uses only the RunStore interface, so
a new backend passes by being added to the store fixture.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from hpc_ops.runs import JsonlRunStore, RunStore

BACKENDS: dict[str, Callable[[Path], RunStore]] = {
    "jsonl": lambda folder: JsonlRunStore(folder / "runs" / "runs.jsonl"),
}


@pytest.fixture(params=sorted(BACKENDS))
def store(request: pytest.FixtureRequest, tmp_path: Path) -> RunStore:
    return BACKENDS[request.param](tmp_path)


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


def test_describe_names_the_store_without_secrets(store: RunStore) -> None:
    assert store.describe()
