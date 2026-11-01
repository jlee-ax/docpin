from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from typing import Final

from paper_agent.history import HistoryStoreError
from paper_agent.history_projection_drilldown import ExactHistoryDrilldown
from paper_agent.history_sqlite import connect_history_database
from paper_agent.history_sqlite_lens_build import canonical_metadata, lens_connect
from paper_agent.history_sqlite_lenses import SQLiteHistoryLenses
from paper_agent.models import JsonObject, JsonValue

MAX_PROJECTION_NODES: Final = 1_200
MAX_PROJECTION_EDGES: Final = 2_400
MAX_PROJECTION_COMMUNITIES: Final = 128
PROPAGATION_ROUNDS: Final = 16

SCHEMA: Final = """
PRAGMA foreign_keys=ON;
CREATE TABLE projection_meta(
  projection_id INTEGER PRIMARY KEY CHECK(projection_id=1),
  graph_revision INTEGER NOT NULL, catalog_epoch INTEGER NOT NULL,
  canonical_order_epoch INTEGER NOT NULL, semantic_input_epoch INTEGER NOT NULL,
  canonical_digest TEXT NOT NULL,
  projection_digest TEXT NOT NULL, canonical_node_count INTEGER NOT NULL,
  canonical_edge_count INTEGER NOT NULL, node_count INTEGER NOT NULL,
  edge_count INTEGER NOT NULL, main_node_id TEXT NOT NULL
) STRICT;
CREATE TABLE projection_nodes(
  node_order INTEGER PRIMARY KEY, node_id TEXT NOT NULL UNIQUE,
  payload_json TEXT NOT NULL CHECK(json_valid(payload_json))
) STRICT;
CREATE TABLE projection_edges(
  edge_order INTEGER PRIMARY KEY, edge_id TEXT NOT NULL UNIQUE,
  payload_json TEXT NOT NULL CHECK(json_valid(payload_json))
) STRICT;
"""


def _json(value: JsonValue) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _lens_snapshot(lens_path: Path) -> tuple[JsonObject, list[JsonObject], list[JsonObject]]:
    with closing(lens_connect(lens_path, readonly=True)) as lens:
        row = lens.execute(
            "SELECT graph_revision,catalog_epoch,canonical_order_epoch,semantic_input_epoch,canonical_digest,"
            "node_count,edge_count,main_node_id FROM lens_meta WHERE lens_id=1"
        ).fetchone()
        if row is None:
            raise HistoryStoreError("history_projection_unavailable")
        metadata: JsonObject = {
            "revision": int(row[0]), "catalog_epoch": int(row[1]),
            "canonical_order_epoch": int(row[2]), "semantic_input_epoch": int(row[3]),
            "canonical_digest": str(row[4]), "canonical_node_count": int(row[5]),
            "canonical_edge_count": int(row[6]), "main_node_id": str(row[7]),
        }
        nodes = [json.loads(str(item[0])) for item in lens.execute(
            "SELECT payload_json FROM lens_nodes ORDER BY node_order"
        )]
        edges = [json.loads(str(item[0])) for item in lens.execute(
            "SELECT payload_json FROM lens_edges ORDER BY edge_order"
        )]
    return metadata, nodes, edges


def _communities(node_ids: list[str], edges: list[JsonObject]) -> tuple[list[list[int]], list[int]]:
    indexes = {node_id: index for index, node_id in enumerate(node_ids)}
    adjacency: list[list[int]] = [[] for _ in node_ids]
    for edge in edges:
        left, right = indexes.get(str(edge["source"])), indexes.get(str(edge["target"]))
        if left is None or right is None or left == right:
            continue
        adjacency[left].append(right)
        adjacency[right].append(left)
    labels = list(range(len(node_ids)))
    for _ in range(PROPAGATION_ROUNDS):
        updated = labels.copy()
        for index, neighbors in enumerate(adjacency):
            if neighbors:
                counts = Counter(labels[item] for item in neighbors)
                updated[index] = min(counts, key=lambda item: (-counts[item], item))
        labels = updated
    groups: dict[int, list[int]] = defaultdict(list)
    for index, label in enumerate(labels):
        groups[label].append(index)
    return sorted(groups.values(), key=lambda group: (-len(group), node_ids[min(group)])), [len(items) for items in adjacency]


