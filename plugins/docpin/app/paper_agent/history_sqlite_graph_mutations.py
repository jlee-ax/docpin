from __future__ import annotations

import copy
import json
import sqlite3
import sys

import paper_agent.history as history
from paper_agent.history_capacity_policy import (
    HistoryCapacityPolicy,
    history_capacity_permits,
    require_history_capacity_policy,
)
from paper_agent.history_semantic_epoch import active_source_identities, commit_semantic_change
from paper_agent.history_relation_input_epoch import relation_input_digest_for_state
from paper_agent.history_sqlite_mutations import (
    _chunks,
    _matching_ids,
    _patch_ids,
    _store_entry,
    operation_applied,
)
from paper_agent.history_sqlite_rows import catalog_entry, load_edges, load_library, load_nodes
from paper_agent.models import JsonObject


def _ensure_source_generation(
    connection: sqlite3.Connection,
    source_id: str,
    generation: str,
    fingerprint: str,
) -> None:
    row = connection.execute(
        "SELECT source_fingerprint FROM source_generations WHERE source_id=? AND generation=?",
        (source_id, generation),
    ).fetchone()
    if row is not None:
        if str(row[0]) != fingerprint:
            raise history.HistoryStoreError("history_paper_agent_metadata_invalid")
        return
    next_order = int(connection.execute(
        "SELECT COALESCE(MAX(generation_order),-1)+1 FROM source_generations WHERE source_id=?",
        (source_id,),
    ).fetchone()[0])
    connection.execute(
        "INSERT INTO source_generations VALUES(?,?,?,?,?)",
        (source_id, generation, next_order, fingerprint, history._now()),
    )


def _staged_patches(connection: sqlite3.Connection, source_id: str, generation: str) -> list[tuple[JsonObject, dict[str, str]]]:
    patches: list[tuple[JsonObject, dict[str, str]]] = []
    for row in connection.execute(
        "SELECT patch_json,node_bindings_json FROM source_generation_staging "
        "WHERE source_id=? AND generation=? ORDER BY patch_order",
        (source_id, generation),
    ):
        try:
            value = json.loads(str(row[0]))
            bindings = json.loads(str(row[1]))
        except json.JSONDecodeError:
            raise history.HistoryStoreError("history_artifact_invalid") from None
        if not isinstance(value, dict):
            raise history.HistoryStoreError("history_artifact_invalid")
        if not isinstance(bindings, dict) or not all(
            isinstance(key, str) and history._NODE_ID_RE.fullmatch(key)
            and isinstance(target, str) and history._NODE_ID_RE.fullmatch(target)
            for key, target in bindings.items()
        ):
            raise history.HistoryStoreError("history_artifact_invalid")
        patches.append((value, bindings))
    return patches


