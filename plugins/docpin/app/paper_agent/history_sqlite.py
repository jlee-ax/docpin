from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Final

from paper_agent.history import (
    HISTORY_SCHEMA,
    HistoryStore,
    HistoryStoreError,
    _empty_state,
    _operation_id,
    _public_payload,
    _source_id,
    _validate_state,
)
from paper_agent.history_capacity_policy import HistoryCapacityPolicy, require_history_capacity_policy
from paper_agent.history_sqlite_graph_mutations import (
    apply_coverage_unit as mutate_apply_coverage_unit,
    apply_generation_patch as mutate_apply_generation_patch,
    mark_studied as mutate_mark_studied,
    merge_studied as mutate_merge_studied,
    publish_finalized_active_coverages as mutate_publish_finalized_active_coverages,
    reconcile as mutate_reconcile,
    staged_generation_graph as load_staged_generation_graph,
)
from paper_agent.history_sqlite_import import write_initial_history_state
from paper_agent.history_sqlite_migrations import migrate_history_schema, require_supported_history_schema
from paper_agent.history_sqlite_mutations import (
    note_source as mutate_note_source,
    mutation_receipt,
    operation_applied as sqlite_operation_applied,
    require_capacity as sqlite_require_capacity,
    set_archived as mutate_set_archived,
    source_state as sqlite_source_state,
    transact,
)
from paper_agent.history_sqlite_rows import load_edges, load_library, load_nodes
from paper_agent.models import JsonObject
from paper_agent.history_sqlite_sync import sync_history_state


SCHEMA_PATH: Final = Path(__file__).with_name("history_sqlite_schema.sql")
SAFE_WAL_VERSION: Final = (3, 51, 3)
DEFAULT_BYTE_BUDGET: Final = 250 * 1024 * 1024
BUSY_TIMEOUT_MS: Final = 150
MAX_WAL_BYTES: Final = 16 * 1024 * 1024


def _journal_mode() -> str:
    return "WAL" if sqlite3.sqlite_version_info >= SAFE_WAL_VERSION else "DELETE"


def connect_history_database(path: Path, *, initialize: bool = True) -> sqlite3.Connection:
    connection = sqlite3.connect(
        path,
        timeout=BUSY_TIMEOUT_MS / 1000,
        isolation_level=None,
    )
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        if initialize:
            schema_exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_meta'"
            ).fetchone()
            if schema_exists is not None:
                require_supported_history_schema(connection)
            selected = str(connection.execute(f"PRAGMA journal_mode = {_journal_mode()}").fetchone()[0]).upper()
            if selected != _journal_mode():
                raise HistoryStoreError("history_write_failed")
            if selected == "WAL":
                page_size = int(connection.execute("PRAGMA page_size").fetchone()[0])
                connection.execute(f"PRAGMA wal_autocheckpoint = {max(1, MAX_WAL_BYTES // page_size)}")
                connection.execute(f"PRAGMA journal_size_limit = {MAX_WAL_BYTES}")
                wal_path = Path(f"{path}-wal")
                if wal_path.exists() and wal_path.stat().st_size > MAX_WAL_BYTES:
                    checkpoint = connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                    if checkpoint is None or int(checkpoint[0]) != 0:
                        raise HistoryStoreError("history_database_locked")
            connection.execute("PRAGMA synchronous = FULL")
            if schema_exists is None:
                connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
            migrate_history_schema(connection)
    except (HistoryStoreError, OSError, UnicodeError, sqlite3.Error):
        connection.close()
        raise
    return connection


def export_history_state(
    connection: sqlite3.Connection,
    *,
    capacity_policy: HistoryCapacityPolicy | None = None,
) -> JsonObject:
    if connection.execute("SELECT 1 FROM revisions LIMIT 1").fetchone() is None:
        return _empty_state()

    revision_row = connection.execute(
        "SELECT graph_revision FROM revisions ORDER BY revision_id DESC LIMIT 1"
    ).fetchone()
    operations = [
        {"operation_id": row["operation_id"], "updated_at": row["updated_at"]}
        for row in connection.execute("SELECT operation_id, updated_at FROM operations ORDER BY operation_order")
    ]
    state: JsonObject = {
        "version": HISTORY_SCHEMA,
        "library": load_library(connection),
        "knowledge": {
            "revision": int(revision_row["graph_revision"]),
            "nodes": load_nodes(connection),
            "edges": load_edges(connection),
        },
        "applied_operations": operations,
    }
    policy = require_history_capacity_policy(capacity_policy)
    _validate_state(state, policy)
    return state


