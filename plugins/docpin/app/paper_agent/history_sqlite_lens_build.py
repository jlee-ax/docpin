from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import tempfile
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from typing import Final

from paper_agent.history import HistoryStoreError, _active_graph
from paper_agent.history_sqlite import connect_history_database
from paper_agent.history_sqlite_rows import load_edges, load_library, load_nodes
from paper_agent.history_relation_input_epoch import relation_metadata
from paper_agent.models import JsonObject, JsonValue


LENS_SCHEMA_VERSION: Final = 1
LENS_SCHEMA: Final = """
PRAGMA foreign_keys = ON;
CREATE TABLE lens_schema (
    schema_id INTEGER PRIMARY KEY CHECK (schema_id = 1),
    schema_version INTEGER NOT NULL CHECK (schema_version >= 1)
) STRICT;
INSERT INTO lens_schema VALUES(1, 1);
CREATE TABLE lens_meta (
    lens_id INTEGER PRIMARY KEY CHECK (lens_id = 1),
    graph_revision INTEGER NOT NULL CHECK (graph_revision >= 0),
    catalog_epoch INTEGER NOT NULL CHECK (catalog_epoch >= 0),
    canonical_order_epoch INTEGER NOT NULL CHECK (canonical_order_epoch >= 1),
    semantic_input_epoch INTEGER NOT NULL CHECK (semantic_input_epoch >= 0),
    relation_input_epoch INTEGER NOT NULL CHECK (relation_input_epoch >= 0),
    relation_universe_digest TEXT NOT NULL CHECK (length(relation_universe_digest) = 64),
    source_identity_digest TEXT NOT NULL CHECK (length(source_identity_digest) = 64),
    canonical_digest TEXT NOT NULL,
    node_count INTEGER NOT NULL CHECK (node_count >= 0),
    edge_count INTEGER NOT NULL CHECK (edge_count >= 0),
    main_node_id TEXT NOT NULL
) STRICT;
CREATE TABLE lens_sources (
    source_order INTEGER PRIMARY KEY CHECK (source_order >= 0),
    source_id TEXT NOT NULL UNIQUE,
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json))
) STRICT;
CREATE TABLE lens_nodes (
    node_order INTEGER PRIMARY KEY CHECK (node_order >= 0),
    node_id TEXT NOT NULL UNIQUE,
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json))
) STRICT;
CREATE TABLE lens_node_refs (
    source_id TEXT NOT NULL,
    generation TEXT NOT NULL,
    node_id TEXT NOT NULL REFERENCES lens_nodes(node_id) ON DELETE CASCADE,
    ref_order INTEGER NOT NULL CHECK (ref_order >= 0),
    PRIMARY KEY (source_id, generation, node_id)
) STRICT;
CREATE INDEX lens_node_refs_source_node ON lens_node_refs(source_id, generation, node_id);
CREATE TABLE lens_edges (
    edge_order INTEGER PRIMARY KEY CHECK (edge_order >= 0),
    edge_id TEXT NOT NULL UNIQUE,
    source_node_id TEXT NOT NULL,
    target_node_id TEXT NOT NULL,
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json))
) STRICT;
CREATE INDEX lens_edges_source_order ON lens_edges(source_node_id, edge_order);
CREATE INDEX lens_edges_target_order ON lens_edges(target_node_id, edge_order);
CREATE TABLE lens_communities (
    community_order INTEGER PRIMARY KEY CHECK (community_order >= 0),
    community_id TEXT NOT NULL UNIQUE,
    level INTEGER NOT NULL CHECK (level IN (1, 2)),
    parent_id TEXT NOT NULL,
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json))
) STRICT;
CREATE INDEX lens_communities_parent ON lens_communities(parent_id, community_order);
CREATE TABLE lens_community_members (
    community_id TEXT NOT NULL REFERENCES lens_communities(community_id) ON DELETE CASCADE,
    node_id TEXT NOT NULL REFERENCES lens_nodes(node_id) ON DELETE CASCADE,
    member_order INTEGER NOT NULL CHECK (member_order >= 0),
    PRIMARY KEY (community_id, node_id)
) STRICT;
CREATE INDEX lens_community_members_node ON lens_community_members(node_id, community_id);
CREATE TABLE lens_community_edges (
    source_community_id TEXT NOT NULL REFERENCES lens_communities(community_id) ON DELETE CASCADE,
    target_community_id TEXT NOT NULL REFERENCES lens_communities(community_id) ON DELETE CASCADE,
    edge_count INTEGER NOT NULL CHECK (edge_count > 0),
    weight REAL NOT NULL CHECK (weight > 0),
    PRIMARY KEY (source_community_id, target_community_id),
    CHECK (source_community_id < target_community_id)
) STRICT;
"""


