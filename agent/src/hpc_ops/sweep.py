"""A read-only sweep that turns tool output into fleet cards and attention items.

The sweep calls four read-only MCP tools for every cluster and applies fixed rules
(ADR 0003). It makes no model calls, so it can run every few minutes for free.
"Investigate" in the UI sends an item's question to POST /api/ask, scoped to the
item's cluster, so model cost happens only when a person asks.

Rules:

| Rule | Severity | Tool |
| --- | --- | --- |
| A pending workload has waited 2 hours or more | high | get_job_queue |
| An admitted workload is flagged underutilised (under 30% GPU) | medium | get_gpu_utilization |
| A spot pool's eviction risk band is high | medium | get_spot_eviction_risk |
| A node pool has NotReady nodes | medium | get_nodepool_status |

A card's health is the worst item's severity: attention for high, warning for
medium, ok for none. A tool that fails makes the card unknown. A tool that
list_clusters names in the cluster's unavailableTools (one whose data source the
cluster does not have) is not called and is listed in notCovered, so a gap is
shown rather than hidden.
"""

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from opentelemetry import trace

from hpc_ops.mcp_tools import McpTools, ToolOutput

PENDING_HIGH_MINUTES = 120
DEFAULT_INTERVAL_SECONDS = 300.0

QUEUE = "get_job_queue"
UTILIZATION = "get_gpu_utilization"
SPOT_RISK = "get_spot_eviction_risk"
NODEPOOLS = "get_nodepool_status"
SWEEP_TOOLS = (QUEUE, UTILIZATION, SPOT_RISK, NODEPOOLS)

type Severity = Literal["high", "medium"]
type Health = Literal["attention", "warning", "ok", "unknown"]

_SEVERITY_ORDER: dict[Severity, int] = {"high": 0, "medium": 1}
_log = logging.getLogger(__name__)
_tracer = trace.get_tracer("hpc_ops")


class ToolCaller(Protocol):
    """The part of McpTools the sweep uses, so tests can pass a fake."""

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolOutput: ...


@dataclass(frozen=True, slots=True)
class AttentionItem:
    """One finding from a rule, with a question a person can ask the agent."""

    # Stable across sweeps while the finding lasts: cluster, rule and subject.
    id: str
    cluster: str
    severity: Severity
    rule: str
    title: str
    detail: str
    question: str

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "cluster": self.cluster,
            "severity": self.severity,
            "rule": self.rule,
            "title": self.title,
            "detail": self.detail,
            "question": self.question,
        }


@dataclass(frozen=True, slots=True)
class ClusterCard:
    """What the fleet view shows for one cluster."""

    name: str
    backend: str | None
    simulated: bool
    health: Health
    # None when the tool that provides the number failed or is not available.
    pending_workloads: int | None
    gpus_allocated: int | None
    gpus_total: int | None
    # The data time the tools report (scenarios have a fixed clock), if any.
    data_as_of: str | None
    not_covered: tuple[str, ...] = ()
    failed: tuple[str, ...] = ()

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "backend": self.backend,
            "simulated": self.simulated,
            "health": self.health,
            "pendingWorkloads": self.pending_workloads,
            "gpusAllocated": self.gpus_allocated,
            "gpusTotal": self.gpus_total,
            "dataAsOf": self.data_as_of,
            "notCovered": list(self.not_covered),
            "failed": list(self.failed),
        }


@dataclass(frozen=True, slots=True)
class Snapshot:
    """The result of one sweep across every cluster."""

    as_of: datetime
    duration_seconds: float
    clusters: tuple[ClusterCard, ...]
    attention: tuple[AttentionItem, ...]

    def to_json(self) -> dict[str, Any]:
        return {
            "asOf": self.as_of.isoformat().replace("+00:00", "Z"),
            "durationMs": round(self.duration_seconds * 1000),
            "clusters": [card.to_json() for card in self.clusters],
            "attention": [item.to_json() for item in self.attention],
        }


def pending_items(cluster: str, queue: dict[str, Any]) -> list[AttentionItem]:
    """High: a pending workload has waited PENDING_HIGH_MINUTES or more."""
    items = []
    for cq in queue["queues"]:
        for job in cq["pending"]:
            wait = job["waitMinutes"]
            if wait < PENDING_HIGH_MINUTES:
                continue
            items.append(
                AttentionItem(
                    id=f"{cluster}:pending:{job['namespace']}/{job['name']}",
                    cluster=cluster,
                    severity="high",
                    rule="pending",
                    title=f"{job['name']} has been pending for {_duration(wait)}",
                    detail=(
                        f"{job['namespace']}/{job['name']} needs {_count(job['gpus'], 'GPU')} "
                        f"in ClusterQueue {cq['name']}"
                    ),
                    question=f"Why is {job['name']} still pending on {cluster}?",
                )
            )
    return items


