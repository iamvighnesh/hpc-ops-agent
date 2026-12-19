"""The interface every model provider implements, and a scripted fake for tests."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

from hpc_ops.mcp_tools import ToolSpec
from hpc_ops.messages import AssistantMessage, Message

# Effort levels a run can ask for. Providers map them to their own setting; the
# Anthropic client passes them through as output_config.effort.
type Effort = Literal["low", "medium", "high", "xhigh", "max"]


class ModelClient(Protocol):
    """Sends a conversation to a model and returns its next message."""

    @property
    def model(self) -> str:
        """The model identifier, recorded with every run."""
        ...

    @property
    def provider(self) -> str:
        """The provider name used in traces, such as "anthropic"."""
        ...

    async def complete(
        self,
        *,
        system: str,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
    ) -> AssistantMessage:
        """Return the model's response to the conversation so far."""
        ...


@dataclass(frozen=True, slots=True)
class Request:
    """What a FakeModel was asked, kept so tests can assert on it."""

    system: str
    messages: tuple[Message, ...]
    tools: tuple[ToolSpec, ...]


@dataclass
class FakeModel:
    """A ModelClient that returns scripted replies in order, for tests."""

    replies: list[AssistantMessage]
    model: str = "fake"
    provider: str = "fake"
    requests: list[Request] = field(default_factory=list)

    async def complete(
        self,
        *,
        system: str,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
    ) -> AssistantMessage:
        self.requests.append(Request(system, tuple(messages), tuple(tools)))
        if not self.replies:
            raise AssertionError("FakeModel has no scripted replies left")
        return self.replies.pop(0)
