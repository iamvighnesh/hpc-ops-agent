"""Append each agent run to a JSONL file, one JSON object per line.

The record is the input for evals and debugging: the question, how the run ended, the
answer, token usage, and every model turn and tool call in order. Provider-specific
blocks (such as thinking signatures) are not written.
"""

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from hpc_ops import __version__
from hpc_ops.agent import AgentResult
from hpc_ops.messages import (
    AssistantMessage,
    Message,
    ToolResultsMessage,
    UserMessage,
)

SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class RunSettings:
    """The settings a run used, recorded so runs can be compared."""

    model: str
    effort: str
    scenario: str
    max_turns: int


def build_record(
    question: str,
    result: AgentResult,
    settings: RunSettings,
    *,
    started_at: datetime,
    duration_seconds: float,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Return the JSON-ready record for one run."""
    return {
        "schemaVersion": SCHEMA_VERSION,
        "runId": run_id or str(uuid.uuid4()),
        "startedAt": started_at.astimezone(UTC).isoformat(timespec="seconds"),
        "durationSeconds": round(duration_seconds, 3),
        "agentVersion": __version__,
        "settings": {
            "model": settings.model,
            "effort": settings.effort,
            "scenario": settings.scenario,
            "maxTurns": settings.max_turns,
        },
        "question": question,
        "outcome": result.outcome,
        "turns": result.turns,
        "answer": result.answer,
        "usage": _usage(result),
        "messages": [_message(message) for message in result.messages],
    }


def append_record(path: Path, record: dict[str, Any]) -> None:
    """Append one record as a single line, creating the file and folders if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False) + "\n")


def _usage(result: AgentResult) -> dict[str, int]:
    usage = result.usage
    return {
        "inputTokens": usage.input_tokens,
        "outputTokens": usage.output_tokens,
        "cacheReadInputTokens": usage.cache_read_input_tokens,
        "cacheCreationInputTokens": usage.cache_creation_input_tokens,
    }


def _message(message: Message) -> dict[str, Any]:
    match message:
        case UserMessage(text=text):
            return {"role": "user", "text": text}
        case AssistantMessage():
            return {
                "role": "assistant",
                "model": message.model,
                "stop": message.stop,
                "text": message.text,
                "toolCalls": [
                    {"id": call.id, "name": call.name, "arguments": call.arguments}
                    for call in message.tool_calls
                ],
                "usage": {
                    "inputTokens": message.usage.input_tokens,
                    "outputTokens": message.usage.output_tokens,
                },
            }
        case ToolResultsMessage(results=results):
            return {
                "role": "tool",
                "results": [
                    {
                        "callId": result.call_id,
                        "isError": result.output.is_error,
                        "text": result.output.text,
                    }
                    for result in results
                ],
            }