def canonical_json(value: JsonValue) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def canonical_metadata(connection: sqlite3.Connection) -> tuple[int, int, int, int]:
    row = connection.execute(
        "SELECT graph_revision,catalog_epoch,canonical_order_epoch,semantic_input_epoch "
        "FROM revisions WHERE revision_id=1 LIMIT 1"
    ).fetchone()
    if row is None:
        raise HistoryStoreError("history_artifact_invalid")
    return int(row[0]), int(row[1]), int(row[2]), int(row[3])


def source_identity_rows(library: list[JsonObject]) -> list[JsonObject]:
    return [{
        "source_id": str(entry["source_id"]),
        "artifact_generation": str(entry["artifact_generation"]),
        "source_fingerprint": str(entry["source_fingerprint"]),
        "archived": bool(entry["archived"]),
        "studied": bool(entry["studied"]),
    } for entry in library if entry.get("source_type", "pdf") == "pdf"]


def load_source_identity_rows(connection: sqlite3.Connection) -> list[JsonObject]:
    return [{
        "source_id": str(row["source_id"]),
        "artifact_generation": str(row["artifact_generation"]),
        "source_fingerprint": str(row["source_fingerprint"]),
        "archived": bool(row["archived"]),
        "studied": bool(row["studied"]),
    } for row in connection.execute(
        "SELECT source_id,artifact_generation,source_fingerprint,archived,studied "
        "FROM catalog_aliases WHERE source_type='pdf' ORDER BY alias_order"
    )]


def source_identity_digest(library: list[JsonObject]) -> str:
    return hashlib.sha256(canonical_json(source_identity_rows(library)).encode("utf-8")).hexdigest()


def _weighted_graph(
    nodes: list[JsonObject],
    edges: list[JsonObject],
) -> tuple[list[str], list[dict[int, float]], list[float]]:
    node_ids = [str(node["id"]) for node in nodes]
    indexes = {node_id: index for index, node_id in enumerate(node_ids)}
    adjacency: list[dict[int, float]] = [defaultdict(float) for _ in node_ids]
    for edge in edges:
        left = indexes.get(str(edge.get("source") or ""))
        right = indexes.get(str(edge.get("target") or ""))
        if left is None or right is None or left == right:
            continue
        weight = 0.35 if edge.get("status") == "contested" else 1.0
        adjacency[left][right] += weight
        adjacency[right][left] += weight
    return node_ids, adjacency, [sum(neighbors.values()) for neighbors in adjacency]


