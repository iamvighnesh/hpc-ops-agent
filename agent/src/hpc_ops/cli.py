"""Command-line entry point for hpc-ops."""

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import get_args

import anthropic
from opentelemetry import trace

from hpc_ops import __version__
from hpc_ops.agent import DEFAULT_MAX_TURNS
from hpc_ops.anthropic_model import DEFAULT_EFFORT, DEFAULT_MODEL, AnthropicModel
from hpc_ops.auth import (
    AUDIENCE_ENV,
    CLIENT_ENV,
    ISSUER_ENV,
    LOOPBACK_HOSTS,
    KeysUnavailable,
    OidcConfig,
    TokenVerifier,
    config_for,
)
from hpc_ops.mcp_tools import ServerStartError, ToolOutput
from hpc_ops.messages import ToolCall
from hpc_ops.model import Effort
from hpc_ops.postgres_store import (
    DATABASE_URL_ENV,
    DatabaseUnavailableError,
    PostgresRunStore,
)
from hpc_ops.run_record import USER_KEY_FILE_ENV, USER_KEY_NAME, RunSettings, user_key
from hpc_ops.runs import JsonlRunStore, RunStore
from hpc_ops.runs_cli import add_runs_command, run_runs_command
from hpc_ops.service import AskConfig, ask
from hpc_ops.sweep import DEFAULT_INTERVAL_SECONDS
from hpc_ops.telemetry import build_tracer_provider

SERVER_ENV = "HPC_OPS_MCP_SERVER"
WEB_DIR_ENV = "HPC_OPS_WEB_DIR"
DEFAULT_SCENARIO = "default"
DEFAULT_RECORD = Path("runs/runs.jsonl")
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
# The backend a run records when the server reads a clusters file: each cluster
# in the file names its own backend.
CLUSTERS_FILE_BACKEND = "clusters-file"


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
    _add_run_arguments(ask)
    ask.add_argument(
        "--mode",
        choices=["single", "multi"],
        default="single",
        help="single: one agent with every tool; multi: an orchestrator and two sub-agents",
    )
    ask.add_argument(
        "--cluster",
        action="append",
        dest="scope",
        metavar="NAME",
        help="scope the run to this cluster; repeat for several (default: every cluster)",
    )

    serve = commands.add_parser(
        "serve", help="serve the HTTP API that streams answers over server-sent events"
    )
    _add_run_arguments(serve)
    serve.add_argument(
        "--host", default=DEFAULT_HOST, help=f"address to listen on (default: {DEFAULT_HOST})"
    )
    serve.add_argument(
        "--port", type=int, default=DEFAULT_PORT, help=f"port (default: {DEFAULT_PORT})"
    )
    serve.add_argument(
        "--sweep-interval",
        type=positive_int,
        default=int(DEFAULT_INTERVAL_SECONDS),
        metavar="SECONDS",
        help="seconds between read-only fleet sweeps for GET /api/fleet "
        f"(default: {int(DEFAULT_INTERVAL_SECONDS)})",
    )
    serve.add_argument(
        "--no-sweep", action="store_true", help="do not sweep; GET /api/fleet returns 404"
    )
    web_dir = os.environ.get(WEB_DIR_ENV)
    serve.add_argument(
        "--web-dir",
        type=Path,
        default=Path(web_dir) if web_dir else None,
        metavar="DIR",
        help="also serve the built web UI in DIR (web/dist after `npm run build`) at / "
        f"(default: ${WEB_DIR_ENV}, else the API alone)",
    )
    serve.add_argument(
        "--auth",
        choices=("auto", "off", "oidc"),
        default="auto",
        help=f"auto: oidc when {ISSUER_ENV}, {CLIENT_ENV} or {AUDIENCE_ENV} is set, otherwise "
        "off; off: no sign-in, only on a localhost --host; oidc: require access tokens from "
        "the OpenID Connect provider those and the optional HPC_OPS_OIDC_* variables "
        "describe, see docs/sign-in.md (default: auto)",
    )
    add_runs_command(commands, DEFAULT_RECORD)
    return parser


