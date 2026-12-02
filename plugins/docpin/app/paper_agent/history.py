from __future__ import annotations
# noqa: SIZE_OK — one stdlib validation and atomic-persistence boundary owns the History artifact.

import copy
import hashlib
import json
import os
import re
import tempfile
import threading
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final
from urllib.parse import urlsplit

from paper_agent.history_capacity_policy import (
    HistoryCapacityPolicy,
    history_capacity_permits,
    require_history_capacity_policy,
)
from paper_agent.models import JsonObject, JsonValue
from paper_agent.storage import validate_source_id

HISTORY_SCHEMA: Final = 4
MAX_LIBRARY_ENTRIES: Final = 500
MAX_GRAPH_NODES: Final = 5_000
MAX_GRAPH_EDGES: Final = 15_000
MAX_PATCH_NODES: Final = 24
MAX_PATCH_EDGES: Final = 48
MAX_RECONCILIATION_MERGES: Final = 24
MAX_RECONCILIATION_REFS: Final = 8
MAX_METADATA_TEXT: Final = 240
MAX_NODE_LABEL: Final = 120
MAX_NODE_SUMMARY: Final = 800
MAX_NODE_ALIASES: Final = 8
MAX_EVIDENCE_IDS: Final = 24
MAX_APPLIED_OPERATIONS: Final = 2_048

NODE_KINDS: Final = frozenset(
    "concept claim method result equation table figure dataset limitation finding unknown".split()
)
EDGE_RELATIONS: Final = frozenset(
    "defines supports contradicts qualifies uses implements derives evaluates produces measures compares extends cites part_of related".split()
)
EDGE_STATUSES: Final = frozenset({"supported", "contested"})

_PATCH_KEY_RE: Final = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_NODE_ID_RE: Final = re.compile(r"^kg-[0-9a-f]{16}$")
_EDGE_ID_RE: Final = re.compile(r"^ke-[0-9a-f]{16}$")
_OPERATION_ID_RE: Final = re.compile(r"^ho-[0-9a-f]{24}$")
_EVIDENCE_ID_RE: Final = re.compile(
    r"^(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}$",
    re.IGNORECASE,
)
_PRIVATE_KEY_PARTS: Final = frozenset(
    "answer authorization base64 bearer body content credential data_url document file image local_path password path pdf_path prompt question raw response secret selected_text source_path token text".split()
)
_PRIVATE_TEXT_RE: Final = re.compile(
    r"data:image|authorization:\s*|bearer\s+|file://|/(?:Users|home|private|tmp|var|etc)/|[A-Za-z]:\\",
    re.IGNORECASE,
)
_HISTORY_WRITE_LOCK: Final = threading.RLock()
_PAPER_KEYS: Final = frozenset(
    "artifact_generation chunk_count error_code eval_profile_id page_count parser parser_version ready_level readiness_state source_fingerprint status text_fingerprint title updated_at".split()
)
_ENTRY_KEYS: Final = frozenset(
    "source_id source_type name updated_at source_url source_url_redacted file_name archived studied studied_at source_fingerprint artifact_generation paper_agent".split()
)
_NODE_KEYS: Final = frozenset(
    {"id", "label", "kind", "summary", "aliases", "source_refs", "created_at", "updated_at"}
)
_EDGE_KEYS: Final = frozenset(
    {"id", "source", "target", "relation", "status", "source_refs", "created_at", "updated_at"}
)
_REF_KEYS: Final = frozenset({"source_id", "generation", "evidence_ids"})
_EDGE_REF_KEYS: Final = frozenset({*_REF_KEYS, "status"})
_APPLIED_OPERATION_KEYS: Final = frozenset({"operation_id", "updated_at"})
_MAIN_NODE_DAMPING: Final = 0.85
_MAIN_NODE_ITERATIONS: Final = 32


@dataclass(slots=True)
class HistoryStoreError(ValueError):
    """A rejected or unreadable History operation."""

    code: str

    def __str__(self) -> str:
        return self.code


def history_support_count(value: JsonValue, source_identity_by_id: dict[str, str]) -> int:
    """Count distinct documents without discarding exact source references."""
    if not isinstance(value, list):
        return 0
    identities = {
        source_identity_by_id.get(source_id, source_id)
        for ref in value
        if isinstance(ref, dict)
        and isinstance((source_id := ref.get("source_id")), str)
        and source_id
    }
    return len(identities)


