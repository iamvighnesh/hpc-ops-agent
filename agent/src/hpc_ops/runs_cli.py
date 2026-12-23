"""`hpc-ops runs export`, `import` and `erase` (ADR 0004).

export writes every run record as JSON Lines, oldest first, from whichever store the
agent uses: PostgreSQL when HPC_OPS_DATABASE_URL is set, otherwise the --record file.
agent-evals reads that output the same way it reads runs.jsonl.

import copies a runs.jsonl file into PostgreSQL once, for moving from the JSONL store.
Runs already in the database are skipped, so it can be run again safely.

erase deletes every run one person asked, from either store, for an operator acting
on that person's request. Runs store only an opaque userId, so erase computes it
from the person's OIDC issuer and subject with the same user-id key the API uses.
Without --yes it only counts the runs.
"""

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO
from uuid import UUID

from hpc_ops.postgres_store import DATABASE_URL_ENV, PostgresRunStore, RecordRefusedError
from hpc_ops.run_record import USER_KEY_FILE_ENV, USER_KEY_NAME, user_id, user_key
from hpc_ops.runs import JsonlRunStore, RunStore


def add_runs_command(
    commands: "argparse._SubParsersAction[argparse.ArgumentParser]", default_record: Path
) -> None:
    runs = commands.add_parser("runs", help="export, import or erase run records")
    actions = runs.add_subparsers(
        dest="runs_command", metavar="{export,import,erase}", required=True
    )

    export = actions.add_parser(
        "export",
        help="write every run as JSON Lines, oldest first",
        description=f"Reads PostgreSQL when {DATABASE_URL_ENV} is set, otherwise --record.",
    )
    export.add_argument(
        "--record",
        type=Path,
        default=default_record,
        help=f"JSONL file to read when {DATABASE_URL_ENV} is not set (default: {default_record})",
    )
    export.add_argument(
        "--format", choices=["jsonl"], default="jsonl", help="output format (default: jsonl)"
    )
    export.add_argument(
        "--output",
        type=Path,
        metavar="FILE",
        help="file to create; it must not exist yet (default: standard output)",
    )

    imp = actions.add_parser(
        "import",
        help=f"copy a runs.jsonl file into the PostgreSQL database {DATABASE_URL_ENV} names",
    )
    imp.add_argument("file", type=Path, help="the JSONL file to import, such as runs/runs.jsonl")

    erase = actions.add_parser(
        "erase",
        help="delete every run one signed-in person asked",
        description=(
            f"Deletes from PostgreSQL when {DATABASE_URL_ENV} is set, otherwise from "
            f"--record. The userId comes from --issuer and --subject with the key in "
            f"{USER_KEY_FILE_ENV}, or {USER_KEY_NAME} beside --record. Without --yes, "
            "only counts the runs."
        ),
    )
    erase.add_argument(
        "--issuer", required=True, help="the person's OIDC issuer (the iss claim of their token)"
    )
    erase.add_argument(
        "--subject",
        required=True,
        help="the person's oid claim if their tokens carry one (Entra ID), else sub",
    )
    erase.add_argument(
        "--record",
        type=Path,
        default=default_record,
        help=f"JSONL run file, and where the key is when {USER_KEY_FILE_ENV} is not set "
        f"(default: {default_record})",
    )
    erase.add_argument("--yes", action="store_true", help="delete the runs, not only count them")


async def run_runs_command(args: argparse.Namespace) -> int:
    """Run export or import; return the exit code."""
    url = os.environ.get(DATABASE_URL_ENV, "").strip()
    if args.runs_command == "export":
        store: RunStore = PostgresRunStore(url) if url else JsonlRunStore(args.record)
        if args.output is None:
            return await _export(store, sys.stdout)
        try:
            with args.output.open("x", encoding="utf-8") as out:
                return await _export(store, out)
        except FileExistsError:
            print(f"hpc-ops: {args.output} already exists; choose a new file", file=sys.stderr)
            return 2
    if args.runs_command == "erase":
        return await _erase(args, PostgresRunStore(url) if url else JsonlRunStore(args.record))
    if not url:
        print(f"hpc-ops: set {DATABASE_URL_ENV} to the database to import into", file=sys.stderr)
        return 2
    return await _import(args.file, PostgresRunStore(url))


async def _export(store: RunStore, out: TextIO) -> int:
    count = 0
    await store.open()
    try:
        async for record in store.export():
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
            count += 1
    finally:
        await store.close()
    print(f"hpc-ops: exported {count} runs from {store.describe()}", file=sys.stderr)
    return 0


async def _import(path: Path, store: PostgresRunStore) -> int:
    if not path.is_file():
        print(f"hpc-ops: {path} is not a file", file=sys.stderr)
        return 2
    parsed = JsonlRunStore(path).records()  # lines that are not JSON or lack a runId are logged
    valid = [record for record in parsed if importable(record)]
    for record in parsed:
        if not importable(record):
            print(
                f"hpc-ops: skipped run {record['runId']!r}: runId must be a UUID and "
                "startedAt an ISO 8601 time with an offset",
                file=sys.stderr,
            )
    await store.open()
    try:
        added, present = await store.import_records(valid)
    except RecordRefusedError as err:
        print(f"hpc-ops: {err}", file=sys.stderr)
        return 2
    finally:
        await store.close()
    print(
        f"hpc-ops: imported {added} runs into {store.describe()}; {present} were already "
        f"there; {len(parsed) - len(valid)} skipped",
        file=sys.stderr,
    )
    return 0


async def _erase(args: argparse.Namespace, store: RunStore) -> int:
    shared = os.environ.get(USER_KEY_FILE_ENV, "").strip()
    key_file = Path(shared) if shared else args.record.parent / USER_KEY_NAME
    try:
        # Never create a key here: a new key would match nobody's runs.
        key = user_key(key_file, create=False)
    except ValueError as err:
        print(f"hpc-ops: {err}; runs cannot be matched to a person", file=sys.stderr)
        return 2
    person = user_id(key, args.issuer, args.subject)
    await store.open()
    try:
        count = await store.erase(person, dry_run=not args.yes)
    finally:
        await store.close()
    if args.yes:
        print(f"hpc-ops: erased {count} runs from {store.describe()}", file=sys.stderr)
    else:
        print(
            f"hpc-ops: {count} runs in {store.describe()} match; add --yes to erase them",
            file=sys.stderr,
        )
    return 0


def importable(record: dict[str, Any]) -> bool:
    """True when runId is a UUID and startedAt an ISO 8601 time with a UTC offset.

    PostgreSQL would also take words such as "yesterday" as a time, so check here.
    """
    try:
        UUID(record["runId"])
        started = datetime.fromisoformat(record["startedAt"])
    except (KeyError, TypeError, ValueError):
        return False
    return started.utcoffset() is not None
