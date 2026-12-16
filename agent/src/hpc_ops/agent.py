"""The agent loop: ask the model, run the tools it asks for, repeat until it answers."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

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

SYSTEM_PROMPT = """\
You are an operations assistant for a Kubernetes cluster that runs HPC and GPU workloads.
Answer questions about node pool health, spot eviction risk, the Kueue job queue, GPU
utilisation and cost by calling the read-only tools provided.

Base every claim on tool output and quote the numbers you rely on. If the tools cannot
answer part of a question, say so rather than guessing. You cannot change the cluster:
when a fix needs an action, recommend it for a human operator to take.

Before recommending that a workload be stopped, paused or evicted, check how it uses its
GPUs with the utilisation tool and quote the figures, so the operator can weigh what would
be lost. When a recommendation depends on something the tools do not report, such as
whether a job can be placed across node pools, or when running jobs will finish, state it
as an assumption next to the recommendation.

The cluster data comes from a simulated scenario. Say so if the question is about a
real production system.

Format answers in GitHub-flavoured Markdown, chosen to make the answer quick to read:
- Start with the answer in one or two sentences, then the evidence.
- Use a table to compare several items on the same attributes, such as pools, queues,
  workloads or namespaces.
- Use lists for findings, and a numbered list for actions in priority order.
- Use a small Mermaid diagram in a ```mermaid block when a relationship or flow matters,
  such as what blocks a pending job. Use a Mermaid xychart for a trend over several
  points in time.
- When an action needs a command, put it in a ```bash block for the operator to run.
  Use only resource names that appear in tool output. Give a read-only check (such as
  kubectl get or kubectl describe) before any command that changes the cluster, and
  say in one line what each changing command affects.
- Include only links that appear in tool output. Never invent a URL.
- Keep a short answer as plain sentences; add structure only when it helps."""

DEFAULT_MAX_TURNS = 10

type Outcome = Literal["answered", "refused", "max_tokens", "turn_limit", "other"]


class Tools(Protocol):
    """The part of McpTools the loop uses, so tests can pass a fake."""

    async def list_tools(self) -> list[ToolSpec]: ...

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolOutput: ...


type ToolObserver = Callable[[ToolCall, ToolOutput], None]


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
) -> AgentResult:
    """Run the agent until the model answers, stops, or max_turns model calls are used."""
    specs: Sequence[ToolSpec] = await tools.list_tools()
    messages: list[Message] = [UserMessage(question)]

    for turn in range(1, max_turns + 1):
        reply = await model.complete(system=system, messages=messages, tools=specs)
        messages.append(reply)

        if reply.stop == "tool_use" and reply.tool_calls:
            results: list[ToolResult] = []
            for call in reply.tool_calls:
                output = await tools.call(call.name, call.arguments)
                if on_tool_call is not None:
                    on_tool_call(call, output)
                results.append(ToolResult(call.id, output))
            messages.append(ToolResultsMessage(tuple(results)))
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
