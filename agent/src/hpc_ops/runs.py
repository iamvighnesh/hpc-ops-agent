"""Where run records are kept, and how the web UI's Chats view reads them back.

RunStore is the one interface the CLI, the API and service.ask use (ADR 0004): append
a record, list runs a page at a time, read one back, and export every record. Each
backend stores the record as run_record.build_record makes it, and shapes it for the
API with summary() and detail() here, so every backend answers the same way.

JsonlRunStore keeps records in a JSON Lines file, the default. Every run in it is
listed, whichever interface asked it. Runs are appended in the order they finish, so
the newest is last; lists come newest first. A line that is not a JSON object with a
runId is skipped, so a half-written last line (a run still being appended) or a hand
edit does not break the list.
"""

import contextlib
import fcntl
import json
import logging
import os
import stat
import tempfile
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from hpc_ops import telemetry
from hpc_ops.run_record import append_record

_log = logging.getLogger(__name__)

MAX_LIMIT = 100


class RunStore(Protocol):
    """Where run records are appended and read back."""

    def describe(self) -> str:
        """Where the records go, for messages such as "recorded in ..."; no secrets."""
        ...

    async def open(self) -> None:
        """Connect and prepare the store; called once before any other method."""
        ...

    async def close(self) -> None:
        """Release connections; called once when done."""
        ...

    async def append(self, record: dict[str, Any]) -> None:
        """Keep one record, as run_record.build_record made it."""
        ...

    async def page(
        self,
        query: str = "",
        limit: int = 50,
        before: str | None = None,
        user: str | None = None,
    ) -> dict[str, Any]:
        """Return run summaries newest first, with the cursor for the next page.

        query keeps runs whose question or cluster names contain it, case ignored.
        before is the runId of the last run of the previous page. next is None on
        the last page. user, a userId, keeps only the runs that person asked.
        """
        ...

    async def erase(self, user: str, *, dry_run: bool = False) -> int:
        """Delete every run the person with this userId asked; return how many.

        With dry_run, count them and delete nothing.
        """
        ...

    async def get(self, run_id: str, viewer: str | None = None) -> dict[str, Any] | None:
        """Return one run as the Chats view shows it, or None if no run has that id.

        viewer is the userId of the person asking for it, to say whether they asked.
        """
        ...

    def export(self) -> AsyncIterator[dict[str, Any]]:
        """Yield every record as it was appended, oldest first."""
        ...


@dataclass(slots=True)
class JsonlRunStore:
    """Records in one JSON Lines file, parsed again only when the file changes."""

    path: Path
    _stamp: tuple[int, int] | None = field(default=None, init=False)
    _records: list[dict[str, Any]] = field(default_factory=list, init=False)

    def records(self) -> list[dict[str, Any]]:
        """Return every valid record, oldest first. A missing file has none."""
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            return []
        stamp = (stat.st_mtime_ns, stat.st_size)
        if stamp != self._stamp:
            self._records = _parse(self.path)
            self._stamp = stamp
        return self._records

    def describe(self) -> str:
        return str(self.path)

    async def open(self) -> None:
        pass

    async def close(self) -> None:
        pass

    async def append(self, record: dict[str, Any]) -> None:
        append_record(self.path, record)

    async def page(
        self,
        query: str = "",
        limit: int = 50,
        before: str | None = None,
        user: str | None = None,
    ) -> dict[str, Any]:
        needle = query.strip().casefold()
        newest_first = [
            r
            for r in reversed(self.records())
            if _matches(r, needle) and (user is None or r.get("userId") == user)
        ]
        start = 0
        if before is not None:
            ids = [r["runId"] for r in newest_first]
            start = ids.index(before) + 1 if before in ids else len(ids)
        chosen = newest_first[start : start + limit]
        more = start + limit < len(newest_first)
        return {
            "runs": [summary(r) for r in chosen],
            "next": chosen[-1]["runId"] if more and chosen else None,
        }

    async def erase(self, user: str, *, dry_run: bool = False) -> int:
        if not self.path.exists():
            return 0
        # Hold the file lock that append_record takes, so no run is added while the
        # file is rewritten; then swap the new file in whole.
        with self.path.open("r+", encoding="utf-8") as current:
            fcntl.flock(current, fcntl.LOCK_EX)
            kept: list[str] = []
            erased = 0
            for line in current:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    kept.append(line)  # keep what this store cannot read, untouched
                    continue
                if isinstance(record, dict) and record.get("userId") == user:
                    erased += 1
                else:
                    kept.append(line)
            if erased and not dry_run:
                fd, temp = tempfile.mkstemp(dir=self.path.parent, prefix=".runs-", suffix=".tmp")
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as out:
                        out.writelines(kept)
                        out.flush()
                        os.fsync(out.fileno())
                    os.chmod(temp, stat.S_IMODE(os.fstat(current.fileno()).st_mode))
                    os.replace(temp, self.path)
                except BaseException:
                    with contextlib.suppress(FileNotFoundError):
                        os.unlink(temp)
                    raise
                self._stamp = None
        return erased

    async def get(self, run_id: str, viewer: str | None = None) -> dict[str, Any] | None:
        for record in reversed(self.records()):
            if record["runId"] == run_id:
                return detail(record, viewer)
        return None

    async def export(self) -> AsyncIterator[dict[str, Any]]:
        for record in self.records():
            yield record


