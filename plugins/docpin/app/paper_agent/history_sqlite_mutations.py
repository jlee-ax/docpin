from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable

import paper_agent.history as history
from paper_agent.history_capacity_policy import (
    HistoryCapacityPolicy,
    history_capacity_permits,
    require_history_capacity_policy,
)
from paper_agent.history_semantic_epoch import active_source_identity, commit_semantic_change
from paper_agent.history_relation_input_epoch import refresh_relation_identity
from paper_agent.history_sqlite_migrations import SQLITE_SCHEMA_VERSION
from paper_agent.history_sqlite_rows import catalog_entry, load_edges, load_nodes
from paper_agent.models import JsonObject, JsonValue


_CHUNK = 400


def _json(value: JsonValue) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def transact(
    connection: sqlite3.Connection,
    byte_budget: int,
    capacity_policy: HistoryCapacityPolicy,
    action: Callable[[], None],
) -> None:
    policy = require_history_capacity_policy(capacity_policy)
    page_size = int(connection.execute("PRAGMA page_size").fetchone()[0])
    page_count = int(connection.execute("PRAGMA page_count").fetchone()[0])
    if byte_budget < page_size * 8 or page_count * page_size > byte_budget:
        raise history.HistoryStoreError("history_storage_capacity")
    connection.execute(f"PRAGMA max_page_count = {max(8, byte_budget // page_size)}")
    connection.execute("BEGIN IMMEDIATE")
    try:
        node_count = int(connection.execute("SELECT COUNT(*) FROM nodes").fetchone()[0])
        edge_count = int(connection.execute("SELECT COUNT(*) FROM edges").fetchone()[0])
        if not history_capacity_permits(policy, node_count, edge_count):
            raise history.HistoryStoreError("history_artifact_invalid")
        connection.executemany(
            "INSERT OR IGNORE INTO schema_meta VALUES(?,?)",
            (("schema_version", SQLITE_SCHEMA_VERSION), ("canonical_order_version", "1"), ("catalog_epoch", "0")),
        )
        connection.execute(
            "INSERT OR IGNORE INTO revisions("
            "revision_id,graph_revision,catalog_epoch,canonical_order_epoch,committed_at,semantic_input_epoch"
            ") VALUES(1,0,0,1,?,0)",
            (history._now(),),
        )
        action()
        row = connection.execute(
            "SELECT relation_universe_digest FROM revisions WHERE revision_id=1"
        ).fetchone()
        if row is not None and not str(row[0]):
            refresh_relation_identity(connection, initialize=True)
        if int(connection.execute("PRAGMA page_count").fetchone()[0]) * page_size > byte_budget:
            raise history.HistoryStoreError("history_storage_capacity")
        connection.commit()
    except history.HistoryStoreError:
        connection.rollback()
        raise
    except sqlite3.Error as error:
        connection.rollback()
        if getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL:
            raise history.HistoryStoreError("history_storage_capacity") from None
        raise history.HistoryStoreError("history_write_failed") from None
    except (KeyError, TypeError, ValueError):
        connection.rollback()
        raise


def operation_applied(connection: sqlite3.Connection, operation_id: str) -> bool:
    checked = history._operation_id(operation_id)
    return bool(checked and connection.execute(
        "SELECT 1 FROM operations WHERE operation_id=?",
        (checked,),
    ).fetchone())


def mutation_receipt(connection: sqlite3.Connection) -> JsonObject:
    row = connection.execute("SELECT graph_revision FROM revisions WHERE revision_id=1").fetchone()
    if row is None:
        raise history.HistoryStoreError("history_artifact_invalid")
    return {"graph": {"revision": int(row["graph_revision"])}}


