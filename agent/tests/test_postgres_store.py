"""PostgreSQL store details beyond the shared RunStore suite (test_run_store.py)."""

import asyncio
import os

import pytest
from psycopg import AsyncConnection

from hpc_ops.postgres_store import (
    DatabaseUnavailableError,
    PostgresRunStore,
    check_url,
    migrations,
)

TEST_DATABASE_URL = os.environ.get("HPC_OPS_TEST_DATABASE_URL", "")
needs_database = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="HPC_OPS_TEST_DATABASE_URL is not set"
)


def test_migrations_are_numbered_sql_files_in_order() -> None:
    versions = [version for version, _ in migrations()]
    assert versions[0] == "0001_runs"
    assert versions == sorted(versions)


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://app:secret@localhost:5432/hpcops",
        "postgresql://app:secret@127.0.0.1/hpcops",
        "postgresql://app@/hpcops?host=/var/run/postgresql",
        "postgresql://app:secret@db.example.com/hpcops?sslmode=verify-full",
        "postgresql://app:secret@db.example.com/hpcops?sslmode=require",
    ],
)
def test_accepts_local_hosts_and_remote_hosts_with_tls(url: str) -> None:
    assert check_url(url)["dbname"] == "hpcops"


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://app:secret@db.example.com/hpcops",
        "postgresql://app:secret@db.example.com/hpcops?sslmode=prefer",
        "postgresql://app:secret@localhost,db.example.com/hpcops",
    ],
)
def test_refuses_a_remote_host_without_tls(url: str) -> None:
    with pytest.raises(ValueError, match="without TLS"):
        check_url(url)


def test_refuses_a_malformed_url_without_echoing_it() -> None:
    with pytest.raises(ValueError, match="not a valid connection URI") as err:
        check_url("postgresql://app:secret@host:notaport/db?nonsense=1")
    assert "secret" not in str(err.value)


def test_describe_shows_database_and_host_but_not_credentials() -> None:
    store = PostgresRunStore(
        "postgresql://app:s3cr3t@db.example.com:6432/hpcops?sslmode=verify-full"
    )
    assert store.describe() == "PostgreSQL database hpcops on db.example.com:6432"
    assert "s3cr3t" not in store.describe() and "app" not in store.describe()


async def _tables() -> set[str]:
    async with await AsyncConnection.connect(TEST_DATABASE_URL) as conn:
        rows = await (
            await conn.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = current_schema()"
            )
        ).fetchall()
    return {row[0] for row in rows}


@needs_database
@pytest.mark.anyio
async def test_replicas_starting_together_apply_each_migration_once() -> None:
    async with await AsyncConnection.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        await conn.execute("DROP TABLE IF EXISTS runs, schema_migrations")
    stores = [PostgresRunStore(TEST_DATABASE_URL) for _ in range(3)]

    await asyncio.gather(*(store.open() for store in stores))
    try:
        async with await AsyncConnection.connect(TEST_DATABASE_URL) as conn:
            applied = await (
                await conn.execute("SELECT version FROM schema_migrations ORDER BY version")
            ).fetchall()
        assert [row[0] for row in applied] == [version for version, _ in migrations()]
        assert {"runs", "schema_migrations"} <= await _tables()
    finally:
        await asyncio.gather(*(store.close() for store in stores))


@pytest.mark.anyio
async def test_an_unreachable_database_fails_fast_with_a_clear_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("hpc_ops.postgres_store.CONNECT_TIMEOUT_SECONDS", 0.5)
    store = PostgresRunStore("postgresql://app:secret@127.0.0.1:1/hpcops?connect_timeout=1")

    with pytest.raises(DatabaseUnavailableError, match="cannot reach PostgreSQL") as err:
        await store.open()
    assert "secret" not in str(err.value)
