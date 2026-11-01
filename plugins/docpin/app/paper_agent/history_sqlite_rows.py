from __future__ import annotations

import json
import sqlite3

from paper_agent.models import JsonObject


_CHUNK = 400


def catalog_entry(row: sqlite3.Row) -> JsonObject:
    return {
        "source_id": row["source_id"],
        "source_type": row["source_type"],
        "name": row["name"],
        "updated_at": row["updated_at"],
        "source_url": row["source_url"] or None,
        "source_url_redacted": bool(row["source_url_redacted"]),
        "file_name": row["file_name"] or None,
        "archived": bool(row["archived"]),
        "studied": bool(row["studied"]),
        "studied_at": row["studied_at"] or None,
        "source_fingerprint": row["source_fingerprint"],
        "artifact_generation": row["artifact_generation"],
        "paper_agent": json.loads(row["paper_agent_json"]),
    }


def load_library(connection: sqlite3.Connection) -> list[JsonObject]:
    return [catalog_entry(row) for row in connection.execute(
        "SELECT * FROM catalog_aliases ORDER BY alias_order"
    )]


def _selected(
    connection: sqlite3.Connection,
    sql: str,
    column: str,
    ids: set[str] | None,
) -> list[sqlite3.Row]:
    if ids is None:
        return list(connection.execute(sql))
    if not ids:
        return []
    values = sorted(ids)
    rows: list[sqlite3.Row] = []
    for offset in range(0, len(values), _CHUNK):
        chunk = values[offset:offset + _CHUNK]
        placeholders = ",".join("?" for _value in chunk)
        rows.extend(connection.execute(f"{sql} WHERE {column} IN ({placeholders})", chunk))
    return rows


def load_nodes(connection: sqlite3.Connection, ids: set[str] | None = None) -> list[JsonObject]:
    node_rows = _selected(connection, "SELECT * FROM nodes", "node_id", ids)
    node_rows.sort(key=lambda row: int(row["node_order"]))
    aliases: dict[str, list[sqlite3.Row]] = {}
    for row in _selected(connection, "SELECT * FROM node_aliases", "node_id", ids):
        aliases.setdefault(str(row["node_id"]), []).append(row)
    refs: dict[str, list[sqlite3.Row]] = {}
    for row in _selected(connection, "SELECT * FROM node_refs", "node_id", ids):
        refs.setdefault(str(row["node_id"]), []).append(row)
    evidence: dict[tuple[str, int], list[sqlite3.Row]] = {}
    for row in _selected(connection, "SELECT * FROM node_evidence_refs", "node_id", ids):
        evidence.setdefault((str(row["node_id"]), int(row["ref_order"])), []).append(row)

    nodes: list[JsonObject] = []
    for row in node_rows:
        node_id = str(row["node_id"])
        node_aliases = sorted(aliases.get(node_id, []), key=lambda item: int(item["alias_order"]))
        node_refs = sorted(refs.get(node_id, []), key=lambda item: int(item["ref_order"]))
        nodes.append({
            "id": node_id,
            "label": row["label"],
            "kind": row["kind"],
            "summary": row["summary"],
            "aliases": [item["alias"] for item in node_aliases],
            "source_refs": [{
                "source_id": ref["source_id"],
                "generation": ref["generation"],
                "evidence_ids": [item["evidence_id"] for item in sorted(
                    evidence.get((node_id, int(ref["ref_order"])), []),
                    key=lambda value: int(value["evidence_order"]),
                )],
            } for ref in node_refs],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        })
    return nodes


def load_edges(connection: sqlite3.Connection, ids: set[str] | None = None) -> list[JsonObject]:
    edge_rows = _selected(connection, "SELECT * FROM edges", "edge_id", ids)
    edge_rows.sort(key=lambda row: int(row["edge_order"]))
    refs: dict[str, list[sqlite3.Row]] = {}
    for row in _selected(connection, "SELECT * FROM edge_refs", "edge_id", ids):
        refs.setdefault(str(row["edge_id"]), []).append(row)
    evidence: dict[tuple[str, int], list[sqlite3.Row]] = {}
    for row in _selected(connection, "SELECT * FROM edge_evidence_refs", "edge_id", ids):
        evidence.setdefault((str(row["edge_id"]), int(row["ref_order"])), []).append(row)

    edges: list[JsonObject] = []
    for row in edge_rows:
        edge_id = str(row["edge_id"])
        edge_refs = sorted(refs.get(edge_id, []), key=lambda item: int(item["ref_order"]))
        edges.append({
            "id": edge_id,
            "source": row["source_node_id"],
            "target": row["target_node_id"],
            "relation": row["relation"],
            "status": row["status"],
            "source_refs": [{
                "source_id": ref["source_id"],
                "generation": ref["generation"],
                "evidence_ids": [item["evidence_id"] for item in sorted(
                    evidence.get((edge_id, int(ref["ref_order"])), []),
                    key=lambda value: int(value["evidence_order"]),
                )],
                "status": ref["status"],
            } for ref in edge_refs],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        })
    return edges