def utilization_items(cluster: str, usage: dict[str, Any]) -> list[AttentionItem]:
    """Medium: an admitted workload is flagged underutilised by the tool."""
    below, window = usage["underutilizedBelowPercent"], usage["windowMinutes"]
    return [
        AttentionItem(
            id=f"{cluster}:underutilized:{w['namespace']}/{w['workload']}",
            cluster=cluster,
            severity="medium",
            rule="underutilized",
            title=f"{w['workload']} averages {_number(w['avgUtilPercent'])}% GPU utilisation",
            detail=(
                f"{_count(w['gpus'], 'GPU')} in {w['namespace']} on {w['pool']}, under {below}% "
                f"over the last {window} minutes "
                f"({_count(w['idleGpuEquivalents'], 'idle GPU-equivalent')})"
            ),
            question=f"Is {w['workload']} on {cluster} wasting GPUs, and what should we do?",
        )
        for w in usage["workloads"]
        if w["underutilized"]
    ]


def spot_risk_items(cluster: str, risk: dict[str, Any]) -> list[AttentionItem]:
    """Medium: a spot pool's eviction risk band is high."""
    return [
        AttentionItem(
            id=f"{cluster}:spot-risk:{pool['pool']}",
            cluster=cluster,
            severity="medium",
            rule="spot-risk",
            title=f"High spot eviction risk on {pool['pool']}",
            detail=(
                f"{pool['evictions']} evictions across {pool['nodes']} nodes "
                f"in the last {risk['windowHours']} hours"
            ),
            question=f"How exposed are the jobs on {pool['pool']} in {cluster} to spot evictions?",
        )
        for pool in risk["pools"]
        if pool["risk"] == "high"
    ]


def not_ready_items(cluster: str, status: dict[str, Any]) -> list[AttentionItem]:
    """Medium: a node pool has NotReady nodes."""
    items = []
    for pool in status["pools"]:
        nodes = pool["notReadyNodes"]
        if not nodes:
            continue
        first, names = nodes[0]["name"], ", ".join(node["name"] for node in nodes)
        reasons = sorted({node["reason"] for node in nodes if node["reason"]})
        count = f"{len(nodes)} NotReady node" + ("s" if len(nodes) > 1 else "")
        items.append(
            AttentionItem(
                id=f"{cluster}:not-ready:{pool['name']}",
                cluster=cluster,
                severity="medium",
                rule="not-ready",
                title=f"{count} in {pool['name']}",
                detail=f"{names}" + (f" ({', '.join(reasons)})" if reasons else ""),
                question=f"Why is {first} NotReady on {cluster}, and what does it block?",
            )
        )
    return items


_RULES: dict[str, Callable[[str, dict[str, Any]], list[AttentionItem]]] = {
    QUEUE: pending_items,
    UTILIZATION: utilization_items,
    SPOT_RISK: spot_risk_items,
    NODEPOOLS: not_ready_items,
}


def evaluate(
    info: dict[str, Any], outputs: dict[str, ToolOutput]
) -> tuple[ClusterCard, list[AttentionItem]]:
    """Apply the rules to one cluster's tool outputs. info is its list_clusters entry.

    outputs holds the tools in covered_tools(info); a missing one counts as failed.
    """
    cluster = info["name"]
    parsed: dict[str, dict[str, Any]] = {}
    not_covered = [tool for tool in SWEEP_TOOLS if tool not in covered_tools(info)]
    failed: list[str] = []
    for tool in covered_tools(info):
        output = outputs.get(tool)
        if output is None or output.is_error:
            failed.append(tool)
        else:
            try:
                parsed[tool] = json.loads(output.text)
            except json.JSONDecodeError:
                failed.append(tool)

    items: list[AttentionItem] = []
    for tool, data in list(parsed.items()):
        try:
            items += _RULES[tool](cluster, data)
        except (KeyError, TypeError):
            # The output did not have the shape the rule expects.
            _log.warning("sweep rule for %s on %s could not read the output", tool, cluster)
            failed.append(tool)
            del parsed[tool]

    queue, pools = parsed.get(QUEUE), parsed.get(NODEPOOLS)
    card = ClusterCard(
        name=cluster,
        backend=info.get("backend"),
        simulated=bool(info.get("simulated", False)),
        health=_health(items, failed),
        pending_workloads=sum(q["pendingWorkloads"] for q in queue["queues"]) if queue else None,
        gpus_allocated=sum(p["gpuAllocated"] for p in pools["pools"]) if pools else None,
        gpus_total=sum(p["gpuCapacity"] for p in pools["pools"]) if pools else None,
        data_as_of=next((d["asOf"] for d in parsed.values() if "asOf" in d), None),
        not_covered=tuple(not_covered),
        failed=tuple(t for t in SWEEP_TOOLS if t in failed),
    )
    return card, items


