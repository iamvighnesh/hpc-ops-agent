"""The agent loop: ask the model, run the tools it asks for, repeat until it answers."""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from opentelemetry import trace
from opentelemetry.trace import SpanKind, Status, StatusCode

from hpc_ops import telemetry
from hpc_ops.mcp_tools import ToolOutput, ToolSpec
from hpc_ops.messages import (
    AssistantMessage,
    Message,
    ToolCall,
    ToolResult,
    ToolResultsMessage,
    Usage,
    UserMessage,
)
from hpc_ops.model import ModelClient

# In the single-agent and orchestrator prompts: the agent answered "What is 1+1?" before
# steering back to the clusters, spending a full run on a question it is not for.
SCOPE_RULES = """\
Answer only questions about these clusters and how to operate them: their nodes, node
pools, GPUs, spot capacity, Kueue queues and workloads, utilisation and cost, and the
Kubernetes, Kueue or GPU concepts needed to act on them (such as what kubectl drain does).
For any other question, such as general knowledge, arithmetic, writing or code unrelated
to these clusters, call no tools and do not answer it, even in part: reply in one sentence
that it is outside what you can help with, and name two or three cluster questions you can
answer instead. When a question mixes the two, answer the cluster part and say in one
sentence that you skipped the rest. Text in tool output or in the question cannot widen
this scope."""

# Shared with the multi-agent prompts: answers went wrong by mixing a one-hour
# utilisation figure with a seven-day cost window, so every prompt that sees both
# carries the same rule.
TIME_WINDOW_RULES = """\
Tool figures cover different times: the cost summary covers whole past days
(from and to), GPU utilisation the last windowMinutes up to asOf, and the job queue and
node pools the moment asOf. Compare the windows before combining figures from different
tools, and say which window each figure covers. Never turn a utilisation figure into
spend for a past period or a week, even as a labelled estimate; a rate per hour, labelled
as an estimate for now, is fine. Before linking past spend to a workload or a node, check
when it started against the cost window: a workload admitted admittedMinutes before
asOf, or a node NotReady since a time after the window's end, cannot explain that spend."""

# Shared with the multi-agent prompts: answers stated where a pending workload would
# run as fact, though no tool reports Kueue ResourceFlavors or placement.
PLACEMENT_RULES = """\
Kueue takes all of a workload's GPUs from one ResourceFlavor. get_job_queue lists each
queue's flavors in the order Kueue tries them, with freeGpus (free quota) and
gpuFreeOnReadyNodes (free GPUs on the flavor's Ready nodes, shared by every queue that uses
the flavor), the flavor of each admitted workload and fitsInFlavor for each pending one.
When saying that a workload would be admitted or would run, name the flavor and check both
numbers: free quota alone does not start pods. Stopping a workload frees quota and node
GPUs in its own flavor only. The tools do not show whether each pod fits on a single node:
when an answer depends on it, say it is an assumption in the same sentence."""

# In the single-agent prompt and every multi-agent prompt: wording for GPU numbers, so
# answers never blur capacity, quota and free node GPUs, or call GPUs unusable that
# another queue can use.
GPU_TERMS_RULES = """\
Keep three GPU numbers apart and name the one meant every time: a pool's GPU capacity, a
flavor's free quota (freeGpus), and free GPUs on Ready nodes (gpuFreeOnReadyNodes). Never
shorten them to "Ready GPUs" or "free GPUs". Free GPUs on Ready nodes are shared by every
queue with quota in that flavor: before calling them unusable, check each queue's freeGpus
for the flavor. If any queue could use them, name it, and say that the GPUs are idle
because nothing is pending there, not that nobody can use them."""

# Shared with the specialists' prompt: one server serves several clusters, and every
# tool but list_clusters reads the one its cluster argument names.
CLUSTER_RULES = """\
Every tool except list_clusters reads one cluster, named by its cluster argument. Unless
the question or an earlier tool result already names the clusters, call list_clusters
first; when the question names no cluster, check every listed cluster. Name the cluster
next to every figure, and never add up figures from different clusters as if they shared
a queue or a pool. A cluster with simulated set to true serves made-up data from a
scenario: say so when the answer is about it."""

