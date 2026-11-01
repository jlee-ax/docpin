from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Final

import paper_agent.history as history
from paper_agent.history_sqlite_rows import load_library, load_nodes
from paper_agent.models import JsonObject, JsonValue


CURRENT_SHARD: Final = 80
PEER_SHARD: Final = 160
SCOUTS_PER_SLICE: Final = 4
RELATION_DIGEST_VERSION: Final = 3
MAX_EPOCH: Final = 2_147_483_647
_ZERO_DIGEST: Final = bytes(32)
_SQLITE_CHUNK: Final = 400


def _json(value: JsonValue) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def relation_digest_bytes(digest: str) -> bytes:
    if (
        not isinstance(digest, str)
        or len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest)
    ):
        raise history.HistoryStoreError("history_relation_identity_invalid")
    return bytes.fromhex(digest)


def _xor(left: bytes, right: bytes) -> bytes:
    return bytes(a ^ b for a, b in zip(left, right, strict=True))


def _visible_node(
    raw: JsonObject,
    active_entries: dict[str, JsonObject],
    source_identity_by_id: dict[str, str],
) -> JsonObject | None:
    refs = history._active_refs(raw["source_refs"], active_entries)
    if not refs:
        return None
    return {
        "id": raw["id"],
        "label": raw["label"],
        "kind": raw["kind"],
        "summary": raw["summary"],
        "aliases": raw["aliases"],
        "source_refs": refs,
        "support_count": history.history_support_count(refs, source_identity_by_id),
        "updated_at": raw["updated_at"],
    }


def _state_identity_parts(
    state: JsonObject,
) -> tuple[tuple[tuple[str, str, str], ...], int, bytes]:
    library = state.get("library")
    knowledge = state.get("knowledge")
    if not isinstance(library, list) or not isinstance(knowledge, dict):
        raise history.HistoryStoreError("history_artifact_invalid")
    nodes = knowledge.get("nodes")
    if not isinstance(nodes, list):
        raise history.HistoryStoreError("history_artifact_invalid")
    active_entries = {
        str(item["source_id"]): item
        for item in library
        if isinstance(item, dict)
        and item.get("source_type") == "pdf"
        and item.get("studied") is True
        and item.get("archived") is not True
    }
    source_identity_by_id = {
        source_id: str(entry.get("source_fingerprint") or source_id)
        for source_id, entry in active_entries.items()
    }
    accumulator = _ZERO_DIGEST
    count = 0
    for raw in nodes:
        if not isinstance(raw, dict):
            raise history.HistoryStoreError("history_artifact_invalid")
        node = _visible_node(raw, active_entries, source_identity_by_id)
        if node is None:
            continue
        accumulator = _xor(accumulator, hashlib.sha256(_json(node)).digest())
        count += 1
    from paper_agent.history_semantic_epoch import active_source_identities

    return active_source_identities(state), count, accumulator


def _identity_payload(
    identities: tuple[tuple[str, str, str], ...],
    node_count: int,
    accumulator: bytes,
    *,
    canonical_order_epoch: int,
    mode: str,
    focus_node_ids: tuple[str, ...],
    shard_basis: tuple[int, int, int],
) -> JsonObject:
    return {
        "version": RELATION_DIGEST_VERSION,
        "canonical_order_epoch": canonical_order_epoch,
        "mode": mode,
        "focus_node_ids": list(focus_node_ids),
        "shard_basis": {
            "current": shard_basis[0],
            "peer": shard_basis[1],
            "scouts_per_slice": shard_basis[2],
        },
        "eligible_sources": [
            {"source_id": source_id, "generation": generation, "fingerprint": fingerprint}
            for source_id, generation, fingerprint in identities
        ],
        "node_count": node_count,
        "node_accumulator": accumulator.hex(),
    }


def relation_input_payload(
    state: JsonObject,
    *,
    canonical_order_epoch: int,
    mode: str = "automatic",
    focus_node_ids: tuple[str, ...] = (),
    shard_basis: tuple[int, int, int] = (CURRENT_SHARD, PEER_SHARD, SCOUTS_PER_SLICE),
) -> JsonObject:
    if (
        isinstance(canonical_order_epoch, bool)
        or not isinstance(canonical_order_epoch, int)
        or canonical_order_epoch < 1
        or not isinstance(mode, str)
        or not mode
        or any(not isinstance(item, str) or not item for item in focus_node_ids)
        or len(shard_basis) != 3
        or any(isinstance(item, bool) or not isinstance(item, int) or item < 1 for item in shard_basis)
    ):
        raise history.HistoryStoreError("history_relation_identity_invalid")
    identities, node_count, accumulator = _state_identity_parts(state)
    return _identity_payload(
        identities,
        node_count,
        accumulator,
        canonical_order_epoch=canonical_order_epoch,
        mode=mode,
        focus_node_ids=focus_node_ids,
        shard_basis=shard_basis,
    )


