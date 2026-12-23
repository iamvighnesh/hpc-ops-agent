"""Run records in PostgreSQL (ADR 0004), for API replicas that share one history.

HPC_OPS_DATABASE_URL, a standard postgresql:// connection URI, selects this store;
without it, runs stay in the JSONL file. The store uses only core SQL and jsonb, so it
works the same on any managed PostgreSQL service and on a self-hosted cluster.

Each record is kept whole in a jsonb column, beside the columns that lists filter and
sort by. Responses are shaped by runs.summary and runs.detail, as for the JSONL file,
so both stores answer the API the same way.

The schema lives in numbered SQL files in the migrations folder. open() applies the
ones the database has not seen, in order and in one transaction, under an advisory
lock so that replicas starting together apply each file once.
"""

from collections.abc import AsyncIterator, Iterable
from importlib import resources
from typing import Any
from uuid import UUID

import psycopg
from psycopg import AsyncConnection
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import TupleRow
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool, PoolTimeout

from hpc_ops.runs import detail, summary

DATABASE_URL_ENV = "HPC_OPS_DATABASE_URL"

# Any fixed number shared by every replica; it only has to differ from other apps' locks.
_MIGRATION_LOCK = 0x4850434F5053  # "HPCOPS"
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_TLS_MODES = {"require", "verify-ca", "verify-full"}
CONNECT_TIMEOUT_SECONDS = 10.0


class DatabaseUnavailableError(RuntimeError):
    """The database could not be reached when the store opened."""


class RecordRefusedError(RuntimeError):
    """The database refused one record of an import, so the import added nothing."""


def migrations() -> list[tuple[str, str]]:
    """Return (version, SQL) for every migration file, in the order they apply."""
    folder = resources.files("hpc_ops") / "migrations"
    files = sorted((f for f in folder.iterdir() if f.name.endswith(".sql")), key=lambda f: f.name)
    return [(f.name.removesuffix(".sql"), f.read_text(encoding="utf-8")) for f in files]


def check_url(url: str) -> dict[str, str]:
    """Parse a connection URI; raise ValueError if it would reach a remote host without TLS."""
    try:
        params: dict[str, str] = {k: str(v) for k, v in conninfo_to_dict(url).items()}
    except Exception as err:  # psycopg raises ProgrammingError for malformed URIs
        raise ValueError(f"{DATABASE_URL_ENV} is not a valid connection URI") from err
    hosts = params.get("host", "").split(",")
    local = all(not h or h in _LOCAL_HOSTS or h.startswith("/") for h in hosts)
    if not local and params.get("sslmode") not in _TLS_MODES:
        raise ValueError(
            f"{DATABASE_URL_ENV} reaches {params.get('host')} without TLS: "
            "add sslmode=verify-full (or require) to the URI"
        )
    return params


