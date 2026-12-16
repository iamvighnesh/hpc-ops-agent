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
class Usage:
    """Tokens used by one or more model calls."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cache_read_input_tokens + other.cache_read_input_tokens,
            self.cache_creation_input_tokens + other.cache_creation_input_tokens,
        )


@dataclass(frozen=True, slots=True)
class AssistantMessage:
    """One model response.

    provider_content holds the provider's raw response blocks. Only the model client
    that produced it reads it, to send the turn back unchanged on the next request.
    Anthropic needs this for thinking blocks and fallback blocks.
    model is the model that actually answered, which differs from the requested model
    when a provider falls back to another one."""

    text: str
    tool_calls: tuple[ToolCall, ...] = ()
    stop: StopReason = "end_turn"
    usage: Usage = Usage()
    model: str = ""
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
