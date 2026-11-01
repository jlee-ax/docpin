from __future__ import annotations

import base64
import binascii
import json
import re
import sqlite3
from collections import defaultdict, deque
from contextlib import ExitStack, closing
from pathlib import Path
from typing import Final

from paper_agent.history import MAX_LIBRARY_ENTRIES, MAX_METADATA_TEXT, HistoryStoreError, _clean_text
from paper_agent.history_sqlite import connect_history_database
from paper_agent.history_sqlite_lens_build import (
    LENS_SCHEMA_VERSION,
    build_history_lenses,
    canonical_metadata,
    lens_connect,
    load_source_identity_rows,
    source_identity_digest,
    source_identity_rows,
)
from paper_agent.history_relation_input_epoch import relation_metadata
from paper_agent.models import JsonObject, JsonValue
from paper_agent.storage import validate_generation, validate_source_id
from scripts.credential_boundary import contains_auth_credential


MAX_CURSOR_BYTES: Final = 2048
NODE_ID_RE: Final = re.compile(r"^kg-[0-9a-f]{16}$")
COMMUNITY_ID_RE: Final = re.compile(r"^hc-[12]-[0-9a-f]{16}$")
_REVISION_KEYS = ("revision", "catalog_epoch", "canonical_order_epoch", "semantic_input_epoch")
_RELATION_KEYS = ("relation_input_epoch", "relation_universe_digest")
_CURSOR_METADATA_KEYS = (*_REVISION_KEYS, *_RELATION_KEYS, "source_identity_digest")
_HINT_PRIVATE_TEXT_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]|(?:^|[^A-Za-z0-9_])(?:/|~[/\\]|\.\.?[/\\]|[A-Za-z]:[/\\]|\\\\)\S+"
)


def _json(value: JsonValue) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _wire_bytes(value: JsonValue) -> int:
    return len(json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8"))


def _cursor(payload: JsonObject) -> str:
    return base64.urlsafe_b64encode(_json(payload).encode("utf-8")).decode("ascii").rstrip("=")


def _decode(cursor: str, kind: str, metadata: JsonObject) -> JsonObject:
    if not cursor:
        return {"after": -1, "edge_after": -1, "page_index": 0}
    if len(cursor) > MAX_CURSOR_BYTES or re.fullmatch(r"[A-Za-z0-9_-]+", cursor) is None:
        raise HistoryStoreError("history_lens_cursor_invalid")
    try:
        value = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError):
        raise HistoryStoreError("history_lens_cursor_invalid") from None
    required = {"v", "kind", "snapshot", "after", "edge_after", "page_index", *_CURSOR_METADATA_KEYS}
    if not isinstance(value, dict) or set(value) != required or value.get("v") != 2 or value.get("kind") != kind:
        raise HistoryStoreError("history_lens_cursor_invalid")
    if any(value.get(key) != metadata[key] for key in _CURSOR_METADATA_KEYS):
        raise HistoryStoreError("history_lens_stale")
    if value.get("snapshot") != metadata["canonical_digest"]:
        raise HistoryStoreError("history_lens_stale")
    if any(not isinstance(value.get(key), int) or isinstance(value.get(key), bool) or value[key] < -1 for key in ("after", "edge_after")):
        raise HistoryStoreError("history_lens_cursor_invalid")
    if not isinstance(value.get("page_index"), int) or isinstance(value.get("page_index"), bool) or value["page_index"] < 1:
        raise HistoryStoreError("history_lens_cursor_invalid")
    if value["after"] >= metadata["node_count"] or value["edge_after"] >= metadata["edge_count"]:
        raise HistoryStoreError("history_lens_cursor_invalid")
    if kind == "nodes" and value["edge_after"] != -1:
        raise HistoryStoreError("history_lens_cursor_invalid")
    if kind == "graph" and value["edge_after"] >= 0 and value["after"] != metadata["node_count"] - 1:
        raise HistoryStoreError("history_lens_cursor_invalid")
    return value


def _payloads(rows: list[sqlite3.Row]) -> list[JsonObject]:
    return [json.loads(str(row["payload_json"])) for row in rows]


def _terms(value: list[str]) -> list[str]:
    terms = list(dict.fromkeys(item.strip().casefold() for item in value if item.strip()))
    if not terms or len(terms) > 4 or any(len(item) > 80 for item in terms):
        raise HistoryStoreError("history_find_query_invalid")
    return terms


