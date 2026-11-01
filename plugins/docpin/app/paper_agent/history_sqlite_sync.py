from __future__ import annotations

import json
import sqlite3

from paper_agent.history import HistoryStoreError, _validate_state
from paper_agent.history_capacity_policy import HistoryCapacityPolicy, require_history_capacity_policy
from paper_agent.history_semantic_epoch import commit_semantic_change, semantic_input_signature
from paper_agent.history_relation_input_epoch import (
    refresh_relation_identity,
    relation_input_digest_for_state,
)
from paper_agent.history_sqlite_migrations import SQLITE_SCHEMA_VERSION
from paper_agent.history_sqlite_rows import load_edges, load_library, load_nodes
from paper_agent.models import JsonObject, JsonValue


def _json(value: JsonValue) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _delete_missing(connection: sqlite3.Connection, table: str, column: str, values: list[str]) -> None:
    if not values:
        connection.execute(f"DELETE FROM {table}")
        return
    placeholders = ",".join("?" for _value in values)
    connection.execute(f"DELETE FROM {table} WHERE {column} NOT IN ({placeholders})", values)


def _prepare_capacity(connection: sqlite3.Connection, byte_budget: int) -> tuple[int, int]:
    page_size = int(connection.execute("PRAGMA page_size").fetchone()[0])
    page_count = int(connection.execute("PRAGMA page_count").fetchone()[0])
    if byte_budget < page_size * 8 or page_count * page_size > byte_budget:
        raise HistoryStoreError("history_storage_capacity")
    max_pages = max(8, byte_budget // page_size)
    connection.execute(f"PRAGMA max_page_count = {max_pages}")
    return page_size, max_pages


def _sync_catalog(connection: sqlite3.Connection, library: list[JsonValue]) -> dict[str, str]:
    existing_ids = {
        str(row[0]) for row in connection.execute("SELECT source_id FROM catalog_aliases")
    }
    generation_by_source: dict[str, str] = {}
    desired_ids: set[str] = set()
    for order, value in enumerate(library):
        if not isinstance(value, dict):
            raise HistoryStoreError("history_artifact_invalid")
        source_id = str(value["source_id"])
        fingerprint = str(value["source_fingerprint"])
        canonical_key = fingerprint or f"source:{source_id}"
        desired_ids.add(source_id)
        connection.execute(
            "INSERT INTO canonical_sources VALUES(?,?) "
            "ON CONFLICT(canonical_key) DO UPDATE SET source_fingerprint=excluded.source_fingerprint",
            (canonical_key, fingerprint),
        )
        connection.execute(
            "INSERT INTO catalog_aliases VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(source_id) DO UPDATE SET "
            "canonical_key=excluded.canonical_key,alias_order=excluded.alias_order,"
            "source_type=excluded.source_type,name=excluded.name,file_name=excluded.file_name,"
            "source_url=excluded.source_url,source_url_redacted=excluded.source_url_redacted,"
            "archived=excluded.archived,studied=excluded.studied,studied_at=excluded.studied_at,"
            "source_fingerprint=excluded.source_fingerprint,artifact_generation=excluded.artifact_generation,"
            "paper_agent_json=excluded.paper_agent_json,updated_at=excluded.updated_at",
            (
                source_id,
                canonical_key,
                order,
                value["source_type"],
                value["name"],
                value["file_name"] or "",
                value["source_url"] or "",
                int(bool(value["source_url_redacted"])),
                int(bool(value["archived"]) or value["source_type"] != "pdf"),
                int(bool(value["studied"])),
                value["studied_at"] or "",
                fingerprint,
                value["artifact_generation"],
                _json(value["paper_agent"]),
                value["updated_at"],
            ),
        )
        generation = str(value["artifact_generation"])
        generation_by_source[source_id] = generation
        if generation:
            next_order = int(connection.execute(
                "SELECT COALESCE(MAX(generation_order),-1)+1 FROM source_generations WHERE source_id=?",
                (source_id,),
            ).fetchone()[0])
            connection.execute(
                "INSERT INTO source_generations VALUES(?,?,?,?,?) "
                "ON CONFLICT(source_id,generation) DO UPDATE SET source_fingerprint=excluded.source_fingerprint",
                (source_id, generation, next_order, fingerprint, value["updated_at"]),
            )
    if not existing_ids.issubset(desired_ids):
        raise HistoryStoreError("history_artifact_invalid")
    return generation_by_source


def _sync_nodes(
    connection: sqlite3.Connection,
    nodes: list[JsonValue],
    generation_by_source: dict[str, str],
) -> None:
    desired_ids = [str(value["id"]) for value in nodes if isinstance(value, dict)]
    offset = int(connection.execute("SELECT COALESCE(MAX(node_order),-1)+1 FROM nodes").fetchone()[0]) + len(nodes)
    connection.execute("UPDATE nodes SET node_order=node_order+?", (offset,))
    for order, value in enumerate(nodes):
        if not isinstance(value, dict):
            raise HistoryStoreError("history_artifact_invalid")
        node_id = str(value["id"])
        connection.execute(
            "INSERT INTO nodes VALUES(?,?,?,?,?,?,?) ON CONFLICT(node_id) DO UPDATE SET "
            "node_order=excluded.node_order,label=excluded.label,kind=excluded.kind,summary=excluded.summary,"
            "created_at=excluded.created_at,updated_at=excluded.updated_at",
            (node_id, order, value["label"], value["kind"], value["summary"], value["created_at"], value["updated_at"]),
        )
        connection.execute("DELETE FROM node_aliases WHERE node_id=?", (node_id,))
        connection.executemany(
            "INSERT INTO node_aliases VALUES(?,?,?)",
            ((node_id, alias_order, alias) for alias_order, alias in enumerate(value["aliases"])),
        )
        connection.execute("DELETE FROM node_refs WHERE node_id=?", (node_id,))
        for ref_order, ref in enumerate(value["source_refs"]):
            if not isinstance(ref, dict) or generation_by_source.get(str(ref["source_id"])) != ref["generation"]:
                raise HistoryStoreError("history_artifact_invalid")
            connection.execute(
                "INSERT INTO node_refs VALUES(?,?,?,?)",
                (node_id, ref_order, ref["source_id"], ref["generation"]),
            )
            connection.executemany(
                "INSERT INTO node_evidence_refs VALUES(?,?,?,?)",
                ((node_id, ref_order, evidence_order, evidence_id) for evidence_order, evidence_id in enumerate(ref["evidence_ids"])),
            )
    _delete_missing(connection, "nodes", "node_id", desired_ids)


def _sync_edges(
    connection: sqlite3.Connection,
    edges: list[JsonValue],
    generation_by_source: dict[str, str],
) -> None:
    desired_ids = [str(value["id"]) for value in edges if isinstance(value, dict)]
    _delete_missing(connection, "edges", "edge_id", desired_ids)
    offset = int(connection.execute("SELECT COALESCE(MAX(edge_order),-1)+1 FROM edges").fetchone()[0]) + len(edges)
    connection.execute("UPDATE edges SET edge_order=edge_order+?", (offset,))
    for order, value in enumerate(edges):
        if not isinstance(value, dict):
            raise HistoryStoreError("history_artifact_invalid")
        edge_id = str(value["id"])
        connection.execute(
            "INSERT INTO edges VALUES(?,?,?,?,?,?,?,?,1) ON CONFLICT(edge_id) DO UPDATE SET "
            "edge_order=excluded.edge_order,source_node_id=excluded.source_node_id,target_node_id=excluded.target_node_id,"
            "relation=excluded.relation,status=excluded.status,created_at=excluded.created_at,updated_at=excluded.updated_at",
            (edge_id, order, value["source"], value["target"], value["relation"], value["status"], value["created_at"], value["updated_at"]),
        )
        connection.execute("DELETE FROM edge_refs WHERE edge_id=?", (edge_id,))
        for ref_order, ref in enumerate(value["source_refs"]):
            if not isinstance(ref, dict) or generation_by_source.get(str(ref["source_id"])) != ref["generation"]:
                raise HistoryStoreError("history_artifact_invalid")
            connection.execute(
                "INSERT INTO edge_refs VALUES(?,?,?,?,?)",
                (edge_id, ref_order, ref["source_id"], ref["generation"], ref["status"]),
            )
            connection.executemany(
                "INSERT INTO edge_evidence_refs VALUES(?,?,?,?)",
                ((edge_id, ref_order, evidence_order, evidence_id) for evidence_order, evidence_id in enumerate(ref["evidence_ids"])),
            )


def sync_history_state(
    connection: sqlite3.Connection,
    state: JsonObject,
    *,
    byte_budget: int,
    capacity_policy: HistoryCapacityPolicy | None = None,
) -> None:
    policy = require_history_capacity_policy(capacity_policy)
    _validate_state(state, policy)
    library = state["library"]
    knowledge = state["knowledge"]
    operations = state["applied_operations"]
    if not isinstance(library, list) or not isinstance(knowledge, dict) or not isinstance(operations, list):
        raise HistoryStoreError("history_artifact_invalid")
    nodes = knowledge["nodes"]
    edges = knowledge["edges"]
    if not isinstance(nodes, list) or not isinstance(edges, list):
        raise HistoryStoreError("history_artifact_invalid")
    page_size, _max_pages = _prepare_capacity(connection, byte_budget)
    connection.execute("BEGIN IMMEDIATE")
    try:
        current_row = connection.execute(
            "SELECT graph_revision,canonical_order_epoch FROM revisions WHERE revision_id=1"
        ).fetchone()
        current_revision = int(current_row[0]) if current_row is not None else None
        current_state: JsonObject = {
            "library": load_library(connection),
            "knowledge": {"nodes": load_nodes(connection), "edges": load_edges(connection)},
        }
        semantic_before = semantic_input_signature(current_state) if current_row is not None else None
        semantic_after = semantic_input_signature(state)
        relation_before = (
            relation_input_digest_for_state(current_state, canonical_order_epoch=int(current_row[1]))
            if current_row is not None else None
        )
        relation_after = relation_input_digest_for_state(
            state,
            canonical_order_epoch=int(current_row[1]) if current_row is not None else 1,
        )
        connection.executemany(
            "INSERT OR IGNORE INTO schema_meta VALUES(?,?)",
            (("schema_version", SQLITE_SCHEMA_VERSION), ("canonical_order_version", "1"), ("catalog_epoch", "0")),
        )
        connection.execute(
            "INSERT OR IGNORE INTO revisions("
            "revision_id,graph_revision,catalog_epoch,canonical_order_epoch,committed_at,semantic_input_epoch"
            ") VALUES(1,?,0,1,'commit',0)",
            (knowledge["revision"],),
        )
        connection.execute("DELETE FROM source_generation_staging")
        connection.execute("DELETE FROM source_coverage_dispositions")
        connection.execute("DELETE FROM source_coverage")
        generation_by_source = _sync_catalog(connection, library)
        _delete_missing(
            connection,
            "edges",
            "edge_id",
            [str(value["id"]) for value in edges if isinstance(value, dict)],
        )
        _sync_nodes(connection, nodes, generation_by_source)
        _sync_edges(connection, edges, generation_by_source)
        connection.execute("DELETE FROM operations")
        connection.executemany(
            "INSERT INTO operations VALUES(?,?,?)",
            ((value["operation_id"], order, value["updated_at"]) for order, value in enumerate(operations) if isinstance(value, dict)),
        )
        if current_revision is not None:
            target_revision = int(knowledge["revision"])
            relation_changed = relation_after != relation_before
            if semantic_after != semantic_before or relation_changed:
                commit_semantic_change(
                    connection,
                    target_revision,
                    relation_inputs_changed=relation_changed,
                    relation_trigger_source_ids=(
                        str(entry["source_id"])
                        for entry in state["library"]
                        if isinstance(entry, dict)
                    ),
                )
            elif target_revision != current_revision:
                connection.execute(
                    "UPDATE revisions SET graph_revision=?,committed_at='commit' WHERE revision_id=1",
                    (target_revision,),
                )
        else:
            refresh_relation_identity(connection, initialize=True)
        if int(connection.execute("PRAGMA page_count").fetchone()[0]) * page_size > byte_budget:
            raise HistoryStoreError("history_storage_capacity")
        connection.commit()
    except HistoryStoreError:
        connection.rollback()
        raise
    except sqlite3.Error as error:
        connection.rollback()
        if getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL:
            raise HistoryStoreError("history_storage_capacity") from None
        raise HistoryStoreError("history_write_failed") from None
    except (KeyError, TypeError, ValueError):
        connection.rollback()
        raise HistoryStoreError("history_artifact_invalid") from None
