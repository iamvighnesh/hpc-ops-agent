"""Connection to the hpc-ops MCP server over stdio."""

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Self

from mcp import Client, MCPError, StdioServerParameters
from mcp.types import TextContent

_KUBERNETES_VARIABLES = frozenset(
    {"KUBECONFIG", "KUBERNETES_SERVICE_HOST", "KUBERNETES_SERVICE_PORT"}
)


class ServerStartError(RuntimeError):
    """The MCP server process exited before the session started.

    The server writes its own reason to stderr, which the agent's terminal shows,
    for example a kubeconfig it could not load.
    """


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """A tool the model can call, in a provider-neutral shape."""

    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ToolOutput:
    """The text a tool call returns to the model, and whether it failed."""

    text: str
    is_error: bool = False


def server_environment(env: Mapping[str, str] = os.environ) -> dict[str, str]:
    """Return the variables to pass to the server process on top of the safe ones.

    The stdio client starts the server with only a few safe variables, such as PATH
    and HOME. Three more groups are passed on:
    - OTEL_* lets the server export its spans to the same collector as the agent;
      the trace context itself travels in each request's _meta.
    - KUBECONFIG lets the kube backend read the same cluster as kubectl in the
      agent's shell, instead of falling back to ~/.kube/config.
    - KUBERNETES_SERVICE_HOST and _PORT, which Kubernetes sets in every pod, let the
      kube backend find the API server of the cluster it runs in.
    """
    return {
        name: value
        for name, value in env.items()
        if name.startswith("OTEL_") or name in _KUBERNETES_VARIABLES
    }


class McpTools:
    """Starts the MCP server as a subprocess and exposes its tools.

    Use it as an async context manager so the server process is always stopped:

        async with McpTools("mcp-server/bin/hpc-ops-mcp") as tools:
            specs = await tools.list_tools()
            output = await tools.call("get_job_queue", {})
    """

    def __init__(self, command: str, args: Sequence[str] = ()) -> None:
        params = StdioServerParameters(command=command, args=list(args), env=server_environment())
        self._client = Client(params)

    async def __aenter__(self) -> Self:
        try:
            await self._client.__aenter__()
        except* MCPError as group:
            raise ServerStartError(
                "the MCP server exited before the session started; its error is above"
            ) from group
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            await self._client.__aexit__(exc_type, exc, tb)
        except BaseExceptionGroup as group:
            # The client runs the server in nested task groups, which wrap an error
            # raised inside the async with block in ExceptionGroups. When that error is
            # the only one, raise it unwrapped, so callers can catch it by type, such as
            # anthropic.AnthropicError.
            _, others = group.split(lambda err: err is exc)
            if exc is not None and others is None:
                raise exc from None
            raise

    async def list_tools(self) -> list[ToolSpec]:
        """Return every tool the server offers, following pagination."""
        specs: list[ToolSpec] = []
        cursor: str | None = None
        while True:
            result = await self._client.list_tools(cursor=cursor)
            specs.extend(
                ToolSpec(
                    name=tool.name,
                    description=tool.description or "",
                    input_schema=tool.input_schema,
                )
                for tool in result.tools
            )
            cursor = result.next_cursor
            if cursor is None:
                return specs

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolOutput:
        """Call a tool and return its text.

        Errors come back as a ToolOutput with is_error set, never as an exception, so the
        agent loop can show them to the model and let it correct the call.
        """
        try:
            result = await self._client.call_tool(name, arguments)
        except MCPError as err:
            return ToolOutput(text=f"MCP error: {err}", is_error=True)
        text = "\n".join(block.text for block in result.content if isinstance(block, TextContent))
        return ToolOutput(text=text, is_error=result.is_error)
