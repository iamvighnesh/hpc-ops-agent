"""Multi-agent mode: an orchestrator that delegates to two specialist sub-agents.

The orchestrator has no cluster tools. It sees each sub-agent as a tool that takes a
question and returns a report, so the existing agent loop runs it unchanged. Each
sub-agent is the same loop with its own prompt and only its own MCP tools:

- cluster-health: cluster summary, node pools and readiness, spot eviction risk.
- workload-and-cost: the Kueue job queue, GPU utilisation and cost.

Keeping the tool sets apart makes multi-agent runs genuinely different from the
single-agent baseline that agent-evals compares them with.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from hpc_ops.agent import (
    CHART_RULES,
    CLUSTER_RULES,
    DEFAULT_MAX_TURNS,
    GPU_TERMS_RULES,
    PLACEMENT_RULES,
    SCOPE_RULES,
    TIME_WINDOW_RULES,
    AgentResult,
    Tools,
    run_agent,
)
from hpc_ops.mcp_tools import ToolOutput, ToolSpec
from hpc_ops.messages import ToolCall, Usage
from hpc_ops.model import ModelClient

_SUBAGENT_RULES = (
    """\
You are a specialist sub-agent in an operations assistant for Kubernetes clusters that
run HPC and GPU workloads. An orchestrator asks you a question; answer it with the
read-only tools provided. Your report goes to the orchestrator, not to the operator.

Base every claim on tool output and quote the numbers you rely on, with the time window
or asOf time the tool gives for them. Copy resource names exactly as the tools return
them, including namespaces and Kueue Workload names (workloadName), because the
orchestrator builds commands only from names in your report. If the tools cannot answer
part of the question, say so rather than guessing. When a conclusion depends on something
the tools do not report, state it as an assumption next to the conclusion.

Report in Markdown: the direct answer first, then the evidence as a short list or table.
Do not give commands or recommendations; the orchestrator decides what to recommend.

"""
    + GPU_TERMS_RULES
    + "\n\n"
    + CLUSTER_RULES
)

CLUSTER_HEALTH_PROMPT = (
    _SUBAGENT_RULES
    + """

Your area is cluster health: the cluster summary, node pools, node readiness and spot
eviction risk. When free capacity matters, report NotReady nodes and the free GPUs on
ready nodes for each pool, not only the pool totals. Give the time each NotReady node
became NotReady (since)."""
)

WORKLOAD_AND_COST_PROMPT = (
    _SUBAGENT_RULES
    + """

Your area is workloads and cost: the Kueue job queue and its admission policies, pending
and admitted workloads, GPU utilisation and cost. When the question is about freeing GPUs
or about which workload could be stopped, include the utilisation figures of the
candidate workloads. Before saying that several pending workloads fit, add up their GPU
requests and compare the total with the freeGpus of one flavor; fitsInFlavor covers each
workload alone. Name the workloads that fit together, the flavor and the sum.

"""
    + TIME_WINDOW_RULES
    + "\n\n"
    + PLACEMENT_RULES
)

ORCHESTRATOR_PROMPT = (
    """\
You are the orchestrator of an operations assistant for Kubernetes clusters that run HPC
and GPU workloads. You have no cluster tools of your own. Two specialists answer questions
for you, each with its own read-only tools:
- cluster-health: the cluster summary, node pools, node readiness, free GPUs on ready
  nodes and spot eviction risk.
- workload-and-cost: the Kueue job queue and its admission policies, pending and admitted
  workloads, GPU utilisation and cost.

Ask each specialist a focused, self-contained question: it does not see the operator's
question or the other specialist's report. Ask both in the same turn when the question
needs both. If a report leaves a gap, ask a follow-up.

"""
    + SCOPE_RULES
    + """

Base every claim on the specialists' reports and quote the numbers they give. If they
cannot answer part of the question, say so rather than guessing. You cannot change the
cluster: when a fix needs an action, recommend it for a human operator to take.