def relation_input_digest_for_state(
    state: JsonObject,
    *,
    canonical_order_epoch: int,
    mode: str = "automatic",
    focus_node_ids: tuple[str, ...] = (),
    shard_basis: tuple[int, int, int] = (CURRENT_SHARD, PEER_SHARD, SCOUTS_PER_SLICE),
) -> str:
    payload = relation_input_payload(
        state,
        canonical_order_epoch=canonical_order_epoch,
        mode=mode,
        focus_node_ids=focus_node_ids,
        shard_basis=shard_basis,
    )
    return hashlib.sha256(_json(payload)).hexdigest()


def relation_universe_digest(
    connection: sqlite3.Connection,
    *,
    mode: str = "automatic",
    focus_node_ids: tuple[str, ...] = (),
    shard_basis: tuple[int, int, int] = (CURRENT_SHARD, PEER_SHARD, SCOUTS_PER_SLICE),
) -> str:
    row = connection.execute(
        "SELECT graph_revision,canonical_order_epoch FROM revisions WHERE revision_id=1"
    ).fetchone()
    if row is None:
        raise history.HistoryStoreError("history_artifact_invalid")
    cache_ready = connection.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name IN "
        "('relation_identity_state','relation_node_identity','relation_identity_dirty')"
    ).fetchone()
    if cache_ready is not None and int(cache_ready[0]) == 3:
        identities, node_count, accumulator = _sqlite_identity_parts(connection)
        return hashlib.sha256(_json(_identity_payload(
            identities,
            node_count,
            accumulator,
            canonical_order_epoch=int(row[1]),
            mode=mode,
            focus_node_ids=focus_node_ids,
            shard_basis=shard_basis,
        ))).hexdigest()
    state: JsonObject = {
        "library": load_library(connection),
        "knowledge": {
            "revision": int(row[0]),
            "nodes": load_nodes(connection),
            "edges": [],
        },
    }
    return relation_input_digest_for_state(
        state,
        canonical_order_epoch=int(row[1]),
        mode=mode,
        focus_node_ids=focus_node_ids,
        shard_basis=shard_basis,
    )


def _sqlite_source_identities(connection: sqlite3.Connection) -> tuple[tuple[str, str, str], ...]:
    return tuple(
        (str(row[0]), str(row[1]), str(row[2]))
        for row in connection.execute(
            "SELECT catalog.source_id,catalog.artifact_generation,catalog.source_fingerprint "
            "FROM catalog_aliases AS catalog WHERE catalog.source_type='pdf' "
            "AND catalog.studied=1 AND catalog.archived=0 "
            "AND EXISTS(SELECT 1 FROM node_refs AS refs WHERE refs.source_id=catalog.source_id) "
            "ORDER BY catalog.source_id,"
            "catalog.artifact_generation,catalog.source_fingerprint"
        )
    )


def _sqlite_identity_parts(
    connection: sqlite3.Connection,
) -> tuple[tuple[tuple[str, str, str], ...], int, bytes]:
    state = connection.execute(
        "SELECT digest_version,node_count,node_accumulator FROM relation_identity_state WHERE identity_id=1"
    ).fetchone()
    if state is None or int(state[0]) != RELATION_DIGEST_VERSION:
        connection.execute("DELETE FROM relation_node_identity")
        connection.execute("DELETE FROM relation_identity_dirty")
        connection.execute(
            "INSERT INTO relation_identity_dirty SELECT node_id FROM nodes"
        )
        connection.execute(
            "INSERT INTO relation_identity_state(identity_id,digest_version,node_count,node_accumulator) "
            "VALUES(1,?,0,?) ON CONFLICT(identity_id) DO UPDATE SET "
            "digest_version=excluded.digest_version,node_count=0,node_accumulator=excluded.node_accumulator",
            (RELATION_DIGEST_VERSION, _ZERO_DIGEST),
        )
        state = (RELATION_DIGEST_VERSION, 0, _ZERO_DIGEST)

    dirty_ids = [str(row[0]) for row in connection.execute(
        "SELECT node_id FROM relation_identity_dirty ORDER BY node_id"
    )]
    node_count = int(state[1])
    accumulator = bytes(state[2])
    if len(accumulator) != 32 or node_count < 0:
        raise history.HistoryStoreError("history_relation_identity_invalid")
    if dirty_ids:
        dirty = set(dirty_ids)
        old = {
            str(row[0]): bytes(row[1])
            for row in connection.execute(
                "SELECT node_id,contribution_digest FROM relation_node_identity "
                f"WHERE node_id IN ({','.join('?' for _item in dirty_ids)})",
                dirty_ids,
            )
        }
        if len(dirty_ids) > _SQLITE_CHUNK:
            active_entries = {
                str(item["source_id"]): item
                for item in load_library(connection)
                if item.get("source_type") == "pdf"
                and item.get("studied") is True
                and item.get("archived") is not True
            }
        else:
            placeholders = ",".join("?" for _item in dirty_ids)
            active_entries = {
                str(row[0]): {
                    "source_id": str(row[0]),
                    "artifact_generation": str(row[1]),
                    "source_fingerprint": str(row[2]),
                }
                for row in connection.execute(
                    "SELECT DISTINCT catalog.source_id,catalog.artifact_generation,catalog.source_fingerprint "
                    "FROM catalog_aliases AS catalog JOIN node_refs AS refs "
                    "ON refs.source_id=catalog.source_id "
                    f"WHERE refs.node_id IN ({placeholders}) AND catalog.source_type='pdf' "
                    "AND catalog.studied=1 AND catalog.archived=0",
                    dirty_ids,
                )
            }
        source_identity_by_id = {
            source_id: str(entry.get("source_fingerprint") or source_id)
            for source_id, entry in active_entries.items()
        }
        current: dict[str, bytes] = {}
        for raw in load_nodes(connection, dirty):
            node = _visible_node(raw, active_entries, source_identity_by_id)
            if node is not None:
                current[str(raw["id"])] = hashlib.sha256(_json(node)).digest()
        for node_id in dirty_ids:
            previous = old.get(node_id)
            replacement = current.get(node_id)
            if previous is not None:
                accumulator = _xor(accumulator, previous)
                node_count -= 1
            if replacement is not None:
                accumulator = _xor(accumulator, replacement)
                node_count += 1
                connection.execute(
                    "INSERT INTO relation_node_identity VALUES(?,?) ON CONFLICT(node_id) DO UPDATE SET "
                    "contribution_digest=excluded.contribution_digest",
                    (node_id, replacement),
                )
            else:
                connection.execute("DELETE FROM relation_node_identity WHERE node_id=?", (node_id,))
        connection.execute("DELETE FROM relation_identity_dirty")
        connection.execute(
            "UPDATE relation_identity_state SET node_count=?,node_accumulator=? WHERE identity_id=1",
            (node_count, accumulator),
        )
    return _sqlite_source_identities(connection), node_count, accumulator


