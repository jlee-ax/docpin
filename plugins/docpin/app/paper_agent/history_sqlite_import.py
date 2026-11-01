from __future__ import annotations

import json
import sqlite3

from paper_agent.history import HistoryStoreError, _validate_state
from paper_agent.history_capacity_policy import HistoryCapacityPolicy, require_history_capacity_policy
from paper_agent.models import JsonObject, JsonValue
from paper_agent.history_sqlite_migrations import SQLITE_SCHEMA_VERSION
from paper_agent.history_relation_input_epoch import refresh_relation_identity


def _json(value: JsonValue) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _clear(connection: sqlite3.Connection) -> None:
    for table in (
        "relation_epoch_queue", "projection_metadata", "relation_cursors", "relation_coverage",
        "source_coverage_dispositions", "source_generation_staging", "source_coverage",
        "relation_generation_keys", "edge_evidence_refs",
        "edge_refs", "edges", "node_evidence_refs", "node_refs", "node_aliases", "nodes",
        "relation_identity_dirty", "relation_node_identity", "relation_identity_state",
        "operations", "revisions", "source_generations", "catalog_aliases", "canonical_sources", "schema_meta",
    ):
        connection.execute(f"DELETE FROM {table}")


def write_initial_history_state(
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
    assert isinstance(library, list) and isinstance(knowledge, dict) and isinstance(operations, list)
    nodes = knowledge["nodes"]
    edges = knowledge["edges"]
    assert isinstance(nodes, list) and isinstance(edges, list)
    page_size = int(connection.execute("PRAGMA page_size").fetchone()[0])
    if byte_budget < page_size * 8:
        raise HistoryStoreError("history_storage_capacity")
    connection.execute(f"PRAGMA max_page_count = {max(8, byte_budget // page_size)}")
    connection.execute("BEGIN IMMEDIATE")
    try:
        _clear(connection)
        connection.executemany(
            "INSERT INTO schema_meta VALUES(?,?)",
            (("schema_version", SQLITE_SCHEMA_VERSION), ("canonical_order_version", "1"), ("catalog_epoch", "0")),
        )
        connection.execute(
            "INSERT INTO revisions("
            "revision_id,graph_revision,catalog_epoch,canonical_order_epoch,committed_at,semantic_input_epoch"
            ") VALUES(1,?,0,1,'commit',0)",
            (knowledge["revision"],),
        )
        generation_by_source: dict[str, str] = {}
        for order, raw in enumerate(library):
            assert isinstance(raw, dict)
            source_id = str(raw["source_id"])
            fingerprint = str(raw["source_fingerprint"])
            canonical_key = fingerprint or f"source:{source_id}"
            connection.execute("INSERT OR IGNORE INTO canonical_sources VALUES(?,?)", (canonical_key, fingerprint))
            connection.execute(
                "INSERT INTO catalog_aliases VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    source_id, canonical_key, order, raw["source_type"], raw["name"], raw["file_name"] or "",
                    raw["source_url"] or "", int(raw["source_url_redacted"]),
                    int(bool(raw["archived"]) or raw["source_type"] != "pdf"),
                    int(raw["studied"]), raw["studied_at"] or "", fingerprint, raw["artifact_generation"],
                    _json(raw["paper_agent"]), raw["updated_at"],
                ),
            )
            generation = str(raw["artifact_generation"])
            generation_by_source[source_id] = generation
            if generation:
                connection.execute(
                    "INSERT INTO source_generations VALUES(?,?,?,?,?)",
                    (source_id, generation, 0, fingerprint, raw["updated_at"]),
                )
        for order, raw in enumerate(nodes):
            assert isinstance(raw, dict)
            node_id = str(raw["id"])
            connection.execute(
                "INSERT INTO nodes VALUES(?,?,?,?,?,?,?)",
                (node_id, order, raw["label"], raw["kind"], raw["summary"], raw["created_at"], raw["updated_at"]),
            )
            connection.executemany(
                "INSERT INTO node_aliases VALUES(?,?,?)",
                ((node_id, index, alias) for index, alias in enumerate(raw["aliases"])),
            )
            for ref_order, ref in enumerate(raw["source_refs"]):
                assert isinstance(ref, dict)
                if generation_by_source.get(str(ref["source_id"])) != ref["generation"]:
                    raise HistoryStoreError("history_artifact_invalid")
                connection.execute(
                    "INSERT INTO node_refs VALUES(?,?,?,?)",
                    (node_id, ref_order, ref["source_id"], ref["generation"]),
                )
                connection.executemany(
                    "INSERT INTO node_evidence_refs VALUES(?,?,?,?)",
                    ((node_id, ref_order, index, item) for index, item in enumerate(ref["evidence_ids"])),
                )
        for order, raw in enumerate(edges):
            assert isinstance(raw, dict)
            edge_id = str(raw["id"])
            connection.execute(
                "INSERT INTO edges VALUES(?,?,?,?,?,?,?,?,1)",
                (
                    edge_id, order, raw["source"], raw["target"], raw["relation"], raw["status"],
                    raw["created_at"], raw["updated_at"],
                ),
            )
            for ref_order, ref in enumerate(raw["source_refs"]):
                assert isinstance(ref, dict)
                if generation_by_source.get(str(ref["source_id"])) != ref["generation"]:
                    raise HistoryStoreError("history_artifact_invalid")
                connection.execute(
                    "INSERT INTO edge_refs VALUES(?,?,?,?,?)",
                    (edge_id, ref_order, ref["source_id"], ref["generation"], ref["status"]),
                )
                connection.executemany(
                    "INSERT INTO edge_evidence_refs VALUES(?,?,?,?)",
                    ((edge_id, ref_order, index, item) for index, item in enumerate(ref["evidence_ids"])),
                )
        connection.executemany(
            "INSERT INTO operations VALUES(?,?,?)",
            (
                (raw["operation_id"], order, raw["updated_at"])
                for order, raw in enumerate(operations)
                if isinstance(raw, dict)
            ),
        )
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
    except (AssertionError, KeyError, TypeError, ValueError):
        connection.rollback()
        raise HistoryStoreError("history_artifact_invalid") from None