def _louvain_partition(
    keys: list[str],
    adjacency: list[dict[int, float]],
    *,
    resolution: float,
) -> list[int]:
    """One deterministic Louvain local-moving level over an undirected graph."""

    size = len(keys)
    if size < 2:
        return list(range(size))
    degrees = [sum(neighbors.values()) for neighbors in adjacency]
    total_weight = sum(degrees)
    if total_weight <= 0:
        return list(range(size))
    communities = list(range(size))
    totals = degrees.copy()
    order = sorted(range(size), key=lambda index: keys[index])
    for _pass in range(20):
        moved = False
        for node in order:
            degree = degrees[node]
            if degree <= 0:
                continue
            current = communities[node]
            neighboring: dict[int, float] = defaultdict(float)
            for neighbor, weight in adjacency[node].items():
                neighboring[communities[neighbor]] += weight
            totals[current] -= degree
            best, best_gain = current, 0.0
            for candidate in sorted(neighboring):
                gain = neighboring[candidate] - resolution * totals[candidate] * degree / total_weight
                if gain > best_gain + 1e-12 or (
                    math.isclose(gain, best_gain, abs_tol=1e-12) and gain > 0 and candidate < best
                ):
                    best, best_gain = candidate, gain
            totals[best] += degree
            if best != current:
                communities[node] = best
                moved = True
        if not moved:
            break
    groups: dict[int, list[int]] = defaultdict(list)
    for index, community in enumerate(communities):
        groups[community].append(index)
    ordered_groups = sorted(groups.values(), key=lambda group: min(keys[index] for index in group))
    normalized = [0] * size
    for community, group in enumerate(ordered_groups):
        for index in group:
            normalized[index] = community
    return normalized


def _aggregate_graph(
    keys: list[str],
    adjacency: list[dict[int, float]],
    membership: list[int],
) -> tuple[list[str], list[dict[int, float]]]:
    count = max(membership, default=-1) + 1
    members: list[list[int]] = [[] for _ in range(count)]
    for node, community in enumerate(membership):
        members[community].append(node)
    aggregate_keys = [min(keys[node] for node in group) for group in members]
    aggregate: list[dict[int, float]] = [defaultdict(float) for _ in range(count)]
    for left, neighbors in enumerate(adjacency):
        for right, weight in neighbors.items():
            if right <= left:
                continue
            source, target = membership[left], membership[right]
            if source == target:
                continue
            aggregate[source][target] += weight
            aggregate[target][source] += weight
    return aggregate_keys, aggregate


def _community_id(level: int, member_ids: list[str]) -> str:
    digest = hashlib.sha256((f"{level}\0" + "\0".join(sorted(member_ids))).encode("utf-8")).hexdigest()
    return f"hc-{level}-{digest[:16]}"


