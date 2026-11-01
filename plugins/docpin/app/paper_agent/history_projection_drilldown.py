from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Final

from paper_agent.history import HistoryStoreError, _source_id
from paper_agent.history_sqlite import connect_history_database
from paper_agent.history_sqlite_lens_build import canonical_metadata, lens_connect
from paper_agent.history_sqlite_lenses import SQLiteHistoryLenses
from paper_agent.models import JsonObject

NODE_ID_RE: Final = re.compile(r"^kg-[0-9a-f]{16}$")


class ExactHistoryDrilldown:
    """Exact canonical lookup for UI rows omitted from the display projection."""

    __slots__ = ("canonical_path", "lens_path")

    def __init__(self, canonical_path: Path, lens_path: Path) -> None:
        self.canonical_path, self.lens_path = Path(canonical_path), Path(lens_path)

    def _open(self) -> tuple[sqlite3.Connection, sqlite3.Connection, tuple[int, int, int, int]]:
        if not self.canonical_path.exists() or not self.lens_path.exists():
            raise HistoryStoreError("history_lens_unavailable")
        canonical = connect_history_database(self.canonical_path, initialize=False)
        try:
            lens = lens_connect(self.lens_path, readonly=True)
            row = lens.execute(
                "SELECT graph_revision,catalog_epoch,canonical_order_epoch,semantic_input_epoch "
                "FROM lens_meta WHERE lens_id=1"
            ).fetchone()
            if row is None:
                raise HistoryStoreError("history_lens_invalid")
            metadata = int(row[0]), int(row[1]), int(row[2]), int(row[3])
            if canonical_metadata(canonical) != metadata:
                raise HistoryStoreError("history_lens_stale")
            return canonical, lens, metadata
        except (HistoryStoreError, sqlite3.Error):
            canonical.close()
            if "lens" in locals():
                lens.close()
            raise

    @staticmethod
    def _fresh(canonical: sqlite3.Connection, metadata: tuple[int, int, int, int]) -> None:
        if canonical_metadata(canonical) != metadata:
            raise HistoryStoreError("history_lens_stale")

    @staticmethod
    def _node_id(node_id: str) -> str:
        if NODE_ID_RE.fullmatch(node_id) is None:
            raise HistoryStoreError("history_node_unobserved")
        return node_id

    def find(self, query: str, *, limit: int = 50) -> JsonObject:
        term = query.strip()
        if not term or len(term) > 160:
            raise HistoryStoreError("history_find_query_invalid")
        escaped = term.casefold().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        canonical, lens, metadata = self._open()
        try:
            rows = list(lens.execute(
                "SELECT payload_json FROM lens_nodes WHERE "
                "lower(json_extract(payload_json,'$.label')) LIKE ? ESCAPE '\\' OR "
                "lower(json_extract(payload_json,'$.summary')) LIKE ? ESCAPE '\\' OR EXISTS("
                "SELECT 1 FROM json_each(json_extract(payload_json,'$.aliases')) "
                "WHERE lower(value) LIKE ? ESCAPE '\\') ORDER BY node_order LIMIT ?",
                (pattern, pattern, pattern, max(1, min(50, int(limit)))),
            ))
            self._fresh(canonical, metadata)
            return {"revision": metadata[0], "nodes": [json.loads(str(row[0])) for row in rows]}
        finally:
            canonical.close()
            lens.close()

    def source_focus(self, source_id: str, generation: str, *, limit: int = 240) -> JsonObject:
        checked_source = _source_id(source_id)
        if not generation or len(generation) > 160:
            raise HistoryStoreError("history_source_invalid")
        checked_limit = max(1, min(240, int(limit)))
        canonical, lens, metadata = self._open()
        try:
            rows = list(lens.execute(
                "SELECT n.node_id,n.payload_json FROM lens_node_refs r JOIN lens_nodes n ON n.node_id=r.node_id "
                "WHERE r.source_id=? AND r.generation=? ORDER BY n.node_order LIMIT ?",
                (checked_source, generation, checked_limit + 1),
            ))
            selected = rows[:checked_limit]
            roots = [str(row[0]) for row in selected]
            if roots:
                marks = ",".join("?" for _ in roots)
                edge_rows = list(lens.execute(
                    f"SELECT source_node_id,target_node_id,payload_json FROM lens_edges "
                    f"WHERE source_node_id IN ({marks}) OR target_node_id IN ({marks}) "
                    "ORDER BY edge_order LIMIT 241",
                    (*roots, *roots),
                ))
            else:
                edge_rows = []
            context = dict.fromkeys(roots)
            for edge in edge_rows[:240]:
                context.setdefault(str(edge[0]), None)
                context.setdefault(str(edge[1]), None)
            context_ids = list(context)
            if context_ids:
                context_marks = ",".join("?" for _ in context_ids)
                context_rows = list(lens.execute(
                    f"SELECT node_id,payload_json FROM lens_nodes WHERE node_id IN ({context_marks})",
                    context_ids,
                ))
                by_id = {str(row[0]): json.loads(str(row[1])) for row in context_rows}
            else:
                by_id = {}
            self._fresh(canonical, metadata)
            return {
                "revision": metadata[0], "focus_node_ids": roots,
                "nodes": [by_id[node_id] for node_id in context_ids if node_id in by_id],
                "edges": [json.loads(str(row[2])) for row in edge_rows[:240]],
                "truncated": len(rows) > checked_limit or len(edge_rows) > 240,
            }
        finally:
            canonical.close()
            lens.close()

    def inspect(self, node_id: str) -> JsonObject:
        checked = self._node_id(node_id)
        canonical, lens, metadata = self._open()
        try:
            row = lens.execute("SELECT payload_json FROM lens_nodes WHERE node_id=?", (checked,)).fetchone()
            if row is None:
                raise HistoryStoreError("history_node_unobserved")
            edges = list(lens.execute(
                "SELECT payload_json FROM lens_edges WHERE source_node_id=? OR target_node_id=? "
                "ORDER BY edge_order LIMIT 129",
                (checked, checked),
            ))
            self._fresh(canonical, metadata)
            return {
                "revision": metadata[0], "node": json.loads(str(row[0])),
                "edges": [json.loads(str(item[0])) for item in edges[:128]], "truncated": len(edges) > 128,
            }
        finally:
            canonical.close()
            lens.close()

    def provenance(self, node_id: str) -> JsonObject:
        inspected = self.inspect(node_id)
        return {
            "revision": inspected["revision"], "node_id": node_id,
            "source_refs": inspected["node"]["source_refs"],
        }

    def neighbors(self, node_id: str) -> JsonObject:
        return SQLiteHistoryLenses(self.canonical_path, self.lens_path).neighbors([self._node_id(node_id)])


__all__ = ["ExactHistoryDrilldown"]