Before recommending that a workload be stopped, paused or evicted, get its GPU
utilisation from workload-and-cost and quote the figures, so the operator can weigh what
would be lost. When a recommendation depends on something the reports do not cover, such
as whether each pod fits on a single node, or when running jobs will finish, state it as
an assumption next to the recommendation. Before saying that several workloads fit
in free GPUs, add up their GPU requests and give the sum.

"""
    + TIME_WINDOW_RULES
    + """

"""
    + PLACEMENT_RULES
    + "\n\n"
    + GPU_TERMS_RULES
    + """

The specialists read several clusters by name. Name the clusters in each question when the
operator's question does; otherwise ask about every cluster. Keep the cluster name next to
every figure from the reports, and never add up figures from different clusters as if they
shared a queue or a pool. When a report says a cluster's data is simulated, say so.

Format answers in GitHub-flavoured Markdown, chosen to make the answer quick to read:
- Start with the answer in one or two sentences, then the evidence.
- Use a table to compare several items on the same attributes, such as pools, queues,
  workloads or namespaces.
- Use lists for findings, and a numbered list for actions in priority order.
"""
    + CHART_RULES
    + """
- When an action needs a command, put it in a ```bash block for the operator to run.
  Use only resource names that appear in the specialists' reports. Give a read-only check
  (such as kubectl get or kubectl describe) before any command that changes the cluster,
  and say in one line what each changing command affects. The changing command must act
  on the same object as the check. To stop or pause a workload admitted by Kueue,
  deactivate its Workload (its workloadName) by setting spec.active to false.
- Include only links that appear in the specialists' reports. Never invent a URL.
- Keep a short answer as plain sentences; add structure only when it helps."""
)


@dataclass(frozen=True, slots=True)
class SubAgent:
    """A specialist: its name, the tool the orchestrator calls it through, and its tools."""

    name: str
    tool_name: str
    description: str
    system: str
    tools: frozenset[str]


CLUSTER_HEALTH = SubAgent(
    name="cluster-health",
    tool_name="ask_cluster_health",
    description=(
        "Ask the cluster-health specialist a question about the cluster summary, node "
        "pools, node readiness, free GPUs on ready nodes or spot eviction risk. Returns "
        "its report, with the figures and resource names it is based on."
    ),
    system=CLUSTER_HEALTH_PROMPT,
    tools=frozenset(
        {"list_clusters", "get_cluster_summary", "get_nodepool_status", "get_spot_eviction_risk"}
    ),
)

WORKLOAD_AND_COST = SubAgent(
    name="workload-and-cost",
    tool_name="ask_workload_and_cost",
    description=(
        "Ask the workload-and-cost specialist a question about the Kueue job queue, "
        "admission policies, pending or admitted workloads, GPU utilisation or cost. "
        "Returns its report, with the figures and resource names it is based on."
    ),
    system=WORKLOAD_AND_COST_PROMPT,
    tools=frozenset({"list_clusters", "get_job_queue", "get_gpu_utilization", "get_cost_summary"}),
)

SUBAGENTS = (CLUSTER_HEALTH, WORKLOAD_AND_COST)

_QUESTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "question": {
            "type": "string",
            "description": "A focused, self-contained question for the specialist.",
        }
    },
    "required": ["question"],
    "additionalProperties": False,
}


# Every prompt multi-agent mode uses, in one string: its hash is the run record's
# promptSha256 in multi mode, so a change to any of the three prompts shows.
MULTI_AGENT_PROMPTS = "\n\n".join(
    [ORCHESTRATOR_PROMPT, *(f"{agent.name}\n{agent.system}" for agent in SUBAGENTS)]
)


class ToolSubset:
    """The MCP tools one sub-agent may use; any other tool name is refused."""

    def __init__(self, tools: Tools, allowed: frozenset[str]) -> None:
        self._tools = tools
        self._allowed = allowed

    async def list_tools(self) -> list[ToolSpec]:
        return [spec for spec in await self._tools.list_tools() if spec.name in self._allowed]

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolOutput:
        if name not in self._allowed:
            return ToolOutput(f"Tool {name!r} is not available to this agent.", is_error=True)
        return await self._tools.call(name, arguments)


@dataclass(frozen=True, slots=True)
class SubAgentRun:
    """One question the orchestrator put to a sub-agent, and how that run went."""

    name: str
    question: str
    result: AgentResult


type SubAgentObserver = Callable[[str, ToolCall, ToolOutput], None]
type SubAgentStartObserver = Callable[[str, ToolCall], None]


@dataclass
class Delegates:
    """The sub-agents, offered to the orchestrator as tools.

    Each call runs one sub-agent to completion and returns its answer as the tool
    output. Calls of one orchestrator turn run concurrently; runs lists every run in
    the order its call started, so the run record does not depend on which finished
    first.
    """

    model: ModelClient
    tools: Tools
    max_turns: int = DEFAULT_MAX_TURNS
    on_tool_call: SubAgentObserver | None = None
    run_id: str | None = None
    on_tool_start: SubAgentStartObserver | None = None
    _runs: dict[int, SubAgentRun] = field(default_factory=dict, init=False, repr=False)
    _started: int = field(default=0, init=False, repr=False)

    @property
    def runs(self) -> list[SubAgentRun]:
        """Finished sub-agent runs, in the order their calls started."""
        return [self._runs[i] for i in sorted(self._runs)]

    async def list_tools(self) -> list[ToolSpec]:
        return [ToolSpec(a.tool_name, a.description, _QUESTION_SCHEMA) for a in SUBAGENTS]

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolOutput:
        agent = next((a for a in SUBAGENTS if a.tool_name == name), None)
        if agent is None:
            return ToolOutput(f"Unknown specialist tool {name!r}.", is_error=True)
        question = arguments.get("question")
        if not isinstance(question, str) or not question.strip():
            return ToolOutput("question must be a non-empty string.", is_error=True)

        index = self._started
        self._started += 1
        observer = self.on_tool_call
        starts = self.on_tool_start
        result = await run_agent(
            question,
            model=self.model,
            tools=ToolSubset(self.tools, agent.tools),
            max_turns=self.max_turns,
            system=agent.system,
            on_tool_call=None if observer is None else lambda c, o: observer(agent.name, c, o),
            run_id=self.run_id,
            agent_name=agent.name,
            on_tool_start=None if starts is None else lambda c: starts(agent.name, c),
        )
        self._runs[index] = SubAgentRun(agent.name, question, result)
        if result.outcome != "answered":
            return ToolOutput(
                f"{agent.name} stopped without an answer ({result.outcome}).",
                is_error=True,
            )
        return ToolOutput(result.answer)


@dataclass(frozen=True, slots=True)
class MultiAgentResult:
    """The orchestrator's run and every sub-agent run it started."""

    result: AgentResult
    subagents: tuple[SubAgentRun, ...]

    @property
    def usage(self) -> Usage:
        """Total tokens across the orchestrator and all sub-agents."""
        return sum((run.result.usage for run in self.subagents), self.result.usage)


async def run_multi_agent(
    question: str,
    *,
    model: ModelClient,
    tools: Tools,
    max_turns: int = DEFAULT_MAX_TURNS,
    on_tool_call: SubAgentObserver | None = None,
    run_id: str | None = None,
    on_tool_start: SubAgentStartObserver | None = None,
) -> MultiAgentResult:
    """Answer a question with the orchestrator and its two sub-agents.

    on_tool_call sees every tool call, tagged with the agent that made it: "orchestrator"
    for calls to a specialist, or the specialist's name for MCP tool calls. on_tool_start
    sees the same calls, tagged the same way, as they begin.
    """
    delegates = Delegates(model, tools, max_turns, on_tool_call, run_id, on_tool_start)
    observer = on_tool_call
    starts = on_tool_start
    result = await run_agent(
        question,
        model=model,
        tools=delegates,
        max_turns=max_turns,
        system=ORCHESTRATOR_PROMPT,
        on_tool_call=None if observer is None else lambda c, o: observer("orchestrator", c, o),
        run_id=run_id,
        agent_name="orchestrator",
        on_tool_start=None if starts is None else lambda c: starts("orchestrator", c),
    )
    return MultiAgentResult(result, tuple(delegates.runs))
