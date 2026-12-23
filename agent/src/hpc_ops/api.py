"""HTTP API for the web UI: the fleet view, the clusters, and answers as server-sent events.

GET /api/health reports only that the API is up and its version. GET /api/settings
reports the run settings, whether runs are recorded, the sweep interval, and the code
and prompts the server runs (commit and SHA-256 of the single-agent and multi-agent
prompts), for the Settings view.

With sign-in on (see auth.py), every endpoint but /api/health and /api/auth/config
needs an access token from the configured OpenID Connect IdP in an Authorization:
Bearer header: 401 without a valid one, 403 when it lacks the required scope, 503
when the IdP's signing keys cannot be fetched. GET /api/auth/config tells the web UI
whether to sign in, and with which issuer, client id and scope.

GET /api/fleet returns the latest read-only sweep: a card per cluster and the
attention items (see sweep.py). GET /api/clusters lists the clusters the MCP server
serves, as list_clusters reports them. POST /api/ask takes
{"question": ..., "mode": "single" | "multi", "clusters": [...]} and streams:

- run: the run id and the settings, sent first
- tool_start: one event as each tool call begins, with its id and the agent making it
- tool: one event per finished tool call, with the same id and agent
- answer: the final Markdown answer, how the run ended and its token usage
- error: the run failed; the message says why

clusters is optional and scopes the run to those clusters; an unknown name is
rejected with 422 before the stream starts.

GET /api/runs lists recorded runs newest first (?q= filters by question or cluster,
?limit= and ?before=<runId> page through them, ?mine=true keeps the signed-in
user's own), and DELETE /api/runs/mine?confirm=erase deletes every run the
signed-in user asked (?dryRun=true only counts them). GET /api/runs/{runId} returns
one run with its answer and tool calls. Both read the run store (see runs.py) and
answer 404 when recording is off. With sign-in and recording on, each run records
the asker's userId (see run_record.user_id), and a run read back says whether the
signed-in user asked it (askedBy: "you" or "other"; null for runs without sign-in).

With web_dir set, every other path serves the built web UI from that folder, so one
process on one origin is the whole app. Those files are public: the page has to load
before anyone can sign in.

The stream ends after answer or error. POST rather than GET keeps the question out
of URLs and logs, and lets the browser send an Authorization header later, which
the EventSource API cannot; the UI reads the stream with fetch.
"""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

import anthropic
from fastapi import Depends, FastAPI, HTTPException, Query, Response
from fastapi import Path as PathParam
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, ConfigDict, Field, field_validator

from hpc_ops import __version__
from hpc_ops.agent import SYSTEM_PROMPT
from hpc_ops.anthropic_model import AnthropicModel
from hpc_ops.auth import (
    InvalidToken,
    KeysUnavailable,
    MissingScope,
    OidcConfig,
    TokenVerifier,
    User,
)
from hpc_ops.mcp_tools import ServerStartError, ToolOutput
from hpc_ops.messages import ToolCall, Usage
from hpc_ops.model import ModelClient
from hpc_ops.run_record import Mode, current_provenance, user_id, user_key
from hpc_ops.runs import MAX_LIMIT, RunStore
from hpc_ops.service import AskConfig, ask, list_clusters
from hpc_ops.subagents import MULTI_AGENT_PROMPTS
from hpc_ops.sweep import FleetSweeper
from hpc_ops.web import WebFiles

MAX_QUESTION_LENGTH = 4000
MAX_CLUSTERS = 50

# Run ids are UUIDs (run_record.build_record); the pattern keeps anything else out.
RUN_ID_PATTERN = r"^[0-9a-f-]{36}$"

