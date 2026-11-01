from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from paper_agent.history import HistoryStoreError
from paper_agent.history_capacity_policy import HistoryCapacityPolicy
from paper_agent.history_relation_checkpoint_types import CheckpointResult
from paper_agent.history_sqlite import connect_history_database, export_history_state
from paper_agent.history_sqlite_migrations import SQLITE_SCHEMA_VERSION, require_supported_history_schema
from paper_agent.models import JsonObject, JsonValue

MIN_WRITE_RESERVE_BYTES = 16 * 1024


@dataclass(frozen=True, slots=True)
class WriteBudget:
    byte_budget: int
    reserve_bytes: int
    available_bytes: int | None = None

    def __post_init__(self) -> None:
        if (
            self.byte_budget < 1
            or self.reserve_bytes < MIN_WRITE_RESERVE_BYTES
            or self.available_bytes is not None and self.available_bytes < 0
        ):
            raise HistoryStoreError("history_admission_invalid")


def _encoded(value: JsonValue) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _digest(value: JsonValue) -> str:
    return hashlib.sha256(_encoded(value)).hexdigest()


def _rows(connection: sqlite3.Connection, table: str) -> list[JsonValue]:
    cursor = connection.execute(f"SELECT * FROM {table} ORDER BY " + ",".join(
        str(index) for index in range(1, len(connection.execute(f"SELECT * FROM {table} LIMIT 0").description or ()) + 1)
    ))
    return [
        [value.hex() if isinstance(value, bytes) else value for value in row]
        for row in cursor
    ]


def _checkpoint_rows(connection: sqlite3.Connection, schema_version: str) -> JsonObject:
    tables = {
        str(row[0]) for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name IN "
            "('relation_checkpoint_commits','relation_child_checkpoints')"
        )
    }
    expected = {"relation_checkpoint_commits", "relation_child_checkpoints"}
    if schema_version == SQLITE_SCHEMA_VERSION and tables != expected:
        raise HistoryStoreError("history_artifact_corrupt")
    if tables and tables != expected:
        raise HistoryStoreError("history_artifact_corrupt")
    if not tables:
        return {"commits": [], "children": []}
    children = connection.execute(
        "SELECT checkpoint_id,identity_version,job_id,phase,peer_identity,cursor_identity,call_ordinal,"
        "relation_input_epoch,relation_universe_digest,authority_digest,runtime_digest,kernel_digest,"
        "validator_digest,spec_digest,system_prompt_digest,system_prompt_length,prompt_digest,prompt_length,"
        "schema_digest,schema_length,image_digests_json,result_digest,result_bytes,result_length,idempotency_key,"
        "acknowledging_claim_id,lease_snapshot,acknowledged_at,consumed,consumed_by,consumed_at "
        "FROM relation_child_checkpoints ORDER BY checkpoint_id"
    )
    verified_children: list[JsonValue] = []
    for row in children:
        values = list(row)
        try:
            CheckpointResult.from_stored(
                bytes(values[22]), bytes(values[21]).hex(), expected_length=int(values[23]),
            )
        except (HistoryStoreError, TypeError, ValueError):
            raise HistoryStoreError("history_artifact_corrupt") from None
        del values[22]
        verified_children.append([value.hex() if isinstance(value, bytes) else value for value in values])
    return {
        "commits": _rows(connection, "relation_checkpoint_commits"),
        "children": verified_children,
    }


