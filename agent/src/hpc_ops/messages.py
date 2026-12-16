"""Provider-neutral conversation types shared by the agent loop and model clients."""

from dataclasses import dataclass, field
from typing import Any, Literal

from hpc_ops.mcp_tools import ToolOutput

StopReason = Literal["end_turn", "tool_use", "max_tokens", "refusal", "other"]


@dataclass(frozen=True, slots=True)
class UserMessage:
    """A question or instruction from the person using the agent."""

    text: str


@dataclass(frozen=True, slots=True)
class ToolCall:
    """A request from the model to run one tool."""

    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True, slots=True)
class AssistantMessage:
    """One model response.

    provider_content holds the provider's raw response blocks. Only the model client
    that produced it reads it, to send the turn back unchanged on the next request.
    Anthropic needs this for thinking blocks and fallback blocks.
    """

    text: str
    tool_calls: tuple[ToolCall, ...] = ()
    stop: StopReason = "end_turn"
    provider_content: object = field(default=None, repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class ToolResult:
    """The output of one tool call, matched to the call by its id."""

    call_id: str
    output: ToolOutput


@dataclass(frozen=True, slots=True)
class ToolResultsMessage:
    """The results of every tool call in the previous assistant message."""

    results: tuple[ToolResult, ...]


type Message = UserMessage | AssistantMessage | ToolResultsMessage