class HistoryStore:
    """Persist a bounded source catalog and provenance-bound semantic graph."""

    __slots__ = ("path", "capacity_policy")

    def __init__(self, path: Path, *, capacity_policy: HistoryCapacityPolicy | None = None) -> None:
        target = Path(path)
        self.path = target if target.suffix.lower() == ".json" else target / "history.json"
        self.capacity_policy = require_history_capacity_policy(capacity_policy)

    def load(self) -> JsonObject:
        return self._load()

    def list_payload(self) -> JsonObject:
        return _public_payload(self._load())

    def list(self) -> JsonObject:
        return self.list_payload()

    def library_entries(self) -> list[JsonObject]:
        library = self._load()["library"]
        assert isinstance(library, list)
        return library

    def source_has_knowledge(self, source_id: str, generation: str) -> bool:
        checked = _source_id(source_id)
        return any(
            ref.get("source_id") == checked and ref.get("generation") == generation
            for node in self._load()["knowledge"]["nodes"]
            for ref in node["source_refs"]
        )

    def operation_applied(self, operation_id: str) -> bool:
        checked = _operation_id(operation_id)
        return bool(checked and _operation_applied(self._load(), checked))

    def source_state(self, source_id: str) -> JsonObject:
        target = _find_entry(self._load(), _source_id(source_id))
        if target is None:
            raise HistoryStoreError("history_source_missing")
        return {
            "source_type": target["source_type"],
            "source_id": target["source_id"],
            "name": target["name"],
            "file_name": target["file_name"],
            "source_url": target["source_url"],
            "source_url_redacted": target["source_url_redacted"],
            "updated_at": target["updated_at"],
        }

    def require_capacity(self, source_id: str) -> None:
        """Reject a new catalog source before any PDF bytes are persisted."""
        with _HISTORY_WRITE_LOCK:
            current = self._load()
            checked_source_id = _source_id(source_id)
            if _find_entry(current, checked_source_id) is not None:
                return
            library = current["library"]
            assert isinstance(library, list)
            if len(library) >= MAX_LIBRARY_ENTRIES:
                raise HistoryStoreError("history_library_limit_exceeded")

    def note_source(self, state: JsonObject) -> JsonObject:
        with _HISTORY_WRITE_LOCK:
            current = self._load()
            entry = _entry_from_state(state)
            existing = _find_entry(current, entry["source_id"])
            if existing is None:
                library = current["library"]
                assert isinstance(library, list)
                if len(library) >= MAX_LIBRARY_ENTRIES:
                    raise HistoryStoreError("history_library_limit_exceeded")
                library.append(entry)
            else:
                for key in ("source_type", "name", "updated_at", "source_url", "source_url_redacted", "file_name"):
                    existing[key] = entry[key]
                if entry["source_fingerprint"]:
                    existing["source_fingerprint"] = entry["source_fingerprint"]
            return self._commit(current)

    def mark_studied(
        self,
        source_id: str,
        metadata: JsonObject,
        *,
        knowledge_patch: JsonObject | None = None,
        operation_id: str = "",
    ) -> JsonObject:
        with _HISTORY_WRITE_LOCK:
            current = self._load()
            checked_operation_id = _operation_id(operation_id)
            if checked_operation_id and _operation_applied(current, checked_operation_id):
                return _public_payload(current)
            checked_source_id = _source_id(source_id)
            safe_metadata = _paper_metadata(metadata, checked_source_id)
            existing = _find_entry(current, checked_source_id)
            if existing is None:
                raise HistoryStoreError("history_source_missing")

            generation = safe_metadata.get("artifact_generation")
            if not isinstance(generation, str) or not generation:
                raise HistoryStoreError("history_paper_agent_metadata_invalid")
            graph_before = _canonical_graph(current)
            source_fingerprint = safe_metadata.get("source_fingerprint")
            if (
                existing.get("artifact_generation") not in {"", generation}
                or existing.get("source_fingerprint") not in {"", source_fingerprint}
            ):
                raise HistoryStoreError("history_generation_transition_requires_staging")
            _apply_studied(existing, safe_metadata, refresh_timestamp=True)

            if knowledge_patch is not None:
                _apply_knowledge_patch(
                    current,
                    checked_source_id,
                    generation,
                    knowledge_patch,
                    capacity_policy=self.capacity_policy,
                )
            _drop_orphans(current)
            if _canonical_graph(current) != graph_before:
                _increment_revision(current)
            _record_operation(current, checked_operation_id)
            return self._commit(current)

    def merge_studied(self, items: list[tuple[JsonObject, JsonObject]]) -> JsonObject:
        """Merge legacy sufficient Evidence metadata without inventing knowledge."""
        with _HISTORY_WRITE_LOCK:
            current = self._load()
            before = json.dumps(current, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            library = current["library"]
            assert isinstance(library, list)
            for state, metadata in items:
                entry = _entry_from_state(state)
                source_id = _source_id(entry["source_id"])
                safe = _paper_metadata(metadata, source_id)
                existing = _find_entry(current, source_id)
                if existing is None:
                    if len(library) >= MAX_LIBRARY_ENTRIES:
                        break
                    library.append(entry)
                    existing = entry
                else:
                    for key in ("source_type", "name", "updated_at", "source_url", "source_url_redacted", "file_name"):
                        existing[key] = entry[key]
                generation_changed = (
                    existing.get("artifact_generation") not in {"", safe.get("artifact_generation")}
                    or existing.get("source_fingerprint") not in {"", safe.get("source_fingerprint")}
                )
                if generation_changed:
                    continue
                _apply_studied(existing, safe, refresh_timestamp=False)
            _drop_orphans(current)
            after = json.dumps(current, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            return self._public_or_commit(current, changed=after != before)

    def reconcile(
        self,
        patch: JsonObject,
        *,
        operation_id: str = "",
        support_evidence_allowlist: dict[tuple[str, str], set[str]] | None = None,
    ) -> JsonObject:
        """Apply one independently reviewed, provenance-bound graph reconciliation."""
        with _HISTORY_WRITE_LOCK:
            current = self._load()
            checked_operation_id = _operation_id(operation_id)
            if checked_operation_id and _operation_applied(current, checked_operation_id):
                return _public_payload(current)
            knowledge = current["knowledge"]
            assert isinstance(knowledge, dict)
            nodes_before = copy.deepcopy(knowledge["nodes"])
            edges_before = copy.deepcopy(knowledge["edges"])
            graph_before = _canonical_graph(current)
            _apply_reconciliation_patch(
                current,
                patch,
                capacity_policy=self.capacity_policy,
                support_evidence_allowlist=support_evidence_allowlist,
            )
            _drop_orphans(current)
            if _canonical_graph(current) != graph_before:
                _increment_revision(current)
            else:
                knowledge["nodes"] = nodes_before
                knowledge["edges"] = edges_before
            _record_operation(current, checked_operation_id)
            return self._commit(current)

    def archive(self, source_id: str) -> JsonObject:
        return self._set_archived(source_id, True)

    def restore(self, source_id: str) -> JsonObject:
        return self._set_archived(source_id, False)

    archive_source = archive
    restore_source = restore

    def _set_archived(self, source_id: str, archived: bool) -> JsonObject:
        with _HISTORY_WRITE_LOCK:
            current = self._load()
            target = _find_entry(current, _source_id(source_id))
            if target is None:
                raise HistoryStoreError("history_source_missing")
            if target["archived"] is not archived:
                target["archived"] = archived
                _increment_revision(current)
            return self._commit(current)

    def _load(self) -> JsonObject:
        if not self.path.exists():
            return _empty_state()
        try:
            value: JsonValue = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            raise HistoryStoreError("history_artifact_invalid") from None
        if isinstance(value, dict) and value.get("version") == 1:
            value = _migrate_legacy(value)
        elif isinstance(value, dict) and value.get("version") == 2:
            value = _migrate_graph_refs(value)
        elif isinstance(value, dict) and value.get("version") == 3:
            value = _migrate_operations(value)
        try:
            _validate_state(value, self.capacity_policy)
        except HistoryStoreError:
            raise HistoryStoreError("history_artifact_invalid") from None
        assert isinstance(value, dict)
        return value

    def _commit(self, state: JsonObject) -> JsonObject:
        try:
            current = self._load() if self.path.exists() else _empty_state()
            _validate_state(
                state,
                self.capacity_policy,
                accepted_graph_counts=_graph_counts(current),
            )
            encoded = json.dumps(
                state,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8") + b"\n"
            _atomic_write(self.path, encoded)
        except HistoryStoreError:
            raise
        except (OSError, TypeError, ValueError):
            raise HistoryStoreError("history_write_failed") from None
        return _public_payload(state)

    def _public_or_commit(self, state: JsonObject, *, changed: bool) -> JsonObject:
        return self._commit(state) if changed else _public_payload(state)


def _empty_state() -> JsonObject:
    return {
        "version": HISTORY_SCHEMA,
        "library": [],
        "knowledge": {"revision": 0, "nodes": [], "edges": []},
        "applied_operations": [],
    }


def _migrate_legacy(value: JsonObject) -> JsonObject:
    if set(value) != {"version", "library", "workspaces"} or not isinstance(value.get("library"), list):
        raise HistoryStoreError("history_artifact_invalid")
    migrated = _empty_state()
    migrated["library"] = value["library"]
    return migrated


def _migrate_graph_refs(value: JsonObject) -> JsonObject:
    migrated = json.loads(json.dumps(value, ensure_ascii=False))
    assert isinstance(migrated, dict)
    migrated["version"] = HISTORY_SCHEMA
    migrated["applied_operations"] = []
    knowledge = migrated.get("knowledge")
    if not isinstance(knowledge, dict) or not isinstance(knowledge.get("edges"), list):
        raise HistoryStoreError("history_artifact_invalid")
    for edge in knowledge["edges"]:
        if not isinstance(edge, dict) or not isinstance(edge.get("source_refs"), list):
            raise HistoryStoreError("history_artifact_invalid")
        for ref in edge["source_refs"]:
            if not isinstance(ref, dict):
                raise HistoryStoreError("history_artifact_invalid")
            ref["status"] = edge.get("status")
    return migrated


def _migrate_operations(value: JsonObject) -> JsonObject:
    if set(value) != {"version", "library", "knowledge"}:
        raise HistoryStoreError("history_artifact_invalid")
    migrated = dict(value)
    migrated["version"] = HISTORY_SCHEMA
    migrated["applied_operations"] = []
    return migrated


def _public_payload(state: JsonObject) -> JsonObject:
    library = state["library"]
    knowledge = state["knowledge"]
    assert isinstance(library, list) and isinstance(knowledge, dict)
    current_entries = {
        str(item["source_id"]): item
        for item in library
        if isinstance(item, dict) and item.get("studied") is True
    }
    registered_source_ids = {
        str(ref["source_id"])
        for item in knowledge["nodes"]
        if isinstance(item, dict)
        for ref in _active_refs(item["source_refs"], current_entries)
    }
    return {
        "library": [
            {
                **{key: value for key, value in item.items() if key != "file_name"},
                "knowledge_registered": item["source_id"] in registered_source_ids,
            }
            for item in library
        ],
        "graph": _active_graph(state),
    }


def _active_graph(state: JsonObject) -> JsonObject:
    library = state["library"]
    knowledge = state["knowledge"]
    assert isinstance(library, list) and isinstance(knowledge, dict)
    active_entries = {
        str(item["source_id"]): item
        for item in library
        if (
            isinstance(item, dict)
            and item.get("source_type") == "pdf"
            and item.get("studied") is True
            and item.get("archived") is not True
        )
    }
    source_identity_by_id = {
        source_id: (
            str(entry["source_fingerprint"])
            if isinstance(entry.get("source_fingerprint"), str) and entry["source_fingerprint"]
            else source_id
        )
        for source_id, entry in active_entries.items()
    }

    public_nodes: list[JsonObject] = []
    visible_ids: set[str] = set()
    node_id_map: dict[str, str] = {}
    nodes_by_signature: dict[tuple[object, ...], JsonObject] = {}
    for raw in knowledge["nodes"]:
        assert isinstance(raw, dict)
        refs = _active_refs(raw["source_refs"], active_entries)
        if not refs:
            continue
        node = {
            "id": raw["id"],
            "label": raw["label"],
            "kind": raw["kind"],
            "summary": raw["summary"],
            "aliases": raw["aliases"],
            "source_refs": refs,
            "support_count": history_support_count(refs, source_identity_by_id),
            "updated_at": raw["updated_at"],
        }
        signature = _canonical_node_signature(node, source_identity_by_id)
        existing = nodes_by_signature.get(signature)
        if existing is not None:
            for ref in refs:
                existing["source_refs"] = _merge_source_ref(existing["source_refs"], ref)
            existing["aliases"] = _merged_aliases(existing["aliases"], [*node["aliases"], str(node["label"])])
            existing["support_count"] = history_support_count(existing["source_refs"], source_identity_by_id)
            existing["updated_at"] = max(str(existing["updated_at"]), str(node["updated_at"]))
            node_id_map[str(raw["id"])] = str(existing["id"])
            continue
        public_nodes.append(node)
        visible_ids.add(str(raw["id"]))
        node_id_map[str(raw["id"])] = str(raw["id"])
        nodes_by_signature[signature] = node

    edges_by_signature: dict[tuple[str, str, str], JsonObject] = {}
    for raw in knowledge["edges"]:
        assert isinstance(raw, dict)
        refs = _active_refs(raw["source_refs"], active_entries)
        source = node_id_map.get(str(raw["source"]))
        target = node_id_map.get(str(raw["target"]))
        if not refs or source not in visible_ids or target not in visible_ids or source == target:
            continue
        signature = (source, target, str(raw["relation"]))
        edge = edges_by_signature.get(signature)
        if edge is None:
            edge = {
                "id": _edge_id(source, target, str(raw["relation"])),
                "source": source,
                "target": target,
                "relation": raw["relation"],
                "source_refs": [],
            }
            edges_by_signature[signature] = edge
        for ref in refs:
            edge["source_refs"] = _merge_source_ref(edge["source_refs"], ref)

    public_edges = []
    for edge in edges_by_signature.values():
        refs = edge["source_refs"]
        public_edges.append({
            **edge,
            "status": "contested" if any(ref.get("status") == "contested" for ref in refs) else "supported",
            "source_refs": [{key: value for key, value in ref.items() if key != "status"} for ref in refs],
            "support_count": history_support_count(refs, source_identity_by_id),
        })

    public_nodes.sort(key=lambda item: (str(item["label"]).casefold(), str(item["id"])))
    public_edges.sort(key=lambda item: (str(item["relation"]), str(item["source"]), str(item["target"])))
    return {
        "revision": knowledge["revision"],
        "node_count": len(public_nodes),
        "edge_count": len(public_edges),
        "main_node_id": history_main_node_id(public_nodes, public_edges),
        "nodes": public_nodes,
        "edges": public_edges,
        "truncated": False,
    }


def _canonical_node_signature(node: JsonObject, source_identity_by_id: dict[str, str]) -> tuple[object, ...]:
    refs = node["source_refs"]
    assert isinstance(refs, list)
    support = tuple(sorted({
        (
            source_identity_by_id.get(str(ref["source_id"]), str(ref["source_id"])),
            tuple(sorted(ref["evidence_ids"])),
        )
        for ref in refs
        if isinstance(ref, dict)
    }))
    return str(node["kind"]), str(node["label"]).casefold(), support


def history_node_priorities(nodes: list[JsonObject], edges: list[JsonObject]) -> list[JsonObject]:
    """Rank every node by the existing supported, undirected PageRank contract."""
    node_by_id = {
        str(node.get("id")): node
        for node in nodes
        if isinstance(node.get("id"), str) and node.get("id")
    }
    if not node_by_id:
        return []
    adjacency = {node_id: set() for node_id in node_by_id}
    for edge in edges:
        source = edge.get("source")
        target = edge.get("target")
        if (
            edge.get("status") != "supported"
            or not isinstance(source, str)
            or not isinstance(target, str)
            or source == target
            or source not in adjacency
            or target not in adjacency
        ):
            continue
        adjacency[source].add(target)
        adjacency[target].add(source)

    count = len(node_by_id)
    ranks = {node_id: 1.0 / count for node_id in node_by_id}
    base = (1.0 - _MAIN_NODE_DAMPING) / count
    for _ in range(_MAIN_NODE_ITERATIONS):
        dangling = sum(ranks[node_id] for node_id, neighbors in adjacency.items() if not neighbors)
        next_ranks = {
            node_id: base + (_MAIN_NODE_DAMPING * dangling / count)
            for node_id in node_by_id
        }
        for node_id, neighbors in adjacency.items():
            if not neighbors:
                continue
            share = _MAIN_NODE_DAMPING * ranks[node_id] / len(neighbors)
            for neighbor_id in neighbors:
                next_ranks[neighbor_id] += share
        ranks = next_ranks

    def source_count(node_id: str) -> int:
        support_count = node_by_id[node_id].get("support_count")
        if isinstance(support_count, int) and not isinstance(support_count, bool) and support_count >= 0:
            return support_count
        refs = node_by_id[node_id].get("source_refs")
        if not isinstance(refs, list):
            return 0
        return len({
            str(ref.get("source_id"))
            for ref in refs
            if isinstance(ref, dict) and ref.get("source_id")
        })

    ordered = sorted(
        node_by_id,
        key=lambda node_id: (
            -round(ranks[node_id], 14),
            -source_count(node_id),
            -len(adjacency[node_id]),
            node_id,
        ),
    )
    return [{"id": node_id, "score": ranks[node_id], "degree": len(adjacency[node_id]),
             "support_count": source_count(node_id)} for node_id in ordered]


def history_main_node_id(nodes: list[JsonObject], edges: list[JsonObject]) -> str:
    """Return the structural center of the supported semantic graph."""
    priorities = history_node_priorities(nodes, edges)
    return str(priorities[0]["id"]) if priorities else ""


def _active_refs(value: JsonValue, entries: dict[str, JsonObject]) -> list[JsonObject]:
    assert isinstance(value, list)
    refs: list[JsonObject] = []
    for raw in value:
        assert isinstance(raw, dict)
        source_id = str(raw["source_id"])
        entry = entries.get(source_id)
        if entry is not None and raw["generation"] == entry.get("artifact_generation"):
            refs.append(
                {
                    "source_id": source_id,
                    "generation": raw["generation"],
                    "evidence_ids": list(raw["evidence_ids"]),
                    **({"status": raw["status"]} if raw.get("status") in EDGE_STATUSES else {}),
                }
            )
    return refs


def _now() -> str:
    return datetime.now(tz=UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def _node_id(source_id: str, kind: str, patch_scope: str, patch_key: str) -> str:
    return "kg-" + _digest(f"{source_id}\0{kind}\0{patch_scope}\0{patch_key}")


def _edge_id(source: str, target: str, relation: str) -> str:
    return "ke-" + _digest(f"{source}\0{target}\0{relation}")


def _source_id(value: JsonValue) -> str:
    if not isinstance(value, str):
        raise HistoryStoreError("history_source_id_invalid")
    try:
        validate_source_id(value)
    except (TypeError, ValueError):
        raise HistoryStoreError("history_source_id_invalid") from None
    return value


def _clean_text(value: JsonValue, maximum: int, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise HistoryStoreError("history_metadata_invalid")
    normalized = " ".join(value.split()).strip()
    if len(normalized) > maximum or (not normalized and not allow_empty):
        raise HistoryStoreError("history_metadata_invalid")
    if _PRIVATE_TEXT_RE.search(normalized):
        raise HistoryStoreError("history_private_content_forbidden")
    return normalized


def _name(value: JsonValue, *, allow_empty: bool = False) -> str:
    return _clean_text(value, MAX_METADATA_TEXT, allow_empty=allow_empty)


def _knowledge_text(value: JsonValue, maximum: int, *, allow_empty: bool = False) -> str:
    return _clean_text(value, maximum, allow_empty=allow_empty)


def _reject_private_keys(value: JsonObject, *, source_state: bool = False) -> None:
    for raw_key, item in value.items():
        normalized = re.sub(r"(?<!^)(?=[A-Z])", "_", raw_key.replace("-", "_")).lower()
        parts = frozenset(normalized.split("_"))
        if source_state and normalized == "file_name":
            if item not in (None, "") and (
                not isinstance(item, str) or Path(item).is_absolute() or ".." in Path(item).parts or "\\" in item
            ):
                raise HistoryStoreError("history_private_content_forbidden")
            continue
        if normalized in _PAPER_KEYS or normalized in {"source_id", "source_name", "source_type", "paper_agent", "understanding", "ok"}:
            if isinstance(item, str) and _PRIVATE_TEXT_RE.search(item):
                raise HistoryStoreError("history_private_content_forbidden")
            continue
        if normalized.endswith("_path") or normalized in _PRIVATE_KEY_PARTS or parts.intersection(_PRIVATE_KEY_PARTS):
            raise HistoryStoreError("history_private_content_forbidden")
        if isinstance(item, str) and _PRIVATE_TEXT_RE.search(item):
            raise HistoryStoreError("history_private_content_forbidden")


def _safe_source_url(value: JsonValue) -> tuple[str | None, bool]:
    if value is None:
        return None, False
    if not isinstance(value, str):
        raise HistoryStoreError("history_metadata_invalid")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        raise HistoryStoreError("history_private_content_forbidden") from None
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        raise HistoryStoreError("history_private_content_forbidden")
    host = parsed.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    if port is not None and port != (80 if parsed.scheme == "http" else 443):
        host = f"{host}:{port}"
    safe = f"{parsed.scheme}://{host}{parsed.path or '/'}"
    if len(safe) > MAX_METADATA_TEXT or _PRIVATE_TEXT_RE.search(safe):
        raise HistoryStoreError("history_private_content_forbidden")
    return safe, bool(parsed.query)


def _safe_file_name(value: JsonValue) -> str | None:
    if value in (None, ""):
        return None
    if (
        not isinstance(value, str)
        or Path(value).is_absolute()
        or re.match(r"^[A-Za-z]:[\\/]", value) is not None
        or ".." in Path(value).parts
        or "\\" in value
        or any(char in value for char in ("\x00", "?", "#"))
        or len(value) > MAX_METADATA_TEXT
    ):
        raise HistoryStoreError("history_private_content_forbidden")
    return value


def _entry_from_state(state: JsonObject) -> JsonObject:
    if not isinstance(state, dict):
        raise HistoryStoreError("history_metadata_invalid")
    _reject_private_keys(state, source_state=True)
    source_url, query_redacted = _safe_source_url(state.get("source_url"))
    _safe_source_url(state.get("preview_url"))
    file_name = _safe_file_name(state.get("file_name"))
    source_id = _source_id(state.get("source_id"))
    source_type = state.get("source_type")
    if source_type != "pdf":
        raise HistoryStoreError("history_source_type_invalid")
    source_fingerprint = state.get("source_fingerprint", "")
    if not isinstance(source_fingerprint, str) or (
        source_fingerprint and re.fullmatch(r"[0-9a-f]{64}", source_fingerprint) is None
    ):
        raise HistoryStoreError("history_metadata_invalid")
    return {
        "source_id": source_id,
        "source_type": source_type,
        "name": _name(state.get("name") or source_id),
        "updated_at": _name(state.get("updated_at") or _now()),
        "source_url": source_url,
        "source_url_redacted": bool(state.get("source_url_redacted")) or query_redacted,
        "file_name": file_name,
        "archived": False,
        "studied": False,
        "studied_at": None,
        "source_fingerprint": source_fingerprint,
        "artifact_generation": "",
        "paper_agent": {},
    }


def _paper_metadata(metadata: JsonObject, source_id: str) -> JsonObject:
    if not isinstance(metadata, dict):
        raise HistoryStoreError("history_paper_agent_metadata_invalid")
    _reject_private_keys(metadata)
    raw: JsonValue = metadata.get("paper_agent", metadata)
    if not isinstance(raw, dict):
        raise HistoryStoreError("history_paper_agent_metadata_invalid")
    _reject_private_keys(raw)
    safe: JsonObject = {}
    for key, value in raw.items():
        if key in {"source_id", "source_name", "source_type"}:
            if key == "source_id" and value != source_id:
                raise HistoryStoreError("history_source_id_mismatch")
            continue
        if key == "understanding":
            if not isinstance(value, dict):
                raise HistoryStoreError("history_paper_agent_metadata_invalid")
            title = value.get("title")
            if title is not None:
                safe["title"] = _name(title)
            continue
        if key not in _PAPER_KEYS:
            raise HistoryStoreError("history_paper_agent_metadata_invalid")
        if key in {"page_count", "chunk_count"}:
            if not isinstance(value, int) or isinstance(value, bool) or value < 0 or value > 100_000:
                raise HistoryStoreError("history_paper_agent_metadata_invalid")
            safe[key] = value
        else:
            safe[key] = _name(value)
    return safe


def _apply_studied(entry: JsonObject, metadata: JsonObject, *, refresh_timestamp: bool) -> None:
    was_studied = entry.get("studied") is True
    entry["studied"] = True
    if refresh_timestamp or not was_studied:
        entry["studied_at"] = _now()
    entry["paper_agent"] = metadata
    fingerprint = metadata.get("source_fingerprint") or metadata.get("text_fingerprint")
    if isinstance(fingerprint, str):
        entry["source_fingerprint"] = fingerprint
    generation = metadata.get("artifact_generation")
    if isinstance(generation, str):
        entry["artifact_generation"] = generation


def _apply_knowledge_patch(
    state: JsonObject,
    source_id: str,
    generation: str,
    patch: JsonObject,
    *,
    capacity_policy: HistoryCapacityPolicy | None = None,
    node_bindings: dict[str, str] | None = None,
) -> None:
    policy = require_history_capacity_policy(capacity_policy)
    if not isinstance(patch, dict) or set(patch) != {
        "version",
        "source_id",
        "artifact_generation",
        "nodes",
        "edges",
    }:
        raise HistoryStoreError("history_knowledge_patch_invalid")
    if patch.get("version") != 1 or patch.get("source_id") != source_id or patch.get("artifact_generation") != generation:
        raise HistoryStoreError("history_knowledge_patch_mismatch")
    raw_nodes = patch.get("nodes")
    raw_edges = patch.get("edges")
    if (
        not isinstance(raw_nodes, list)
        or not 1 <= len(raw_nodes) <= MAX_PATCH_NODES
        or not isinstance(raw_edges, list)
        or len(raw_edges) > MAX_PATCH_EDGES
    ):
        raise HistoryStoreError("history_knowledge_patch_invalid")

    knowledge = state["knowledge"]
    assert isinstance(knowledge, dict)
    nodes = knowledge["nodes"]
    edges = knowledge["edges"]
    assert isinstance(nodes, list) and isinstance(edges, list)
    patch_scope = _digest(json.dumps(
        patch,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ))
    nodes_by_id = {str(item["id"]): item for item in nodes if isinstance(item, dict)}
    key_to_id: dict[str, str] = {}
    original_ids: dict[str, str] = {}
    bindings = node_bindings or {}
    timestamp = _now()

    for raw in raw_nodes:
        if not isinstance(raw, dict) or set(raw) not in (
            {"key", "label", "kind", "summary", "aliases", "evidence_ids"},
            {"key", "node_id", "label", "kind", "summary", "aliases", "evidence_ids"},
        ):
            raise HistoryStoreError("history_knowledge_patch_invalid")
        key = raw.get("key")
        kind = raw.get("kind")
        if not isinstance(key, str) or _PATCH_KEY_RE.fullmatch(key) is None or key in key_to_id or kind not in NODE_KINDS:
            raise HistoryStoreError("history_knowledge_patch_invalid")
        label = _knowledge_text(raw.get("label"), MAX_NODE_LABEL)
        summary = _knowledge_text(raw.get("summary"), MAX_NODE_SUMMARY)
        aliases = _knowledge_aliases(raw.get("aliases"), label)
        evidence_ids = _evidence_ids(raw.get("evidence_ids"))
        existing_id = raw.get("node_id")
        original_id = existing_id
        if isinstance(existing_id, str):
            existing_id = bindings.get(existing_id, existing_id)
        if existing_id is not None:
            if not isinstance(existing_id, str) or _NODE_ID_RE.fullmatch(existing_id) is None or existing_id not in nodes_by_id:
                raise HistoryStoreError("history_knowledge_node_unknown")
            node_id = existing_id
        else:
            original_id = _node_id(source_id, str(kind), patch_scope, key)
            node_id = bindings.get(original_id) or _overlapping_source_node_id(
                nodes,
                source_id,
                generation,
                str(kind),
                label,
                evidence_ids,
            ) or original_id
            if original_id in bindings and node_id not in nodes_by_id:
                raise HistoryStoreError("history_knowledge_node_unknown")
        original_ids[key] = str(original_id)
        key_to_id[key] = node_id
        source_ref = {"source_id": source_id, "generation": generation, "evidence_ids": evidence_ids}
        node = nodes_by_id.get(node_id)
        if node is None:
            if not history_capacity_permits(
                policy,
                len(nodes) + 1,
                len(edges),
                accepted_nodes=len(nodes),
                accepted_edges=len(edges),
            ):
                raise HistoryStoreError("history_graph_node_limit_exceeded")
            node = {
                "id": node_id,
                "label": label,
                "kind": kind,
                "summary": summary,
                "aliases": aliases,
                "source_refs": [source_ref],
                "created_at": timestamp,
                "updated_at": timestamp,
            }
            nodes.append(node)
            nodes_by_id[node_id] = node
        else:
            if node["kind"] != kind:
                raise HistoryStoreError("history_knowledge_node_conflict")
            merged_refs, admissible = _merge_existing_knowledge_ref(node["source_refs"], source_ref)
            if admissible:
                merged_aliases = _merged_aliases(
                    node["aliases"],
                    [*aliases, label] if label != node["label"] else aliases,
                )
                # Relation work is bound to the node's last actual change.
                if merged_refs != node["source_refs"] or merged_aliases != node["aliases"]:
                    node["aliases"] = merged_aliases
                    node["source_refs"] = merged_refs
                    node["updated_at"] = timestamp

    edges_by_id = {str(item["id"]): item for item in edges if isinstance(item, dict)}
    endpoint_ids = {**bindings, **key_to_id}
    for raw in raw_edges:
        if not isinstance(raw, dict) or set(raw) != {
            "source",
            "target",
            "relation",
            "status",
            "evidence_ids",
        }:
            raise HistoryStoreError("history_knowledge_patch_invalid")
        source = _resolve_endpoint(raw.get("source"), endpoint_ids, nodes_by_id)
        target = _resolve_endpoint(raw.get("target"), endpoint_ids, nodes_by_id)
        relation = raw.get("relation")
        status = raw.get("status")
        if relation not in EDGE_RELATIONS or status not in EDGE_STATUSES:
            raise HistoryStoreError("history_knowledge_patch_invalid")
        evidence_ids = _evidence_ids(raw.get("evidence_ids"))
        if source == target:
            prior_source = original_ids.get(str(raw.get("source")), str(raw.get("source")))
            prior_target = original_ids.get(str(raw.get("target")), str(raw.get("target")))
            if prior_source != prior_target and (prior_source in bindings or prior_target in bindings):
                continue
            raise HistoryStoreError("history_knowledge_patch_invalid")
        edge_id = _edge_id(source, target, str(relation))
        source_ref = {
            "source_id": source_id,
            "generation": generation,
            "evidence_ids": evidence_ids,
            "status": status,
        }
        edge = edges_by_id.get(edge_id)
        if edge is None:
            if not history_capacity_permits(
                policy,
                len(nodes),
                len(edges) + 1,
                accepted_nodes=len(nodes),
                accepted_edges=len(edges),
            ):
                raise HistoryStoreError("history_graph_edge_limit_exceeded")
            edge = {
                "id": edge_id,
                "source": source,
                "target": target,
                "relation": relation,
                "status": status,
                "source_refs": [source_ref],
                "created_at": timestamp,
                "updated_at": timestamp,
            }
            edges.append(edge)
            edges_by_id[edge_id] = edge
        else:
            merged_refs, admissible = _merge_existing_knowledge_ref(edge["source_refs"], source_ref)
            if admissible:
                merged_status = _edge_status(merged_refs)
                if merged_refs != edge["source_refs"] or merged_status != edge["status"]:
                    edge["source_refs"] = merged_refs
                    edge["status"] = merged_status
                    edge["updated_at"] = timestamp


def _apply_reconciliation_patch(
    state: JsonObject,
    patch: JsonObject,
    *,
    capacity_policy: HistoryCapacityPolicy | None = None,
    support_evidence_allowlist: dict[tuple[str, str], set[str]] | None = None,
) -> dict[str, str]:
    policy = require_history_capacity_policy(capacity_policy)
    if not isinstance(patch, dict) or set(patch) != {
        "version",
        "graph_revision",
        "trigger_source_id",
        "trigger_generation",
        "merges",
        "edges",
    }:
        raise HistoryStoreError("history_reconciliation_patch_invalid")
    knowledge = state["knowledge"]
    library = state["library"]
    assert isinstance(knowledge, dict) and isinstance(library, list)
    graph_revision = patch.get("graph_revision")
    trigger_source_id = _source_id(patch.get("trigger_source_id"))
    trigger_generation = patch.get("trigger_generation")
    raw_merges = patch.get("merges")
    raw_edges = patch.get("edges")
    if (
        isinstance(graph_revision, int)
        and not isinstance(graph_revision, bool)
        and graph_revision != knowledge.get("revision")
    ):
        raise HistoryStoreError("history_reconciliation_revision_stale")
    if (
        patch.get("version") != 1
        or not isinstance(graph_revision, int)
        or isinstance(graph_revision, bool)
        or not isinstance(trigger_generation, str)
        or not trigger_generation
        or not isinstance(raw_merges, list)
        or len(raw_merges) > MAX_RECONCILIATION_MERGES
        or not isinstance(raw_edges, list)
        or len(raw_edges) > MAX_PATCH_EDGES
    ):
        raise HistoryStoreError("history_reconciliation_patch_invalid")
    entries = {
        str(item["source_id"]): item
        for item in library
        if isinstance(item, dict)
        and item.get("studied") is True
        and item.get("archived") is not True
    }
    trigger = entries.get(trigger_source_id)
    if trigger is None or trigger.get("artifact_generation") != trigger_generation:
        raise HistoryStoreError("history_reconciliation_generation_stale")

    nodes = knowledge["nodes"]
    edges = knowledge["edges"]
    assert isinstance(nodes, list) and isinstance(edges, list)
    accepted_nodes, accepted_edges = len(nodes), len(edges)
    nodes_by_id = {str(item["id"]): item for item in nodes if isinstance(item, dict)}
    checked_merges: list[tuple[str, str, list[JsonObject]]] = []
    checked_edges: list[tuple[str, str, str, str, list[JsonObject]]] = []
    seen_merges: set[tuple[str, str]] = set()
    seen_edges: set[tuple[str, str, str]] = set()

    for raw in raw_merges:
        if not isinstance(raw, dict) or set(raw) != {"left", "right", "support_refs"}:
            raise HistoryStoreError("history_reconciliation_patch_invalid")
        left = raw.get("left")
        right = raw.get("right")
        if (
            not isinstance(left, str)
            or not isinstance(right, str)
            or left not in nodes_by_id
            or right not in nodes_by_id
            or left == right
            or nodes_by_id[left]["kind"] != nodes_by_id[right]["kind"]
        ):
            raise HistoryStoreError("history_reconciliation_node_invalid")
        pair = tuple(sorted((left, right)))
        if pair in seen_merges:
            raise HistoryStoreError("history_reconciliation_patch_invalid")
        refs = _checked_reconciliation_refs(
            raw.get("support_refs"),
            [nodes_by_id[left], nodes_by_id[right]],
            entries,
            support_evidence_allowlist,
        )
        _require_trigger_ref(refs, trigger_source_id, trigger_generation)
        checked_merges.append((pair[0], pair[1], refs))
        seen_merges.add(pair)

    for raw in raw_edges:
        if not isinstance(raw, dict) or set(raw) != {
            "source",
            "target",
            "relation",
            "status",
            "support_refs",
        }:
            raise HistoryStoreError("history_reconciliation_patch_invalid")
        source = raw.get("source")
        target = raw.get("target")
        relation = raw.get("relation")
        status = raw.get("status")
        if (
            not isinstance(source, str)
            or not isinstance(target, str)
            or source not in nodes_by_id
            or target not in nodes_by_id
            or source == target
            or relation not in EDGE_RELATIONS
            or status not in EDGE_STATUSES
        ):
            raise HistoryStoreError("history_reconciliation_edge_invalid")
        signature = (source, target, str(relation))
        if signature in seen_edges:
            raise HistoryStoreError("history_reconciliation_patch_invalid")
        refs = _checked_reconciliation_refs(
            raw.get("support_refs"),
            [nodes_by_id[source], nodes_by_id[target]],
            entries,
            support_evidence_allowlist,
        )
        _require_trigger_ref(refs, trigger_source_id, trigger_generation)
        checked_edges.append((source, target, str(relation), str(status), refs))
        seen_edges.add(signature)

    parent = {node_id: node_id for node_id in nodes_by_id}

    def find(node_id: str) -> str:
        while parent[node_id] != node_id:
            parent[node_id] = parent[parent[node_id]]
            node_id = parent[node_id]
        return node_id

    for left, right, _refs in checked_merges:
        left_root = find(left)
        right_root = find(right)
        if left_root != right_root:
            keep, remove = sorted((left_root, right_root))
            parent[remove] = keep
    canonical = {node_id: find(node_id) for node_id in nodes_by_id}
    for source, target, _relation, _status, _refs in checked_edges:
        if canonical[source] == canonical[target]:
            raise HistoryStoreError("history_reconciliation_edge_invalid")

    timestamp = _now()
    members_by_root: dict[str, list[JsonObject]] = {}
    for node_id, node in nodes_by_id.items():
        members_by_root.setdefault(canonical[node_id], []).append(node)
    reconciled_nodes: list[JsonObject] = []
    for root in sorted(members_by_root):
        members = members_by_root[root]
        target = nodes_by_id[root]
        if len(members) > 1:
            aliases = list(target["aliases"])
            refs: list[JsonObject] = []
            for member in sorted(members, key=lambda item: str(item["id"])):
                additions = [
                    value for value in [str(member["label"]), *[str(item) for item in member["aliases"]]]
                    if value.casefold() != str(target["label"]).casefold()
                ]
                aliases = _merged_aliases(aliases, additions)
                refs = _union_source_refs(refs, member["source_refs"], edge=False)
            target = {
                **target,
                "aliases": aliases,
                "source_refs": refs,
                "updated_at": timestamp,
            }
        reconciled_nodes.append(target)

    reconciled_edges: dict[tuple[str, str, str], JsonObject] = {}
    for edge in edges:
        assert isinstance(edge, dict)
        source = canonical[str(edge["source"])]
        target = canonical[str(edge["target"])]
        if source == target:
            continue
        signature = (source, target, str(edge["relation"]))
        existing = reconciled_edges.get(signature)
        refs = edge["source_refs"]
        if existing is None:
            reconciled_edges[signature] = {
                **edge,
                "id": _edge_id(*signature),
                "source": source,
                "target": target,
                "source_refs": list(refs),
            }
        else:
            existing["source_refs"] = _union_source_refs(existing["source_refs"], refs, edge=True)
            existing["status"] = _edge_status(existing["source_refs"])
            existing["updated_at"] = timestamp

    for source, target, relation, status, refs in checked_edges:
        source = canonical[source]
        target = canonical[target]
        signature = (source, target, relation)
        source_refs = [{**ref, "status": status} for ref in refs]
        existing = reconciled_edges.get(signature)
        if existing is None:
            reconciled_edges[signature] = {
                "id": _edge_id(*signature),
                "source": source,
                "target": target,
                "relation": relation,
                "status": status,
                "source_refs": source_refs,
                "created_at": timestamp,
                "updated_at": timestamp,
            }
        else:
            existing["source_refs"] = _union_source_refs(existing["source_refs"], source_refs, edge=True)
            existing["status"] = _edge_status(existing["source_refs"])
            existing["updated_at"] = timestamp

    if not history_capacity_permits(
        policy,
        len(reconciled_nodes),
        len(reconciled_edges),
        accepted_nodes=accepted_nodes,
        accepted_edges=accepted_edges,
    ):
        raise HistoryStoreError("history_graph_limit_exceeded")
    nodes[:] = reconciled_nodes
    edges[:] = sorted(reconciled_edges.values(), key=lambda item: str(item["id"]))
    return {node_id: target for node_id, target in canonical.items() if node_id != target}


def _checked_reconciliation_refs(
    value: JsonValue,
    endpoints: list[JsonObject],
    entries: dict[str, JsonObject],
    support_evidence_allowlist: dict[tuple[str, str], set[str]] | None = None,
) -> list[JsonObject]:
    if not isinstance(value, list) or not 2 <= len(value) <= MAX_RECONCILIATION_REFS:
        raise HistoryStoreError("history_reconciliation_provenance_invalid")
    available_by_endpoint: list[dict[tuple[str, str], set[str]]] = []
    for endpoint in endpoints:
        endpoint_refs: dict[tuple[str, str], set[str]] = {}
        for ref in _active_refs(endpoint["source_refs"], entries):
            endpoint_refs[(str(ref["source_id"]), str(ref["generation"]))] = set(ref["evidence_ids"])
        available_by_endpoint.append(endpoint_refs)
    checked: list[JsonObject] = []
    seen_sources: set[str] = set()
    endpoint_coverage = [False] * len(endpoints)
    for raw in value:
        if not isinstance(raw, dict) or set(raw) != _REF_KEYS:
            raise HistoryStoreError("history_reconciliation_provenance_invalid")
        source_id = _source_id(raw.get("source_id"))
        generation = _name(raw.get("generation"))
        evidence_ids = _evidence_ids(raw.get("evidence_ids"))
        entry = entries.get(source_id)
        if source_id in seen_sources or entry is None or entry.get("artifact_generation") != generation:
            raise HistoryStoreError("history_reconciliation_provenance_invalid")
        selected_ids = set(evidence_ids)
        supplemental_ids = (
            support_evidence_allowlist.get((source_id, generation), set())
            if support_evidence_allowlist is not None else set()
        )
        matched = False
        for index, endpoint_refs in enumerate(available_by_endpoint):
            available = endpoint_refs.get((source_id, generation), set())
            if selected_ids.intersection(available) and selected_ids.issubset(available | supplemental_ids):
                endpoint_coverage[index] = True
                matched = True
        if not matched:
            raise HistoryStoreError("history_reconciliation_provenance_invalid")
        checked.append({"source_id": source_id, "generation": generation, "evidence_ids": evidence_ids})
        seen_sources.add(source_id)
    identities = {
        str(entries[source_id].get("source_fingerprint") or source_id)
        for source_id in seen_sources
    }
    if not all(endpoint_coverage) or len(identities) < 2:
        raise HistoryStoreError("history_reconciliation_provenance_invalid")
    return sorted(checked, key=lambda item: str(item["source_id"]))


def _require_trigger_ref(refs: list[JsonObject], source_id: str, generation: str) -> None:
    if not any(ref["source_id"] == source_id and ref["generation"] == generation for ref in refs):
        raise HistoryStoreError("history_reconciliation_provenance_invalid")


def _union_source_refs(current: JsonValue, additions: JsonValue, *, edge: bool) -> list[JsonObject]:
    if not isinstance(current, list) or not isinstance(additions, list):
        raise HistoryStoreError("history_artifact_invalid")
    grouped: dict[str, JsonObject] = {}
    for raw in [*current, *additions]:
        if not isinstance(raw, dict):
            raise HistoryStoreError("history_artifact_invalid")
        source_id = str(raw.get("source_id") or "")
        generation = str(raw.get("generation") or "")
        evidence_ids = raw.get("evidence_ids")
        if not source_id or not generation or not isinstance(evidence_ids, list):
            raise HistoryStoreError("history_artifact_invalid")
        existing = grouped.get(source_id)
        if existing is not None and existing["generation"] != generation:
            raise HistoryStoreError("history_reconciliation_generation_stale")
        merged_ids = list(existing["evidence_ids"]) if existing is not None else []
        for evidence_id in evidence_ids:
            if evidence_id not in merged_ids:
                merged_ids.append(evidence_id)
        if len(merged_ids) > MAX_EVIDENCE_IDS:
            raise HistoryStoreError("history_reconciliation_evidence_limit")
        grouped[source_id] = {
            "source_id": source_id,
            "generation": generation,
            "evidence_ids": merged_ids,
            **({
                "status": "contested"
                if raw.get("status") == "contested" or existing is not None and existing.get("status") == "contested"
                else "supported",
            } if edge else {}),
        }
    return [grouped[source_id] for source_id in sorted(grouped)]


def _edge_status(refs: JsonValue) -> str:
    if not isinstance(refs, list):
        raise HistoryStoreError("history_artifact_invalid")
    return "contested" if any(isinstance(ref, dict) and ref.get("status") == "contested" for ref in refs) else "supported"


def _knowledge_aliases(value: JsonValue, label: str) -> list[str]:
    if not isinstance(value, list) or len(value) > MAX_NODE_ALIASES:
        raise HistoryStoreError("history_knowledge_patch_invalid")
    aliases: list[str] = []
    for raw in value:
        alias = _knowledge_text(raw, MAX_NODE_LABEL)
        if alias.casefold() != label.casefold() and alias.casefold() not in {item.casefold() for item in aliases}:
            aliases.append(alias)
    return aliases


def _merged_aliases(current: JsonValue, additions: list[str]) -> list[str]:
    if not isinstance(current, list):
        raise HistoryStoreError("history_artifact_invalid")
    merged = list(current)
    seen = {str(item).casefold() for item in merged}
    for alias in additions:
        if alias.casefold() not in seen and len(merged) < MAX_NODE_ALIASES:
            merged.append(alias)
            seen.add(alias.casefold())
    return merged


def _evidence_ids(value: JsonValue) -> list[str]:
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_EVIDENCE_IDS:
        raise HistoryStoreError("history_knowledge_patch_invalid")
    result: list[str] = []
    for raw in value:
        if not isinstance(raw, str) or _EVIDENCE_ID_RE.fullmatch(raw) is None or raw in result:
            raise HistoryStoreError("history_knowledge_patch_invalid")
        result.append(raw)
    return result


def _resolve_endpoint(value: JsonValue, keys: dict[str, str], nodes: dict[str, JsonObject]) -> str:
    if not isinstance(value, str):
        raise HistoryStoreError("history_knowledge_patch_invalid")
    resolved = keys.get(value, value)
    if _NODE_ID_RE.fullmatch(resolved) is None or resolved not in nodes:
        raise HistoryStoreError("history_knowledge_node_unknown")
    return resolved


def _overlapping_source_node_id(
    nodes: list[JsonObject],
    source_id: str,
    generation: str,
    kind: str,
    label: str,
    evidence_ids: list[str],
) -> str:
    requested = set(evidence_ids)
    matches: set[str] = set()
    for node in nodes:
        if node.get("kind") != kind or str(node.get("label") or "").casefold() != label.casefold():
            continue
        for ref in node.get("source_refs", []):
            if (
                isinstance(ref, dict)
                and ref.get("source_id") == source_id
                and ref.get("generation") == generation
                and requested.intersection(ref.get("evidence_ids", []))
            ):
                matches.add(str(node["id"]))
                break
    return min(matches) if matches else ""


def _merge_source_ref(value: JsonValue, source_ref: JsonObject) -> list[JsonObject]:
    if not isinstance(value, list):
        raise HistoryStoreError("history_artifact_invalid")
    existing = next(
        (
            item
            for item in value
            if isinstance(item, dict) and item.get("source_id") == source_ref["source_id"]
        ),
        None,
    )
    if existing is not None and existing.get("generation") == source_ref.get("generation"):
        source_ref = _union_source_refs(
            [existing],
            [source_ref],
            edge="status" in source_ref,
        )[0]
    merged = [
        item
        for item in value
        if isinstance(item, dict) and item.get("source_id") != source_ref["source_id"]
    ]
    merged.append(source_ref)
    merged.sort(key=lambda item: str(item["source_id"]))
    return merged


def _merge_existing_knowledge_ref(
    value: JsonValue,
    source_ref: JsonObject,
) -> tuple[list[JsonObject], bool]:
    try:
        return _merge_source_ref(value, source_ref), True
    except HistoryStoreError as error:
        if error.code != "history_reconciliation_evidence_limit" or not isinstance(value, list):
            raise
        existing = next(
            (
                item
                for item in value
                if isinstance(item, dict)
                and item.get("source_id") == source_ref.get("source_id")
                and item.get("generation") == source_ref.get("generation")
            ),
            None,
        )
        if existing is None:
            raise
        # Existing nodes and edges already have reviewed exact support. A later
        # interaction is not an exhaustive citation ledger for that same fact.
        if source_ref.get("status") == "contested" and existing.get("status") != "contested":
            raise
        return list(value), False


def _remove_source_refs(state: JsonObject, source_id: str) -> None:
    knowledge = state["knowledge"]
    assert isinstance(knowledge, dict)
    for collection in (knowledge["nodes"], knowledge["edges"]):
        assert isinstance(collection, list)
        for item in collection:
            assert isinstance(item, dict) and isinstance(item.get("source_refs"), list)
            item["source_refs"] = [
                ref for ref in item["source_refs"]
                if isinstance(ref, dict) and ref.get("source_id") != source_id
            ]
    edges = knowledge["edges"]
    assert isinstance(edges, list)
    for edge in edges:
        assert isinstance(edge, dict) and isinstance(edge.get("source_refs"), list)
        if edge["source_refs"]:
            edge["status"] = (
                "contested"
                if any(ref.get("status") == "contested" for ref in edge["source_refs"])
                else "supported"
            )


def _drop_orphans(state: JsonObject) -> None:
    knowledge = state["knowledge"]
    assert isinstance(knowledge, dict)
    nodes = knowledge["nodes"]
    edges = knowledge["edges"]
    assert isinstance(nodes, list) and isinstance(edges, list)
    nodes[:] = [item for item in nodes if isinstance(item, dict) and item.get("source_refs")]
    node_ids = {str(item["id"]) for item in nodes if isinstance(item, dict)}
    edges[:] = [
        item for item in edges
        if isinstance(item, dict)
        and item.get("source_refs")
        and item.get("source") in node_ids
        and item.get("target") in node_ids
    ]


def _find_entry(state: JsonObject, source_id: JsonValue) -> JsonObject | None:
    library = state["library"]
    assert isinstance(library, list)
    for item in library:
        assert isinstance(item, dict)
        if item["source_id"] == source_id:
            return item
    return None


def _increment_revision(state: JsonObject) -> None:
    knowledge = state["knowledge"]
    assert isinstance(knowledge, dict)
    revision = knowledge.get("revision")
    knowledge["revision"] = min(2_147_483_647, int(revision) + 1) if isinstance(revision, int) else 1


def _operation_id(value: str) -> str:
    if value and _OPERATION_ID_RE.fullmatch(value) is None:
        raise HistoryStoreError("history_operation_id_invalid")
    return value


def _operation_applied(state: JsonObject, operation_id: str) -> bool:
    operations = state.get("applied_operations")
    assert isinstance(operations, list)
    return any(
        isinstance(item, dict) and item.get("operation_id") == operation_id
        for item in operations
    )


def _record_operation(state: JsonObject, operation_id: str) -> None:
    if not operation_id:
        return
    operations = state.get("applied_operations")
    assert isinstance(operations, list)
    operations.append({"operation_id": operation_id, "updated_at": _now()})
    del operations[:-MAX_APPLIED_OPERATIONS]


def _canonical_graph(state: JsonObject) -> str:
    knowledge = state["knowledge"]
    assert isinstance(knowledge, dict)
    comparable = {
        "nodes": sorted(
            (
                {key: value for key, value in item.items() if key not in {"created_at", "updated_at"}}
                for item in knowledge["nodes"]
                if isinstance(item, dict)
            ),
            key=lambda item: str(item.get("id", "")),
        ),
        "edges": sorted(
            (
                {key: value for key, value in item.items() if key not in {"created_at", "updated_at"}}
                for item in knowledge["edges"]
                if isinstance(item, dict)
            ),
            key=lambda item: str(item.get("id", "")),
        ),
    }
    return json.dumps(comparable, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _graph_counts(value: JsonValue) -> tuple[int, int]:
    if not isinstance(value, dict) or not isinstance((knowledge := value.get("knowledge")), dict):
        return 0, 0
    nodes, edges = knowledge.get("nodes"), knowledge.get("edges")
    return (
        len(nodes) if isinstance(nodes, list) else 0,
        len(edges) if isinstance(edges, list) else 0,
    )


def _validate_state(
    value: JsonValue,
    capacity_policy: HistoryCapacityPolicy | None = None,
    *,
    accepted_graph_counts: tuple[int, int] = (0, 0),
) -> None:
    policy = require_history_capacity_policy(capacity_policy)
    if (
        not isinstance(value, dict)
        or set(value) != {"version", "library", "knowledge", "applied_operations"}
        or value.get("version") != HISTORY_SCHEMA
    ):
        raise HistoryStoreError("history_artifact_invalid")
    library = value.get("library")
    knowledge = value.get("knowledge")
    applied_operations = value.get("applied_operations")
    if (
        not isinstance(library, list)
        or len(library) > MAX_LIBRARY_ENTRIES
        or not isinstance(knowledge, dict)
        or not isinstance(applied_operations, list)
        or len(applied_operations) > MAX_APPLIED_OPERATIONS
    ):
        raise HistoryStoreError("history_artifact_invalid")
    operation_ids: set[str] = set()
    for item in applied_operations:
        if (
            not isinstance(item, dict)
            or set(item) != _APPLIED_OPERATION_KEYS
            or not isinstance(item.get("operation_id"), str)
            or _OPERATION_ID_RE.fullmatch(item["operation_id"]) is None
            or item["operation_id"] in operation_ids
        ):
            raise HistoryStoreError("history_artifact_invalid")
        _name(item.get("updated_at"))
        operation_ids.add(item["operation_id"])
    if set(knowledge) != {"revision", "nodes", "edges"}:
        raise HistoryStoreError("history_artifact_invalid")
    revision = knowledge.get("revision")
    nodes = knowledge.get("nodes")
    edges = knowledge.get("edges")
    if (
        not isinstance(revision, int)
        or isinstance(revision, bool)
        or revision < 0
        or not isinstance(nodes, list)
        or not isinstance(edges, list)
        or not history_capacity_permits(
            policy,
            len(nodes) if isinstance(nodes, list) else 0,
            len(edges) if isinstance(edges, list) else 0,
            accepted_nodes=accepted_graph_counts[0],
            accepted_edges=accepted_graph_counts[1],
        )
    ):
        raise HistoryStoreError("history_artifact_invalid")

    source_ids: set[str] = set()
    generations: dict[str, str] = {}
    for item in library:
        _validate_library_entry(item)
        assert isinstance(item, dict)
        source_id = _source_id(item["source_id"])
        if source_id in source_ids:
            raise HistoryStoreError("history_artifact_invalid")
        source_ids.add(source_id)
        generations[source_id] = str(item["artifact_generation"])

    node_ids: set[str] = set()
    for item in nodes:
        if not isinstance(item, dict) or set(item) != _NODE_KEYS:
            raise HistoryStoreError("history_artifact_invalid")
        node_id = item.get("id")
        if not isinstance(node_id, str) or _NODE_ID_RE.fullmatch(node_id) is None or node_id in node_ids:
            raise HistoryStoreError("history_artifact_invalid")
        if item.get("kind") not in NODE_KINDS:
            raise HistoryStoreError("history_artifact_invalid")
        _knowledge_text(item.get("label"), MAX_NODE_LABEL)
        _knowledge_text(item.get("summary"), MAX_NODE_SUMMARY)
        _knowledge_aliases(item.get("aliases"), str(item["label"]))
        _name(item.get("created_at"))
        _name(item.get("updated_at"))
        _validate_refs(item.get("source_refs"), source_ids, edge=False)
        node_ids.add(node_id)

    edge_ids: set[str] = set()
    for item in edges:
        if not isinstance(item, dict) or set(item) != _EDGE_KEYS:
            raise HistoryStoreError("history_artifact_invalid")
        edge_id = item.get("id")
        if not isinstance(edge_id, str) or _EDGE_ID_RE.fullmatch(edge_id) is None or edge_id in edge_ids:
            raise HistoryStoreError("history_artifact_invalid")
        if (
            item.get("source") not in node_ids
            or item.get("target") not in node_ids
            or item.get("source") == item.get("target")
            or item.get("relation") not in EDGE_RELATIONS
            or item.get("status") not in EDGE_STATUSES
        ):
            raise HistoryStoreError("history_artifact_invalid")
        _name(item.get("created_at"))
        _name(item.get("updated_at"))
        _validate_refs(item.get("source_refs"), source_ids, edge=True)
        edge_ids.add(edge_id)


def _validate_library_entry(item: JsonValue) -> None:
    if not isinstance(item, dict) or set(item) != _ENTRY_KEYS:
        raise HistoryStoreError("history_artifact_invalid")
    source_id = _source_id(item.get("source_id"))
    if item.get("source_type") not in {"pdf", "html"} or not isinstance(item.get("archived"), bool) or not isinstance(item.get("studied"), bool):
        raise HistoryStoreError("history_artifact_invalid")
    _name(item.get("name"))
    _name(item.get("updated_at"))
    source_url = item.get("source_url")
    normalized_url, query_redacted = _safe_source_url(source_url)
    if source_url != normalized_url or query_redacted or not isinstance(item.get("source_url_redacted"), bool):
        raise HistoryStoreError("history_artifact_invalid")
    _safe_file_name(item.get("file_name"))
    if item.get("studied_at") is not None:
        _name(item.get("studied_at"))
    _name(item.get("source_fingerprint"), allow_empty=True)
    _name(item.get("artifact_generation"), allow_empty=True)
    paper_agent = item.get("paper_agent")
    if not isinstance(paper_agent, dict) or any(key not in _PAPER_KEYS for key in paper_agent):
        raise HistoryStoreError("history_artifact_invalid")
    _paper_metadata(paper_agent, source_id)


def _validate_refs(value: JsonValue, source_ids: set[str], *, edge: bool) -> None:
    if not isinstance(value, list) or not value:
        raise HistoryStoreError("history_artifact_invalid")
    seen: set[str] = set()
    for ref in value:
        if not isinstance(ref, dict) or set(ref) != (_EDGE_REF_KEYS if edge else _REF_KEYS):
            raise HistoryStoreError("history_artifact_invalid")
        source_id = _source_id(ref.get("source_id"))
        generation = _name(ref.get("generation"))
        evidence_ids = _evidence_ids(ref.get("evidence_ids"))
        if (
            source_id not in source_ids
            or source_id in seen
            or not generation
            or not evidence_ids
            or (edge and ref.get("status") not in EDGE_STATUSES)
        ):
            raise HistoryStoreError("history_artifact_invalid")
        seen.add(source_id)


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".history-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        with suppress(OSError):
            os.unlink(temporary)
        raise