def source_state(connection: sqlite3.Connection, source_id: str) -> JsonObject:
    checked = history._source_id(source_id)
    row = connection.execute("SELECT * FROM catalog_aliases WHERE source_id=?", (checked,)).fetchone()
    if row is None:
        raise history.HistoryStoreError("history_source_missing")
    entry = catalog_entry(row)
    return {key: entry[key] for key in (
        "source_type", "source_id", "name", "file_name", "source_url", "source_url_redacted", "updated_at"
    )}


def require_capacity(connection: sqlite3.Connection, source_id: str) -> None:
    checked = history._source_id(source_id)
    if connection.execute("SELECT 1 FROM catalog_aliases WHERE source_id=?", (checked,)).fetchone():
        return
    if int(connection.execute("SELECT COUNT(*) FROM catalog_aliases").fetchone()[0]) >= history.MAX_LIBRARY_ENTRIES:
        raise history.HistoryStoreError("history_library_limit_exceeded")


def _store_entry(connection: sqlite3.Connection, entry: JsonObject, alias_order: int) -> None:
    source_id = str(entry["source_id"])
    fingerprint = str(entry["source_fingerprint"])
    canonical_key = fingerprint or f"source:{source_id}"
    connection.execute(
        "INSERT INTO canonical_sources VALUES(?,?) ON CONFLICT(canonical_key) DO UPDATE SET "
        "source_fingerprint=excluded.source_fingerprint",
        (canonical_key, fingerprint),
    )
    connection.execute(
        "INSERT INTO catalog_aliases VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(source_id) DO UPDATE SET "
        "canonical_key=excluded.canonical_key,source_type=excluded.source_type,name=excluded.name,"
        "file_name=excluded.file_name,source_url=excluded.source_url,source_url_redacted=excluded.source_url_redacted,"
        "archived=excluded.archived,studied=excluded.studied,studied_at=excluded.studied_at,"
        "source_fingerprint=excluded.source_fingerprint,artifact_generation=excluded.artifact_generation,"
        "paper_agent_json=excluded.paper_agent_json,updated_at=excluded.updated_at",
        (
            source_id, canonical_key, alias_order, entry["source_type"], entry["name"], entry["file_name"] or "",
            entry["source_url"] or "", int(bool(entry["source_url_redacted"])), int(bool(entry["archived"])),
            int(bool(entry["studied"])), entry["studied_at"] or "", fingerprint, entry["artifact_generation"],
            _json(entry["paper_agent"]), entry["updated_at"],
        ),
    )
    generation = str(entry["artifact_generation"])
    if generation:
        next_order = int(connection.execute(
            "SELECT COALESCE(MAX(generation_order),-1)+1 FROM source_generations WHERE source_id=?",
            (source_id,),
        ).fetchone()[0])
        connection.execute(
            "INSERT INTO source_generations VALUES(?,?,?,?,?) ON CONFLICT(source_id,generation) DO UPDATE SET "
            "source_fingerprint=excluded.source_fingerprint",
            (source_id, generation, next_order, fingerprint, entry["updated_at"]),
        )


def note_source(connection: sqlite3.Connection, state: JsonObject) -> None:
    entry = history._entry_from_state(state)
    row = connection.execute("SELECT * FROM catalog_aliases WHERE source_id=?", (entry["source_id"],)).fetchone()
    before_identity: tuple[str, str, str] | None = None
    if row is None:
        if int(connection.execute("SELECT COUNT(*) FROM catalog_aliases").fetchone()[0]) >= history.MAX_LIBRARY_ENTRIES:
            raise history.HistoryStoreError("history_library_limit_exceeded")
        order = int(connection.execute("SELECT COALESCE(MAX(alias_order),-1)+1 FROM catalog_aliases").fetchone()[0])
    else:
        current = catalog_entry(row)
        if connection.execute(
            "SELECT 1 FROM node_refs WHERE source_id=? LIMIT 1", (entry["source_id"],)
        ).fetchone() is not None:
            before_identity = active_source_identity(current)
        for key in ("source_type", "name", "updated_at", "source_url", "source_url_redacted", "file_name"):
            current[key] = entry[key]
        if entry["source_fingerprint"]:
            current["source_fingerprint"] = entry["source_fingerprint"]
        entry = current
        order = int(row["alias_order"])
    _store_entry(connection, entry, order)
    if before_identity != active_source_identity(entry) and before_identity is not None:
        revision = int(connection.execute(
            "SELECT graph_revision FROM revisions WHERE revision_id=1"
        ).fetchone()[0])
        commit_semantic_change(
            connection,
            revision,
            relation_trigger_source_ids=(str(entry["source_id"]),),
        )