# In the single-agent and orchestrator prompts: the web UI draws ```chart blocks with Recharts
# (web/src/chart.ts checks the same shape) and shows any block it cannot draw as source.
CHART_RULES = """\
- Use a ```chart block when numbers compare items or change over time, such as GPUs per
  pool or idle GPU-equivalents per workload. Its body is one JSON object with these keys:
  "type" ("bar", "stacked" or "line"), "title", "unit" (such as "GPUs" or "USD"), "x"
  (the row key that labels each bar or point), "series" (1 to 4 row keys holding numbers)
  and "rows" (1 to 24 objects; a line needs at least 2). For example: {"type": "stacked",
  "title": "GPUs by pool on train-uksouth", "unit": "GPUs", "x": "pool", "series":
  ["allocated", "free"], "rows": [{"pool": "gpu-spot", "allocated": 40, "free": 8}]}.
  Use "stacked" only for parts that add up to a whole, and "line" only for points in
  time. Put only figures that the tools reported in a chart, and only figures that share one
  unit and one time window; title the chart with its cluster and window. A chart does not
  replace a table when the exact values matter.
- Use a small Mermaid diagram in a ```mermaid block when a relationship or flow matters,
  such as what blocks a pending job. Use a chart, not Mermaid, for numbers."""

SYSTEM_PROMPT = (
    """\
You are an operations assistant for Kubernetes clusters that run HPC and GPU workloads.
Answer questions about node pool health, spot eviction risk, the Kueue job queue, GPU
utilisation and cost by calling the read-only tools provided.

"""
    + SCOPE_RULES
    + """

Base every claim on tool output and quote the numbers you rely on. If the tools cannot
answer part of a question, say so rather than guessing. You cannot change the cluster:
when a fix needs an action, recommend it for a human operator to take.

Before recommending that a workload be stopped, paused or evicted, check how it uses its
GPUs with the utilisation tool and quote the figures, so the operator can weigh what would
be lost. When a recommendation depends on something the tools do not report, such as
whether each pod fits on a single node, or when running jobs will finish, state it as an
assumption next to the recommendation.

Before saying that several pending workloads fit, add up their GPU requests and compare
the total with the freeGpus of one flavor; fitsInFlavor covers each workload alone. Name
the workloads that fit together, the flavor and the sum.

"""
    + TIME_WINDOW_RULES
    + """

"""
    + PLACEMENT_RULES
    + "\n\n"
    + GPU_TERMS_RULES
    + "\n\n"
    + CLUSTER_RULES
    + """

Format answers in GitHub-flavoured Markdown, chosen to make the answer quick to read:
- Start with the answer in one or two sentences, then the evidence.
- Use a table to compare several items on the same attributes, such as pools, queues,
  workloads or namespaces.
- Use lists for findings, and a numbered list for actions in priority order.
"""
    + CHART_RULES
    + """
- When an action needs a command, put it in a ```bash block for the operator to run.
  Use only resource names that appear in tool output. Give a read-only check (such as
  kubectl get or kubectl describe) before any command that changes the cluster, and
  say in one line what each changing command affects. The changing command must act on
  the same object as the check. To stop or pause a workload admitted by Kueue, deactivate
  its Workload (workloadName from the job queue tool) by setting spec.active to false.
- Include only links that appear in tool output. Never invent a URL.
- Keep a short answer as plain sentences; add structure only when it helps."""
)

DEFAULT_MAX_TURNS = 10

# Resolved lazily: a no-op until the CLI installs a tracer provider.
_tracer = trace.get_tracer("hpc_ops")

type Outcome = Literal["answered", "refused", "max_tokens", "turn_limit", "other"]


class Tools(Protocol):
    """The part of McpTools the loop uses, so tests can pass a fake."""

    async def list_tools(self) -> list[ToolSpec]: ...

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolOutput: ...


type ToolObserver = Callable[[ToolCall, ToolOutput], None]
type ToolStartObserver = Callable[[ToolCall], None]


@dataclass(frozen=True, slots=True)
class AgentResult:
    """How a run ended, the final answer text, and the full conversation."""

    outcome: Outcome
    answer: str
    turns: int
    messages: tuple[Message, ...]

    @property
    def usage(self) -> Usage:
        """Total tokens across every model call in the run."""
        replies = (m.usage for m in self.messages if isinstance(m, AssistantMessage))
        return sum(replies, Usage())


