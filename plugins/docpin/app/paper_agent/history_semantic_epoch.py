from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable

import paper_agent.history as history
from paper_agent.models import JsonObject


MAX_EPOCH = 2_147_483_647


def _active_relation_fingerprints(
    connection: sqlite3.Connection,
    source_ids: Iterable[str] | None = None,
) -> set[str]:
    selected = None if source_ids is None else {
        item for item in source_ids if isinstance(item, str) and item
    }
    if selected == set():
        return set()
    clauses = [
        "catalog.source_type='pdf'",
        "catalog.studied=1",
        "catalog.archived=0",
        "length(catalog.source_fingerprint)=64",
        "EXISTS(SELECT 1 FROM node_refs AS refs WHERE refs.source_id=catalog.source_id)",
    ]
    values: list[str] = []
    if selected is not None:
        clauses.append(f"catalog.source_id IN ({','.join('?' for _item in selected)})")
        values.extend(sorted(selected))
    return {
        str(row[0])
        for row in connection.execute(
            "SELECT DISTINCT catalog.source_fingerprint FROM catalog_aliases AS catalog WHERE "
            + " AND ".join(clauses),
            values,
        )
    }


def _relation_change_fingerprints(
    connection: sqlite3.Connection,
    source_ids: Iterable[str],
) -> set[str] | None:
    ready = connection.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table' "
        "AND name IN ('relation_identity_dirty','node_refs','catalog_aliases')"
    ).fetchone()
    if ready is None or int(ready[0]) != 3:
        return None
    fingerprints = _active_relation_fingerprints(connection, source_ids)
    fingerprints.update(
        str(row[0])
        for row in connection.execute(
            "SELECT DISTINCT catalog.source_fingerprint "
            "FROM relation_identity_dirty AS dirty "
            "JOIN node_refs AS refs ON refs.node_id=dirty.node_id "
            "JOIN catalog_aliases AS catalog ON catalog.source_id=refs.source_id "
            "WHERE catalog.source_type='pdf' AND catalog.studied=1 AND catalog.archived=0 "
            "AND length(catalog.source_fingerprint)=64"
        )
    )
    return fingerprints


def active_source_identity(entry: JsonObject) -> tuple[str, str, str] | None:
    if entry.get("source_type") != "pdf" or not bool(entry["studied"]) or bool(entry["archived"]):
        return None
    return (
        str(entry["source_id"]),
        str(entry["artifact_generation"]),
        str(entry["source_fingerprint"]),
    )


def active_source_identities(state: JsonObject) -> tuple[tuple[str, str, str], ...]:
    library = state["library"]
    knowledge = state["knowledge"]
    if not isinstance(library, list) or not isinstance(knowledge, dict):
        raise history.HistoryStoreError("history_artifact_invalid")
    supported = {
        str(ref["source_id"])
        for node in knowledge["nodes"]
        if isinstance(node, dict)
        for ref in node["source_refs"]
        if isinstance(ref, dict)
    }
    return tuple(sorted(
        identity
        for entry in library
        if isinstance(entry, dict)
        if (identity := active_source_identity(entry)) is not None
        if identity[0] in supported
    ))


def semantic_input_signature(state: JsonObject) -> tuple[str, tuple[tuple[str, str, str], ...]]:
    return history._canonical_graph(state), active_source_identities(state)