def _community_index(
    nodes: list[JsonObject],
    edges: list[JsonObject],
    main_node_id: str,
) -> tuple[list[JsonObject], list[tuple[str, str, int]], list[tuple[str, str, int, float]]]:
    node_ids, adjacency, degrees = _weighted_graph(nodes, edges)
    if not node_ids:
        return [], [], []
    fine = _louvain_partition(node_ids, adjacency, resolution=1.0)
    aggregate_keys, aggregate = _aggregate_graph(node_ids, adjacency, fine)
    coarse_for_fine = _louvain_partition(aggregate_keys, aggregate, resolution=0.55)
    fine_groups: dict[int, list[int]] = defaultdict(list)
    coarse_groups: dict[int, list[int]] = defaultdict(list)
    for node, fine_id in enumerate(fine):
        fine_groups[fine_id].append(node)
        coarse_groups[coarse_for_fine[fine_id]].append(node)
    fine_ids = {
        fine_id: _community_id(2, [node_ids[node] for node in members])
        for fine_id, members in fine_groups.items()
    }
    coarse_ids = {
        coarse_id: _community_id(1, [node_ids[node] for node in members])
        for coarse_id, members in coarse_groups.items()
    }
    edge_pairs = [
        (str(edge.get("source") or ""), str(edge.get("target") or ""), edge.get("status"))
        for edge in edges
    ]
    node_to_fine = {node_ids[node]: fine_ids[fine[node]] for node in range(len(node_ids))}
    node_to_coarse = {
        node_ids[node]: coarse_ids[coarse_for_fine[fine[node]]]
        for node in range(len(node_ids))
    }
    internal_counts: dict[str, int] = defaultdict(int)
    for left, right, _status in edge_pairs:
        fine_left, fine_right = node_to_fine.get(left), node_to_fine.get(right)
        coarse_left, coarse_right = node_to_coarse.get(left), node_to_coarse.get(right)
        if fine_left and fine_left == fine_right:
            internal_counts[fine_left] += 1
        if coarse_left and coarse_left == coarse_right:
            internal_counts[coarse_left] += 1

    def payload(level: int, community_id: str, parent_id: str, members: list[int]) -> JsonObject:
        member_set = {node_ids[node] for node in members}
        ranked = sorted(
            members,
            key=lambda node: (
                -degrees[node],
                -int(nodes[node].get("support_count") or 0),
                str(nodes[node].get("label") or "").casefold(),
                node_ids[node],
            ),
        )
        hubs = ranked[:8]
        labels = list(dict.fromkeys(
            str(nodes[node].get("label") or "").strip()[:120] for node in hubs
            if str(nodes[node].get("label") or "").strip()
        ))
        source_ids = sorted({
            str(ref.get("source_id") or "")
            for node in members
            for ref in (nodes[node].get("source_refs") if isinstance(nodes[node].get("source_refs"), list) else [])
            if isinstance(ref, dict) and ref.get("source_id")
        })
        return {
            "id": community_id,
            "level": level,
            "parent_id": parent_id,
            "label": labels[0] if labels else "Unlinked knowledge",
            "summary": " · ".join(labels[:3]),
            "node_count": len(members),
            "edge_count": internal_counts[community_id],
            "source_count": len(source_ids),
            "source_ids": source_ids[:16],
            "hub_node_ids": [node_ids[node] for node in hubs],
            "contains_main_node": main_node_id in member_set,
        }

    communities: list[JsonObject] = []
    memberships: list[tuple[str, str, int]] = []
    for coarse_id, members in sorted(coarse_groups.items(), key=lambda item: min(node_ids[node] for node in item[1])):
        public_id = coarse_ids[coarse_id]
        communities.append(payload(1, public_id, "", members))
        memberships.extend((public_id, node_ids[node], order) for order, node in enumerate(sorted(members, key=lambda item: node_ids[item])))
        children = [
            (fine_id, fine_members)
            for fine_id, fine_members in fine_groups.items()
            if coarse_for_fine[fine_id] == coarse_id
        ]
        for fine_id, fine_members in sorted(children, key=lambda item: min(node_ids[node] for node in item[1])):
            child_id = fine_ids[fine_id]
            communities.append(payload(2, child_id, public_id, fine_members))
            memberships.extend((child_id, node_ids[node], order) for order, node in enumerate(sorted(fine_members, key=lambda item: node_ids[item])))

    crossing: dict[tuple[str, str], tuple[int, float]] = {}
    for left, right, status in edge_pairs:
        source, target = node_to_fine.get(left), node_to_fine.get(right)
        if not source or not target or source == target:
            continue
        pair = tuple(sorted((source, target)))
        count, weight = crossing.get(pair, (0, 0.0))
        crossing[pair] = count + 1, weight + (0.35 if status == "contested" else 1.0)
    community_edges = [(left, right, count, weight) for (left, right), (count, weight) in sorted(crossing.items())]
    return communities, memberships, community_edges