def summary(record: dict[str, Any]) -> dict[str, Any]:
    """The fields a row in the Chats list shows."""
    settings = record.get("settings") or {}
    return {
        "runId": record["runId"],
        "startedAt": record.get("startedAt"),
        "question": record.get("question", ""),
        "outcome": record.get("outcome"),
        "mode": record.get("mode", "single"),
        # None means the run could read every cluster the server served.
        "clusters": settings.get("clusters"),
        "model": settings.get("model"),
        "agentVersion": record.get("agentVersion"),
        "toolCalls": len(tool_calls(record)),
    }


def asked_by(record: dict[str, Any], viewer: str | None) -> str | None:
    """ "you" or "other" for a run with a userId, None for one asked without sign-in.

    Only this comparison leaves the server: the userId itself is not sent.
    """
    user = record.get("userId")
    if not isinstance(user, str):
        return None
    return "you" if user == viewer else "other"


def detail(record: dict[str, Any], viewer: str | None = None) -> dict[str, Any]:
    """A run with its answer, tool calls in call order, usage, settings and who asked."""
    return {
        **summary(record),
        "answer": record.get("answer"),
        "turns": record.get("turns"),
        "durationSeconds": record.get("durationSeconds"),
        "usage": record.get("usage"),
        "settings": record.get("settings"),
        "agentCommit": record.get("agentCommit"),
        "agentDirty": record.get("agentDirty"),
        "promptSha256": record.get("promptSha256"),
        "askedBy": asked_by(record, viewer),
        "tools": tool_calls(record),
    }


def tool_calls(record: dict[str, Any]) -> list[dict[str, Any]]:
    """Every tool call in the run with its result, in call order.

    Single mode has one agent. Multi mode lists the orchestrator's calls to its
    sub-agents, then each sub-agent's own tool calls under its name.
    """
    if record.get("mode") == "multi":
        calls = _calls("orchestrator", record.get("messages") or [])
        for run in record.get("subagents") or []:
            calls += _calls(run.get("name", "sub-agent"), run.get("messages") or [])
        return calls
    return _calls(telemetry.AGENT_NAME, record.get("messages") or [])


def _calls(agent: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results = {
        result["callId"]: result
        for message in messages
        if message.get("role") == "tool"
        for result in message.get("results") or []
    }
    calls = []
    for message in messages:
        if message.get("role") != "assistant":
            continue
        for call in message.get("toolCalls") or []:
            result = results.get(call.get("id"), {})
            calls.append(
                {
                    "agent": agent,
                    "name": call.get("name"),
                    "arguments": call.get("arguments") or {},
                    # None when the run ended before the call returned.
                    "isError": result.get("isError"),
                    "output": result.get("text"),
                }
            )
    return calls


def _matches(record: dict[str, Any], needle: str) -> bool:
    if not needle:
        return True
    clusters = (record.get("settings") or {}).get("clusters") or []
    return any(needle in text.casefold() for text in [record.get("question", ""), *clusters])


def _parse(path: Path) -> list[dict[str, Any]]:
    records = []
    with path.open(encoding="utf-8") as lines:
        for number, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                _log.warning("%s:%d is not JSON; skipped", path, number)
                continue
            if isinstance(record, dict) and isinstance(record.get("runId"), str):
                records.append(record)
            else:
                _log.warning("%s:%d has no runId; skipped", path, number)
    return records
