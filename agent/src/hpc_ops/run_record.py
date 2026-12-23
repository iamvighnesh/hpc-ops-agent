"""Append each agent run to a JSONL file, one JSON object per line.

The record is the input for evals and debugging: the question, how the run ended, the
answer, token usage, and every model turn and tool call in order. Provider-specific
blocks (such as thinking signatures) are not written.

Each record also says which code and prompt produced it: the package version, the git
commit and whether the tree had uncommitted changes, and a hash of the prompts.

When the API runs with sign-in on, a record names who asked by userId: a keyed hash
of the token's issuer and subject (see user_id), never the IdP's own ids or the
person's name. Runs from the CLI, or with sign-in off, have a userId of null.

A record says which mode answered: "single" for one agent with every tool, or "multi"
for the orchestrator and its sub-agents. In multi mode, messages are the orchestrator's,
each sub-agent run is listed under subagents, and usage is the total of all of them.
"""

import fcntl
import hashlib
import hmac
import json
import os
import secrets
import subprocess
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any, Literal

from hpc_ops import __version__
from hpc_ops.agent import AgentResult
from hpc_ops.messages import (
    AssistantMessage,
    Message,
    ToolResultsMessage,
    Usage,
    UserMessage,
)
from hpc_ops.model import Effort
from hpc_ops.subagents import SubAgentRun

# 2: adds mode and subagents; usage becomes the total across all agents in a run.
SCHEMA_VERSION = 2

type Mode = Literal["single", "multi"]

# The secret beside the run file that turns a user's issuer and subject into a userId.
USER_KEY_NAME = ".user-key"
USER_KEY_BYTES = 32
# A key shared by every replica, mounted from a secret store (ADR 0004).
USER_KEY_FILE_ENV = "HPC_OPS_USER_KEY_FILE"

# The commit an image was built from, set by the Dockerfile: an image has no git checkout.
BUILD_COMMIT_ENV = "HPC_OPS_BUILD_COMMIT"

# The package's own folder: git commands run here, so the commit is the agent's,
# whatever folder the CLI was started from.
_PACKAGE_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True, slots=True)
class RunSettings:
    """The settings a run used, recorded so runs can be compared."""

    model: str
    effort: Effort
    max_turns: int
    # Whether model requests carried prompt-cache breakpoints.
    prompt_cache: bool = True
    backend: str = "fake"
    # The fake backend's scenario; None on the kube backend.
    scenario: str | None = "default"
    # The --cluster-name given for the kube backend. None means the server used
    # the kubeconfig context name, or the backend is fake.
    cluster_name: str | None = None
    # The clusters a run was scoped to, in the order given; None means every
    # cluster the server serves.
    clusters: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class Provenance:
    """Which code and prompt produced a run. None means it could not be determined."""

    commit: str | None
    dirty: bool | None
    prompt_sha256: str


def current_provenance(system_prompt: str, repo_dir: Path = _PACKAGE_DIR) -> Provenance:
    """Return the git commit and dirty state of repo_dir, and the prompt's SHA-256.

    Outside a git checkout, or without git installed, dirty is None and the commit is
    the one HPC_OPS_BUILD_COMMIT names, or None when that is not set either.
    """
    commit = _git(repo_dir, "rev-parse", "--short", "HEAD")
    if commit is None:
        commit = os.environ.get(BUILD_COMMIT_ENV, "").strip()
    status = _git(repo_dir, "status", "--porcelain", "--untracked-files=no")
    return Provenance(
        commit=commit or None,
        dirty=None if status is None else status != "",
        prompt_sha256=hashlib.sha256(system_prompt.encode("utf-8")).hexdigest(),
    )