def _selected_nodes(
    nodes: list[JsonObject],
    edges: list[JsonObject],
    main_node_id: str,
    limit: int,
) -> tuple[list[JsonObject], set[str]]:
    node_ids = [str(node["id"]) for node in nodes]
    groups, degrees = _communities(node_ids, edges)
    ranked = [
        sorted(group, key=lambda index: (-degrees[index], -int(nodes[index].get("support_count") or 0), node_ids[index]))
        for group in groups[:min(limit, MAX_PROJECTION_COMMUNITIES)]
    ]
    selected: list[int] = []
    depth = 0
    while len(selected) < limit and any(depth < len(group) for group in ranked):
        for group in ranked:
            if depth < len(group) and len(selected) < limit:
                selected.append(group[depth])
        depth += 1
    by_id = {node_id: index for index, node_id in enumerate(node_ids)}
    main_index = by_id.get(main_node_id)
    if main_index is not None and main_index not in selected:
        selected[-1:] = [main_index]
    selected = sorted(set(selected), key=lambda index: node_ids[index])
    community_by_index = {
        index: community
        for community, group in enumerate(ranked)
        for index in group
    }
    if main_index is not None:
        community_by_index.setdefault(main_index, len(ranked))
    payloads = [{
        "id": node_ids[index], "label": nodes[index]["label"], "kind": nodes[index]["kind"],
        "support_count": int(nodes[index].get("support_count") or 0), "degree": degrees[index],
        "community": community_by_index[index], "layout_order": order,
        "main": node_ids[index] == main_node_id,
    } for order, index in enumerate(selected)]
    return payloads, {str(item["id"]) for item in payloads}


def _selected_edges(edges: list[JsonObject], selected: set[str], limit: int) -> list[JsonObject]:
    candidates = [edge for edge in edges if edge["source"] in selected and edge["target"] in selected]
    candidates.sort(key=lambda edge: (edge.get("status") != "contested", str(edge["id"])))
    return [{
        "id": edge["id"], "source": edge["source"], "target": edge["target"],
        "relation": edge["relation"], "status": edge["status"],
    } for edge in candidates[:limit]]


def build_history_projection(
    canonical_path: Path,
    lens_path: Path,
    projection_path: Path,
    *,
    node_limit: int = 1_200,
    edge_limit: int = 2_400,
) -> JsonObject:
    if not 1 <= node_limit <= MAX_PROJECTION_NODES or not 0 <= edge_limit <= MAX_PROJECTION_EDGES:
        raise HistoryStoreError("history_projection_limit_invalid")
    canonical_target = Path(canonical_path).resolve()
    lens_target = Path(lens_path).resolve()
    target = Path(projection_path).resolve()
    if len({canonical_target, lens_target, target}) != 3:
        raise HistoryStoreError("history_projection_path_invalid")
    metadata, exact_nodes, exact_edges = _lens_snapshot(lens_target)
    with closing(connect_history_database(canonical_target, initialize=False)) as canonical:
        if canonical_metadata(canonical) != (
            metadata["revision"], metadata["catalog_epoch"], metadata["canonical_order_epoch"],
            metadata["semantic_input_epoch"],
        ):
            raise HistoryStoreError("history_projection_stale")
    nodes, selected = _selected_nodes(exact_nodes, exact_edges, str(metadata["main_node_id"]), node_limit)
    edges = _selected_edges(exact_edges, selected, edge_limit)
    digest = hashlib.sha256(_json({"nodes": nodes, "edges": edges}).encode()).hexdigest()
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".next", dir=target.parent)
    os.close(descriptor)
    temporary = Path(name)
    try:
        with closing(sqlite3.connect(temporary, isolation_level=None)) as output:
            output.executescript(SCHEMA)
            with output:
                output.execute("BEGIN IMMEDIATE")
                output.execute(
                    "INSERT INTO projection_meta VALUES(1,?,?,?,?,?,?,?,?,?,?,?)",
                    (metadata["revision"], metadata["catalog_epoch"], metadata["canonical_order_epoch"],
                     metadata["semantic_input_epoch"], metadata["canonical_digest"], digest,
                     metadata["canonical_node_count"],
                     metadata["canonical_edge_count"], len(nodes), len(edges), metadata["main_node_id"]),
                )
                output.executemany("INSERT INTO projection_nodes VALUES(?,?,?)", (
                    (order, item["id"], _json(item)) for order, item in enumerate(nodes)
                ))
                output.executemany("INSERT INTO projection_edges VALUES(?,?,?)", (
                    (order, item["id"], _json(item)) for order, item in enumerate(edges)
                ))
        with closing(connect_history_database(canonical_target, initialize=False)) as canonical:
            if canonical_metadata(canonical) != (
                metadata["revision"], metadata["catalog_epoch"], metadata["canonical_order_epoch"],
                metadata["semantic_input_epoch"],
            ):
                raise HistoryStoreError("history_projection_stale")
        os.replace(temporary, target)
        return {**metadata, "projection_digest": digest, "node_count": len(nodes), "edge_count": len(edges)}
    finally:
        temporary.unlink(missing_ok=True)