async def sweep(
    tools: ToolCaller,
    clusters: Sequence[dict[str, Any]],
    *,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> Snapshot:
    """Call the sweep tools for every cluster at once and apply the rules."""
    start = time.perf_counter()
    with _tracer.start_as_current_span("hpc_ops.sweep") as span:
        span.set_attribute("hpc_ops.sweep.clusters", len(clusters))
        plan = [(info, tool) for info in clusters for tool in covered_tools(info)]
        results = await asyncio.gather(
            *(tools.call(tool, {"cluster": info["name"]}) for info, tool in plan)
        )
        outputs: dict[str, dict[str, ToolOutput]] = {info["name"]: {} for info in clusters}
        for (info, tool), output in zip(plan, results, strict=True):
            outputs[info["name"]][tool] = output
        cards, items = [], []
        for info in clusters:
            card, found = evaluate(info, outputs[info["name"]])
            cards.append(card)
            items += found
        items.sort(key=lambda item: (_SEVERITY_ORDER[item.severity], item.cluster, item.id))
        span.set_attribute("hpc_ops.sweep.items", len(items))
    return Snapshot(
        as_of=now(),
        duration_seconds=time.perf_counter() - start,
        clusters=tuple(cards),
        attention=tuple(items),
    )


def covered_tools(info: dict[str, Any]) -> tuple[str, ...]:
    """The sweep tools that list_clusters does not name as unavailable for a cluster."""
    unavailable = set(info.get("unavailableTools", ()))
    return tuple(tool for tool in SWEEP_TOOLS if tool not in unavailable)


async def list_clusters(tools: ToolCaller) -> list[dict[str, Any]]:
    """Return the clusters the server serves, as list_clusters reports them."""
    output = await tools.call("list_clusters", {})
    if output.is_error:
        raise RuntimeError(f"list_clusters failed: {output.text}")
    clusters: list[dict[str, Any]] = json.loads(output.text)["clusters"]
    return clusters


@dataclass
class FleetSweeper:
    """Runs the sweep on a timer against one long-lived MCP server.

    The first sweep runs at start. If the server dies or a sweep fails, the
    sweeper logs it, keeps the last snapshot and starts a new server on the next
    tick, so one bad sweep never stops the loop.
    """

    server: str
    server_args: tuple[str, ...]
    interval_seconds: float = DEFAULT_INTERVAL_SECONDS
    snapshot: Snapshot | None = None
    last_error: str | None = None
    _task: asyncio.Task[None] | None = field(default=None, init=False, repr=False)

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _run(self) -> None:
        while True:
            try:
                async with McpTools(self.server, self.server_args) as tools:
                    clusters = await list_clusters(tools)
                    while True:
                        self.snapshot = await sweep(tools, clusters)
                        self.last_error = None
                        await asyncio.sleep(self.interval_seconds)
            except asyncio.CancelledError:
                raise
            except Exception as err:  # keep sweeping whatever went wrong
                _log.exception("fleet sweep failed")
                self.last_error = str(err) or type(err).__name__
                await asyncio.sleep(self.interval_seconds)


def _health(items: Sequence[AttentionItem], failed: Sequence[str]) -> Health:
    if failed:
        return "unknown"
    if any(item.severity == "high" for item in items):
        return "attention"
    if items:
        return "warning"
    return "ok"


def _duration(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    if hours == 0:
        return f"{rest} min"
    return f"{hours} h" if rest == 0 else f"{hours} h {rest} min"


def _count(value: float, noun: str) -> str:
    return f"{_number(value)} {noun}" + ("" if value == 1 else "s")


def _number(value: float) -> str:
    return f"{value:g}"