def _git(repo_dir: Path, *args: str) -> str | None:
    """Run a read-only git command and return its output, or None if it fails."""
    try:
        completed = subprocess.run(
            ["git", "-C", str(repo_dir), *args],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return completed.stdout.strip()


def user_key(path: Path, *, create: bool = True) -> bytes:
    """Return the user-id key in the file at path, creating it on first use.

    By default the file is USER_KEY_NAME beside the JSONL run file. The key stays on
    this machine, so records copied elsewhere (such as eval fixtures) cannot be traced
    back to a person. Deleting it gives every user a new userId.

    The file holds 32 raw bytes, or 64 hex digits (what a secret store that keeps
    text can hold). With create False, as for a key mounted from a secret store, a
    missing file is an error: each replica making its own key would give one person
    a different userId on each replica.
    """
    if not create and not path.is_file():
        raise ValueError(f"no user-id key file at {path}")
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            # O_EXCL: if two processes start together, the second reads the first's key.
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "wb") as file:
                file.write(secrets.token_bytes(USER_KEY_BYTES))
    key = path.read_bytes()
    if len(key) == USER_KEY_BYTES:
        return key
    try:
        decoded = bytes.fromhex(key.decode("ascii").strip())
    except (UnicodeDecodeError, ValueError):
        decoded = b""
    if len(decoded) != USER_KEY_BYTES:
        fix = "delete it to make a new one" if create else "replace it with `openssl rand -hex 32`"
        raise ValueError(
            f"{path} is not a {USER_KEY_BYTES}-byte key (raw, or {2 * USER_KEY_BYTES} hex "
            f"digits); {fix}"
        )
    return decoded


def user_id(key: bytes, issuer: str, subject: str) -> str:
    """Return the opaque id for one user: HMAC-SHA256 of issuer and subject, 32 hex digits.

    The same person gets the same id in every run; without the key, the id reveals
    neither the issuer nor the subject.
    """
    message = f"{issuer}\n{subject}".encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()[:32]


def build_record(
    question: str,
    result: AgentResult,
    settings: RunSettings,
    *,
    provenance: Provenance,
    started_at: datetime,
    duration_seconds: float,
    run_id: str | None = None,
    mode: Mode = "single",
    subagents: Sequence[SubAgentRun] = (),
    user: str | None = None,
) -> dict[str, Any]:
    """Return the JSON-ready record for one run; user is the asker's userId, if known."""
    usage = sum((run.result.usage for run in subagents), result.usage)
    return {
        "schemaVersion": SCHEMA_VERSION,
        "runId": run_id or str(uuid.uuid4()),
        "startedAt": started_at.astimezone(UTC).isoformat(timespec="seconds"),
        "durationSeconds": round(duration_seconds, 3),
        "agentVersion": __version__,
        "agentCommit": provenance.commit,
        "agentDirty": provenance.dirty,
        "promptSha256": provenance.prompt_sha256,
        "mode": mode,
        "userId": user,
        "settings": {
            "model": settings.model,
            "effort": settings.effort,
            "promptCache": settings.prompt_cache,
            "backend": settings.backend,
            "scenario": settings.scenario,
            "clusterName": settings.cluster_name,
            "clusters": None if settings.clusters is None else list(settings.clusters),
            "maxTurns": settings.max_turns,
        },
        "question": question,
        "outcome": result.outcome,
        "turns": result.turns,
        "answer": result.answer,
        "usage": _usage(usage),
        "messages": [_message(message) for message in result.messages],
        "subagents": [_subagent(run) for run in subagents],
    }


def append_record(path: Path, record: dict[str, Any]) -> None:
    """Append one record as a single line, creating the file and folders if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False) + "\n"
    while True:
        with path.open("a", encoding="utf-8") as file:
            # JsonlRunStore.erase holds this lock while it writes a new file and moves it
            # into place. If that happened while we waited, this handle is the old file:
            # open the new one and try again, or the run would be lost.
            fcntl.flock(file, fcntl.LOCK_EX)
            if _same_file(file, path):
                file.write(line)
                return


def _same_file(file: IO[str], path: Path) -> bool:
    try:
        now = path.stat()
    except FileNotFoundError:
        return False
    opened = os.fstat(file.fileno())
    return (opened.st_dev, opened.st_ino) == (now.st_dev, now.st_ino)


def _subagent(run: SubAgentRun) -> dict[str, Any]:
    return {
        "name": run.name,
        "question": run.question,
        "outcome": run.result.outcome,
        "turns": run.result.turns,
        "answer": run.result.answer,
        "usage": _usage(run.result.usage),
        "messages": [_message(message) for message in run.result.messages],
    }


def _usage(usage: Usage) -> dict[str, int]:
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
