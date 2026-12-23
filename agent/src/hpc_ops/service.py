"""Answer one question end to end: start the MCP server, run the agent, record the run.

The CLI and the HTTP API both call ask(), so a question asked either way runs the
same code and produces the same run record.
"""

import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from hpc_ops import sweep, telemetry
from hpc_ops.agent import SYSTEM_PROMPT, AgentResult, run_agent
from hpc_ops.mcp_tools import McpTools, ToolOutput
from hpc_ops.messages import ToolCall, Usage
from hpc_ops.model import ModelClient
from hpc_ops.run_record import Mode, RunSettings, build_record, current_provenance
from hpc_ops.runs import RunStore
from hpc_ops.subagents import (
    MULTI_AGENT_PROMPTS,
    SubAgentObserver,
    SubAgentStartObserver,
    run_multi_agent,
)


@dataclass(frozen=True, slots=True)
class AskConfig:
    """How to run a question: the MCP server, the settings, and where to record it."""

    server: str
    server_args: tuple[str, ...]
    settings: RunSettings
    # Where each run is recorded; None turns recording off.
    store: RunStore | None
    # The secret that turns a signed-in user into a userId (run_record.user_key).
    user_key_file: Path | None = None
    # False when the key comes from a secret store: it must exist and is never created.
    create_user_key: bool = True


@dataclass(frozen=True, slots=True)
class AskOutcome:
    """The result of one run, its total token usage, and its record."""

    run_id: str
    result: AgentResult
    usage: Usage
    # The record that was appended, or None when recording is off.
    record: dict[str, Any] | None


async def ask(
    question: str,
    config: AskConfig,
    *,
    model: ModelClient,
    mode: Mode = "single",
    on_tool_call: SubAgentObserver | None = None,
    run_id: str | None = None,
    clusters: Sequence[str] | None = None,
    user: str | None = None,
    on_tool_start: SubAgentStartObserver | None = None,
) -> AskOutcome:
    """Answer a question and append the run to the record file.

    on_tool_call gets the name of the agent that made each call: the agent's own
    name in single mode, the sub-agent's or "orchestrator" in multi mode.

    clusters scopes the run: the server is started with -allow-clusters, so its
    tools and list_clusters see only those clusters. None means every cluster.

    user is the asker's userId (run_record.user_id), recorded with the run.
    """
    run_id = run_id or str(uuid.uuid4())
    started_at = datetime.now(UTC)
    start = time.perf_counter()
    server_args = config.server_args
    settings = config.settings
    if clusters is not None:
        server_args = (*server_args, "-allow-clusters", ",".join(clusters))
        settings = replace(settings, clusters=tuple(clusters))
    async with McpTools(config.server, server_args) as tools:
        if mode == "multi":
            multi = await run_multi_agent(
                question,
                model=model,
                tools=tools,
                max_turns=settings.max_turns,
                on_tool_call=on_tool_call,
                run_id=run_id,
                on_tool_start=on_tool_start,
            )
            result, subagents, usage = multi.result, multi.subagents, multi.usage
            prompts = MULTI_AGENT_PROMPTS
        else:

            def observe(call: ToolCall, output: ToolOutput) -> None:
                if on_tool_call is not None:
                    on_tool_call(telemetry.AGENT_NAME, call, output)

            result = await run_agent(
                question,
                model=model,
                tools=tools,
                max_turns=settings.max_turns,
                on_tool_call=observe,
                run_id=run_id,
                on_tool_start=(
                    None
                    if on_tool_start is None
                    else lambda call: on_tool_start(telemetry.AGENT_NAME, call)
                ),
            )
            subagents, usage = (), result.usage
            prompts = SYSTEM_PROMPT
    duration = time.perf_counter() - start

    record = None
    if config.store is not None:
        record = build_record(
            question,
            result,
            settings,
            provenance=current_provenance(prompts),
            started_at=started_at,
            duration_seconds=duration,
            run_id=run_id,
            mode=mode,
            subagents=subagents,
            user=user,
        )
        await config.store.append(record)
    return AskOutcome(run_id=run_id, result=result, usage=usage, record=record)


async def list_clusters(config: AskConfig) -> list[dict[str, Any]]:
    """Return what list_clusters reports: every cluster the server serves."""
    async with McpTools(config.server, config.server_args) as tools:
        return await sweep.list_clusters(tools)