def _like(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _hint_text(value: JsonValue, maximum: int) -> str:
    if not isinstance(value, str) or _HINT_PRIVATE_TEXT_RE.search(value) or contains_auth_credential(value):
        return ""
    try:
        cleaned = _clean_text(value, max(len(value), maximum), allow_empty=True)[:maximum]
        cleaned.encode("utf-8")
        return cleaned
    except (HistoryStoreError, UnicodeError):
        return ""


def _weighted_adjacency(
    node_ids: list[str],
    rows: list[sqlite3.Row],
) -> tuple[list[dict[int, float]], list[JsonObject]]:
    indexes = {node_id: index for index, node_id in enumerate(node_ids)}
    adjacency: list[dict[int, float]] = [defaultdict(float) for _ in node_ids]
    edges: list[JsonObject] = []
    for row in rows:
        left, right = indexes.get(str(row[0])), indexes.get(str(row[1]))
        if left is None or right is None or left == right:
            continue
        status = str(row[2])
        weight = 0.35 if status == "contested" else 1.0
        adjacency[left][right] += weight
        adjacency[right][left] += weight
        edges.append({"source": str(row[0]), "target": str(row[1]), "status": status})
    return adjacency, edges


def _personalized_page_rank(
    adjacency: list[dict[int, float]],
    seeds: list[int],
    active: set[int],
) -> list[float]:
    scores = [0.0] * len(adjacency)
    for seed in seeds:
        scores[seed] = 1.0 / len(seeds)
    restart = 0.22
    for _iteration in range(28):
        updated = [0.0] * len(adjacency)
        for seed in seeds:
            updated[seed] += restart / len(seeds)
        dangling = 0.0
        for node in active:
            total = sum(weight for neighbor, weight in adjacency[node].items() if neighbor in active)
            if total <= 0:
                dangling += scores[node]
                continue
            share = (1.0 - restart) * scores[node] / total
            for neighbor, weight in adjacency[node].items():
                if neighbor in active:
                    updated[neighbor] += share * weight
        if dangling:
            for seed in seeds:
                updated[seed] += (1.0 - restart) * dangling / len(seeds)
        delta = sum(abs(updated[index] - scores[index]) for index in active)
        scores = updated
        if delta < 1e-10:
            break
    return scores


class SQLiteHistoryLenses:
    __slots__ = ("canonical_path", "lens_path")

    def __init__(self, canonical_path: Path, lens_path: Path) -> None:
        self.canonical_path = Path(canonical_path)
        self.lens_path = Path(lens_path)

    def _open(self) -> tuple[sqlite3.Connection, sqlite3.Connection, JsonObject]:
        if not self.lens_path.exists() or not self.canonical_path.exists():
            raise HistoryStoreError("history_lens_unavailable")
        with ExitStack() as stack:
            canonical = stack.enter_context(closing(connect_history_database(self.canonical_path, initialize=False)))
            lens = stack.enter_context(closing(lens_connect(self.lens_path, readonly=True)))
            try:
                schema = lens.execute(
                    "SELECT schema_version FROM lens_schema WHERE schema_id=1 LIMIT 1"
                ).fetchone()
            except sqlite3.Error:
                raise HistoryStoreError("history_lens_stale") from None
            if schema is None or int(schema[0]) != LENS_SCHEMA_VERSION:
                raise HistoryStoreError("history_lens_stale")
            row = lens.execute(
                "SELECT graph_revision,catalog_epoch,canonical_order_epoch,semantic_input_epoch,"
                "relation_input_epoch,relation_universe_digest,source_identity_digest,canonical_digest,"
                "node_count,edge_count,main_node_id FROM lens_meta WHERE lens_id=1 LIMIT 1"
            ).fetchone()
            if row is None:
                raise HistoryStoreError("history_lens_invalid")
            metadata: JsonObject = {
                "revision": int(row["graph_revision"]),
                "catalog_epoch": int(row["catalog_epoch"]),
                "canonical_order_epoch": int(row["canonical_order_epoch"]),
                "semantic_input_epoch": int(row["semantic_input_epoch"]),
                "relation_input_epoch": int(row["relation_input_epoch"]),
                "relation_universe_digest": str(row["relation_universe_digest"]),
                "source_identity_digest": str(row["source_identity_digest"]),
                "canonical_digest": str(row["canonical_digest"]),
                "node_count": int(row["node_count"]),
                "edge_count": int(row["edge_count"]),
                "main_node_id": str(row["main_node_id"]),
            }
            if (
                canonical_metadata(canonical) != tuple(metadata[key] for key in _REVISION_KEYS)
                or relation_metadata(canonical) != tuple(metadata[key] for key in _RELATION_KEYS)
            ):
                raise HistoryStoreError("history_lens_stale")
            stack.pop_all()
            return canonical, lens, metadata

    def assert_current(self) -> None:
        canonical, lens, _metadata = self._open()
        canonical.close()
        lens.close()

    @staticmethod
    def _fresh(canonical: sqlite3.Connection, metadata: JsonObject) -> None:
        if (
            canonical_metadata(canonical) != tuple(metadata[key] for key in _REVISION_KEYS)
            or relation_metadata(canonical) != tuple(metadata[key] for key in _RELATION_KEYS)
        ):
            raise HistoryStoreError("history_lens_stale")

    def navigation_source_hints(self, graph: JsonObject, *, max_bytes: int = 1_500_000) -> list[JsonObject]:
        canonical, lens, metadata = self._open()
        try:
            canonical.execute("BEGIN")
            self._fresh(canonical, metadata)
            if graph.get("revision") != metadata["revision"] or (
                "snapshot" in graph and graph["snapshot"] != metadata["canonical_digest"]
            ):
                raise HistoryStoreError("history_lens_stale")
            generations: dict[str, set[str]] = {}
            for field in ("nodes", "edges"):
                for item in graph.get(field, []):
                    for ref in item.get("source_refs", []):
                        source_id, generation = ref.get("source_id"), ref.get("generation")
                        if not isinstance(source_id, str) or not isinstance(generation, str):
                            continue
                        try:
                            validate_source_id(source_id)
                            validate_generation(generation)
                        except ValueError:
                            continue
                        if source_id in generations or len(generations) < MAX_LIBRARY_ENTRIES:
                            generations.setdefault(source_id, set()).add(generation)
            hints: list[JsonObject] = []
            if generations:
                marks = ",".join("?" for _ in generations)
                rows = canonical.execute(
                    f"SELECT source_id,name,artifact_generation,source_fingerprint,paper_agent_json "
                    f"FROM catalog_aliases WHERE source_id IN ({marks}) AND source_type='pdf' "
                    "AND archived=0 AND studied=1",
                    list(generations),
                )
                by_id = {str(row["source_id"]): row for row in rows}
                for source_id, observed in generations.items():
                    row = by_id.get(source_id)
                    if row is None or row["artifact_generation"] not in observed:
                        continue
                    try:
                        native = json.loads(str(row["paper_agent_json"]))
                    except (ValueError, RecursionError):
                        continue
                    if (not isinstance(native, dict) or native.get("source_id", source_id) != source_id
                        or native.get("artifact_generation") != row["artifact_generation"]
                        or native.get("source_fingerprint") != row["source_fingerprint"]
                        or native.get("status") != "ready"):
                        continue
                    name = _hint_text(str(row["name"]), MAX_METADATA_TEXT)
                    if "/" in name or "\\" in name:
                        name = ""
                    title = _hint_text(native.get("title"), MAX_METADATA_TEXT * 2)
                    if name or title:
                        hints.append({"source_id": source_id, "artifact_generation": str(row["artifact_generation"]),
                            "source_name": name, "title": title})
            self._fresh(canonical, metadata)
            # Bound only optional metadata; never trim or reorder the returned graph.
            low, high = 0, len(hints)
            if _wire_bytes({**graph, "source_hints": []}) > max_bytes:
                raise HistoryStoreError("history_lens_response_too_large")
            while low < high:
                middle = (low + high + 1) // 2
                if _wire_bytes({**graph, "source_hints": hints[:middle]}) <= max_bytes:
                    low = middle
                else:
                    high = middle - 1
            return hints[:low]
        finally:
            canonical.close()
            lens.close()

    def graph_page(self, *, cursor: str = "", limit: int = 500, max_bytes: int = 1_500_000) -> JsonObject:
        checked_limit = max(1, min(500, int(limit)))
        canonical, lens, metadata = self._open()
        try:
            position = _decode(cursor, "graph", metadata)
            node_after, edge_after = int(position["after"]), int(position["edge_after"])
            page_index = int(position["page_index"])
            library = _payloads(list(lens.execute(
                "SELECT payload_json FROM lens_sources ORDER BY source_order"
            ))) if page_index == 0 else []
            if page_index == 0:
                try:
                    exact_library = source_identity_rows(library)
                except (KeyError, TypeError, ValueError):
                    raise HistoryStoreError("history_lens_invalid") from None
                if (
                    library != exact_library
                    or source_identity_digest(exact_library) != metadata["source_identity_digest"]
                    or source_identity_digest(load_source_identity_rows(canonical)) != metadata["source_identity_digest"]
                ):
                    raise HistoryStoreError("history_lens_invalid")
            node_rows = list(lens.execute(
                "SELECT node_order,payload_json FROM lens_nodes WHERE node_order>? ORDER BY node_order LIMIT ?",
                (node_after, checked_limit),
            ))
            remaining = checked_limit - len(node_rows)
            edge_rows = [] if remaining <= 0 or node_after + len(node_rows) + 1 < metadata["node_count"] else list(lens.execute(
                "SELECT edge_order,payload_json FROM lens_edges WHERE edge_order>? ORDER BY edge_order LIMIT ?",
                (edge_after, remaining),
            ))
            nodes, edges = _payloads(node_rows), _payloads(edge_rows)
            while True:
                next_node = int(node_rows[len(nodes) - 1]["node_order"]) if nodes else node_after
                next_edge = int(edge_rows[len(edges) - 1]["edge_order"]) if edges else edge_after
                more = next_node + 1 < metadata["node_count"] or next_edge + 1 < metadata["edge_count"]
                next_cursor = _cursor({
                    "v": 2, "kind": "graph", "snapshot": metadata["canonical_digest"],
                    "revision": metadata["revision"],
                    "catalog_epoch": metadata["catalog_epoch"],
                    "canonical_order_epoch": metadata["canonical_order_epoch"],
                    "semantic_input_epoch": metadata["semantic_input_epoch"],
                    "relation_input_epoch": metadata["relation_input_epoch"],
                    "relation_universe_digest": metadata["relation_universe_digest"],
                    "source_identity_digest": metadata["source_identity_digest"],
                    "after": next_node, "edge_after": next_edge, "page_index": page_index + 1,
                }) if more else None
                result = {
                    "snapshot": metadata["canonical_digest"],
                    **{key: metadata[key] for key in (
                        *_CURSOR_METADATA_KEYS, "canonical_digest", "node_count", "edge_count", "main_node_id",
                    )},
                    "page_index": page_index,
                    "node_offset": node_after + 1,
                    "edge_offset": edge_after + 1,
                    "library": library,
                    "nodes": nodes, "edges": edges, "truncated": more, "next_cursor": next_cursor,
                }
                if _wire_bytes(result) <= max_bytes:
                    if more and next_node == node_after and next_edge == edge_after:
                        raise HistoryStoreError("history_lens_item_too_large")
                    break
                if edges:
                    edges.pop()
                elif nodes:
                    nodes.pop()
                else:
                    raise HistoryStoreError("history_lens_item_too_large")
            self._fresh(canonical, metadata)
            return result
        finally:
            canonical.close()
            lens.close()

    def node_page(self, *, cursor: str = "", limit: int = 500, max_bytes: int = 1_500_000) -> JsonObject:
        canonical, lens, metadata = self._open()
        try:
            position = _decode(cursor, "nodes", metadata)
            after = int(position["after"])
            page_index = int(position["page_index"])
            rows = list(lens.execute(
                "SELECT node_order,payload_json FROM lens_nodes WHERE node_order>? ORDER BY node_order LIMIT ?",
                (after, max(1, min(500, int(limit)))),
            ))
            next_after = int(rows[-1]["node_order"]) if rows else after
            more = next_after + 1 < metadata["node_count"]
            next_cursor = _cursor({
                "v": 2, "kind": "nodes", "snapshot": metadata["canonical_digest"],
                "revision": metadata["revision"],
                "catalog_epoch": metadata["catalog_epoch"],
                "canonical_order_epoch": metadata["canonical_order_epoch"],
                "semantic_input_epoch": metadata["semantic_input_epoch"],
                "relation_input_epoch": metadata["relation_input_epoch"],
                "relation_universe_digest": metadata["relation_universe_digest"],
                "source_identity_digest": metadata["source_identity_digest"],
                "after": next_after, "edge_after": -1, "page_index": page_index + 1,
            }) if more else None
            result = {"revision": metadata["revision"], "nodes": _payloads(rows), "next_cursor": next_cursor}
            if _wire_bytes(result) > max_bytes:
                raise HistoryStoreError("history_lens_response_too_large")
            self._fresh(canonical, metadata)
            return result
        finally:
            canonical.close()
            lens.close()

    def selected_nodes(self, node_ids: list[str], *, max_bytes: int = 1_500_000) -> JsonObject:
        selected = self._roots(node_ids, 32)
        canonical, lens, metadata = self._open()
        try:
            marks = ",".join("?" for _ in selected)
            rows = list(lens.execute(
                f"SELECT node_id,payload_json FROM lens_nodes WHERE node_id IN ({marks}) LIMIT 32",
                selected,
            ))
            by_id = {str(row["node_id"]): json.loads(str(row["payload_json"])) for row in rows}
            if any(node_id not in by_id for node_id in selected):
                raise HistoryStoreError("history_node_unobserved")
            self._fresh(canonical, metadata)
            result = {"revision": metadata["revision"], "nodes": [by_id[node_id] for node_id in selected]}
            if _wire_bytes(result) > max_bytes:
                raise HistoryStoreError("history_lens_response_too_large")
            return result
        finally:
            canonical.close()
            lens.close()

    def navigation_start(self, terms: list[str], *, limit: int = 64) -> JsonObject:
        checked_limit = max(1, min(64, int(limit)))
        canonical, lens, metadata = self._open()
        try:
            communities = _payloads(list(lens.execute(
                "SELECT payload_json FROM lens_communities WHERE level=1 "
                "ORDER BY json_extract(payload_json,'$.contains_main_node') DESC,"
                "json_extract(payload_json,'$.node_count') DESC,community_order LIMIT ?",
                (checked_limit,),
            )))
            matches: list[JsonObject] = []
            if terms:
                seen: set[str] = set()
                for term in _terms(terms):
                    pattern = _like(term)
                    rows = list(lens.execute(
                        "SELECT node_id,payload_json FROM lens_nodes WHERE "
                        "lower(json_extract(payload_json,'$.label')) LIKE ? ESCAPE '\\' OR "
                        "lower(json_extract(payload_json,'$.summary')) LIKE ? ESCAPE '\\' OR EXISTS("
                        "SELECT 1 FROM json_each(json_extract(payload_json,'$.aliases')) "
                        "WHERE lower(value) LIKE ? ESCAPE '\\') ORDER BY node_order LIMIT 40",
                        (pattern, pattern, pattern),
                    ))
                    for row in rows:
                        node_id = str(row[0])
                        if node_id not in seen and len(matches) < 40:
                            seen.add(node_id)
                            matches.append(json.loads(str(row[1])))
            main = lens.execute(
                "SELECT payload_json FROM lens_nodes WHERE node_id=?",
                (metadata["main_node_id"],),
            ).fetchone()
            if main is not None and all(item.get("id") != metadata["main_node_id"] for item in matches):
                matches.append(json.loads(str(main[0])))
            self._fresh(canonical, metadata)
            return {
                "snapshot": metadata["canonical_digest"],
                "revision": metadata["revision"],
                "node_count": metadata["node_count"],
                "edge_count": metadata["edge_count"],
                "main_node_id": metadata["main_node_id"],
                "communities": communities,
                "nodes": matches,
                "edges": [],
            }
        finally:
            canonical.close()
            lens.close()

    def find(self, terms: list[str], *, limit: int = 40) -> JsonObject:
        checked_terms = _terms(terms)
        checked_limit = max(1, min(40, int(limit)))
        canonical, lens, metadata = self._open()
        try:
            matches: list[JsonObject] = []
            seen: set[str] = set()
            for term in checked_terms:
                pattern = _like(term)
                for row in lens.execute(
                    "SELECT node_id,payload_json FROM lens_nodes WHERE "
                    "lower(json_extract(payload_json,'$.label')) LIKE ? ESCAPE '\\' OR "
                    "lower(json_extract(payload_json,'$.summary')) LIKE ? ESCAPE '\\' OR EXISTS("
                    "SELECT 1 FROM json_each(json_extract(payload_json,'$.aliases')) "
                    "WHERE lower(value) LIKE ? ESCAPE '\\') ORDER BY node_order LIMIT ?",
                    (pattern, pattern, pattern, checked_limit),
                ):
                    node_id = str(row[0])
                    if node_id not in seen and len(matches) < checked_limit:
                        seen.add(node_id)
                        matches.append(json.loads(str(row[1])))
            self._fresh(canonical, metadata)
            return {"revision": metadata["revision"], "nodes": matches, "edges": []}
        finally:
            canonical.close()
            lens.close()

    def community_window(self, community_ids: list[str], *, node_limit: int = 80) -> JsonObject:
        selected = list(dict.fromkeys(community_ids))
        if (
            not selected or len(selected) != len(community_ids) or len(selected) > 4
            or any(COMMUNITY_ID_RE.fullmatch(item) is None for item in selected)
        ):
            raise HistoryStoreError("history_community_unobserved")
        checked_limit = max(len(selected), min(80, int(node_limit)))
        canonical, lens, metadata = self._open()
        try:
            marks = ",".join("?" for _ in selected)
            rows = list(lens.execute(
                f"SELECT community_id,level,payload_json FROM lens_communities "
                f"WHERE community_id IN ({marks}) ORDER BY community_order",
                selected,
            ))
            if {str(row[0]) for row in rows} != set(selected):
                raise HistoryStoreError("history_community_unobserved")
            children = _payloads(list(lens.execute(
                f"SELECT payload_json FROM lens_communities WHERE parent_id IN ({marks}) "
                "ORDER BY json_extract(payload_json,'$.node_count') DESC,community_order LIMIT 64",
                selected,
            )))
            selected_payloads = [json.loads(str(row[2])) for row in rows]
            hub_ids = list(dict.fromkeys(
                node_id
                for item in [*selected_payloads, *children]
                for node_id in item.get("hub_node_ids", [])
                if isinstance(node_id, str) and NODE_ID_RE.fullmatch(node_id)
            ))[:checked_limit]
            nodes: list[JsonObject] = []
            if hub_ids:
                node_marks = ",".join("?" for _ in hub_ids)
                node_rows = list(lens.execute(
                    f"SELECT node_id,payload_json FROM lens_nodes WHERE node_id IN ({node_marks})",
                    hub_ids,
                ))
                by_id = {str(row[0]): json.loads(str(row[1])) for row in node_rows}
                nodes = [by_id[node_id] for node_id in hub_ids if node_id in by_id]
            fine_ids = [str(row[0]) for row in rows if int(row[1]) == 2]
            fine_ids.extend(str(item["id"]) for item in children if item.get("level") == 2)
            crossings: list[JsonObject] = []
            if fine_ids:
                fine_marks = ",".join("?" for _ in fine_ids)
                crossing_rows = list(lens.execute(
                    f"SELECT source_community_id,target_community_id,edge_count,weight "
                    f"FROM lens_community_edges WHERE source_community_id IN ({fine_marks}) "
                    f"OR target_community_id IN ({fine_marks}) ORDER BY edge_count DESC LIMIT 96",
                    (*fine_ids, *fine_ids),
                ))
                crossings = [{
                    "source": str(row[0]), "target": str(row[1]),
                    "edge_count": int(row[2]), "weight": float(row[3]),
                } for row in crossing_rows]
            self._fresh(canonical, metadata)
            result = {
                "snapshot": metadata["canonical_digest"], "revision": metadata["revision"],
                "communities": selected_payloads, "children": children,
                "community_edges": crossings, "nodes": nodes, "edges": [],
            }
            if _wire_bytes(result) > 1_500_000:
                raise HistoryStoreError("history_lens_response_too_large")
            return result
        finally:
            canonical.close()
            lens.close()

    def associate(
        self,
        node_ids: list[str],
        *,
        offset: int = 0,
        limit: int = 64,
        depth: int = 4,
    ) -> JsonObject:
        roots = self._roots(node_ids, 8)
        checked_offset = max(0, int(offset))
        checked_limit = max(len(roots) + 1, min(80, int(limit)))
        checked_depth = max(1, min(6, int(depth)))
        canonical, lens, metadata = self._open()
        try:
            node_rows = list(lens.execute("SELECT node_id,payload_json FROM lens_nodes ORDER BY node_order"))
            all_ids = [str(row[0]) for row in node_rows]
            indexes = {node_id: index for index, node_id in enumerate(all_ids)}
            if any(node_id not in indexes for node_id in roots):
                raise HistoryStoreError("history_node_unobserved")
            edge_rows = list(lens.execute(
                "SELECT source_node_id,target_node_id,"
                "COALESCE(json_extract(payload_json,'$.status'),'supported') "
                "FROM lens_edges ORDER BY edge_order"
            ))
            adjacency, _edges = _weighted_adjacency(all_ids, edge_rows)
            seed_indexes = [indexes[node_id] for node_id in roots]
            active = set(seed_indexes)
            frontier = deque((node, 0) for node in seed_indexes)
            while frontier:
                node, distance = frontier.popleft()
                if distance >= checked_depth:
                    continue
                for neighbor in adjacency[node]:
                    if neighbor not in active:
                        active.add(neighbor)
                        frontier.append((neighbor, distance + 1))
            scores = _personalized_page_rank(adjacency, seed_indexes, active)
            payload_by_id = {str(row[0]): json.loads(str(row[1])) for row in node_rows}
            ranked = sorted(
                (index for index in active if index not in seed_indexes),
                key=lambda index: (
                    -scores[index],
                    -int(payload_by_id[all_ids[index]].get("support_count") or 0),
                    all_ids[index],
                ),
            )
            page_indexes = [*seed_indexes, *ranked[checked_offset:checked_offset + checked_limit - len(seed_indexes)]]
            page_ids = [all_ids[index] for index in page_indexes]
            page_marks = ",".join("?" for _ in page_ids)
            edge_payloads = _payloads(list(lens.execute(
                f"SELECT payload_json FROM lens_edges WHERE source_node_id IN ({page_marks}) "
                f"AND target_node_id IN ({page_marks}) ORDER BY edge_order",
                (*page_ids, *page_ids),
            )))
            visible_nodes = []
            for index in page_indexes:
                item = dict(payload_by_id[all_ids[index]])
                item["association_score"] = round(scores[index], 12)
                visible_nodes.append(item)
            next_offset = checked_offset + max(0, checked_limit - len(seed_indexes))
            if next_offset >= len(ranked):
                next_offset = -1
            self._fresh(canonical, metadata)
            result = {
                "snapshot": metadata["canonical_digest"], "revision": metadata["revision"],
                "root_node_ids": roots, "candidate_count": len(active),
                "nodes": visible_nodes, "edges": edge_payloads[:240],
                "next_offset": None if next_offset < 0 else next_offset,
                "truncated": next_offset >= 0 or len(edge_payloads) > 240,
            }
            if _wire_bytes(result) > 1_500_000:
                raise HistoryStoreError("history_lens_response_too_large")
            return result
        finally:
            canonical.close()
            lens.close()

    def review_context(self, node_ids: list[str], citations: list[JsonObject]) -> JsonObject:
        roots = self._roots(node_ids, 32)
        cited_by_source = {
            str(item.get("source_id") or ""): {
                str(evidence_id) for evidence_id in item.get("evidence_ids", []) if isinstance(evidence_id, str)
            }
            for item in citations if isinstance(item, dict)
        }
        canonical, lens, metadata = self._open()
        try:
            root_marks = ",".join("?" for _ in roots)
            root_rows = list(lens.execute(
                f"SELECT node_id,payload_json FROM lens_nodes WHERE node_id IN ({root_marks})",
                roots,
            ))
            if {str(row[0]) for row in root_rows} != set(roots):
                raise HistoryStoreError("history_node_unobserved")
            rows = list(lens.execute(
                f"SELECT payload_json FROM lens_edges WHERE source_node_id IN ({root_marks}) "
                f"OR target_node_id IN ({root_marks}) ORDER BY edge_order",
                (*roots, *roots),
            ))
            edges = [json.loads(str(row[0])) for row in rows]
            root_set = set(roots)

            def priority(edge: JsonObject) -> int:
                same_source = False
                for ref in edge.get("source_refs", []):
                    if not isinstance(ref, dict):
                        continue
                    cited = cited_by_source.get(str(ref.get("source_id") or ""))
                    if cited is None:
                        continue
                    same_source = True
                    if any(item in cited for item in ref.get("evidence_ids", [])):
                        return 1
                return 2 if same_source else 3

            included: list[JsonObject] = []
            included_ids: set[str] = set()
            context_ids = list(roots)
            context_set = set(roots)

            def add(edge: JsonObject) -> bool:
                edge_id = str(edge.get("id") or "")
                if edge_id in included_ids:
                    return True
                additions = [item for item in (str(edge.get("source") or ""), str(edge.get("target") or "")) if item not in context_set]
                if len(included) >= 128 or len(context_ids) + len(additions) > 64:
                    return False
                included.append(edge)
                included_ids.add(edge_id)
                for node_id in additions:
                    context_set.add(node_id)
                    context_ids.append(node_id)
                return True

            direct = sorted(
                (edge for edge in edges if edge.get("source") in root_set and edge.get("target") in root_set),
                key=lambda edge: str(edge.get("id") or ""),
            )
            if any(not add(edge) for edge in direct):
                raise HistoryStoreError("history_review_context_too_large")
            for level in (1, 2, 3):
                buckets = {
                    root: sorted(
                        (
                            edge for edge in edges
                            if str(edge.get("id") or "") not in included_ids
                            and priority(edge) == level
                            and root in {edge.get("source"), edge.get("target")}
                        ),
                        key=lambda edge: str(edge.get("id") or ""),
                    )
                    for root in sorted(roots)
                }
                rounds = max((len(items) for items in buckets.values()), default=0)
                for index in range(rounds):
                    for root in sorted(roots):
                        if index < len(buckets[root]):
                            add(buckets[root][index])
            context_marks = ",".join("?" for _ in context_ids)
            node_rows = list(lens.execute(
                f"SELECT node_id,payload_json FROM lens_nodes WHERE node_id IN ({context_marks})",
                context_ids,
            ))
            by_id = {str(row[0]): json.loads(str(row[1])) for row in node_rows}
            if any(node_id not in by_id for node_id in context_ids):
                raise HistoryStoreError("history_lens_invalid")
            self._fresh(canonical, metadata)
            return {
                "revision": metadata["revision"], "selected_node_ids": roots,
                "nodes": [by_id[node_id] for node_id in context_ids], "edges": included,
            }
        finally:
            canonical.close()
            lens.close()

    def _edge_rows(self, lens: sqlite3.Connection, roots: list[str], after: int, limit: int) -> list[sqlite3.Row]:
        marks = ",".join("?" for _ in roots)
        return list(lens.execute(
            f"SELECT edge_order,source_node_id,target_node_id,payload_json FROM lens_edges "
            f"WHERE edge_order>? AND (source_node_id IN ({marks}) OR target_node_id IN ({marks})) "
            "ORDER BY edge_order LIMIT ?",
            (after, *roots, *roots, limit),
        ))

    @staticmethod
    def _roots(value: list[str], maximum: int) -> list[str]:
        roots = list(dict.fromkeys(value))
        if not roots or len(roots) != len(value) or len(roots) > maximum or any(NODE_ID_RE.fullmatch(item) is None for item in roots):
            raise HistoryStoreError("history_node_unobserved")
        return roots

    def neighbors(self, node_ids: list[str], *, max_bytes: int = 1_500_000) -> JsonObject:
        roots = self._roots(node_ids, 8)
        canonical, lens, metadata = self._open()
        try:
            neighbors = dict.fromkeys(roots)
            after = -1
            while len(neighbors) < 240:
                rows = self._edge_rows(lens, roots, after, 128)
                if not rows:
                    break
                for row in rows:
                    neighbors.setdefault(str(row["source_node_id"]), None)
                    neighbors.setdefault(str(row["target_node_id"]), None)
                    after = int(row["edge_order"])
                    if len(neighbors) >= 240:
                        break
            ids = list(neighbors)
            marks = ",".join("?" for _ in ids)
            node_rows = list(lens.execute(
                f"SELECT node_id,payload_json FROM lens_nodes WHERE node_id IN ({marks}) LIMIT ?",
                (*ids, len(ids)),
            ))
            by_id = {str(row["node_id"]): json.loads(str(row["payload_json"])) for row in node_rows}
            root_marks = ",".join("?" for _ in roots)
            edge_rows = list(lens.execute(
                f"SELECT payload_json FROM lens_edges WHERE "
                f"(source_node_id IN ({root_marks}) OR target_node_id IN ({root_marks})) "
                f"AND source_node_id IN ({marks}) AND target_node_id IN ({marks}) ORDER BY edge_order LIMIT 480",
                (*roots, *roots, *ids, *ids),
            ))
            self._fresh(canonical, metadata)
            result = {
                "revision": metadata["revision"],
                "nodes": [by_id[node_id] for node_id in ids if node_id in by_id],
                "edges": _payloads(edge_rows),
                "truncated": len(ids) >= 240,
            }
            if _wire_bytes(result) > max_bytes:
                raise HistoryStoreError("history_lens_response_too_large")
            return result
        finally:
            canonical.close()
            lens.close()

    def review_window(self, node_ids: list[str], *, max_bytes: int = 1_500_000) -> JsonObject | None:
        selected = self._roots(node_ids, 32)
        canonical, lens, metadata = self._open()
        try:
            rows = self._edge_rows(lens, selected, -1, 129)
            if len(rows) > 128:
                self._fresh(canonical, metadata)
                return None
            context = dict.fromkeys(selected)
            for row in rows:
                context.setdefault(str(row["source_node_id"]), None)
                context.setdefault(str(row["target_node_id"]), None)
            if len(context) > 64:
                self._fresh(canonical, metadata)
                return None
            ids = list(context)
            marks = ",".join("?" for _ in ids)
            node_rows = list(lens.execute(
                f"SELECT node_id,payload_json FROM lens_nodes WHERE node_id IN ({marks}) LIMIT 64",
                ids,
            ))
            by_id = {str(row["node_id"]): json.loads(str(row["payload_json"])) for row in node_rows}
            self._fresh(canonical, metadata)
            result = {
                "revision": metadata["revision"],
                "selected_node_ids": selected,
                "nodes": [by_id[node_id] for node_id in ids],
                "edges": _payloads(rows),
            }
            if _wire_bytes(result) > max_bytes:
                raise HistoryStoreError("history_lens_response_too_large")
            return result
        finally:
            canonical.close()
            lens.close()


__all__ = ["SQLiteHistoryLenses", "build_history_lenses"]