def _add_run_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the flags that choose the server, backend, model and record file."""
    parser.add_argument(
        "--server",
        default=os.environ.get(SERVER_ENV),
        help=f"path to the hpc-ops MCP server binary (default: ${SERVER_ENV})",
    )
    parser.add_argument(
        "--clusters",
        type=Path,
        metavar="FILE",
        help="YAML file listing the clusters the server serves; replaces the "
        "single-cluster flags --backend, --scenario and the kube flags",
    )
    parser.add_argument(
        "--backend",
        choices=["fake", "kube"],
        help="fake: an embedded scenario; kube: the cluster in the kubeconfig (default: fake)",
    )
    parser.add_argument(
        "--scenario",
        help=f"scenario the fake backend serves (default: {DEFAULT_SCENARIO})",
    )
    parser.add_argument(
        "--kubeconfig",
        help="kubeconfig for the kube backend (default: $KUBECONFIG, then ~/.kube/config)",
    )
    parser.add_argument(
        "--cluster-name",
        help="cluster name the kube backend reports (default: the kubeconfig context name)",
    )
    parser.add_argument(
        "--pool-label",
        help="node label that names a node's pool on the kube backend "
        "(default: karpenter.sh/nodepool)",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Claude model id")
    parser.add_argument(
        "--effort",
        default=DEFAULT_EFFORT,
        choices=get_args(Effort.__value__),
        help="model effort level",
    )
    parser.add_argument(
        "--no-prompt-cache",
        dest="prompt_cache",
        action="store_false",
        help="send model requests without prompt-cache breakpoints (default: caching on)",
    )
    parser.add_argument(
        "--max-turns",
        type=positive_int,
        default=DEFAULT_MAX_TURNS,
        help="model calls allowed per agent (each sub-agent gets its own budget)",
    )
    parser.add_argument(
        "--record",
        type=Path,
        default=DEFAULT_RECORD,
        help=(
            f"JSONL file each run is appended to (default: {DEFAULT_RECORD}); with "
            f"{DATABASE_URL_ENV} set, runs go to PostgreSQL; the user-id key stays in this "
            f"folder unless {USER_KEY_FILE_ENV} names a shared one"
        ),
    )
    parser.add_argument("--no-record", action="store_true", help="do not record the run")


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "runs":
        try:
            return asyncio.run(run_runs_command(args))
        except ValueError as err:  # a malformed or plain-text remote HPC_OPS_DATABASE_URL
            parser.error(str(err))
        except DatabaseUnavailableError as err:
            print(f"hpc-ops: {err}", file=sys.stderr)
            return 2
    if args.command not in ("ask", "serve"):
        parser.print_help()
        return 0
    if not args.server or not Path(args.server).is_file():
        parser.error(
            f"MCP server binary not found ({args.server!r}). Build it with "
            "`go build -o bin/hpc-ops-mcp ./cmd/server` in mcp-server/, then pass "
            f"--server or set {SERVER_ENV}."
        )
    if args.command == "serve" and args.web_dir and not (args.web_dir / "index.html").is_file():
        parser.error(
            f"no built web UI in {args.web_dir}: run `npm run build` in web/, which writes web/dist"
        )
    try:
        config = ask_config(args)
        auth = _auth_config(args)
    except ValueError as err:
        parser.error(str(err))
    provider = build_tracer_provider()
    if provider is not None:
        trace.set_tracer_provider(provider)
    try:
        if args.command == "serve":
            return _serve(args, config, auth)
        return asyncio.run(_ask(args, config))
    except anthropic.AnthropicError as err:
        print(f"hpc-ops: model call failed: {err}", file=sys.stderr)
        return 2
    except (ServerStartError, DatabaseUnavailableError) as err:
        print(f"hpc-ops: {err}", file=sys.stderr)
        return 2
    finally:
        if provider is not None:
            provider.shutdown()  # flushes spans still waiting in the batch processor


def ask_config(args: argparse.Namespace) -> AskConfig:
    """Return the run configuration the flags describe.

    Raises ValueError when a flag belongs to the other backend.
    """
    flags = server_args(args)
    if args.clusters is not None:
        backend, scenario = CLUSTERS_FILE_BACKEND, None
    else:
        backend = args.backend or "fake"
        scenario = (args.scenario or DEFAULT_SCENARIO) if backend == "fake" else None
    settings = RunSettings(
        model=args.model,
        effort=args.effort,
        max_turns=args.max_turns,
        prompt_cache=args.prompt_cache,
        backend=backend,
        scenario=scenario,
        cluster_name=args.cluster_name,
    )
    # A shared key comes from a secret store; otherwise each machine keeps its own.
    shared_key = os.environ.get(USER_KEY_FILE_ENV, "").strip()
    key_file = Path(shared_key) if shared_key else args.record.parent / USER_KEY_NAME
    if shared_key and not args.no_record:
        user_key(key_file, create=False)  # check it now, not at the first sign-in
    return AskConfig(
        server=args.server,
        server_args=tuple(flags),
        settings=settings,
        store=None if args.no_record else run_store(args.record),
        user_key_file=None if args.no_record else key_file,
        create_user_key=not shared_key,
    )


def run_store(record: Path) -> RunStore:
    """PostgreSQL when HPC_OPS_DATABASE_URL is set (ADR 0004), else the JSONL file record."""
    url = os.environ.get(DATABASE_URL_ENV, "").strip()
    return PostgresRunStore(url) if url else JsonlRunStore(record)


def server_args(args: argparse.Namespace) -> list[str]:
    """Return the MCP server's command-line flags for the chosen backend.

    Raises ValueError when a flag belongs to the other backend, or is combined
    with --clusters, so a run never silently ignores a setting the user gave.
    """
    if args.clusters is not None:
        single = {
            "--backend": args.backend,
            "--scenario": args.scenario,
            "--kubeconfig": args.kubeconfig,
            "--cluster-name": args.cluster_name,
            "--pool-label": args.pool_label,
        }
        given = [flag for flag, value in single.items() if value is not None]
        if given:
            raise ValueError(
                f"{', '.join(given)} cannot be combined with --clusters; "
                "set it in the clusters file"
            )
        if not args.clusters.is_file():
            raise ValueError(f"clusters file not found: {args.clusters}")
        return ["-clusters", str(args.clusters)]
    if args.backend in (None, "fake"):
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


async def _ask(args: argparse.Namespace, config: AskConfig) -> int:
    model = AnthropicModel(args.model, effort=args.effort, prompt_cache=args.prompt_cache)
    printer = _print_agent_tool_call if args.mode == "multi" else _print_tool_call
    if config.store is not None:
        await config.store.open()
    try:
        outcome = await ask(
            args.question,
            config,
            model=model,
            mode=args.mode,
            on_tool_call=printer,
            clusters=args.scope,
        )
    finally:
        if config.store is not None:
            await config.store.close()
    result, usage = outcome.result, outcome.usage

    if result.answer:
        print(result.answer)
    print(
        f"hpc-ops: {result.turns} turns, {usage.input_tokens} input and "
        f"{usage.output_tokens} output tokens",
        file=sys.stderr,
    )
    if config.store is not None:
        print(
            f"hpc-ops: run {outcome.run_id} recorded in {config.store.describe()}", file=sys.stderr
        )
    if result.outcome != "answered":
        print(f"hpc-ops: stopped after {result.turns} turns: {result.outcome}", file=sys.stderr)
        return 1
    return 0


def _auth_config(args: argparse.Namespace) -> OidcConfig | None:
    """The sign-in settings for serve; raise ValueError naming what is missing.

    With sign-in off, serve listens only on this machine: anyone who can reach an open
    API can ask about the clusters and read every recorded run.
    """
    if args.command != "serve":
        return None
    auth = config_for(args.auth)
    if auth is None and args.host not in LOOPBACK_HOSTS:
        raise ValueError(
            f"--host {args.host} would let other machines use the API without signing in; "
            "turn sign-in on (docs/sign-in.md) or listen on 127.0.0.1"
        )
    return auth


def _serve(args: argparse.Namespace, config: AskConfig, auth: OidcConfig | None) -> int:
    import uvicorn

    from hpc_ops.api import create_app

    interval = None if args.no_sweep else float(args.sweep_interval)
    verifier = None
    if auth is None:
        print("hpc-ops: sign-in off: the API is open to anyone on this machine", file=sys.stderr)
    else:
        verifier = TokenVerifier(auth)
        try:
            keys = verifier.load_keys()
        except KeysUnavailable as err:
            print(f"hpc-ops: {err}", file=sys.stderr)
            return 2
        print(
            f"hpc-ops: sign-in on: {auth.display_name} ({auth.issuer}), {keys} signing keys",
            file=sys.stderr,
        )
        for warning in auth.warnings():
            print(f"hpc-ops: warning: {warning}", file=sys.stderr)
    if verifier is not None and config.create_user_key and os.environ.get(DATABASE_URL_ENV):
        print(
            f"hpc-ops: warning: the user-id key is {config.user_key_file}, on this machine "
            f"only; with more than one replica, set {USER_KEY_FILE_ENV} to a key file every "
            "replica mounts from the same secret",
            file=sys.stderr,
        )
    app = create_app(
        config, sweep_interval=interval, auth=auth, verifier=verifier, web_dir=args.web_dir
    )
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def _print_tool_call(_agent: str, call: ToolCall, output: ToolOutput) -> None:
    status = "error" if output.is_error else "ok"
    print(f"-> {call.name} {json.dumps(call.arguments)} [{status}]", file=sys.stderr)


def _print_agent_tool_call(agent: str, call: ToolCall, output: ToolOutput) -> None:
    status = "error" if output.is_error else "ok"
    print(f"-> [{agent}] {call.name} {json.dumps(call.arguments)} [{status}]", file=sys.stderr)