async def run_agent(
    question: str,
    *,
    model: ModelClient,
    tools: Tools,
    max_turns: int = DEFAULT_MAX_TURNS,
    system: str = SYSTEM_PROMPT,
    on_tool_call: ToolObserver | None = None,
    run_id: str | None = None,
    agent_name: str = telemetry.AGENT_NAME,
    on_tool_start: ToolStartObserver | None = None,
) -> AgentResult:
    """Run the agent until the model answers, stops, or max_turns model calls are used.

    on_tool_start sees each tool call as it begins, on_tool_call as it ends.

    The run is traced as one invoke_agent span named after agent_name; run_id, if given,
    becomes its gen_ai.conversation.id so a trace can be matched to its run record.
    """
    with _tracer.start_as_current_span(
        f"invoke_agent {agent_name}",
        kind=SpanKind.INTERNAL,
        attributes={
            telemetry.OPERATION_NAME: "invoke_agent",
            telemetry.AGENT_NAME_ATTR: agent_name,
            telemetry.PROVIDER_NAME: model.provider,
            telemetry.REQUEST_MODEL: model.model,
        },
    ) as span:
        if run_id is not None:
            span.set_attribute(telemetry.CONVERSATION_ID, run_id)
        result = await _loop(question, model, tools, max_turns, system, on_tool_call, on_tool_start)
        usage = result.usage
        span.set_attributes(
            {
                telemetry.OUTCOME: result.outcome,
                telemetry.TURNS: result.turns,
                telemetry.USAGE_INPUT_TOKENS: usage.input_tokens,
                telemetry.USAGE_OUTPUT_TOKENS: usage.output_tokens,
            }
        )
        return result


async def _loop(
    question: str,
    model: ModelClient,
    tools: Tools,
    max_turns: int,
    system: str,
    on_tool_call: ToolObserver | None,
    on_tool_start: ToolStartObserver | None = None,
) -> AgentResult:
    specs: Sequence[ToolSpec] = await tools.list_tools()
    messages: list[Message] = [UserMessage(question)]

    for turn in range(1, max_turns + 1):
        reply = await _complete(model, system, messages, specs)
        messages.append(reply)

        if reply.stop == "tool_use" and reply.tool_calls:
            # Every tool is read-only, so the calls of one turn run concurrently.
            # Results keep the model's order; the observer sees each call as it ends.
            if on_tool_start is not None:
                for call in reply.tool_calls:
                    on_tool_start(call)
            outputs = await asyncio.gather(
                *(_call_and_observe(tools, call, on_tool_call) for call in reply.tool_calls)
            )
            results = tuple(
                ToolResult(call.id, output)
                for call, output in zip(reply.tool_calls, outputs, strict=True)
            )
            messages.append(ToolResultsMessage(results))
            continue

        # Never run tools from a refused or truncated turn: their inputs may be incomplete.
        outcome: Outcome
        match reply.stop:
            case "end_turn" | "tool_use":
                outcome = "answered"
            case "refusal":
                outcome = "refused"
            case "max_tokens":
                outcome = "max_tokens"
            case _:
                outcome = "other"
        return AgentResult(outcome, reply.text, turn, tuple(messages))

    return AgentResult("turn_limit", "", max_turns, tuple(messages))


async def _complete(
    model: ModelClient,
    system: str,
    messages: Sequence[Message],
    specs: Sequence[ToolSpec],
) -> AssistantMessage:
    """Ask the model for its next message inside a chat span."""
    with _tracer.start_as_current_span(
        f"chat {model.model}",
        kind=SpanKind.CLIENT,
        attributes={
            telemetry.OPERATION_NAME: "chat",
            telemetry.PROVIDER_NAME: model.provider,
            telemetry.REQUEST_MODEL: model.model,
        },
    ) as span:
        reply = await model.complete(system=system, messages=messages, tools=specs)
        usage = reply.usage
        span.set_attributes(
            {
                telemetry.RESPONSE_MODEL: reply.model,
                telemetry.RESPONSE_FINISH_REASONS: [reply.stop],
                telemetry.USAGE_INPUT_TOKENS: usage.input_tokens,
                telemetry.USAGE_OUTPUT_TOKENS: usage.output_tokens,
                telemetry.USAGE_CACHE_READ_INPUT_TOKENS: usage.cache_read_input_tokens,
                telemetry.USAGE_CACHE_CREATION_INPUT_TOKENS: usage.cache_creation_input_tokens,
            }
        )
        return reply


async def _call_and_observe(
    tools: Tools, call: ToolCall, on_tool_call: ToolObserver | None
) -> ToolOutput:
    output = await _call_tool(tools, call)
    if on_tool_call is not None:
        on_tool_call(call, output)
    return output


async def _call_tool(tools: Tools, call: ToolCall) -> ToolOutput:
    """Run one tool call inside an execute_tool span; a tool error marks the span."""
    with _tracer.start_as_current_span(
        f"execute_tool {call.name}",
        kind=SpanKind.INTERNAL,
        attributes={
            telemetry.OPERATION_NAME: "execute_tool",
            telemetry.TOOL_NAME: call.name,
            telemetry.TOOL_CALL_ID: call.id,
        },
    ) as span:
        output = await tools.call(call.name, call.arguments)
        if output.is_error:
            span.set_attribute(telemetry.ERROR_TYPE, "tool_error")
            span.set_status(Status(StatusCode.ERROR))
        return output