def lens_connect(path: Path, *, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, isolation_level=None)
    else:
        connection = sqlite3.connect(path, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 150")
    return connection


def _snapshot(canonical_path: Path) -> tuple[tuple[int, int, int, int], tuple[int, str], JsonObject]:
    with closing(connect_history_database(canonical_path, initialize=False)) as connection:
        with connection:
            connection.execute("BEGIN")
            metadata = canonical_metadata(connection)
            relation = relation_metadata(connection)
            state: JsonObject = {
                "library": load_library(connection),
                "knowledge": {
                    "revision": metadata[0],
                    "nodes": load_nodes(connection),
                    "edges": load_edges(connection),
                },
            }
        return metadata, relation, state


def _metadata_payload(
    metadata: tuple[int, int, int, int],
    relation: tuple[int, str],
    graph: JsonObject,
    library: list[JsonObject],
) -> JsonObject:
    graph_revision, catalog_epoch, canonical_order_epoch, semantic_input_epoch = metadata
    digest = hashlib.sha256(canonical_json(graph).encode("utf-8")).hexdigest()
    return {
        "revision": graph_revision,
        "catalog_epoch": catalog_epoch,
        "canonical_order_epoch": canonical_order_epoch,
        "semantic_input_epoch": semantic_input_epoch,
        "relation_input_epoch": relation[0],
        "relation_universe_digest": relation[1],
        "source_identity_digest": source_identity_digest(library),
        "canonical_digest": digest,
        "node_count": int(graph["node_count"]),
        "edge_count": int(graph["edge_count"]),
        "main_node_id": str(graph["main_node_id"]),
    }


def build_history_lenses(canonical_path: Path, lens_path: Path) -> JsonObject:
    metadata, relation, state = _snapshot(Path(canonical_path))
    graph = _active_graph(state)
    if int(graph["revision"]) != metadata[0]:
        raise HistoryStoreError("history_lens_stale")
    library = state["library"]
    assert isinstance(library, list)
    public = _metadata_payload(metadata, relation, graph, library)
    source_rows = source_identity_rows(library)
    communities, community_members, community_edges = _community_index(
        graph["nodes"],
        graph["edges"],
        str(graph["main_node_id"]),
    )
    target = Path(lens_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".next", dir=target.parent)
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        with closing(lens_connect(temporary)) as connection:
            connection.executescript(LENS_SCHEMA)
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    "INSERT INTO lens_meta VALUES(1,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        public["revision"], public["catalog_epoch"], public["canonical_order_epoch"],
                        public["semantic_input_epoch"],
                        public["relation_input_epoch"], public["relation_universe_digest"],
                        public["source_identity_digest"], public["canonical_digest"],
                        public["node_count"], public["edge_count"],
                        public["main_node_id"],
                    ),
                )
                connection.executemany(
                    "INSERT INTO lens_sources VALUES(?,?,?)",
                    (
                        (order, entry["source_id"], canonical_json(entry))
                        for order, entry in enumerate(source_rows)
                    ),
                )
                connection.executemany(
                    "INSERT INTO lens_nodes VALUES(?,?,?)",
                    (
                        (order, node["id"], canonical_json(node))
                        for order, node in enumerate(graph["nodes"])
                    ),
                )
                connection.executemany(
                    "INSERT INTO lens_node_refs VALUES(?,?,?,?)",
                    (
                        (ref["source_id"], ref["generation"], node["id"], ref_order)
                        for node in graph["nodes"]
                        for ref_order, ref in enumerate(node["source_refs"])
                    ),
                )
                connection.executemany(
                    "INSERT INTO lens_edges VALUES(?,?,?,?,?)",
                    (
                        (order, edge["id"], edge["source"], edge["target"], canonical_json(edge))
                        for order, edge in enumerate(graph["edges"])
                    ),
                )
                connection.executemany(
                    "INSERT INTO lens_communities VALUES(?,?,?,?,?)",
                    (
                        (order, item["id"], item["level"], item["parent_id"], canonical_json(item))
                        for order, item in enumerate(communities)
                    ),
                )
                connection.executemany(
                    "INSERT INTO lens_community_members VALUES(?,?,?)",
                    community_members,
                )
                connection.executemany(
                    "INSERT INTO lens_community_edges VALUES(?,?,?,?)",
                    community_edges,
                )
            if str(connection.execute("PRAGMA integrity_check").fetchone()[0]).lower() != "ok":
                raise HistoryStoreError("history_lens_invalid")
        with closing(connect_history_database(Path(canonical_path), initialize=False)) as check:
            if (
                canonical_metadata(check) != metadata
                or relation_metadata(check) != relation
                or source_identity_digest(load_source_identity_rows(check)) != public["source_identity_digest"]
            ):
                raise HistoryStoreError("history_lens_stale")
        os.replace(temporary, target)
        return public
    finally:
        temporary.unlink(missing_ok=True)
