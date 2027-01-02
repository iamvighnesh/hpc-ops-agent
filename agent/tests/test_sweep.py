import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from hpc_ops.mcp_tools import McpTools, ToolOutput
from hpc_ops.sweep import (
    NODEPOOLS,
    QUEUE,
    SPOT_RISK,
    UTILIZATION,
    FleetSweeper,
    evaluate,
    list_clusters,
    pending_items,
    sweep,
    utilization_items,
)

SCENARIO_DEFAULT = {"name": "scenario-default", "backend": "fake", "simulated": True}
KUBE = {"name": "kind-hpc-ops", "backend": "kube", "simulated": False}
NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)


def _queue(*waits: int) -> dict[str, Any]:
    pending = [
        {"name": f"job-{wait}", "namespace": "team", "gpus": 8, "waitMinutes": wait}
        for wait in waits
    ]
    return {
        "asOf": "2026-12-15T09:00:00Z",
        "queues": [{"name": "gpu-training", "pendingWorkloads": len(pending), "pending": pending}],
    }


def _pools(not_ready: int = 0) -> dict[str, Any]:
    nodes = [
        {"name": f"gpu-spot-{n}", "reason": "NodeStatusUnknown"} for n in range(1, not_ready + 1)
    ]
    return {
        "pools": [
            {"name": "gpu-spot", "gpuAllocated": 40, "gpuCapacity": 48, "notReadyNodes": nodes}
        ]
    }


def _ok(data: dict[str, Any]) -> ToolOutput:
    return ToolOutput(json.dumps(data))


@pytest.mark.anyio
async def test_sweep_of_the_default_scenario_finds_one_item_per_rule(server_binary: Path) -> None:
    async with McpTools(str(server_binary), ("-backend", "fake", "-scenario", "default")) as tools:
        clusters = await list_clusters(tools)
        snapshot = await sweep(tools, clusters, now=lambda: NOW)

    assert [(item.severity, item.id) for item in snapshot.attention] == [
        ("high", "scenario-default:pending:team-research/rl-sweep-1"),
        ("medium", "scenario-default:not-ready:gpu-spot"),
        ("medium", "scenario-default:spot-risk:gpu-spot"),
        ("medium", "scenario-default:underutilized:team-ml/eval-e"),
    ]
    pending = snapshot.attention[0]
    assert pending.title == "rl-sweep-1 has been pending for 3 h"
    assert pending.question == "Why is rl-sweep-1 still pending on scenario-default?"
    assert snapshot.attention[3].title == "eval-e averages 12% GPU utilisation"
    (card,) = snapshot.clusters
    assert card.to_json() == {
        "name": "scenario-default",
        "backend": "fake",
        "simulated": True,
        "health": "attention",
        "pendingWorkloads": 4,
        "gpusAllocated": 64,
        "gpusTotal": 80,
        "dataAsOf": "2026-12-15T09:00:00Z",
        "notCovered": [],
        "failed": [],
    }
    assert snapshot.to_json()["asOf"] == "2026-12-19T12:00:00Z"


def test_pending_rule_starts_at_two_hours() -> None:
    items = pending_items("c", _queue(119, 120, 185))

    assert [item.title for item in items] == [
        "job-120 has been pending for 2 h",
        "job-185 has been pending for 3 h 5 min",
    ]


def test_details_count_one_gpu_in_the_singular() -> None:
    usage = {
        "underutilizedBelowPercent": 30,
        "windowMinutes": 60,
        "workloads": [
            {
                "namespace": "team-gpu",
                "workload": "notebook",
                "pool": "gpu",
                "gpus": gpus,
                "avgUtilPercent": 0,
                "idleGpuEquivalents": gpus,
                "underutilized": True,
            }
            for gpus in (1, 2)
        ],
    }

    assert [item.detail for item in utilization_items("c", usage)] == [
        "1 GPU in team-gpu on gpu, under 30% over the last 60 minutes (1 idle GPU-equivalent)",
        "2 GPUs in team-gpu on gpu, under 30% over the last 60 minutes (2 idle GPU-equivalents)",
    ]


