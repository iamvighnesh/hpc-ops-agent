"""ModelClient for Claude models through the Anthropic API."""

from collections.abc import Sequence
from typing import cast

from anthropic import AnthropicError, AsyncAnthropic, OpenTelemetryOptions, omit
from anthropic.types.beta import (
    BetaCacheControlEphemeralParam,
    BetaContentBlock,
    BetaContentBlockParam,
    BetaMessage,
    BetaMessageParam,
    BetaTextBlockParam,
    BetaToolParam,
    BetaToolResultBlockParam,
)

from hpc_ops.mcp_tools import ToolSpec
from hpc_ops.messages import (
    AssistantMessage,
    Message,
    StopReason,
    ToolCall,
    ToolResultsMessage,
    Usage,
    UserMessage,
)
from hpc_ops.model import Effort

DEFAULT_MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"

DEFAULT_EFFORT: Effort = "high"

# Prompt caching uses the default 5-minute TTL: the turns of one question are seconds
# apart, and the 1-hour TTL doubles the price of each cache write.
EPHEMERAL: BetaCacheControlEphemeralParam = {"type": "ephemeral"}

# The SDK's own spans stay on: they record retries and HTTP status under our chat span,
# without prompt or answer content. Propagation is off so trace ids are not sent to the
# API in request headers. Passing this option also makes the SDK ignore the
# ANTHROPIC_OPEN_TELEMETRY* environment variables, so content cannot be turned on there.
OPEN_TELEMETRY: OpenTelemetryOptions = {
    "propagation": False,
    "traces": {"enabled": True, "content_mode": "metadata_only"},
}


class AnthropicModel:
    """Calls Claude with adaptive thinking, explicit effort and server-side refusal fallback.

    With prompt_cache on (the default), each request carries two cache breakpoints:
    one on the system prompt, which caches the tool definitions and the system prompt
    together, and the request-level automatic breakpoint, which caches the conversation
    so far. Later turns of the same question then read the earlier prefix from the cache.

    Credentials come from the SDK's default chain: ANTHROPIC_API_KEY, or a profile
    created with `ant auth login`.
    """

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        *,
        effort: Effort = DEFAULT_EFFORT,
        max_tokens: int = 16000,
        prompt_cache: bool = True,
        client: AsyncAnthropic | None = None,
    ) -> None:
        self._model = model
        self._effort: Effort = effort
        self._max_tokens = max_tokens
        self._prompt_cache = prompt_cache
        if client is None:
            client = AsyncAnthropic(open_telemetry=OPEN_TELEMETRY)
        self._client = client

    @property
    def model(self) -> str:
        return self._model

    @property
    def provider(self) -> str:
        return "anthropic"

    @property
    def prompt_cache(self) -> bool:
        return self._prompt_cache

    async def complete(
        self,
        *,
        system: str,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
    ) -> AssistantMessage:
        api_system: str | list[BetaTextBlockParam] = system
        if self._prompt_cache:
            api_system = [{"type": "text", "text": system, "cache_control": EPHEMERAL}]
        try:
            async with self._client.beta.messages.stream(
                model=self._model,
                max_tokens=self._max_tokens,
                system=api_system,
                cache_control=EPHEMERAL if self._prompt_cache else omit,
                messages=to_api_messages(messages),
                tools=[to_api_tool(spec) for spec in tools],
                thinking={"type": "adaptive"},
                output_config={"effort": self._effort},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            ) as stream:
                response = await stream.get_final_message()
        except TypeError as err:
            # What the SDK raises when it finds no credentials, before any request.
            if "authentication method" not in str(err):
                raise
            raise AnthropicError(
                "no Anthropic credentials: set ANTHROPIC_API_KEY or run `ant auth login`"
            ) from err
        return from_api_message(response)


def to_api_tool(spec: ToolSpec) -> BetaToolParam:
    return {
        "name": spec.name,
        "description": spec.description,
        "input_schema": spec.input_schema,
    }


def to_api_messages(messages: Sequence[Message]) -> list[BetaMessageParam]:
    api_messages: list[BetaMessageParam] = []
    for message in messages:
        match message:
            case UserMessage(text=text):
                api_messages.append({"role": "user", "content": text})
            case AssistantMessage(provider_content=content) if content is not None:
                # Replay the blocks exactly as the API returned them, including thinking
                # and fallback blocks. The SDK serialises its own response objects.
                blocks = cast(list[BetaContentBlockParam], list(cast(tuple[object, ...], content)))
                api_messages.append({"role": "assistant", "content": blocks})
            case AssistantMessage():
                raise ValueError("AssistantMessage was not produced by AnthropicModel")
            case ToolResultsMessage(results=results):
                api_messages.append(
                    {
                        "role": "user",
                        "content": [
                            BetaToolResultBlockParam(
                                type="tool_result",
                                tool_use_id=result.call_id,
                                content=result.output.text,
                                is_error=result.output.is_error,
                            )
                            for result in results
                        ],
                    }
                )
    return api_messages


def from_api_message(response: BetaMessage) -> AssistantMessage:
    content: tuple[BetaContentBlock, ...] = tuple(response.content)
    text = "".join(block.text for block in content if block.type == "text")
    tool_calls = tuple(
        ToolCall(id=block.id, name=block.name, arguments=dict(block.input))
        for block in content
        if block.type == "tool_use"
    )

    usage = response.usage
    return AssistantMessage(
        text=text,
        tool_calls=tool_calls,
        stop=_stop_reason(response.stop_reason),
        usage=Usage(
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_input_tokens=usage.cache_read_input_tokens or 0,
            cache_creation_input_tokens=usage.cache_creation_input_tokens or 0,
        ),
        model=response.model,
        provider_content=content,
    )


def _stop_reason(reason: str | None) -> StopReason:
    match reason:
        case "end_turn" | "tool_use" | "max_tokens" | "refusal":
            return reason
        case _:
            return "other"