# The cluster name rule the MCP server enforces (internal/clusters in mcp-server).
type ClusterName = Annotated[
    str, Field(pattern=r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$", max_length=63)
]

ERASE_CONFIRMATION = "erase"
_log = logging.getLogger(__name__)

type ModelFactory = Callable[[], ModelClient]


class AskRequest(BaseModel):
    """The body of POST /api/ask."""

    model_config = ConfigDict(extra="forbid")

    question: Annotated[str, Field(min_length=1, max_length=MAX_QUESTION_LENGTH)]
    mode: Mode = "single"
    # The clusters to scope the run to; None means every cluster the server serves.
    clusters: Annotated[list[ClusterName], Field(min_length=1, max_length=MAX_CLUSTERS)] | None = (
        None
    )

    @field_validator("clusters")
    @classmethod
    def _unique(cls, value: list[str] | None) -> list[str] | None:
        if value is not None and len(set(value)) != len(value):
            raise ValueError("cluster names must be unique")
        return value


class ClusterCache:
    """The list_clusters result, fetched once on first use.

    The server's clusters are fixed by its flags, so one call is enough. A failed
    call is not cached, so the next request tries again.
    """

    def __init__(self, config: AskConfig) -> None:
        self._config = config
        self._clusters: list[dict[str, Any]] | None = None
        self._lock = asyncio.Lock()

    async def get(self) -> list[dict[str, Any]]:
        """Return the clusters, or raise HTTPException 503 if the server cannot list them."""
        async with self._lock:
            if self._clusters is None:
                try:
                    self._clusters = await list_clusters(self._config)
                except (RuntimeError, OSError) as err:  # ServerStartError is a RuntimeError
                    _log.warning("listing clusters failed: %s", err)
                    raise HTTPException(503, "the MCP server could not list its clusters") from err
            return self._clusters


def create_app(
    config: AskConfig,
    *,
    model_factory: ModelFactory | None = None,
    sweep_interval: float | None = None,
    auth: OidcConfig | None = None,
    verifier: TokenVerifier | None = None,
    web_dir: Path | None = None,
) -> FastAPI:
    """Return the API app. Every request runs with the settings in config.

    model_factory makes the model for each run; tests pass one that returns a fake.
    sweep_interval is the seconds between fleet sweeps; None turns the sweep off.
    The sweep starts with the app's lifespan and stops with it.
    auth turns on OpenID Connect sign-in; None leaves the API open, for local use.
    verifier checks tokens; tests pass one with a local signing key.
    web_dir is the built web UI to serve at /; None serves the API alone.
    """
    settings = config.settings
    # The code is loaded once, so the commit and prompts cannot change while the app runs.
    single = current_provenance(SYSTEM_PROMPT)
    multi = current_provenance(MULTI_AGENT_PROMPTS)

    def default_model() -> ModelClient:
        return AnthropicModel(
            settings.model, effort=settings.effort, prompt_cache=settings.prompt_cache
        )

    make_model = model_factory or default_model
    cache = ClusterCache(config)
    sweeper = (
        None
        if sweep_interval is None
        else FleetSweeper(config.server, config.server_args, sweep_interval)
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if config.store is not None:
            await config.store.open()
        if sweeper is not None:
            sweeper.start()
        try:
            yield
        finally:
            if sweeper is not None:
                await sweeper.stop()
            if config.store is not None:
                await config.store.close()

    app = FastAPI(title="hpc-ops", version=__version__, lifespan=lifespan)

    if auth is not None and verifier is None:
        verifier = TokenVerifier(auth)
    bearer = HTTPBearer(auto_error=False)

    def signed_in(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> User | None:
        """Require a valid access token when auth is on; return its user, or None when off.

        A plain def, so FastAPI runs it in a worker thread: fetching the IdP's
        signing keys is a blocking HTTP call, made only when a new key id appears.
        """
        if verifier is None:
            return None
        challenge = {"WWW-Authenticate": "Bearer"}
        if credentials is None:
            raise HTTPException(401, "sign in required", headers=challenge)
        try:
            return verifier.verify(credentials.credentials)
        except InvalidToken as err:
            _log.info("rejected a token: %s", err)
            raise HTTPException(401, "invalid or expired token", headers=challenge) from err
        except MissingScope as err:
            raise HTTPException(403, str(err)) from err
        except KeysUnavailable as err:
            _log.warning("cannot check tokens: %s", err)
            raise HTTPException(503, "the sign-in provider's keys are not available") from err

    protected = [Depends(signed_in)]

    # Only with sign-in and recording both on is there a user to record.
    key = (
        None
        if verifier is None or config.store is None or config.user_key_file is None
        else user_key(config.user_key_file, create=config.create_user_key)
    )

    def asker(user: Annotated[User | None, Depends(signed_in)]) -> str | None:
        """The signed-in user's userId, or None when sign-in or recording is off."""
        if user is None or key is None:
            return None
        return user_id(key, user.issuer, user.subject)

    async def checked(request: AskRequest) -> AskRequest:
        """Reject a request that names a cluster the server does not serve.

        This runs as a dependency, before the endpoint starts streaming, so the
        client gets a plain 422 rather than an error event.
        """
        if request.clusters is not None:
            known = {cluster["name"] for cluster in await cache.get()}
            unknown = [name for name in request.clusters if name not in known]
            if unknown:
                raise HTTPException(422, f"unknown clusters: {', '.join(unknown)}")
        return request

    @app.get("/api/health")
    def health() -> dict[str, str]:
        """Report that the API is up. Open to anyone, so it says nothing else."""
        return {"status": "ok", "version": __version__}

    @app.get("/api/auth/config")
    def auth_config() -> dict[str, Any]:
        """Tell the web UI whether to sign in, and how. The ids are public by design."""
        if auth is None:
            return {"mode": "off"}
        config: dict[str, Any] = {
            "mode": "oidc",
            "provider": auth.provider,
            "providerName": auth.display_name,
            "issuer": auth.issuer,
            "clientId": auth.client_id,
            "scope": auth.request_scope,
        }
        if auth.send_audience:
            config["audience"] = auth.audience
        return config

    @app.get("/api/settings", dependencies=protected)
    def settings_view() -> dict[str, Any]:
        """Report the settings the API runs with, for the Settings view."""
        return {
            "version": __version__,
            "auth": "off" if auth is None else "oidc",
            "authIssuer": None if auth is None else auth.issuer,
            "model": settings.model,
            "effort": settings.effort,
            "promptCache": settings.prompt_cache,
            "backend": settings.backend,
            "scenario": settings.scenario,
            "clusterName": settings.cluster_name,
            "maxTurns": settings.max_turns,
            "recording": config.store is not None,
            "sweepIntervalSeconds": sweep_interval,
            "agentCommit": single.commit,
            "agentDirty": single.dirty,
            "promptSha256": {"single": single.prompt_sha256, "multi": multi.prompt_sha256},
        }

    @app.get("/api/fleet", dependencies=protected)
    def fleet(response: Response) -> dict[str, Any]:
        """Return the latest sweep: a card per cluster and the attention items.

        404 when the sweep is off; 503 with Retry-After until the first sweep ends.
        """
        if sweeper is None:
            raise HTTPException(404, "the fleet sweep is off")
        snapshot = sweeper.snapshot
        if snapshot is None:
            detail = "the first fleet sweep has not finished"
            if sweeper.last_error is not None:
                detail += f"; last error: {sweeper.last_error}"
            raise HTTPException(503, detail, headers={"Retry-After": "5"})
        response.headers["Cache-Control"] = "no-store"
        return {
            **snapshot.to_json(),
            "intervalSeconds": sweeper.interval_seconds,
            "lastError": sweeper.last_error,
        }

    @app.get("/api/clusters", dependencies=protected)
    async def clusters() -> dict[str, Any]:
        """List the clusters the server serves, as list_clusters reports them."""
        return {"clusters": await cache.get()}

    def run_store() -> RunStore:
        if config.store is None:
            raise HTTPException(404, "run recording is off")
        return config.store

    @app.get("/api/runs", dependencies=protected)
    async def list_runs(
        me: Annotated[str | None, Depends(asker)],
        q: Annotated[str, Query(max_length=200)] = "",
        limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 50,
        before: Annotated[str | None, Query(pattern=RUN_ID_PATTERN)] = None,
        mine: bool = False,
    ) -> dict[str, Any]:
        """List recorded runs newest first, one page at a time; mine keeps your own."""
        if not mine:
            return await run_store().page(q, limit, before)
        if me is None:
            raise HTTPException(400, "mine needs sign-in, so runs record who asked them")
        return await run_store().page(q, limit, before, user=me)

    @app.delete("/api/runs/mine", dependencies=protected)
    async def erase_my_runs(
        me: Annotated[str | None, Depends(asker)],
        confirm: Annotated[str, Query()] = "",
        dry_run: Annotated[bool, Query(alias="dryRun")] = False,
    ) -> dict[str, Any]:
        """Delete every run you asked. Needs ?confirm=erase; ?dryRun=true only counts."""
        if me is None:
            raise HTTPException(400, "erasing needs sign-in, so runs record who asked them")
        store = run_store()
        if dry_run:
            return {"erased": 0, "matching": await store.erase(me, dry_run=True)}
        if confirm != ERASE_CONFIRMATION:
            raise HTTPException(400, f"add ?confirm={ERASE_CONFIRMATION} to erase your runs")
        erased = await store.erase(me)
        _log.info("erased %d runs for one signed-in user", erased)
        return {"erased": erased, "matching": 0}

    @app.get("/api/runs/{run_id}", dependencies=protected)
    async def get_run(
        run_id: Annotated[str, PathParam(pattern=RUN_ID_PATTERN)],
        me: Annotated[str | None, Depends(asker)],
    ) -> dict[str, Any]:
        """Return one recorded run with its answer, tool calls and whether you asked it."""
        run = await run_store().get(run_id, viewer=me)
        if run is None:
            raise HTTPException(404, "no run with that id")
        return run

    @app.post("/api/ask", response_class=EventSourceResponse, dependencies=protected)
    async def ask_endpoint(
        request: Annotated[AskRequest, Depends(checked)],
        me: Annotated[str | None, Depends(asker)],
    ) -> AsyncIterator[ServerSentEvent]:
        """Answer one question, streaming tool calls as they finish."""
        async for event in _run_events(request, config, make_model, user=me):
            yield event

    if web_dir is not None:
        # Last, so it only gets the paths no endpoint above matched.
        app.mount("/", WebFiles(web_dir), name="web")

    return app


async def _run_events(
    request: AskRequest, config: AskConfig, make_model: ModelFactory, user: str | None = None
) -> AsyncIterator[ServerSentEvent]:
    """Run the agent in a task and yield its events as they happen.

    If the client disconnects, the generator is closed and the run is cancelled,
    which also stops the MCP server process.
    """
    queue: asyncio.Queue[ServerSentEvent | None] = asyncio.Queue()
    run_id = str(uuid.uuid4())

    def on_tool_start(agent: str, call: ToolCall) -> None:
        data = {"id": call.id, "agent": agent, "name": call.name, "arguments": call.arguments}
        queue.put_nowait(ServerSentEvent(event="tool_start", data=data))

    def on_tool_call(agent: str, call: ToolCall, output: ToolOutput) -> None:
        data = {
            "id": call.id,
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
                clusters=request.clusters,
                user=user,
                on_tool_start=on_tool_start,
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
            "clusters": request.clusters,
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