def import_history_state(
    connection: sqlite3.Connection,
    state: JsonObject,
    *,
    byte_budget: int = DEFAULT_BYTE_BUDGET,
    capacity_policy: HistoryCapacityPolicy | None = None,
) -> None:
    write_initial_history_state(
        connection,
        state,
        byte_budget=byte_budget,
        capacity_policy=capacity_policy,
    )

class SQLiteHistoryStore(HistoryStore):
    """HistoryStore semantics persisted in the normalized SQLite ledger."""

    __slots__ = ("byte_budget",)

    def __init__(
        self,
        path: Path,
        *,
        byte_budget: int = DEFAULT_BYTE_BUDGET,
        capacity_policy: HistoryCapacityPolicy | None = None,
    ) -> None:
        target = Path(path)
        if target.suffix.lower() in {".sqlite", ".sqlite3", ".db"}:
            self.path = target
        elif target.suffix:
            self.path = target.with_suffix(".sqlite3")
        else:
            self.path = target / "history.sqlite3"
        self.byte_budget = byte_budget
        self.capacity_policy = require_history_capacity_policy(capacity_policy)

    def _load(self) -> JsonObject:
        if not self.path.exists():
            return _empty_state()
        try:
            connection = connect_history_database(self.path, initialize=False)
            try:
                return export_history_state(connection, capacity_policy=self.capacity_policy)
            finally:
                connection.close()
        except HistoryStoreError:
            raise
        except (OSError, sqlite3.Error, TypeError, ValueError):
            raise HistoryStoreError("history_artifact_invalid") from None

    def operation_applied(self, operation_id: str) -> bool:
        checked = _operation_id(operation_id)
        if not self.path.exists():
            return False
        connection = connect_history_database(self.path, initialize=False)
        try:
            return sqlite_operation_applied(connection, checked)
        finally:
            connection.close()

    def library_entries(self) -> list[JsonObject]:
        if not self.path.exists():
            return []
        connection = connect_history_database(self.path, initialize=False)
        try:
            return load_library(connection)
        finally:
            connection.close()

    def source_has_knowledge(self, source_id: str, generation: str) -> bool:
        checked = _source_id(source_id)
        if not self.path.exists():
            return False
        connection = connect_history_database(self.path, initialize=False)
        try:
            return connection.execute(
                "SELECT 1 FROM node_refs WHERE source_id=? AND generation=? LIMIT 1",
                (checked, generation),
            ).fetchone() is not None
        finally:
            connection.close()

    def source_state(self, source_id: str) -> JsonObject:
        checked = _source_id(source_id)
        if not self.path.exists():
            raise HistoryStoreError("history_source_missing")
        connection = connect_history_database(self.path, initialize=False)
        try:
            return sqlite_source_state(connection, checked)
        finally:
            connection.close()

    def require_capacity(self, source_id: str) -> None:
        checked = _source_id(source_id)
        if not self.path.exists():
            return
        connection = connect_history_database(self.path, initialize=False)
        try:
            sqlite_require_capacity(connection, checked)
        finally:
            connection.close()

    def note_source(self, state: JsonObject) -> JsonObject:
        return self._mutate(lambda connection: mutate_note_source(connection, state))

    def mark_studied(
        self,
        source_id: str,
        metadata: JsonObject,
        *,
        knowledge_patch: JsonObject | None = None,
        operation_id: str = "",
    ) -> JsonObject:
        return self._mutate(lambda connection: mutate_mark_studied(
            connection,
            source_id,
            metadata,
            knowledge_patch,
            operation_id,
            self.capacity_policy,
        ))

    def apply_generation_patch(
        self,
        source_id: str,
        metadata: JsonObject,
        knowledge_patch: JsonObject,
        operation_id: str,
        *,
        coverage_evidence_ids: list[str] | None = None,
    ) -> JsonObject:
        status: list[str] = []

        def apply(connection: sqlite3.Connection) -> None:
            status.append(mutate_apply_generation_patch(
                connection,
                source_id,
                metadata,
                knowledge_patch,
                operation_id,
                self.capacity_policy,
                coverage_evidence_ids,
            ))

        receipt = self._mutate(apply)
        receipt["generation_status"] = status[0]
        return receipt

    def apply_coverage_unit(
        self,
        source_id: str,
        metadata: JsonObject,
        knowledge_patch: JsonObject | None,
        operation_id: str,
        *,
        plan_digest: str,
        total_units: int,
        unit_index: int,
        represented: int,
        redundant: int,
        irrelevant: int,
        unresolved: int,
        dispositions: list[JsonObject],
    ) -> JsonObject:
        status: list[str] = []
        generation_status: list[str] = []

        def apply(connection: sqlite3.Connection) -> None:
            status.append(mutate_apply_coverage_unit(
                connection,
                source_id,
                metadata,
                knowledge_patch,
                operation_id,
                self.capacity_policy,
                plan_digest=plan_digest,
                total_units=total_units,
                unit_index=unit_index,
                represented=represented,
                redundant=redundant,
                irrelevant=irrelevant,
                unresolved=unresolved,
                dispositions=dispositions,
            ))
            row = connection.execute(
                "SELECT artifact_generation FROM catalog_aliases WHERE source_id=?",
                (source_id,),
            ).fetchone()
            generation_status.append(
                "active" if row is not None and str(row[0]) == metadata.get("artifact_generation") else "staged"
            )

        receipt = self._mutate(apply)
        receipt["coverage_status"] = status[0]
        receipt["generation_status"] = generation_status[0]
        return receipt

    def staged_generation_graph(self, source_id: str, generation: str) -> JsonObject:
        checked = _source_id(source_id)
        if not self.path.exists():
            return {"revision": 0, "nodes": [], "edges": []}
        connection = connect_history_database(self.path, initialize=False)
        try:
            return load_staged_generation_graph(
                connection,
                checked,
                generation,
                self.capacity_policy,
            )
        finally:
            connection.close()

    def coverage_state(self, source_id: str, generation: str) -> JsonObject | None:
        checked = _source_id(source_id)
        if not self.path.exists():
            return None
        connection = connect_history_database(self.path, initialize=False)
        try:
            row = connection.execute(
                "SELECT * FROM source_coverage WHERE source_id=? AND generation=?",
                (checked, generation),
            ).fetchone()
            return dict(row) if row is not None else None
        finally:
            connection.close()

    def coverage_dispositions(self, source_id: str, generation: str) -> list[JsonObject]:
        checked = _source_id(source_id)
        if not self.path.exists():
            return []
        connection = connect_history_database(self.path, initialize=False)
        try:
            return [dict(row) for row in connection.execute(
                "SELECT plan_digest,unit_index,evidence_index,evidence_id,state,review_issue,updated_at "
                "FROM source_coverage_dispositions WHERE source_id=? AND generation=? "
                "ORDER BY unit_index,evidence_index",
                (checked, generation),
            )]
        finally:
            connection.close()

    def publish_finalized_active_coverages(self) -> int:
        published: list[int] = []
        self._mutate(lambda connection: published.append(
            mutate_publish_finalized_active_coverages(connection, self.capacity_policy)
        ))
        return published[0]

    def _set_archived(self, source_id: str, archived: bool) -> JsonObject:
        return self._mutate(lambda connection: mutate_set_archived(connection, source_id, archived))

    def merge_studied(self, items: list[tuple[JsonObject, JsonObject]]) -> JsonObject:
        return self._mutate(lambda connection: mutate_merge_studied(
            connection,
            items,
            self.capacity_policy,
        ))

    def reconcile(
        self,
        patch: JsonObject,
        *,
        operation_id: str = "",
        support_evidence_allowlist: dict[tuple[str, str], set[str]] | None = None,
        resolve_coverage_support: bool = False,
    ) -> JsonObject:
        return self._mutate(lambda connection: mutate_reconcile(
            connection,
            patch,
            operation_id,
            self.capacity_policy,
            support_evidence_allowlist,
            resolve_coverage_support,
        ))

    def _mutate(self, action: Callable[[sqlite3.Connection], None]) -> JsonObject:
        from paper_agent.history_authority_state import authority_write_lock

        with authority_write_lock(self.path.parent):
            self.path.parent.mkdir(parents=True, exist_ok=True)
            try:
                connection = connect_history_database(self.path)
                try:
                    transact(
                        connection,
                        self.byte_budget,
                        self.capacity_policy,
                        lambda: action(connection),
                    )
                    return mutation_receipt(connection)
                finally:
                    connection.close()
            except HistoryStoreError:
                raise
            except (OSError, sqlite3.Error):
                raise HistoryStoreError("history_write_failed") from None

    def _commit(self, state: JsonObject) -> JsonObject:
        from paper_agent.history_authority_state import authority_write_lock

        with authority_write_lock(self.path.parent):
            self.path.parent.mkdir(parents=True, exist_ok=True)
            try:
                connection = connect_history_database(self.path)
                try:
                    sync_history_state(
                        connection,
                        state,
                        byte_budget=self.byte_budget,
                        capacity_policy=self.capacity_policy,
                    )
                finally:
                    connection.close()
            except HistoryStoreError:
                raise
            except OSError:
                raise HistoryStoreError("history_write_failed") from None
        return _public_payload(state)