def relation_metadata(connection: sqlite3.Connection) -> tuple[int, str]:
    row = connection.execute(
        "SELECT relation_input_epoch,relation_universe_digest FROM revisions WHERE revision_id=1"
    ).fetchone()
    if row is None:
        raise history.HistoryStoreError("history_artifact_invalid")
    epoch, digest = int(row[0]), str(row[1])
    if not 0 <= epoch <= MAX_EPOCH:
        raise history.HistoryStoreError("history_relation_identity_invalid")
    relation_digest_bytes(digest)
    return epoch, digest


def refresh_relation_identity(connection: sqlite3.Connection, *, initialize: bool = False) -> tuple[int, str]:
    row = connection.execute(
        "SELECT graph_revision,relation_input_epoch,relation_universe_digest FROM revisions WHERE revision_id=1"
    ).fetchone()
    if row is None:
        raise history.HistoryStoreError("history_artifact_invalid")
    identity_state = connection.execute(
        "SELECT digest_version FROM relation_identity_state WHERE identity_id=1"
    ).fetchone()
    full_refresh = identity_state is None or int(identity_state[0]) != RELATION_DIGEST_VERSION
    digest = relation_universe_digest(connection)
    if str(row[2]) == digest:
        return int(row[1]), digest
    if not initialize:
        trigger_source_ids = (
            tuple(str(item[0]) for item in connection.execute(
                "SELECT catalog.source_id FROM catalog_aliases AS catalog "
                "WHERE catalog.source_type='pdf' AND catalog.studied=1 AND catalog.archived=0 "
                "AND EXISTS(SELECT 1 FROM node_refs AS refs WHERE refs.source_id=catalog.source_id)"
            ))
            if full_refresh else ()
        )
        return commit_relation_visible_change(
            connection,
            int(row[0]),
            relation_trigger_source_ids=trigger_source_ids,
        )
    occupied = connection.execute(
        "SELECT EXISTS(SELECT 1 FROM relation_coverage),"
        "EXISTS(SELECT 1 FROM relation_cursors),EXISTS(SELECT 1 FROM relation_epoch_queue)"
    ).fetchone()
    if str(row[2]) or occupied is None or any(bool(item) for item in occupied):
        raise history.HistoryStoreError("history_relation_identity_invalid")
    connection.execute(
        "UPDATE revisions SET relation_universe_digest=? WHERE revision_id=1",
        (digest,),
    )
    return int(row[1]), digest


def commit_relation_visible_change(
    connection: sqlite3.Connection,
    graph_revision: int,
    *,
    relation_trigger_source_ids: tuple[str, ...] = (),
) -> tuple[int, str]:
    from paper_agent.history_semantic_epoch import commit_semantic_change

    commit_semantic_change(
        connection,
        graph_revision,
        relation_inputs_changed=True,
        relation_trigger_source_ids=relation_trigger_source_ids,
    )
    return relation_metadata(connection)


__all__ = [
    "CURRENT_SHARD",
    "PEER_SHARD",
    "SCOUTS_PER_SLICE",
    "commit_relation_visible_change",
    "relation_digest_bytes",
    "refresh_relation_identity",
    "relation_input_digest_for_state",
    "relation_input_payload",
    "relation_metadata",
    "relation_universe_digest",
]
