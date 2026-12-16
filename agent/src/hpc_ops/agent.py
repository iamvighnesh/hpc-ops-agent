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

The cluster data comes from a simulated scenario. Say so if the question is about a
real production system."""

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
