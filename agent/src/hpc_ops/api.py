"""HTTP API for the web UI: one endpoint that answers a question as server-sent events.

POST /api/ask takes {"question": ..., "mode": "single" | "multi"} and streams:

- run: the run id and the settings, sent first
- tool: one event per finished tool call, with the agent that made it
- answer: the final Markdown answer, how the run ended and its token usage
- error: the run failed; the message says why

The stream ends after answer or error. POST rather than GET keeps the question out
of URLs and logs, and lets the browser send an Authorization header later, which
the EventSource API cannot; the UI reads the stream with fetch.
"""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import AsyncIterator, Callable
from typing import Annotated, Any

import anthropic
from fastapi import FastAPI
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, ConfigDict, Field

from hpc_ops import __version__
from hpc_ops.anthropic_model import AnthropicModel
from hpc_ops.mcp_tools import ServerStartError, ToolOutput
from hpc_ops.messages import ToolCall, Usage
from hpc_ops.model import ModelClient
from hpc_ops.run_record import Mode
from hpc_ops.service import AskConfig, ask

MAX_QUESTION_LENGTH = 4000

_log = logging.getLogger(__name__)

type ModelFactory = Callable[[], ModelClient]


class AskRequest(BaseModel):
    """The body of POST /api/ask."""

    model_config = ConfigDict(extra="forbid")

    question: Annotated[str, Field(min_length=1, max_length=MAX_QUESTION_LENGTH)]
    mode: Mode = "single"


def create_app(config: AskConfig, *, model_factory: ModelFactory | None = None) -> FastAPI:
    """Return the API app. Every request runs with the settings in config.

    model_factory makes the model for each run; tests pass one that returns a fake.
    """
    settings = config.settings

    def default_model() -> ModelClient:
        return AnthropicModel(settings.model, effort=settings.effort)

    make_model = model_factory or default_model
    app = FastAPI(title="hpc-ops", version=__version__)

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        """Report that the API is up and which settings it runs with."""
        return {
            "status": "ok",
            "version": __version__,
            "model": settings.model,
            "effort": settings.effort,
            "backend": settings.backend,
            "scenario": settings.scenario,
            "clusterName": settings.cluster_name,
        }

    @app.post("/api/ask", response_class=EventSourceResponse)
    async def ask_endpoint(request: AskRequest) -> AsyncIterator[ServerSentEvent]:
        """Answer one question, streaming tool calls as they finish."""
        async for event in _run_events(request, config, make_model):
            yield event

    return app


async def _run_events(
    request: AskRequest, config: AskConfig, make_model: ModelFactory
) -> AsyncIterator[ServerSentEvent]:
    """Run the agent in a task and yield its events as they happen.

    If the client disconnects, the generator is closed and the run is cancelled,
    which also stops the MCP server process.
    """
    queue: asyncio.Queue[ServerSentEvent | None] = asyncio.Queue()
    run_id = str(uuid.uuid4())

    def on_tool_call(agent: str, call: ToolCall, output: ToolOutput) -> None:
        data = {
            "agent": agent,
            "name": call.name,
            "arguments": call.arguments,
            "isError": output.is_error,
        }
        queue.put_nowait(ServerSentEvent(event="tool", data=data))

    async def work() -> None:
        try:
            outcome = await ask(
                request.question,
                config,
                model=make_model(),
                mode=request.mode,
                on_tool_call=on_tool_call,
                run_id=run_id,
            )
            data = {
                "runId": outcome.run_id,
                "outcome": outcome.result.outcome,
                "answer": outcome.result.answer,
                "turns": outcome.result.turns,
                "usage": _usage(outcome.usage),
                "recorded": outcome.record is not None,
            }
            queue.put_nowait(ServerSentEvent(event="answer", data=data))
        except anthropic.AnthropicError as err:
            queue.put_nowait(_error(f"model call failed: {err}"))
        except ServerStartError as err:
            queue.put_nowait(_error(str(err)))
        except Exception:
            _log.exception("run %s failed", run_id)
            queue.put_nowait(_error("internal error; see the API log"))
        finally:
            queue.put_nowait(None)

    yield ServerSentEvent(
        event="run",
        data={
            "runId": run_id,
            "mode": request.mode,
            "model": config.settings.model,
            "backend": config.settings.backend,
        },
    )
    task = asyncio.create_task(work())
    try:
        while (event := await queue.get()) is not None:
            yield event
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


def _error(message: str) -> ServerSentEvent:
    return ServerSentEvent(event="error", data={"message": message})


def _usage(usage: Usage) -> dict[str, int]:
    return {"inputTokens": usage.input_tokens, "outputTokens": usage.output_tokens}