def commit_semantic_change(
    connection: sqlite3.Connection,
    graph_revision: int,
    *,
    relation_inputs_changed: bool = True,
    relation_trigger_source_ids: Iterable[str] = (),
    carry_relation_progress: bool = False,
) -> int:
    """Advance broad freshness and, only when needed, relation work identity."""
    row = connection.execute(
        "SELECT catalog_epoch,canonical_order_epoch,semantic_input_epoch,"
        "relation_input_epoch,relation_universe_digest "
        "FROM revisions WHERE revision_id=1"
    ).fetchone()
    if row is None or not 0 <= graph_revision <= MAX_EPOCH or not isinstance(carry_relation_progress, bool):
        raise history.HistoryStoreError("history_artifact_invalid")
    catalog_epoch = int(row["catalog_epoch"])
    canonical_order_epoch = int(row["canonical_order_epoch"])
    semantic_input_epoch = int(row["semantic_input_epoch"])
    relation_input_epoch = int(row["relation_input_epoch"])
    relation_digest = str(row["relation_universe_digest"])
    if semantic_input_epoch >= MAX_EPOCH:
        raise history.HistoryStoreError("history_semantic_epoch_exhausted")
    next_epoch = semantic_input_epoch + 1
    now = history._now()
    next_relation_epoch = relation_input_epoch
    next_relation_digest = relation_digest
    next_relation_triggers: set[str] | None = set()
    if relation_inputs_changed:
        from paper_agent.history_relation_input_epoch import relation_universe_digest

        next_relation_triggers = _relation_change_fingerprints(
            connection,
            relation_trigger_source_ids,
        )
        candidate_digest = relation_universe_digest(connection)
        if candidate_digest != relation_digest:
            if relation_input_epoch >= MAX_EPOCH:
                raise history.HistoryStoreError("history_relation_epoch_exhausted")
            next_relation_epoch += 1
            next_relation_digest = candidate_digest
    connection.execute(
        "UPDATE revisions SET graph_revision=?,semantic_input_epoch=?,relation_input_epoch=?,"
        "relation_universe_digest=?,committed_at=? WHERE revision_id=1",
        (graph_revision, next_epoch, next_relation_epoch, next_relation_digest, now),
    )
    connection.execute(
        "INSERT INTO projection_metadata("
        "projection_id,canonical_revision,catalog_epoch,projection_revision,status,updated_at,semantic_input_epoch"
        ") VALUES(1,?,?,?,'pending',?,?) ON CONFLICT(projection_id) DO UPDATE SET "
        "canonical_revision=excluded.canonical_revision,catalog_epoch=excluded.catalog_epoch,"
        "projection_revision=excluded.projection_revision,status='pending',updated_at=excluded.updated_at,"
        "semantic_input_epoch=excluded.semantic_input_epoch",
        (graph_revision, catalog_epoch, next_epoch, now, next_epoch),
    )
    if next_relation_epoch != relation_input_epoch:
        connection.execute(
            "UPDATE relation_epoch_queue SET status='superseded',updated_at=? "
            "WHERE relation_input_epoch<? AND status IN ('pending','leased','retryable')",
            (now, next_relation_epoch),
        )
        connection.execute(
            "DELETE FROM relation_epoch_queue WHERE relation_input_epoch<? "
            "AND status IN ('committed','superseded')",
            (next_relation_epoch,),
        )
        queue_order = int(connection.execute(
            "SELECT COALESCE(MAX(queue_order),-1)+1 FROM relation_epoch_queue"
        ).fetchone()[0])
        connection.execute(
            "INSERT INTO relation_epoch_queue("
            "relation_input_epoch,relation_universe_digest,semantic_input_epoch,graph_revision,"
            "catalog_epoch,canonical_order_epoch,queue_order,status,created_at,updated_at,"
            "trigger_fingerprints_json,carry_relation_progress"
            ") VALUES(?,?,?,?,?,?,?,'pending',?,?,?,?)",
            (
                next_relation_epoch, next_relation_digest, next_epoch, graph_revision,
                catalog_epoch, canonical_order_epoch, queue_order, now, now,
                None if next_relation_triggers is None else json.dumps(
                    sorted(next_relation_triggers), separators=(",", ":")
                ),
                int(carry_relation_progress),
            ),
        )
    return next_epoch


__all__ = [
    "active_source_identities",
    "active_source_identity",
    "commit_semantic_change",
    "semantic_input_signature",
]