class PostgresRunStore:
    """Records in one PostgreSQL table; open() before use, close() when done."""

    def __init__(self, url: str, *, max_size: int = 4) -> None:
        self._params = check_url(url)
        self._pool: AsyncConnectionPool[AsyncConnection[TupleRow]] = AsyncConnectionPool(
            url, min_size=1, max_size=max_size, open=False
        )

    def describe(self) -> str:
        """The database and host, never the user or password."""
        host = self._params.get("host") or "local socket"
        port = self._params.get("port")
        where = f"{host}:{port}" if port else host
        return f"PostgreSQL database {self._params.get('dbname', '(default)')} on {where}"

    async def open(self) -> None:
        try:
            await self._pool.open(wait=True, timeout=CONNECT_TIMEOUT_SECONDS)
        except PoolTimeout as err:
            await self._pool.close()
            raise DatabaseUnavailableError(
                f"cannot reach {self.describe()} within {CONNECT_TIMEOUT_SECONDS:g} s; "
                "check the host, port, credentials and TLS settings in "
                f"{DATABASE_URL_ENV}"
            ) from err
        async with self._pool.connection() as conn:
            await _migrate(conn)

    async def close(self) -> None:
        await self._pool.close()

    async def append(self, record: dict[str, Any]) -> None:
        async with self._pool.connection() as conn:
            await conn.execute(_INSERT, _row(record))

    async def import_records(self, records: Iterable[dict[str, Any]]) -> tuple[int, int]:
        """Add records in order, in one transaction; return (added, already present).

        A run whose runId is already stored is left as it is, so an import can be
        repeated. If any record is refused, nothing is added.
        """
        added = present = 0
        async with self._pool.connection() as conn, conn.transaction():
            for record in records:
                try:
                    cursor = await conn.execute(
                        _INSERT + " ON CONFLICT (run_id) DO NOTHING", _row(record)
                    )
                except psycopg.DataError as err:  # e.g. a bad timestamp, or \u0000 in text
                    raise RecordRefusedError(
                        f"run {record['runId']} was refused ({err.sqlstate}: {err}); "
                        "nothing was imported"
                    ) from err
                if cursor.rowcount == 1:
                    added += 1
                else:
                    present += 1
        return added, present

    async def page(
        self,
        query: str = "",
        limit: int = 50,
        before: str | None = None,
        user: str | None = None,
    ) -> dict[str, Any]:
        # Same match as the JSONL store: the question or a cluster name contains the text.
        pattern = "%" + _escape_like(query.strip()) + "%"
        async with self._pool.connection() as conn:
            if before is not None:
                if not _is_uuid(before):
                    return {"runs": [], "next": None}
                row = await (
                    await conn.execute("SELECT seq FROM runs WHERE run_id = %s", (before,))
                ).fetchone()
                if row is None:
                    return {"runs": [], "next": None}
                below = row[0]
            else:
                below = None
            cursor = await conn.execute(
                "SELECT record FROM runs"
                " WHERE (%(below)s::bigint IS NULL OR seq < %(below)s)"
                " AND (%(user)s::text IS NULL OR user_id = %(user)s)"
                " AND (question ILIKE %(pattern)s OR EXISTS ("
                "  SELECT 1 FROM jsonb_array_elements_text("
                "   CASE jsonb_typeof(record->'settings'->'clusters')"
                "    WHEN 'array' THEN record->'settings'->'clusters' ELSE '[]'::jsonb END) c"
                "  WHERE c ILIKE %(pattern)s))"
                " ORDER BY seq DESC LIMIT %(limit)s",
                {"below": below, "user": user, "pattern": pattern, "limit": limit + 1},
            )
            rows = await cursor.fetchall()
        chosen = [row[0] for row in rows[:limit]]
        more = len(rows) > limit
        return {
            "runs": [summary(r) for r in chosen],
            "next": chosen[-1]["runId"] if more and chosen else None,
        }

    async def erase(self, user: str, *, dry_run: bool = False) -> int:
        async with self._pool.connection() as conn, conn.transaction():
            if dry_run:
                row = await (
                    await conn.execute("SELECT count(*) FROM runs WHERE user_id = %s", (user,))
                ).fetchone()
                return 0 if row is None else int(row[0])
            cursor = await conn.execute("DELETE FROM runs WHERE user_id = %s", (user,))
            return cursor.rowcount

    async def get(self, run_id: str, viewer: str | None = None) -> dict[str, Any] | None:
        if not _is_uuid(run_id):  # the column is uuid, so any other text cannot match
            return None
        async with self._pool.connection() as conn:
            row = await (
                await conn.execute("SELECT record FROM runs WHERE run_id = %s", (run_id,))
            ).fetchone()
        return None if row is None else detail(row[0], viewer)

    async def export(self) -> AsyncIterator[dict[str, Any]]:
        # A server-side cursor (named, inside a transaction), so a large table streams.
        async with (
            self._pool.connection() as conn,
            conn.transaction(),
            conn.cursor(name="export_runs") as cursor,
        ):
            await cursor.execute("SELECT record FROM runs ORDER BY seq")
            async for row in cursor:
                yield row[0]


_INSERT = (
    "INSERT INTO runs (run_id, started_at, user_id, agent_version, outcome, mode, question,"
    " record) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
)


def _row(record: dict[str, Any]) -> tuple[Any, ...]:
    return (
        record["runId"],
        record["startedAt"],
        record.get("userId"),
        record.get("agentVersion"),
        record.get("outcome"),
        record.get("mode", "single"),
        record.get("question", ""),
        Jsonb(record),
    )


async def _migrate(conn: AsyncConnection[TupleRow]) -> None:
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(%s)", (_MIGRATION_LOCK,))
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = {
            row[0]
            for row in await (
                await conn.execute("SELECT version FROM schema_migrations")
            ).fetchall()
        }
        for version, sql in migrations():
            if version in done:
                continue
            # Without parameters, one execute may hold several statements.
            await conn.execute(sql.encode())
            await conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (version,))


def _is_uuid(text: str) -> bool:
    try:
        UUID(text)
    except ValueError:
        return False
    return True


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
