"""Connection to the hpc-ops MCP server over stdio."""

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Self

from mcp import Client, MCPError, StdioServerParameters
from mcp.types import TextContent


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


def otel_environment(env: Mapping[str, str] = os.environ) -> dict[str, str]:
    """Return the OTEL_* variables to pass to the server process.

    The stdio client starts the server with only a few safe variables, such as PATH.
    Passing the OpenTelemetry ones on lets the server export its spans to the same
    collector as the agent; the trace context itself travels in each request's _meta.
    """
    return {name: value for name, value in env.items() if name.startswith("OTEL_")}


class McpTools:
    """Starts the MCP server as a subprocess and exposes its tools.

    Use it as an async context manager so the server process is always stopped:

        async with McpTools("mcp-server/bin/hpc-ops-mcp") as tools:
            specs = await tools.list_tools()
            output = await tools.call("get_job_queue", {})
    """

    def __init__(self, command: str, args: Sequence[str] = ()) -> None:
        params = StdioServerParameters(command=command, args=list(args), env=otel_environment())
        self._client = Client(params)

    async def __aenter__(self) -> Self:
        await self._client.__aenter__()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self._client.__aexit__(exc_type, exc, tb)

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
