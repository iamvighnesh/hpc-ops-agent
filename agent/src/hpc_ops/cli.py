"""Command-line entry point for hpc-ops."""

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

import anthropic

from hpc_ops import __version__
from hpc_ops.agent import DEFAULT_MAX_TURNS, run_agent
from hpc_ops.anthropic_model import DEFAULT_MODEL, AnthropicModel
from hpc_ops.mcp_tools import McpTools, ToolOutput
from hpc_ops.messages import ToolCall

SERVER_ENV = "HPC_OPS_MCP_SERVER"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hpc-ops",
        description="Ask operations questions about an HPC or GPU cluster.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command")

    ask = commands.add_parser("ask", help="ask the agent one question")
    ask.add_argument("question", help="the question, in quotes")
    ask.add_argument(
        "--server",
        default=os.environ.get(SERVER_ENV),
        help=f"path to the hpc-ops MCP server binary (default: ${SERVER_ENV})",
    )
    ask.add_argument("--scenario", default="default", help="fake-backend scenario to serve")
    ask.add_argument("--model", default=DEFAULT_MODEL, help="Claude model id")
    ask.add_argument(
        "--effort",
        default="high",
        choices=["low", "medium", "high", "xhigh", "max"],
        help="model effort level",
    )
    ask.add_argument("--max-turns", type=int, default=DEFAULT_MAX_TURNS)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command != "ask":
        parser.print_help()
        return 0
    if not args.server or not Path(args.server).is_file():
        parser.error(
            f"MCP server binary not found ({args.server!r}). Build it with "
            "`go build -o bin/hpc-ops-mcp ./cmd/server` in mcp-server/, then pass "
            f"--server or set {SERVER_ENV}."
        )
    try:
        return asyncio.run(_ask(args))
    except anthropic.AnthropicError as err:
        print(f"hpc-ops: model call failed: {err}", file=sys.stderr)
        return 2


async def _ask(args: argparse.Namespace) -> int:
    model = AnthropicModel(args.model, effort=args.effort)
    async with McpTools(args.server, ["-scenario", args.scenario]) as tools:
        result = await run_agent(
            args.question,
            model=model,
            tools=tools,
            max_turns=args.max_turns,
            on_tool_call=_print_tool_call,
        )
    if result.answer:
        print(result.answer)
    if result.outcome != "answered":
        print(f"hpc-ops: stopped after {result.turns} turns: {result.outcome}", file=sys.stderr)
        return 1
    return 0


def _print_tool_call(call: ToolCall, output: ToolOutput) -> None:
    status = "error" if output.is_error else "ok"
    print(f"-> {call.name} {json.dumps(call.arguments)} [{status}]", file=sys.stderr)