class HistoryProjection:
    __slots__ = ("canonical_path", "projection_path")

    def __init__(self, canonical_path: Path, projection_path: Path) -> None:
        self.canonical_path, self.projection_path = Path(canonical_path), Path(projection_path)

    def overview(self) -> JsonObject:
        if not self.canonical_path.exists() or not self.projection_path.exists():
            raise HistoryStoreError("history_projection_unavailable")
        try:
            with closing(sqlite3.connect(f"file:{self.projection_path}?mode=ro", uri=True)) as projection:
                row = projection.execute("SELECT * FROM projection_meta WHERE projection_id=1").fetchone()
                if row is None:
                    raise HistoryStoreError("history_projection_invalid")
                nodes = [json.loads(str(item[0])) for item in projection.execute(
                    "SELECT payload_json FROM projection_nodes ORDER BY node_order"
                )]
                edges = [json.loads(str(item[0])) for item in projection.execute(
                    "SELECT payload_json FROM projection_edges ORDER BY edge_order"
                )]
                metadata = tuple(int(row[index]) for index in (1, 2, 3, 4))
                digest = hashlib.sha256(_json({"nodes": nodes, "edges": edges}).encode()).hexdigest()
                if digest != str(row[6]) or len(nodes) != int(row[9]) or len(edges) != int(row[10]):
                    raise HistoryStoreError("history_projection_invalid")
                with closing(connect_history_database(self.canonical_path, initialize=False)) as canonical:
                    if canonical_metadata(canonical) != metadata:
                        raise HistoryStoreError("history_projection_stale")
                return {
                    "authority": "display_only", "revision": metadata[0], "catalog_epoch": metadata[1],
                    "canonical_order_epoch": metadata[2], "semantic_input_epoch": metadata[3],
                    "canonical_digest": str(row[5]), "projection_digest": str(row[6]),
                    "canonical_node_count": int(row[7]), "canonical_edge_count": int(row[8]),
                    "node_count": len(nodes), "edge_count": len(edges),
                    "main_node_id": str(row[11]), "nodes": nodes, "edges": edges,
                }
        except HistoryStoreError:
            raise
        except (OSError, sqlite3.Error, json.JSONDecodeError, TypeError, ValueError):
            raise HistoryStoreError("history_projection_invalid") from None


def load_history_overview(canonical_path: Path, lens_path: Path, projection_path: Path) -> JsonObject:
    try:
        return HistoryProjection(canonical_path, projection_path).overview()
    except HistoryStoreError as error:
        page = SQLiteHistoryLenses(canonical_path, lens_path).graph_page(limit=500)
        return {"authority": "canonical_exact", "projection_status": str(error), **page}


__all__ = ["ExactHistoryDrilldown", "HistoryProjection", "build_history_projection", "load_history_overview"]