def set_archived(connection: sqlite3.Connection, source_id: str, archived: bool) -> None:
    checked = history._source_id(source_id)
    row = connection.execute("SELECT archived FROM catalog_aliases WHERE source_id=?", (checked,)).fetchone()
    if row is None:
        raise history.HistoryStoreError("history_source_missing")
    if bool(row["archived"]) is archived:
        return
    affects_relations = connection.execute(
        "SELECT 1 FROM node_refs WHERE source_id=? UNION ALL "
        "SELECT 1 FROM edge_refs WHERE source_id=? LIMIT 1",
        (checked, checked),
    ).fetchone() is not None
    connection.execute("UPDATE catalog_aliases SET archived=? WHERE source_id=?", (int(archived), checked))
    revision = int(connection.execute("SELECT graph_revision FROM revisions WHERE revision_id=1").fetchone()[0])
    next_revision = min(2_147_483_647, revision + 1)
    if affects_relations:
        commit_semantic_change(
            connection,
            next_revision,
            relation_trigger_source_ids=(checked,),
        )
    else:
        connection.execute(
            "UPDATE revisions SET graph_revision=?,committed_at=? WHERE revision_id=1",
            (next_revision, history._now()),
        )


def _chunks(values: set[str]) -> list[list[str]]:
    ordered = sorted(values)
    return [ordered[offset:offset + _CHUNK] for offset in range(0, len(ordered), _CHUNK)]


def _matching_ids(connection: sqlite3.Connection, sql: str, values: set[str]) -> set[str]:
    result: set[str] = set()
    for chunk in _chunks(values):
        placeholders = ",".join("?" for _value in chunk)
        result.update(str(row[0]) for row in connection.execute(sql.format(placeholders), chunk))
    return result


def _patch_ids(
    source_id: str,
    patch: JsonObject | None,
    existing_node_ids: dict[str, str] | None = None,
) -> tuple[set[str], set[str]]:
    if not isinstance(patch, dict) or not isinstance(patch.get("nodes"), list):
        return set(), set()
    try:
        scope = history._digest(_json(patch))
    except (TypeError, ValueError):
        return set(), set()
    node_ids: set[str] = set()
    keys: dict[str, str] = {}
    for raw in patch["nodes"]:
        if not isinstance(raw, dict):
            continue
        key = raw.get("key")
        node_id = raw.get("node_id")
        if not isinstance(node_id, str) and existing_node_ids and isinstance(key, str):
            node_id = existing_node_ids.get(key)
        if not isinstance(node_id, str) and isinstance(raw.get("key"), str) and isinstance(raw.get("kind"), str):
            node_id = history._node_id(source_id, raw["kind"], scope, raw["key"])
        if isinstance(node_id, str):
            node_ids.add(node_id)
            if isinstance(key, str):
                keys[key] = node_id
    edge_ids: set[str] = set()
    if isinstance(patch.get("edges"), list):
        for raw in patch["edges"]:
            if not isinstance(raw, dict):
                continue
            source = keys.get(raw.get("source"), raw.get("source"))
            target = keys.get(raw.get("target"), raw.get("target"))
            relation = raw.get("relation")
            if isinstance(source, str) and isinstance(target, str):
                node_ids.update((source, target))
                if isinstance(relation, str):
                    edge_ids.add(history._edge_id(source, target, relation))
    return node_ids, edge_ids