def sqlite_authority_snapshot(
    path: Path,
    *,
    capacity_policy: HistoryCapacityPolicy | None = None,
) -> JsonObject:
    target = Path(path)
    if target.is_symlink() or target.exists() and not target.is_file():
        raise HistoryStoreError("history_artifact_unsafe")
    if not target.exists():
        raise HistoryStoreError("history_artifact_missing")
    try:
        with closing(connect_history_database(target, initialize=False)) as connection:
            connection.execute("BEGIN")
            schema_version = require_supported_history_schema(connection)
            state = export_history_state(connection, capacity_policy=capacity_policy)
            revision = state["knowledge"]["revision"]
            canonical = _digest(state)
            revisions = _rows(connection, "revisions")
            queue = _digest({"revisions": revisions, "rows": _rows(connection, "relation_epoch_queue")})
            coverage = _digest({
                "revisions": revisions,
                "keys": _rows(connection, "relation_generation_keys"),
                "coverage": _rows(connection, "relation_coverage"),
                "cursors": _rows(connection, "relation_cursors"),
                "source_coverage": _rows(connection, "source_coverage"),
                "source_coverage_dispositions": _rows(connection, "source_coverage_dispositions"),
                "source_generation_staging": _rows(connection, "source_generation_staging"),
            })
            checkpoints = _digest(_checkpoint_rows(connection, schema_version))
            authority = _digest({
                "canonical": canonical, "schema": _rows(connection, "schema_meta"),
                "revisions": revisions, "queue": queue, "coverage": coverage,
                "projection": _rows(connection, "projection_metadata"),
            })
            recovery = _digest({"authority": authority, "checkpoints": checkpoints})
            connection.rollback()
    except sqlite3.Error as error:
        if str(error) == "history_schema_version_unsupported":
            raise HistoryStoreError("history_schema_unsupported") from None
        code = getattr(error, "sqlite_errorcode", 0) & 0xFF
        if code in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
            raise HistoryStoreError("history_database_locked") from None
        if code in {sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB}:
            raise HistoryStoreError("history_artifact_corrupt") from None
        raise HistoryStoreError("history_database_unavailable") from None
    except HistoryStoreError:
        raise
    except OSError:
        raise HistoryStoreError("history_database_unavailable") from None
    except (KeyError, TypeError, ValueError):
        raise HistoryStoreError("history_artifact_corrupt") from None
    return {
        "revision": int(revision), "canonical_digest": canonical,
        "authority_digest": authority, "relation_queue_digest": queue,
        "relation_coverage_digest": coverage, "checkpoint_digest": checkpoints,
        "recovery_digest": recovery,
    }


def file_write_admission(
    path: Path,
    budget: WriteBudget,
    *,
    companions: tuple[str, ...] = (),
) -> JsonObject:
    target = Path(path)
    try:
        free = shutil.disk_usage(target.parent).free if budget.available_bytes is None else budget.available_bytes
        sizes = [
            item.stat().st_size for item in (target, *(Path(f"{target}{suffix}") for suffix in companions))
            if item.exists()
        ]
        footprint = sum(sizes)
    except OSError:
        return {"status": "paused", "retryable": True, "reason": "storage_unavailable"}
    atomic_copy_bytes = sizes[0] if sizes and not companions else 0
    if (
        free < atomic_copy_bytes + budget.reserve_bytes
        or footprint + budget.reserve_bytes > budget.byte_budget
    ):
        return {"status": "paused", "retryable": True, "reason": "storage_pressure"}
    return {"status": "admitted", "retryable": False, "reason": ""}


def sqlite_write_admission(
    path: Path,
    budget: WriteBudget,
) -> JsonObject:
    target = Path(path)
    result = file_write_admission(
        target, budget, companions=("-wal", "-shm"),
    )
    if result["status"] != "admitted" or not target.exists():
        return result
    try:
        connection = sqlite3.connect(f"file:{target}?mode=rw", uri=True, timeout=0, isolation_level=None)
        try:
            connection.execute("PRAGMA busy_timeout=0")
            connection.execute("BEGIN IMMEDIATE")
            connection.rollback()
        finally:
            connection.close()
    except sqlite3.Error as error:
        locked = getattr(error, "sqlite_errorcode", None) in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}
        return {"status": "paused", "retryable": True, "reason": "writer_locked" if locked else "writer_unavailable"}
    return result


def backup_history_database(source: Path, target: Path) -> None:
    origin_path, destination = Path(source), Path(target)
    if not origin_path.is_file() or origin_path.is_symlink():
        raise HistoryStoreError("history_backup_invalid")
    temporary = destination.with_suffix(f"{destination.suffix}.next")
    if any(Path(f"{destination}{suffix}").exists() for suffix in ("-wal", "-shm", "-journal")):
        raise HistoryStoreError("history_database_busy")
    temporary.unlink(missing_ok=True)
    try:
        with closing(connect_history_database(origin_path, initialize=False)) as origin, closing(sqlite3.connect(temporary)) as copy:
            origin.backup(copy)
            if str(copy.execute("PRAGMA integrity_check").fetchone()[0]) != "ok":
                raise HistoryStoreError("history_backup_invalid")
            copy.execute("PRAGMA journal_mode=DELETE")
        temporary.replace(destination)
    except HistoryStoreError:
        raise
    except (OSError, sqlite3.Error):
        raise HistoryStoreError("history_backup_invalid") from None
    finally:
        temporary.unlink(missing_ok=True)
        for suffix in ("-wal", "-shm", "-journal"):
            Path(f"{temporary}{suffix}").unlink(missing_ok=True)


def restore_history_database(backup: Path, target: Path) -> None:
    backup_history_database(backup, target)