def test_tools_the_backend_does_not_offer_are_listed_not_counted_as_failures() -> None:
    kube = {**KUBE, "unavailableTools": ["get_cost_summary", UTILIZATION, SPOT_RISK]}
    outputs = {QUEUE: _ok(_queue(30)), NODEPOOLS: _ok(_pools(not_ready=1))}

    card, items = evaluate(kube, outputs)

    assert card.health == "warning"
    assert card.not_covered == (UTILIZATION, SPOT_RISK)
    assert card.failed == ()
    assert [item.rule for item in items] == ["not-ready"]
    assert items[0].title == "1 NotReady node in gpu-spot"


def test_a_failed_tool_makes_the_card_unknown_but_keeps_other_items() -> None:
    outputs = {
        QUEUE: _ok(_queue(200)),
        UTILIZATION: ToolOutput("connection refused", True),
        SPOT_RISK: ToolOutput("not json"),
        NODEPOOLS: _ok({"pools": "unexpected shape"}),
    }

    card, items = evaluate(KUBE, outputs)

    assert card.health == "unknown"
    assert card.failed == (UTILIZATION, SPOT_RISK, NODEPOOLS)
    assert card.gpus_total is None
    assert card.pending_workloads == 1
    assert [item.rule for item in items] == ["pending"]


def test_a_cluster_with_no_findings_is_ok() -> None:
    outputs = {
        QUEUE: _ok(_queue()),
        UTILIZATION: _ok({"underutilizedBelowPercent": 30, "windowMinutes": 60, "workloads": []}),
        SPOT_RISK: _ok({"windowHours": 24, "pools": [{"pool": "gpu-spot", "risk": "low"}]}),
        NODEPOOLS: _ok(_pools()),
    }

    card, items = evaluate(SCENARIO_DEFAULT, outputs)

    assert (card.health, items) == ("ok", [])


class _RecordingTools:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolOutput:
        self.calls.append((name, arguments["cluster"]))
        return ToolOutput("not called in this test", True)


@pytest.mark.anyio
async def test_sweep_skips_tools_a_cluster_lists_as_unavailable() -> None:
    tools = _RecordingTools()
    kube = {**KUBE, "unavailableTools": [UTILIZATION, SPOT_RISK, QUEUE]}

    snapshot = await sweep(tools, [kube], now=lambda: NOW)

    assert tools.calls == [(NODEPOOLS, "kind-hpc-ops")]
    assert snapshot.clusters[0].not_covered == (QUEUE, UTILIZATION, SPOT_RISK)


@pytest.mark.anyio
async def test_sweeper_publishes_a_snapshot_at_start(server_binary: Path) -> None:
    sweeper = FleetSweeper(str(server_binary), ("-backend", "fake"), interval_seconds=3600)
    sweeper.start()
    try:
        for _ in range(100):
            if sweeper.snapshot is not None:
                break
            await asyncio.sleep(0.1)
    finally:
        await sweeper.stop()

    assert sweeper.snapshot is not None
    assert [card.name for card in sweeper.snapshot.clusters] == ["scenario-default"]
    assert sweeper.last_error is None


@pytest.mark.anyio
async def test_sweeper_records_the_error_and_keeps_running(tmp_path: Path) -> None:
    sweeper = FleetSweeper(str(tmp_path / "missing"), (), interval_seconds=3600)
    sweeper.start()
    try:
        for _ in range(50):
            if sweeper.last_error is not None:
                break
            await asyncio.sleep(0.1)
    finally:
        await sweeper.stop()

    assert sweeper.snapshot is None
    assert sweeper.last_error is not None


FLEET_FILE = Path(__file__).resolve().parents[2] / "mcp-server" / "fleet.example.yaml"


@pytest.mark.anyio
async def test_the_example_fleet_shows_every_health_state(server_binary: Path) -> None:
    async with McpTools(str(server_binary), ("-clusters", str(FLEET_FILE))) as tools:
        snapshot = await sweep(tools, await list_clusters(tools), now=lambda: NOW)

    assert [(card.name, card.health) for card in snapshot.clusters] == [
        ("train-uksouth", "attention"),
        ("research-eastus", "attention"),
        ("batch-northeurope", "warning"),
        ("infer-westeurope", "warning"),
        ("dev-uksouth", "ok"),
    ]
    high = [item.id for item in snapshot.attention if item.severity == "high"]
    assert high == [
        "research-eastus:pending:team-research/sweep-a",
        "research-eastus:pending:team-research/sweep-b",
        "train-uksouth:pending:team-research/rl-sweep-1",
    ]
    assert len(snapshot.attention) == 10
