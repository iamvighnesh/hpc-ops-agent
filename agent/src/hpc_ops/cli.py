"""Command-line entry point for hpc-ops."""

import argparse
import asyncio
import json
import os
import sys
import time
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args

import anthropic
from opentelemetry import trace

from hpc_ops import __version__
from hpc_ops.agent import DEFAULT_MAX_TURNS, SYSTEM_PROMPT, run_agent
from hpc_ops.anthropic_model import DEFAULT_EFFORT, DEFAULT_MODEL, AnthropicModel, Effort
from hpc_ops.mcp_tools import McpTools, ServerStartError, ToolOutput
from hpc_ops.messages import ToolCall
from hpc_ops.run_record import RunSettings, append_record, build_record, current_provenance
from hpc_ops.subagents import MULTI_AGENT_PROMPTS, run_multi_agent
from hpc_ops.telemetry import build_tracer_provider

SERVER_ENV = "HPC_OPS_MCP_SERVER"
DEFAULT_SCENARIO = "default"
DEFAULT_RECORD = Path("runs/runs.jsonl")


def positive_int(value: str) -> int:
    """argparse type for integers of at least 1."""
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, got {number}")
    return number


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
    ask.add_argument(
        "--backend",
        choices=["fake", "kube"],
        default="fake",
        help="fake: an embedded scenario; kube: the cluster in the kubeconfig",
    )
    ask.add_argument(
        "--scenario",
        help=f"scenario the fake backend serves (default: {DEFAULT_SCENARIO})",
    )
    ask.add_argument(
        "--kubeconfig",
        help="kubeconfig for the kube backend (default: $KUBECONFIG, then ~/.kube/config)",
    )
    ask.add_argument(
        "--cluster-name",
        help="cluster name the kube backend reports (default: the kubeconfig context name)",
    )
    ask.add_argument(
        "--pool-label",
        help="node label that names a node's pool on the kube backend "
        "(default: karpenter.sh/nodepool)",
    )
    ask.add_argument("--model", default=DEFAULT_MODEL, help="Claude model id")
    ask.add_argument(
        "--effort",
        default=DEFAULT_EFFORT,
        choices=get_args(Effort.__value__),
        help="model effort level",
    )
    ask.add_argument(
        "--mode",
        choices=["single", "multi"],
        default="single",
        help="single: one agent with every tool; multi: an orchestrator and two sub-agents",
    )
    ask.add_argument(
        "--max-turns",
        type=positive_int,
        default=DEFAULT_MAX_TURNS,
        help="model calls allowed per agent (each sub-agent gets its own budget)",
    )
    ask.add_argument(
        "--record",
        type=Path,
        default=DEFAULT_RECORD,
        help=f"JSONL file each run is appended to (default: {DEFAULT_RECORD})",
    )
    ask.add_argument("--no-record", action="store_true", help="do not record the run")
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
        args.server_args = server_args(args)
    except ValueError as err:
        parser.error(str(err))
    provider = build_tracer_provider()
    if provider is not None:
        trace.set_tracer_provider(provider)
    try:
        return asyncio.run(_ask(args))
    except anthropic.AnthropicError as err:
        print(f"hpc-ops: model call failed: {err}", file=sys.stderr)
        return 2
    except ServerStartError as err:
        print(f"hpc-ops: {err}", file=sys.stderr)
        return 2
    finally:
        if provider is not None:
            provider.shutdown()  # flushes spans still waiting in the batch processor


def server_args(args: argparse.Namespace) -> list[str]:
    """Return the MCP server's command-line flags for the chosen backend.

    Raises ValueError when a flag belongs to the other backend, so a run never
    silently ignores a setting the user gave.
    """
    if args.backend == "fake":
        kube_flags = {
            "--kubeconfig": args.kubeconfig,
            "--cluster-name": args.cluster_name,
            "--pool-label": args.pool_label,
        }
        given = [flag for flag, value in kube_flags.items() if value is not None]
        if given:
            raise ValueError(f"{', '.join(given)} needs --backend kube")
        return ["-backend", "fake", "-scenario", args.scenario or DEFAULT_SCENARIO]
    if args.scenario is not None:
        raise ValueError("--scenario needs --backend fake")
    flags = ["-backend", "kube"]
    for flag, value in (
        ("-kubeconfig", args.kubeconfig),
        ("-cluster-name", args.cluster_name),
        ("-pool-label", args.pool_label),
    ):
        if value is not None:
            flags += [flag, value]
    return flags


async def _ask(args: argparse.Namespace) -> int:
    model = AnthropicModel(args.model, effort=args.effort)
    started_at = datetime.now(UTC)
    run_id = str(uuid.uuid4())
    start = time.perf_counter()
    async with McpTools(args.server, args.server_args) as tools:
        if args.mode == "multi":
            multi = await run_multi_agent(
                args.question,
                model=model,
                tools=tools,
                max_turns=args.max_turns,
                on_tool_call=_print_agent_tool_call,
                run_id=run_id,
            )
            result, subagents, usage = multi.result, multi.subagents, multi.usage
            prompts = MULTI_AGENT_PROMPTS
        else:
            result = await run_agent(
                args.question,
                model=model,
                tools=tools,
                max_turns=args.max_turns,
                on_tool_call=_print_tool_call,
                run_id=run_id,
            )
            subagents, usage = (), result.usage
            prompts = SYSTEM_PROMPT
    duration = time.perf_counter() - start

    if result.answer:
        print(result.answer)
    print(
        f"hpc-ops: {result.turns} turns, {usage.input_tokens} input and "
        f"{usage.output_tokens} output tokens",
        file=sys.stderr,
    )
    if not args.no_record:
        settings = RunSettings(
            model=args.model,
            effort=args.effort,
            max_turns=args.max_turns,
            backend=args.backend,
            scenario=(args.scenario or DEFAULT_SCENARIO) if args.backend == "fake" else None,
            cluster_name=args.cluster_name,
        )
        record = build_record(
            args.question,
            result,
            settings,
            provenance=current_provenance(prompts),
            started_at=started_at,
            duration_seconds=duration,
            run_id=run_id,
            mode=args.mode,
            subagents=subagents,
        )
        append_record(args.record, record)
        print(f"hpc-ops: run {record['runId']} recorded in {args.record}", file=sys.stderr)
    if result.outcome != "answered":
        print(f"hpc-ops: stopped after {result.turns} turns: {result.outcome}", file=sys.stderr)
        return 1
    return 0


def _print_tool_call(call: ToolCall, output: ToolOutput) -> None:
    status = "error" if output.is_error else "ok"
    print(f"-> {call.name} {json.dumps(call.arguments)} [{status}]", file=sys.stderr)


def _print_agent_tool_call(agent: str, call: ToolCall, output: ToolOutput) -> None:
    status = "error" if output.is_error else "ok"
    print(f"-> [{agent}] {call.name} {json.dumps(call.arguments)} [{status}]", file=sys.stderr)