def _rebind_staged_nodes(connection: sqlite3.Connection, redirects: dict[str, str]) -> None:
    if not redirects:
        return
    rows = connection.execute(
        "SELECT source_id,generation,patch_order FROM source_generation_staging ORDER BY source_id,generation,patch_order"
    ).fetchall()
    orders_by_source: dict[tuple[str, str], list[int]] = {}
    for row in rows:
        orders_by_source.setdefault((str(row[0]), str(row[1])), []).append(int(row[2]))
    for (source_id, generation), orders in orders_by_source.items():
        for order, (patch, bindings) in zip(orders, _staged_patches(connection, source_id, generation), strict=True):
            scope = history._digest(json.dumps(patch, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
            referenced = set(bindings)
            for node in patch.get("nodes", []):
                if isinstance(node, dict):
                    referenced.add(node.get("node_id"))
                    referenced.add(history._node_id(source_id, str(node.get("kind")), scope, str(node.get("key"))))
            for edge in patch.get("edges", []):
                if isinstance(edge, dict):
                    referenced.update((edge.get("source"), edge.get("target")))
            updated = {
                key: target for key in referenced if isinstance(key, str)
                if (target := redirects.get(bindings.get(key, key), bindings.get(key, key))) != key
            }
            if updated != bindings:
                connection.execute(
                    "UPDATE source_generation_staging SET node_bindings_json=? "
                    "WHERE source_id=? AND generation=? AND patch_order=?",
                    (json.dumps(updated, sort_keys=True, separators=(",", ":")), source_id, generation, order),
                )


def _has_staged_patches(connection: sqlite3.Connection, source_id: str, generation: str) -> bool:
    return connection.execute(
        "SELECT 1 FROM source_generation_staging WHERE source_id=? AND generation=? LIMIT 1",
        (source_id, generation),
    ).fetchone() is not None


def _stage_patch(
    connection: sqlite3.Connection,
    source_id: str,
    generation: str,
    patch: JsonObject,
    operation_id: str,
    capacity_policy: HistoryCapacityPolicy,
) -> None:
    staged = {
        "version": history.HISTORY_SCHEMA,
        "library": load_library(connection),
        "knowledge": {
            "revision": int(connection.execute(
                "SELECT graph_revision FROM revisions WHERE revision_id=1"
            ).fetchone()[0]),
            "nodes": load_nodes(connection),
            "edges": load_edges(connection),
        },
        "applied_operations": [],
    }
    _remove_other_generation_refs(staged, source_id, generation)
    history._drop_orphans(staged)
    for prior, bindings in _staged_patches(connection, source_id, generation):
        history._apply_knowledge_patch(
            staged, source_id, generation, prior, capacity_policy=capacity_policy, node_bindings=bindings,
        )
    history._apply_knowledge_patch(
        staged, source_id, generation, patch, capacity_policy=capacity_policy,
    )
    order = int(connection.execute(
        "SELECT COALESCE(MAX(patch_order),-1)+1 FROM source_generation_staging "
        "WHERE source_id=? AND generation=?",
        (source_id, generation),
    ).fetchone()[0])
    connection.execute(
        "INSERT INTO source_generation_staging(source_id,generation,patch_order,operation_id,patch_json,created_at) VALUES(?,?,?,?,?,?)",
        (
            source_id,
            generation,
            order,
            operation_id,
            json.dumps(patch, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
            history._now(),
        ),
    )


def staged_generation_graph(
    connection: sqlite3.Connection,
    source_id: str,
    generation: str,
    capacity_policy: HistoryCapacityPolicy,
) -> JsonObject:
    policy = require_history_capacity_policy(capacity_policy)
    graph: JsonObject = {
        "version": history.HISTORY_SCHEMA,
        "library": load_library(connection),
        "knowledge": {
            "revision": int(connection.execute(
                "SELECT graph_revision FROM revisions WHERE revision_id=1"
            ).fetchone()[0]),
            "nodes": load_nodes(connection),
            "edges": load_edges(connection),
        },
        "applied_operations": [],
    }
    _remove_other_generation_refs(graph, source_id, generation)
    history._drop_orphans(graph)
    for patch, bindings in _staged_patches(connection, source_id, generation):
        history._apply_knowledge_patch(graph, source_id, generation, patch, capacity_policy=policy, node_bindings=bindings)
    knowledge = graph["knowledge"]
    assert isinstance(knowledge, dict)
    nodes = knowledge["nodes"]
    edges = knowledge["edges"]
    assert isinstance(nodes, list) and isinstance(edges, list)
    staged_edges = [
        edge for edge in edges
        if isinstance(edge, dict)
        and any(
            isinstance(ref, dict)
            and ref.get("source_id") == source_id
            and ref.get("generation") == generation
            for ref in edge.get("source_refs", []) if isinstance(edge.get("source_refs"), list)
        )
    ]
    node_ids = {
        endpoint
        for edge in staged_edges
        for endpoint in (edge.get("source"), edge.get("target"))
        if isinstance(endpoint, str)
    }
    staged_nodes = [
        node for node in nodes
        if isinstance(node, dict)
        and (
            node.get("id") in node_ids
            or any(
                isinstance(ref, dict)
                and ref.get("source_id") == source_id
                and ref.get("generation") == generation
                for ref in node.get("source_refs", []) if isinstance(node.get("source_refs"), list)
            )
        )
    ]
    return {"revision": knowledge["revision"], "nodes": staged_nodes, "edges": staged_edges}


def _remove_other_generation_refs(state: JsonObject, source_id: str, generation: str) -> None:
    knowledge = state["knowledge"]
    assert isinstance(knowledge, dict)
    for collection in (knowledge["nodes"], knowledge["edges"]):
        assert isinstance(collection, list)
        for item in collection:
            assert isinstance(item, dict) and isinstance(item.get("source_refs"), list)
            item["source_refs"] = [
                ref for ref in item["source_refs"]
                if isinstance(ref, dict)
                and (ref.get("source_id") != source_id or ref.get("generation") == generation)
            ]
    for edge in knowledge["edges"]:
        assert isinstance(edge, dict) and isinstance(edge.get("source_refs"), list)
        if edge["source_refs"]:
            edge["status"] = (
                "contested"
                if any(ref.get("status") == "contested" for ref in edge["source_refs"])
                else "supported"
            )


def _overlapping_patch_nodes(
    connection: sqlite3.Connection,
    source_id: str,
    patch: JsonObject | None,
) -> dict[str, str]:
    if not isinstance(patch, dict) or not isinstance(patch.get("nodes"), list):
        return {}
    if not any(
        isinstance(raw, dict) and not isinstance(raw.get("node_id"), str)
        for raw in patch["nodes"]
    ):
        return {}
    generation = patch.get("artifact_generation")
    if not isinstance(generation, str) or not generation:
        return {}
    candidates: dict[tuple[str, str], dict[str, set[str]]] = {}
    for row in connection.execute(
        "SELECT n.node_id,n.label,n.kind,e.evidence_id FROM nodes n "
        "JOIN node_refs r ON r.node_id=n.node_id "
        "JOIN node_evidence_refs e ON e.node_id=r.node_id AND e.ref_order=r.ref_order "
        "WHERE r.source_id=? AND r.generation=?",
        (source_id, generation),
    ):
        identity = (str(row["kind"]), str(row["label"]).casefold())
        candidates.setdefault(identity, {}).setdefault(str(row["node_id"]), set()).add(str(row["evidence_id"]))
    result: dict[str, str] = {}
    for raw in patch["nodes"]:
        if not isinstance(raw, dict) or isinstance(raw.get("node_id"), str):
            continue
        key, kind, label, evidence_ids = (
            raw.get("key"), raw.get("kind"), raw.get("label"), raw.get("evidence_ids")
        )
        if (
            not isinstance(key, str)
            or not isinstance(kind, str)
            or not isinstance(label, str)
            or not isinstance(evidence_ids, list)
        ):
            continue
        requested = {item for item in evidence_ids if isinstance(item, str)}
        matches = [
            node_id
            for node_id, existing_ids in candidates.get((kind, label.casefold()), {}).items()
            if requested.intersection(existing_ids)
        ]
        if matches:
            result[key] = min(matches)
    return result


def _fragment(
    connection: sqlite3.Connection,
    entry: JsonObject,
    patch: JsonObject | None,
    generation_changed: bool,
) -> JsonObject:
    source_id = str(entry["source_id"])
    node_ids, edge_ids = _patch_ids(
        source_id,
        patch,
        _overlapping_patch_nodes(connection, source_id, patch),
    )
    if generation_changed:
        node_ids.update(str(row[0]) for row in connection.execute(
            "SELECT node_id FROM node_refs WHERE source_id=?",
            (source_id,),
        ))
        edge_ids.update(str(row[0]) for row in connection.execute(
            "SELECT edge_id FROM edge_refs WHERE source_id=?",
            (source_id,),
        ))
        edge_ids.update(_matching_ids(
            connection,
            "SELECT edge_id FROM edges WHERE source_node_id IN ({})",
            node_ids,
        ))
        edge_ids.update(_matching_ids(
            connection,
            "SELECT edge_id FROM edges WHERE target_node_id IN ({})",
            node_ids,
        ))
    edges = load_edges(connection, edge_ids)
    for edge in edges:
        node_ids.update((str(edge["source"]), str(edge["target"])))
    revision = int(connection.execute(
        "SELECT graph_revision FROM revisions WHERE revision_id=1"
    ).fetchone()[0])
    return {
        "version": history.HISTORY_SCHEMA,
        "library": [entry],
        "knowledge": {
            "revision": revision,
            "nodes": load_nodes(connection, node_ids),
            "edges": edges,
        },
        "applied_operations": [],
    }


def _orders(
    connection: sqlite3.Connection,
    table: str,
    id_column: str,
    order_column: str,
    ids: set[str],
) -> dict[str, int]:
    result: dict[str, int] = {}
    for chunk in _chunks(ids):
        placeholders = ",".join("?" for _value in chunk)
        for row in connection.execute(
            f"SELECT {id_column},{order_column} FROM {table} WHERE {id_column} IN ({placeholders})",
            chunk,
        ):
            result[str(row[0])] = int(row[1])
    return result


def _write_node(connection: sqlite3.Connection, node: JsonObject, order: int) -> None:
    node_id = str(node["id"])
    connection.execute(
        "INSERT INTO nodes VALUES(?,?,?,?,?,?,?) ON CONFLICT(node_id) DO UPDATE SET "
        "label=excluded.label,kind=excluded.kind,summary=excluded.summary,"
        "created_at=excluded.created_at,updated_at=excluded.updated_at",
        (node_id, order, node["label"], node["kind"], node["summary"], node["created_at"], node["updated_at"]),
    )
    connection.execute("DELETE FROM node_aliases WHERE node_id=?", (node_id,))
    connection.executemany(
        "INSERT INTO node_aliases VALUES(?,?,?)",
        ((node_id, index, alias) for index, alias in enumerate(node["aliases"])),
    )
    connection.execute("DELETE FROM node_refs WHERE node_id=?", (node_id,))
    for ref_order, ref in enumerate(node["source_refs"]):
        connection.execute(
            "INSERT INTO node_refs VALUES(?,?,?,?)",
            (node_id, ref_order, ref["source_id"], ref["generation"]),
        )
        connection.executemany(
            "INSERT INTO node_evidence_refs VALUES(?,?,?,?)",
            ((node_id, ref_order, index, evidence_id) for index, evidence_id in enumerate(ref["evidence_ids"])),
        )


def _write_edge(connection: sqlite3.Connection, edge: JsonObject, order: int) -> None:
    edge_id = str(edge["id"])
    connection.execute(
        "INSERT INTO edges VALUES(?,?,?,?,?,?,?,?,1) ON CONFLICT(edge_id) DO UPDATE SET "
        "source_node_id=excluded.source_node_id,target_node_id=excluded.target_node_id,"
        "relation=excluded.relation,status=excluded.status,created_at=excluded.created_at,updated_at=excluded.updated_at",
        (
            edge_id, order, edge["source"], edge["target"], edge["relation"], edge["status"],
            edge["created_at"], edge["updated_at"],
        ),
    )
    connection.execute("DELETE FROM edge_refs WHERE edge_id=?", (edge_id,))
    for ref_order, ref in enumerate(edge["source_refs"]):
        connection.execute(
            "INSERT INTO edge_refs VALUES(?,?,?,?,?)",
            (edge_id, ref_order, ref["source_id"], ref["generation"], ref["status"]),
        )
        connection.executemany(
            "INSERT INTO edge_evidence_refs VALUES(?,?,?,?)",
            ((edge_id, ref_order, index, evidence_id) for index, evidence_id in enumerate(ref["evidence_ids"])),
        )


def _persist_graph(
    connection: sqlite3.Connection,
    before: JsonObject,
    after: JsonObject,
    capacity_policy: HistoryCapacityPolicy,
) -> None:
    before_knowledge = before["knowledge"]
    after_knowledge = after["knowledge"]
    assert isinstance(before_knowledge, dict) and isinstance(after_knowledge, dict)
    before_nodes = {str(node["id"]): node for node in before_knowledge["nodes"] if isinstance(node, dict)}
    after_nodes = {str(node["id"]): node for node in after_knowledge["nodes"] if isinstance(node, dict)}
    before_edges = {str(edge["id"]): edge for edge in before_knowledge["edges"] if isinstance(edge, dict)}
    after_edges = {str(edge["id"]): edge for edge in after_knowledge["edges"] if isinstance(edge, dict)}
    node_count = int(connection.execute("SELECT COUNT(*) FROM nodes").fetchone()[0])
    edge_count = int(connection.execute("SELECT COUNT(*) FROM edges").fetchone()[0])
    if not history_capacity_permits(capacity_policy, node_count, edge_count):
        raise history.HistoryStoreError("history_artifact_invalid")
    projected_nodes = node_count - len(before_nodes.keys() - after_nodes.keys()) + len(after_nodes.keys() - before_nodes.keys())
    projected_edges = edge_count - len(before_edges.keys() - after_edges.keys()) + len(after_edges.keys() - before_edges.keys())
    admitted = history_capacity_permits(
        capacity_policy,
        projected_nodes,
        projected_edges,
        accepted_nodes=node_count,
        accepted_edges=edge_count,
    )
    if not admitted and projected_nodes > node_count:
        raise history.HistoryStoreError("history_graph_node_limit_exceeded")
    if not admitted and projected_edges > edge_count:
        raise history.HistoryStoreError("history_graph_edge_limit_exceeded")

    node_orders = _orders(connection, "nodes", "node_id", "node_order", set(before_nodes))
    edge_orders = _orders(connection, "edges", "edge_id", "edge_order", set(before_edges))
    next_node = int(connection.execute("SELECT COALESCE(MAX(node_order),-1)+1 FROM nodes").fetchone()[0])
    next_edge = int(connection.execute("SELECT COALESCE(MAX(edge_order),-1)+1 FROM edges").fetchone()[0])
    connection.executemany("DELETE FROM edges WHERE edge_id=?", ((item,) for item in before_edges.keys() - after_edges.keys()))
    connection.executemany("DELETE FROM nodes WHERE node_id=?", ((item,) for item in before_nodes.keys() - after_nodes.keys()))
    for node in after_knowledge["nodes"]:
        assert isinstance(node, dict)
        node_id = str(node["id"])
        if before_nodes.get(node_id) == node:
            continue
        order = node_orders.get(node_id)
        if order is None:
            order, next_node = next_node, next_node + 1
        _write_node(connection, node, order)
    for edge in after_knowledge["edges"]:
        assert isinstance(edge, dict)
        edge_id = str(edge["id"])
        if before_edges.get(edge_id) == edge:
            continue
        order = edge_orders.get(edge_id)
        if order is None:
            order, next_edge = next_edge, next_edge + 1
        _write_edge(connection, edge, order)


def _record_operation(connection: sqlite3.Connection, operation_id: str) -> None:
    if not operation_id:
        return
    order = int(connection.execute("SELECT COALESCE(MAX(operation_order),-1)+1 FROM operations").fetchone()[0])
    connection.execute("INSERT INTO operations VALUES(?,?,?)", (operation_id, order, history._now()))
    overflow = int(connection.execute("SELECT COUNT(*) FROM operations").fetchone()[0]) - history.MAX_APPLIED_OPERATIONS
    if overflow > 0:
        connection.execute(
            "DELETE FROM operations WHERE operation_id IN (SELECT operation_id FROM operations ORDER BY operation_order LIMIT ?)",
            (overflow,),
        )


def _persist_semantic_fragment(
    connection: sqlite3.Connection,
    before: JsonObject,
    graph: JsonObject,
    capacity_policy: HistoryCapacityPolicy,
    source_id: str,
    *,
    advance_revision: bool = True,
) -> None:
    graph_before = history._canonical_graph(before)
    sources_before = active_source_identities(before)
    order_epoch = int(connection.execute(
        "SELECT canonical_order_epoch FROM revisions WHERE revision_id=1"
    ).fetchone()[0])
    relation_before = relation_input_digest_for_state(before, canonical_order_epoch=order_epoch)
    _persist_graph(connection, before, graph, capacity_policy)
    graph_changed = history._canonical_graph(graph) != graph_before
    relation_after = relation_input_digest_for_state(graph, canonical_order_epoch=order_epoch)
    relation_changed = relation_after != relation_before
    if graph_changed or active_source_identities(graph) != sources_before or relation_changed:
        revision = int(connection.execute(
            "SELECT graph_revision FROM revisions WHERE revision_id=1"
        ).fetchone()[0])
        commit_semantic_change(
            connection,
            min(2_147_483_647, revision + 1) if graph_changed and advance_revision else revision,
            relation_inputs_changed=relation_changed,
            relation_trigger_source_ids=(source_id,),
        )


def _reconciliation_fragment(connection: sqlite3.Connection, patch: JsonObject) -> JsonObject:
    raw_merges = patch.get("merges") if isinstance(patch, dict) else None
    raw_edges = patch.get("edges") if isinstance(patch, dict) else None
    node_ids: set[str] = set()
    merged_ids: set[str] = set()
    edge_ids: set[str] = set()
    if isinstance(raw_merges, list):
        for raw in raw_merges:
            if not isinstance(raw, dict):
                continue
            for key in ("left", "right"):
                value = raw.get(key)
                if isinstance(value, str):
                    node_ids.add(value)
                    merged_ids.add(value)
    if isinstance(raw_edges, list):
        for raw in raw_edges:
            if not isinstance(raw, dict):
                continue
            source, target, relation = raw.get("source"), raw.get("target"), raw.get("relation")
            if isinstance(source, str):
                node_ids.add(source)
            if isinstance(target, str):
                node_ids.add(target)
            if isinstance(source, str) and isinstance(target, str) and isinstance(relation, str):
                edge_ids.add(history._edge_id(source, target, relation))
    for chunk in _chunks(merged_ids):
        placeholders = ",".join("?" for _value in chunk)
        edge_ids.update(str(row[0]) for row in connection.execute(
            f"SELECT edge_id FROM edges WHERE source_node_id IN ({placeholders}) "
            f"OR target_node_id IN ({placeholders})",
            (*chunk, *chunk),
        ))
    edges = load_edges(connection, edge_ids)
    for edge in edges:
        node_ids.update((str(edge["source"]), str(edge["target"])))
    revision = int(connection.execute(
        "SELECT graph_revision FROM revisions WHERE revision_id=1"
    ).fetchone()[0])
    return {
        "version": history.HISTORY_SCHEMA,
        "library": load_library(connection),
        "knowledge": {
            "revision": revision,
            "nodes": load_nodes(connection, node_ids),
            "edges": edges,
        },
        "applied_operations": [],
    }


def _canonicalize_graph_order(connection: sqlite3.Connection) -> bool:
    changed = False
    for table, id_column, order_column in (
        ("nodes", "node_id", "node_order"),
        ("edges", "edge_id", "edge_order"),
    ):
        mismatch = connection.execute(
            f"SELECT EXISTS(SELECT 1 FROM ("
            f"SELECT {order_column},row_number() OVER (ORDER BY {id_column})-1 AS expected FROM {table}"
            f") WHERE {order_column}!=expected)"
        ).fetchone()
        if mismatch is None or int(mismatch[0]) == 0:
            continue
        changed = True
        connection.execute("DROP TABLE IF EXISTS temp.history_reorder")
        connection.execute(
            "CREATE TEMP TABLE history_reorder(id TEXT PRIMARY KEY, ordinal INTEGER NOT NULL) WITHOUT ROWID"
        )
        connection.execute(
            f"INSERT INTO history_reorder SELECT {id_column},row_number() OVER (ORDER BY {id_column})-1 FROM {table}"
        )
        offset = int(connection.execute(f"SELECT COALESCE(MAX({order_column}),-1)+1 FROM {table}").fetchone()[0])
        connection.execute(f"UPDATE {table} SET {order_column}={order_column}+?", (offset,))
        connection.execute(
            f"UPDATE {table} SET {order_column}=(SELECT ordinal FROM history_reorder WHERE id={table}.{id_column})"
        )
    connection.execute("DROP TABLE IF EXISTS temp.history_reorder")
    return changed


def reconcile(
    connection: sqlite3.Connection,
    patch: JsonObject,
    operation_id: str,
    capacity_policy: HistoryCapacityPolicy,
    support_evidence_allowlist: dict[tuple[str, str], set[str]] | None = None,
    resolve_coverage_support: bool = False,
) -> None:
    policy = require_history_capacity_policy(capacity_policy)
    checked_operation = history._operation_id(operation_id)
    if checked_operation and operation_applied(connection, checked_operation):
        return
    fragment = _reconciliation_fragment(connection, patch)
    before = copy.deepcopy(fragment)
    graph_before = history._canonical_graph(before)
    merge_node_ids = {
        str(raw[key])
        for raw in patch.get("merges", [])
        if isinstance(raw, dict)
        for key in ("left", "right")
        if isinstance(raw.get(key), str)
    }
    order_epoch = int(connection.execute(
        "SELECT canonical_order_epoch FROM revisions WHERE revision_id=1"
    ).fetchone()[0])
    relation_before = relation_input_digest_for_state(before, canonical_order_epoch=order_epoch)
    redirects = history._apply_reconciliation_patch(
        fragment,
        patch,
        capacity_policy=policy,
        support_evidence_allowlist=support_evidence_allowlist,
    )
    history._drop_orphans(fragment)
    graph_changed = history._canonical_graph(fragment) != graph_before
    if graph_changed:
        _persist_graph(connection, before, fragment, policy)
        _rebind_staged_nodes(connection, redirects)
    order_changed = _canonicalize_graph_order(connection) if graph_changed else False
    if graph_changed or order_changed:
        relation_after = relation_input_digest_for_state(fragment, canonical_order_epoch=order_epoch)
        affected_sources = {
            str(ref["source_id"])
            for state in (before, fragment)
            for node in state["knowledge"]["nodes"]
            if isinstance(node, dict)
            if str(node["id"]) in merge_node_ids
            for ref in node["source_refs"]
            if isinstance(ref, dict)
        }
        revision = int(connection.execute(
            "SELECT graph_revision FROM revisions WHERE revision_id=1"
        ).fetchone()[0])
        commit_semantic_change(
            connection,
            min(2_147_483_647, revision + 1),
            relation_inputs_changed=relation_after != relation_before,
            relation_trigger_source_ids=affected_sources,
            carry_relation_progress=bool(merge_node_ids),
        )
    if resolve_coverage_support:
        refs: dict[tuple[str, str], set[str]] = {}
        for raw in [*patch.get("merges", []), *patch.get("edges", [])]:
            for ref in raw.get("support_refs", []) if isinstance(raw, dict) else []:
                if not isinstance(ref, dict):
                    continue
                source_id = history._source_id(ref.get("source_id"))
                generation = ref.get("generation")
                if not isinstance(generation, str) or not generation:
                    raise history.HistoryStoreError("history_reconciliation_generation_stale")
                refs.setdefault((source_id, generation), set()).update(
                    history._evidence_ids(ref.get("evidence_ids"))
                )
        for (source_id, generation), evidence_ids in refs.items():
            _resolve_active_coverage_evidence(
                connection,
                source_id,
                generation,
                evidence_ids,
                policy,
            )
    _record_operation(connection, checked_operation)


def merge_studied(
    connection: sqlite3.Connection,
    items: list[tuple[JsonObject, JsonObject]],
    capacity_policy: HistoryCapacityPolicy,
) -> None:
    policy = require_history_capacity_policy(capacity_policy)
    for state, metadata in items:
        entry = history._entry_from_state(state)
        source_id = history._source_id(entry["source_id"])
        safe_metadata = history._paper_metadata(metadata, source_id)
        row = connection.execute(
            "SELECT * FROM catalog_aliases WHERE source_id=?",
            (source_id,),
        ).fetchone()
        if row is None:
            if int(connection.execute("SELECT COUNT(*) FROM catalog_aliases").fetchone()[0]) >= history.MAX_LIBRARY_ENTRIES:
                break
            order = int(connection.execute(
                "SELECT COALESCE(MAX(alias_order),-1)+1 FROM catalog_aliases"
            ).fetchone()[0])
        else:
            current = catalog_entry(row)
            for key in ("source_type", "name", "updated_at", "source_url", "source_url_redacted", "file_name"):
                current[key] = entry[key]
            entry = current
            order = int(row["alias_order"])
        _store_entry(connection, entry, order)
        generation = safe_metadata.get("artifact_generation")
        fingerprint = safe_metadata.get("source_fingerprint")
        if (
            entry.get("artifact_generation") not in {"", generation}
            or entry.get("source_fingerprint") not in {"", fingerprint}
        ):
            continue
        mark_studied(
            connection,
            source_id,
            safe_metadata,
            None,
            "",
            policy,
            refresh_timestamp=False,
        )


def mark_studied(
    connection: sqlite3.Connection,
    source_id: str,
    metadata: JsonObject,
    patch: JsonObject | None,
    operation_id: str,
    capacity_policy: HistoryCapacityPolicy,
    *,
    refresh_timestamp: bool = True,
) -> None:
    policy = require_history_capacity_policy(capacity_policy)
    checked_operation = history._operation_id(operation_id)
    if checked_operation and operation_applied(connection, checked_operation):
        return
    checked_source = history._source_id(source_id)
    safe_metadata = history._paper_metadata(metadata, checked_source)
    row = connection.execute("SELECT * FROM catalog_aliases WHERE source_id=?", (checked_source,)).fetchone()
    if row is None:
        raise history.HistoryStoreError("history_source_missing")
    entry = catalog_entry(row)
    generation = safe_metadata.get("artifact_generation")
    if not isinstance(generation, str) or not generation:
        raise history.HistoryStoreError("history_paper_agent_metadata_invalid")
    fingerprint = safe_metadata.get("source_fingerprint")
    generation_changed = (
        entry.get("artifact_generation") not in {"", generation}
        or entry.get("source_fingerprint") not in {"", fingerprint}
    )
    if generation_changed:
        raise history.HistoryStoreError("history_generation_transition_requires_staging")
    graph = _fragment(connection, entry, patch, generation_changed)
    before = copy.deepcopy(graph)
    history._apply_studied(entry, safe_metadata, refresh_timestamp=refresh_timestamp)
    if patch is not None:
        history._apply_knowledge_patch(
            graph,
            checked_source,
            generation,
            patch,
            capacity_policy=policy,
        )
    history._drop_orphans(graph)
    _store_entry(connection, entry, int(row["alias_order"]))
    _persist_semantic_fragment(
        connection,
        before,
        graph,
        policy,
        checked_source,
        advance_revision=refresh_timestamp,
    )
    _record_operation(connection, checked_operation)


def apply_generation_patch(
    connection: sqlite3.Connection,
    source_id: str,
    metadata: JsonObject,
    patch: JsonObject,
    operation_id: str,
    capacity_policy: HistoryCapacityPolicy,
    coverage_evidence_ids: list[str] | None = None,
) -> str:
    policy = require_history_capacity_policy(capacity_policy)
    checked_operation = history._operation_id(operation_id)
    if not checked_operation:
        raise history.HistoryStoreError("history_operation_id_invalid")
    if operation_applied(connection, checked_operation):
        row = connection.execute(
            "SELECT artifact_generation FROM catalog_aliases WHERE source_id=?",
            (source_id,),
        ).fetchone()
        return "active" if row is not None and str(row[0]) == metadata.get("artifact_generation") else "staged"
    checked_source = history._source_id(source_id)
    safe_metadata = history._paper_metadata(metadata, checked_source)
    row = connection.execute("SELECT * FROM catalog_aliases WHERE source_id=?", (checked_source,)).fetchone()
    if row is None:
        raise history.HistoryStoreError("history_source_missing")
    entry = catalog_entry(row)
    generation = safe_metadata.get("artifact_generation")
    fingerprint = safe_metadata.get("source_fingerprint")
    if not isinstance(generation, str) or not generation or not isinstance(fingerprint, str) or not fingerprint:
        raise history.HistoryStoreError("history_paper_agent_metadata_invalid")
    raw_resolution_ids = coverage_evidence_ids or []
    resolution_ids = history._evidence_ids(raw_resolution_ids) if raw_resolution_ids else []
    if len(resolution_ids) != len(raw_resolution_ids):
        raise history.HistoryStoreError("history_source_coverage_invalid")
    resolvable = {
        str(item[0])
        for item in connection.execute(
            "SELECT evidence_id FROM source_coverage_dispositions "
            "WHERE source_id=? AND generation=? AND state='unresolved'",
            (checked_source, generation),
        )
        if str(item[0]) in resolution_ids
    }
    generation_changed = (
        entry.get("artifact_generation") not in {"", generation}
        or entry.get("source_fingerprint") not in {"", fingerprint}
    )
    if not generation_changed:
        if resolvable:
            _stage_patch(connection, checked_source, generation, patch, checked_operation, policy)
        mark_studied(
            connection,
            checked_source,
            safe_metadata,
            patch,
            checked_operation,
            policy,
        )
        if resolvable:
            _resolve_coverage_dispositions(
                connection,
                entry,
                safe_metadata,
                resolvable,
                policy,
            )
        return "active"
    _ensure_source_generation(connection, checked_source, generation, fingerprint)
    _stage_patch(connection, checked_source, generation, patch, checked_operation, policy)
    coverage_status = _resolve_coverage_dispositions(
        connection,
        entry,
        safe_metadata,
        resolvable,
        policy,
    ) if resolvable else ""
    _record_operation(connection, checked_operation)
    return "active" if coverage_status == "complete" else "staged"


def _promote_staged_generation(
    connection: sqlite3.Connection,
    entry: JsonObject,
    metadata: JsonObject,
    capacity_policy: HistoryCapacityPolicy,
) -> None:
    source_id = str(entry["source_id"])
    generation = str(metadata["artifact_generation"])
    graph: JsonObject = {
        "version": history.HISTORY_SCHEMA,
        "library": load_library(connection),
        "knowledge": {
            "revision": int(connection.execute(
                "SELECT graph_revision FROM revisions WHERE revision_id=1"
            ).fetchone()[0]),
            "nodes": load_nodes(connection),
            "edges": load_edges(connection),
        },
        "applied_operations": [],
    }
    before = copy.deepcopy(graph)
    _remove_other_generation_refs(graph, source_id, generation)
    history._drop_orphans(graph)
    patches = _staged_patches(connection, source_id, generation)
    for patch, bindings in patches:
        history._apply_knowledge_patch(
            graph, source_id, generation, patch, capacity_policy=capacity_policy, node_bindings=bindings,
        )
    history._apply_studied(entry, metadata, refresh_timestamp=True)
    history._drop_orphans(graph)
    row = connection.execute(
        "SELECT alias_order FROM catalog_aliases WHERE source_id=?",
        (source_id,),
    ).fetchone()
    if row is None:
        raise history.HistoryStoreError("history_source_missing")
    _store_entry(connection, entry, int(row[0]))
    _persist_semantic_fragment(connection, before, graph, capacity_policy, source_id)
    connection.execute(
        "DELETE FROM source_generation_staging WHERE source_id=? AND generation=?",
        (source_id, generation),
    )
    connection.execute(
        "UPDATE source_coverage SET status='superseded',updated_at=? "
        "WHERE source_id=? AND generation<>? AND status<>'superseded'",
        (history._now(), source_id, generation),
    )


def _resolve_coverage_dispositions(
    connection: sqlite3.Connection,
    entry: JsonObject,
    metadata: JsonObject,
    evidence_ids: set[str],
    capacity_policy: HistoryCapacityPolicy,
) -> str:
    source_id = str(entry["source_id"])
    generation = str(metadata["artifact_generation"])
    row = connection.execute(
        "SELECT * FROM source_coverage WHERE source_id=? AND generation=?",
        (source_id, generation),
    ).fetchone()
    if row is None or str(row["status"]) not in {"pending", "incomplete"} or not evidence_ids:
        return str(row["status"]) if row is not None else ""
    matched = [
        str(item[0])
        for item in connection.execute(
            "SELECT evidence_id FROM source_coverage_dispositions "
            "WHERE source_id=? AND generation=? AND state='unresolved'",
            (source_id, generation),
        )
        if str(item[0]) in evidence_ids
    ]
    if not matched:
        return str(row["status"])
    now = history._now()
    connection.executemany(
        "UPDATE source_coverage_dispositions SET state='represented',"
        "review_issue='interaction_resolved',updated_at=? "
        "WHERE source_id=? AND generation=? AND evidence_id=? AND state='unresolved'",
        ((now, source_id, generation, evidence_id) for evidence_id in matched),
    )
    represented = int(row["represented_evidence"]) + len(matched)
    unresolved = int(row["unresolved_evidence"]) - len(matched)
    status = "complete" if int(row["completed_units"]) == int(row["total_units"]) and unresolved == 0 else str(row["status"])
    connection.execute(
        "UPDATE source_coverage SET represented_evidence=?,unresolved_evidence=?,status=?,updated_at=? "
        "WHERE source_id=? AND generation=?",
        (represented, unresolved, status, now, source_id, generation),
    )
    if status == "complete" and _has_staged_patches(connection, source_id, generation):
        _promote_staged_generation(connection, entry, metadata, capacity_policy)
    return status


def _resolve_active_coverage_evidence(
    connection: sqlite3.Connection,
    source_id: str,
    generation: str,
    evidence_ids: set[str],
    capacity_policy: HistoryCapacityPolicy,
) -> str:
    checked_source = history._source_id(source_id)
    row = connection.execute(
        "SELECT * FROM catalog_aliases WHERE source_id=?",
        (checked_source,),
    ).fetchone()
    if row is None:
        raise history.HistoryStoreError("history_source_missing")
    entry = catalog_entry(row)
    if entry.get("artifact_generation") != generation:
        return ""
    paper_agent = entry.get("paper_agent")
    metadata = {
        **(paper_agent if isinstance(paper_agent, dict) else {}),
        "source_fingerprint": entry.get("source_fingerprint"),
        "artifact_generation": generation,
    }
    return _resolve_coverage_dispositions(
        connection,
        entry,
        metadata,
        evidence_ids,
        capacity_policy,
    )


def apply_coverage_unit(
    connection: sqlite3.Connection,
    source_id: str,
    metadata: JsonObject,
    patch: JsonObject | None,
    operation_id: str,
    capacity_policy: HistoryCapacityPolicy,
    *,
    plan_digest: str,
    total_units: int,
    unit_index: int,
    represented: int,
    redundant: int,
    irrelevant: int,
    unresolved: int,
    dispositions: list[JsonObject],
) -> str:
    policy = require_history_capacity_policy(capacity_policy)
    checked_operation = history._operation_id(operation_id)
    counts = (represented, redundant, irrelevant, unresolved)
    states = {"represented", "redundant", "irrelevant", "unresolved"}
    review_issues = {
        "none", "wrong_state", "unsupported", "ambiguous", "graph_rejected",
    }
    if (
        not checked_operation
        or not isinstance(plan_digest, str)
        or len(plan_digest) != 64
        or any(character not in "0123456789abcdef" for character in plan_digest)
        or isinstance(total_units, bool)
        or not isinstance(total_units, int)
        or total_units < 1
        or isinstance(unit_index, bool)
        or not isinstance(unit_index, int)
        or not 0 <= unit_index < total_units
        or any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in counts)
        or not isinstance(dispositions, list)
        or len(dispositions) != sum(counts)
        or any(
            not isinstance(item, dict)
            or set(item) != {"evidence_id", "state", "review_issue"}
            or history._evidence_ids([item.get("evidence_id")]) != [item.get("evidence_id")]
            or item.get("state") not in states
            or item.get("review_issue") not in review_issues
            or (item.get("state") != "unresolved" and item.get("review_issue") != "none")
            for item in dispositions
        )
        or len({str(item["evidence_id"]) for item in dispositions}) != len(dispositions)
        or any(
            sum(item.get("state") == state for item in dispositions) != count
            for state, count in zip(("represented", "redundant", "irrelevant", "unresolved"), counts, strict=True)
        )
    ):
        raise history.HistoryStoreError("history_source_coverage_invalid")
    if operation_applied(connection, checked_operation):
        row = connection.execute(
            "SELECT status FROM source_coverage WHERE source_id=? AND generation=?",
            (source_id, metadata.get("artifact_generation")),
        ).fetchone()
        return str(row[0]) if row is not None else "pending"
    checked_source = history._source_id(source_id)
    safe_metadata = history._paper_metadata(metadata, checked_source)
    generation = safe_metadata.get("artifact_generation")
    fingerprint = safe_metadata.get("source_fingerprint")
    if not isinstance(generation, str) or not generation or not isinstance(fingerprint, str) or not fingerprint:
        raise history.HistoryStoreError("history_paper_agent_metadata_invalid")
    catalog_row = connection.execute(
        "SELECT * FROM catalog_aliases WHERE source_id=?",
        (checked_source,),
    ).fetchone()
    if catalog_row is None:
        raise history.HistoryStoreError("history_source_missing")
    entry = catalog_entry(catalog_row)
    _ensure_source_generation(connection, checked_source, generation, fingerprint)
    coverage = connection.execute(
        "SELECT * FROM source_coverage WHERE source_id=? AND generation=?",
        (checked_source, generation),
    ).fetchone()
    if coverage is None:
        if unit_index != 0:
            raise history.HistoryStoreError("history_source_coverage_stale")
        accumulated = [0, 0, 0, 0]
    else:
        if (
            str(coverage["plan_digest"]) != plan_digest
            or int(coverage["total_units"]) != total_units
            or int(coverage["completed_units"]) != unit_index
            or str(coverage["status"]) != "pending"
        ):
            raise history.HistoryStoreError("history_source_coverage_stale")
        accumulated = [
            int(coverage["represented_evidence"]),
            int(coverage["redundant_evidence"]),
            int(coverage["irrelevant_evidence"]),
            int(coverage["unresolved_evidence"]),
        ]
    evidence_ids = {str(item["evidence_id"]) for item in dispositions}
    if any(
        int(row[0]) == unit_index or str(row[1]) in evidence_ids
        for row in connection.execute(
            "SELECT unit_index,evidence_id FROM source_coverage_dispositions "
            "WHERE source_id=? AND generation=?",
            (checked_source, generation),
        )
    ):
        raise history.HistoryStoreError("history_source_coverage_stale")
    if patch is not None:
        _stage_patch(connection, checked_source, generation, patch, checked_operation, policy)
    now = history._now()
    connection.executemany(
        "INSERT INTO source_coverage_dispositions VALUES(?,?,?,?,?,?,?,?,?)",
        (
            (
                checked_source,
                generation,
                plan_digest,
                unit_index,
                evidence_index,
                item["evidence_id"],
                item["state"],
                item["review_issue"],
                now,
            )
            for evidence_index, item in enumerate(dispositions)
        ),
    )
    totals = [left + right for left, right in zip(accumulated, counts, strict=True)]
    completed_units = unit_index + 1
    status = "pending"
    if completed_units == total_units:
        status = "complete" if totals[3] == 0 else "incomplete"
    connection.execute(
        "INSERT INTO source_coverage VALUES(?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(source_id,generation) DO UPDATE SET "
        "plan_digest=excluded.plan_digest,total_units=excluded.total_units,"
        "completed_units=excluded.completed_units,represented_evidence=excluded.represented_evidence,"
        "redundant_evidence=excluded.redundant_evidence,irrelevant_evidence=excluded.irrelevant_evidence,"
        "unresolved_evidence=excluded.unresolved_evidence,status=excluded.status,updated_at=excluded.updated_at",
        (
            checked_source, generation, plan_digest, total_units, completed_units,
            totals[0], totals[1], totals[2], totals[3], status, now,
        ),
    )
    active_generation = (
        entry.get("artifact_generation") == generation
        and entry.get("source_fingerprint") == fingerprint
    )
    if (status == "complete" and not active_generation) or (
        active_generation
        and _has_staged_patches(connection, checked_source, generation)
    ):
        _promote_staged_generation(connection, entry, safe_metadata, policy)
    _record_operation(connection, checked_operation)
    return status


def publish_finalized_active_coverages(
    connection: sqlite3.Connection,
    capacity_policy: HistoryCapacityPolicy,
) -> int:
    """Publish reviewed patches for the active generation, without closing coverage."""
    policy = require_history_capacity_policy(capacity_policy)
    candidates = connection.execute(
        "SELECT sc.source_id,sc.generation FROM source_coverage sc "
        "JOIN catalog_aliases c ON c.source_id=sc.source_id "
        "WHERE sc.status IN ('pending','incomplete') "
        "AND c.artifact_generation=sc.generation "
        "AND EXISTS (SELECT 1 FROM source_generation_staging s "
        "WHERE s.source_id=sc.source_id AND s.generation=sc.generation) "
        "ORDER BY sc.source_id"
    ).fetchall()
    published = 0
    for candidate in candidates:
        source_id = str(candidate["source_id"])
        generation = str(candidate["generation"])
        row = connection.execute(
            "SELECT * FROM catalog_aliases WHERE source_id=?",
            (source_id,),
        ).fetchone()
        if row is None:
            raise history.HistoryStoreError("history_source_missing")
        entry = catalog_entry(row)
        paper_agent = entry.get("paper_agent")
        metadata = history._paper_metadata({
            **(paper_agent if isinstance(paper_agent, dict) else {}),
            "source_fingerprint": entry.get("source_fingerprint"),
            "artifact_generation": generation,
        }, source_id)
        connection.execute("SAVEPOINT active_coverage_publication")
        try:
            _promote_staged_generation(connection, entry, metadata, policy)
        except history.HistoryStoreError as error:
            connection.execute("ROLLBACK TO active_coverage_publication")
            if error.code != "history_knowledge_node_unknown":
                raise
            print(f"History coverage publication deferred: {source_id} ({error.code})", file=sys.stderr)
        else:
            published += 1
        finally:
            connection.execute("RELEASE active_coverage_publication")
    return published
