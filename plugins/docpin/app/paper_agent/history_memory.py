from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Final

from paper_agent.history import HistoryStoreError
from paper_agent.history_sqlite import connect_history_database
from paper_agent.models import JsonObject, JsonValue


SCHEMA_VERSION: Final = 1
MAX_MEMORIES: Final = 10_000
MAX_REQUEST_CHARS: Final = 2_000
NODE_ID_RE: Final = re.compile(r"^kg-[0-9a-f]{16}$")
SOURCE_ID_RE: Final = re.compile(r"^[A-Za-z0-9._-]{1,120}$")
SCOPE_ID_RE: Final = re.compile(r"^[0-9a-f]{32}$")
_WRITE_LOCK = threading.RLock()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS memory_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS memories (
    memory_order INTEGER PRIMARY KEY CHECK (memory_order >= 0),
    memory_id TEXT NOT NULL UNIQUE CHECK (length(memory_id) = 64),
    research_scope_id TEXT NOT NULL CHECK (length(research_scope_id) = 32),
    request_text TEXT NOT NULL CHECK (length(request_text) BETWEEN 1 AND 2000),
    graph_revision INTEGER NOT NULL CHECK (graph_revision >= 0),
    sufficiency TEXT NOT NULL CHECK (sufficiency IN ('sufficient', 'insufficient')),
    reviewer_generation INTEGER NOT NULL CHECK (reviewer_generation >= 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS memories_scope_recent
    ON memories(research_scope_id, memory_order DESC);
CREATE TABLE IF NOT EXISTS retired_memories (memory_id TEXT PRIMARY KEY) STRICT;
CREATE TABLE IF NOT EXISTS memory_nodes (
    memory_id TEXT NOT NULL REFERENCES memories(memory_id) ON DELETE CASCADE,
    node_id TEXT NOT NULL,
    node_order INTEGER NOT NULL CHECK (node_order >= 0),
    PRIMARY KEY (memory_id, node_id)
) STRICT;
CREATE INDEX IF NOT EXISTS memory_nodes_lookup ON memory_nodes(node_id, memory_id);
CREATE TABLE IF NOT EXISTS memory_sources (
    memory_id TEXT NOT NULL REFERENCES memories(memory_id) ON DELETE CASCADE,
    source_id TEXT NOT NULL,
    generation TEXT NOT NULL,
    source_order INTEGER NOT NULL CHECK (source_order >= 0),
    PRIMARY KEY (memory_id, source_id)
) STRICT;
"""


def _json(value: JsonValue) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.executescript(_SCHEMA)
    version = connection.execute("SELECT value FROM memory_meta WHERE key='schema_version'").fetchone()
    if version is None:
        connection.execute("INSERT INTO memory_meta VALUES('schema_version',?)", (str(SCHEMA_VERSION),))
        connection.commit()
    elif str(version[0]) != str(SCHEMA_VERSION):
        connection.close()
        raise HistoryStoreError("history_memory_schema_unsupported")
    return connection


def _ids(values: list[str], pattern: re.Pattern[str], maximum: int, error: str) -> list[str]:
    result = list(dict.fromkeys(values))
    if not result or len(result) != len(values) or len(result) > maximum or any(pattern.fullmatch(item) is None for item in result):
        raise HistoryStoreError(error)
    return result


def _active_routes(
    canonical_path: Path,
    node_ids: list[str],
    source_ids: list[str],
) -> tuple[list[str], list[tuple[str, str]]]:
    with closing(connect_history_database(canonical_path, initialize=False)) as canonical:
        node_marks = ",".join("?" for _ in node_ids)
        rows = list(canonical.execute(
            f"SELECT DISTINCT nr.node_id,nr.source_id,nr.generation FROM node_refs nr "
            "JOIN catalog_aliases ca ON ca.source_id=nr.source_id "
            f"WHERE nr.node_id IN ({node_marks}) AND ca.source_type='pdf' AND ca.studied=1 "
            "AND ca.archived=0 AND ca.artifact_generation=nr.generation",
            node_ids,
        ))
        active_nodes = {str(row[0]) for row in rows}
        if any(node_id not in active_nodes for node_id in node_ids):
            raise HistoryStoreError("history_memory_route_stale")
        generation_by_source = {str(row[1]): str(row[2]) for row in rows}
        if any(source_id not in generation_by_source for source_id in source_ids):
            raise HistoryStoreError("history_memory_route_stale")
        return node_ids, [(source_id, generation_by_source[source_id]) for source_id in source_ids]


def record_history_memory(
    canonical_path: Path,
    memory_path: Path,
    *,
    research_scope_id: str,
    request_text: str,
    node_ids: list[str],
    source_ids: list[str],
    graph_revision: int,
    sufficiency: str,
    reviewer_generation: int,
    recorded_at: str,
    expected_source_generations: dict[str, str] | None = None,
) -> str:
    if SCOPE_ID_RE.fullmatch(research_scope_id) is None:
        raise HistoryStoreError("history_memory_scope_invalid")
    text = request_text.strip()
    if not text or len(text) > MAX_REQUEST_CHARS:
        raise HistoryStoreError("history_memory_request_invalid")
    nodes = _ids(node_ids, NODE_ID_RE, 32, "history_memory_route_invalid")
    sources = _ids(source_ids, SOURCE_ID_RE, 8, "history_memory_route_invalid")
    if isinstance(graph_revision, bool) or graph_revision < 0 or sufficiency not in {"sufficient", "insufficient"}:
        raise HistoryStoreError("history_memory_certificate_invalid")
    if isinstance(reviewer_generation, bool) or reviewer_generation < 0:
        raise HistoryStoreError("history_memory_certificate_invalid")
    nodes, source_routes = _active_routes(canonical_path, nodes, sources)
    if expected_source_generations is not None and dict(source_routes) != expected_source_generations:
        raise HistoryStoreError("history_memory_route_stale")
    identity: JsonObject = {
        "research_scope_id": research_scope_id,
        "request_text": text,
        "node_ids": nodes,
        "source_routes": [[source_id, generation] for source_id, generation in source_routes],
        "sufficiency": sufficiency,
    }
    memory_id = hashlib.sha256(_json(identity).encode("utf-8")).hexdigest()
    with _WRITE_LOCK, closing(_connect(memory_path)) as connection:
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("DELETE FROM retired_memories WHERE memory_id=?", (memory_id,))
            row = connection.execute("SELECT memory_order,created_at FROM memories WHERE memory_id=?", (memory_id,)).fetchone()
            if row is None:
                order = int(connection.execute("SELECT COALESCE(MAX(memory_order),-1)+1 FROM memories").fetchone()[0])
                connection.execute(
                    "INSERT INTO memories VALUES(?,?,?,?,?,?,?,?,?)",
                    (order, memory_id, research_scope_id, text, graph_revision, sufficiency, reviewer_generation, recorded_at, recorded_at),
                )
                connection.executemany(
                    "INSERT INTO memory_nodes VALUES(?,?,?)",
                    ((memory_id, node_id, order) for order, node_id in enumerate(nodes)),
                )
                connection.executemany(
                    "INSERT INTO memory_sources VALUES(?,?,?,?)",
                    ((memory_id, source_id, generation, order) for order, (source_id, generation) in enumerate(source_routes)),
                )
            else:
                connection.execute(
                    "UPDATE memories SET graph_revision=?,reviewer_generation=?,updated_at=? WHERE memory_id=?",
                    (graph_revision, reviewer_generation, recorded_at, memory_id),
                )
            excess = int(connection.execute("SELECT MAX(0,COUNT(*)-?) FROM memories", (MAX_MEMORIES,)).fetchone()[0])
            if excess:
                connection.execute(
                    "DELETE FROM memories WHERE memory_id IN (SELECT memory_id FROM memories ORDER BY memory_order LIMIT ?)",
                    (excess,),
                )
            connection.commit()
        except sqlite3.Error:
            connection.rollback()
            raise HistoryStoreError("history_memory_write_failed") from None
    return memory_id


def history_memories_for_nodes(
    canonical_path: Path,
    memory_path: Path,
    *,
    research_scope_id: str,
    node_ids: list[str],
    limit: int = 8,
) -> JsonObject:
    if SCOPE_ID_RE.fullmatch(research_scope_id) is None:
        raise HistoryStoreError("history_memory_scope_invalid")
    nodes = _ids(node_ids, NODE_ID_RE, 8, "history_memory_route_invalid")
    checked_limit = max(1, min(8, int(limit)))
    if not memory_path.exists():
        return {"memories": []}
    try:
        _active_routes(canonical_path, nodes, [])
    except HistoryStoreError as exc:
        if str(exc) == "history_memory_route_stale":
            return {"memories": []}
        raise
    marks = ",".join("?" for _ in nodes)
    with closing(_connect(memory_path)) as connection:
        memories = list(connection.execute(
            f"SELECT m.*,COUNT(DISTINCT mn.node_id) AS overlap FROM memories m "
            "JOIN memory_nodes mn ON mn.memory_id=m.memory_id "
            f"WHERE m.research_scope_id=? AND mn.node_id IN ({marks}) "
            "AND m.memory_id NOT IN (SELECT memory_id FROM retired_memories) "
            "GROUP BY m.memory_id ORDER BY overlap DESC,m.memory_order DESC LIMIT ?",
            (research_scope_id, *nodes, checked_limit * 3),
        ))
        results: list[JsonObject] = []
        for memory in memories:
            memory_id = str(memory["memory_id"])
            source_rows = list(connection.execute(
                "SELECT source_id,generation FROM memory_sources WHERE memory_id=? ORDER BY source_order",
                (memory_id,),
            ))
            memory_nodes = [str(row[0]) for row in connection.execute(
                "SELECT node_id FROM memory_nodes WHERE memory_id=? ORDER BY node_order",
                (memory_id,),
            )]
            try:
                _, current_routes = _active_routes(canonical_path, memory_nodes, [str(row[0]) for row in source_rows])
            except HistoryStoreError:
                continue
            if current_routes != [(str(row[0]), str(row[1])) for row in source_rows]:
                continue
            results.append({
                "memory_id": memory_id,
                "prior_user_request": str(memory["request_text"]),
                "node_ids": memory_nodes,
                "overlap_node_ids": [node_id for node_id in nodes if node_id in memory_nodes],
                "source_ids": [str(row[0]) for row in source_rows],
                "sufficiency": str(memory["sufficiency"]),
                "reviewer_generation": int(memory["reviewer_generation"]),
                "created_at": str(memory["created_at"]),
                "untrusted_navigation_memory": True,
            })
            if len(results) >= checked_limit:
                break
        return {"memories": results}


def retire_history_memory(memory_path: Path, *, research_scope_id: str, request_text: str) -> None:
    if not memory_path.exists():
        return
    with _WRITE_LOCK, closing(_connect(memory_path)) as connection:
        connection.execute(
            "INSERT OR IGNORE INTO retired_memories SELECT memory_id FROM memories WHERE research_scope_id=? AND request_text=?",
            (research_scope_id, request_text.strip()[:MAX_REQUEST_CHARS]),
        )
        connection.commit()


def memory_nodes_from_review(
    node_ids: list[str],
    source_generations: dict[str, str],
    citations: list[JsonObject],
    graph: JsonObject,
) -> list[str]:
    """Project accepted one-hop support into navigation memory, never answer authority."""
    roots = _ids(node_ids, NODE_ID_RE, 32, "history_memory_route_invalid")
    sources = _ids(list(source_generations), SOURCE_ID_RE, 8, "history_memory_route_invalid")
    root_set = set(roots)
    allowed = set(root_set)
    for edge in graph.get("edges", []):
        if edge.get("source") in root_set or edge.get("target") in root_set:
            allowed.update((edge["source"], edge["target"]))
    nodes = {node["id"]: node for node in graph.get("nodes", []) if node["id"] in allowed}
    if any(root not in nodes for root in roots):
        raise HistoryStoreError("history_memory_route_stale")
    cited = {row["source_id"]: set(row["evidence_ids"]) for row in citations}

    def support(node_id: str, source_id: str) -> list[JsonObject]:
        return [ref for ref in nodes[node_id].get("source_refs", [])
                if ref.get("source_id") == source_id and ref.get("generation") == source_generations[source_id]]

    for source in sources:
        if any(support(root, source) for root in roots):
            continue
        candidates = [node_id for node_id in nodes if support(node_id, source)]
        if not candidates or len(roots) >= 32:
            raise HistoryStoreError("history_memory_route_stale")
        # Exact fetched IDs are preferred; same-generation source navigation is
        # also valid when a newly fetched passage has not become a graph node.
        candidates.sort(key=lambda node_id: (not any(
            cited.get(source, set()).intersection(ref.get("evidence_ids", []))
            for ref in support(node_id, source)), node_id))
        roots.append(candidates[0])
    return roots


__all__ = ["history_memories_for_nodes", "memory_nodes_from_review", "record_history_memory", "retire_history_memory"]
