from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from paper_agent.history import HistoryStoreError, _source_id
from paper_agent.history_relation_input_epoch import (
    CURRENT_SHARD,
    PEER_SHARD,
    SCOUTS_PER_SLICE,
    relation_metadata,
)
from paper_agent.history_sqlite import connect_history_database
from paper_agent.history_sqlite_lens_build import canonical_metadata, lens_connect
from paper_agent.history_sqlite_lenses import SQLiteHistoryLenses
from paper_agent.models import JsonObject


FRONTIER_LIMIT = 8


def exact_relation_graph_page(
    canonical_path: Path,
    lens_path: Path,
    *,
    cursor: str = "",
    limit: int = 500,
    max_bytes: int = 1_500_000,
) -> JsonObject:
    """Return transport rows only; JavaScript must fully reassemble before Pi runs."""
    return SQLiteHistoryLenses(canonical_path, lens_path).graph_page(
        cursor=cursor,
        limit=limit,
        max_bytes=max_bytes,
    )


def open_relation_streams(
    canonical_path: Path,
    lens_path: Path,
) -> tuple[sqlite3.Connection, sqlite3.Connection, tuple[int, int, int, int, int, str]]:
    if not canonical_path.exists() or not lens_path.exists():
        raise HistoryStoreError("history_relation_stream_unavailable")
    canonical: sqlite3.Connection | None = None
    try:
        canonical = connect_history_database(canonical_path, initialize=False)
        lens = lens_connect(lens_path, readonly=True)
    except (OSError, sqlite3.Error):
        if canonical is not None:
            canonical.close()
        raise HistoryStoreError("history_relation_stream_unavailable") from None
    try:
        metadata = lens_metadata(lens)
        matches = relation_stream_metadata(canonical) == metadata
    except (HistoryStoreError, sqlite3.Error):
        canonical.close()
        lens.close()
        raise
    if not matches:
        canonical.close()
        lens.close()
        raise HistoryStoreError("stale_relation_cursor")
    return canonical, lens, metadata


def relation_stream_metadata(connection: sqlite3.Connection) -> tuple[int, int, int, int, int, str]:
    return (*canonical_metadata(connection), *relation_metadata(connection))


def relation_epoch_dispatch(
    canonical_path: Path,
    lens_path: Path,
) -> JsonObject | None:
    """Return the current durable relation epoch and its exact active sources."""
    canonical, lens, metadata = open_relation_streams(canonical_path, lens_path)
    try:
        row = canonical.execute(
            "SELECT relation_input_epoch,relation_universe_digest,status,created_at,"
            "trigger_fingerprints_json,carry_relation_progress FROM relation_epoch_queue "
            "WHERE relation_input_epoch=? AND relation_universe_digest=? "
            "AND status IN ('pending','leased','retryable')",
            (metadata[4], metadata[5]),
        ).fetchone()
        if row is None:
            return None
        carry_relation_progress = row["carry_relation_progress"]
        if carry_relation_progress not in {0, 1}:
            raise HistoryStoreError("history_relation_identity_invalid")
        raw_triggers = row["trigger_fingerprints_json"]
        triggers: list[str] | None = None
        if raw_triggers is not None:
            try:
                parsed = json.loads(str(raw_triggers))
            except (TypeError, ValueError):
                raise HistoryStoreError("history_relation_identity_invalid") from None
            if (
                not isinstance(parsed, list)
                or any(
                    not isinstance(item, str)
                    or len(item) != 64
                    or any(character not in "0123456789abcdef" for character in item)
                    for item in parsed
                )
                or parsed != sorted(parsed)
                or len(set(parsed)) != len(parsed)
            ):
                raise HistoryStoreError("history_relation_identity_invalid")
            triggers = parsed
        trigger_set = set(triggers or ())
        supported = {
            (str(item[0]), str(item[1]))
            for item in lens.execute("SELECT DISTINCT source_id,generation FROM lens_node_refs")
        }
        sources = [
            {
                "source_id": str(item["source_id"]),
                "generation": str(item["artifact_generation"]),
                "fingerprint": str(item["source_fingerprint"]),
            }
            for item in canonical.execute(
                "SELECT source_id,artifact_generation,source_fingerprint FROM catalog_aliases "
                "WHERE source_type='pdf' AND studied=1 AND archived=0 ORDER BY source_id"
            )
            if (str(item["source_id"]), str(item["artifact_generation"])) in supported
        ]
        if relation_stream_metadata(canonical) != metadata:
            raise HistoryStoreError("stale_relation_cursor")
        return {
            "graph_revision": metadata[0],
            "relation_input_epoch": metadata[4],
            "relation_universe_digest": metadata[5],
            "status": str(row["status"]),
            "created_at": str(row["created_at"]),
            "trigger_fingerprints": triggers,
            "carry_relation_progress": bool(carry_relation_progress),
            "sources": [
                {
                    **source,
                    "trigger": source["fingerprint"] in trigger_set,
                    "peer_count": sum(
                        peer["source_id"] != source["source_id"]
                        and peer["fingerprint"] != source["fingerprint"]
                        for peer in sources
                    ),
                }
                for source in sources
            ],
        }
    finally:
        canonical.close()
        lens.close()


def set_relation_epoch_triggers(
    canonical_path: Path,
    relation_input_epoch: int,
    relation_universe_digest: str,
    fingerprints: set[str],
) -> bool:
    if (
        isinstance(relation_input_epoch, bool)
        or not isinstance(relation_input_epoch, int)
        or relation_input_epoch < 0
        or len(relation_universe_digest) != 64
        or any(character not in "0123456789abcdef" for character in relation_universe_digest)
        or any(
            not isinstance(item, str)
            or len(item) != 64
            or any(character not in "0123456789abcdef" for character in item)
            for item in fingerprints
        )
    ):
        raise HistoryStoreError("history_relation_identity_invalid")
    connection = connect_history_database(canonical_path, initialize=False)
    try:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            if relation_metadata(connection) != (relation_input_epoch, relation_universe_digest):
                return False
            changed = connection.execute(
                "UPDATE relation_epoch_queue SET trigger_fingerprints_json=?,updated_at=? "
                "WHERE relation_input_epoch=? AND relation_universe_digest=? "
                "AND status IN ('pending','leased','retryable')",
                (
                    json.dumps(sorted(fingerprints), separators=(",", ":")),
                    datetime.now(tz=UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                    relation_input_epoch,
                    relation_universe_digest,
                ),
            ).rowcount
            return changed == 1
    except sqlite3.Error:
        raise HistoryStoreError("history_write_failed") from None
    finally:
        connection.close()


def set_relation_epoch_status(
    canonical_path: Path,
    relation_input_epoch: int,
    relation_universe_digest: str,
    status: str,
) -> bool:
    if status not in {"leased", "retryable", "committed"}:
        raise HistoryStoreError("history_relation_identity_invalid")
    connection = connect_history_database(canonical_path, initialize=False)
    try:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            current = relation_metadata(connection)
            if current != (relation_input_epoch, relation_universe_digest):
                return False
            changed = connection.execute(
                "UPDATE relation_epoch_queue SET status=?,updated_at=? "
                "WHERE relation_input_epoch=? AND relation_universe_digest=? "
                "AND status IN ('pending','leased','retryable')",
                (
                    status,
                    datetime.now(tz=UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                    relation_input_epoch,
                    relation_universe_digest,
                ),
            ).rowcount
            return changed == 1
    except sqlite3.Error:
        raise HistoryStoreError("history_write_failed") from None
    finally:
        connection.close()


def lens_metadata(connection: sqlite3.Connection) -> tuple[int, int, int, int, int, str]:
    row = connection.execute(
        "SELECT graph_revision,catalog_epoch,canonical_order_epoch,semantic_input_epoch,"
        "relation_input_epoch,relation_universe_digest "
        "FROM lens_meta WHERE lens_id=1"
    ).fetchone()
    if row is None:
        raise HistoryStoreError("history_relation_stream_unavailable")
    return int(row[0]), int(row[1]), int(row[2]), int(row[3]), int(row[4]), str(row[5])


def relation_source(connection: sqlite3.Connection, source_id: str) -> JsonObject:
    row = connection.execute(
        "SELECT source_id,artifact_generation,source_fingerprint,source_type,archived,studied "
        "FROM catalog_aliases WHERE source_id=?",
        (_source_id(source_id),),
    ).fetchone()
    if row is None or row["source_type"] != "pdf" or bool(row["archived"]) or not bool(row["studied"]):
        raise HistoryStoreError("history_relation_source_ineligible")
    generation, fingerprint = str(row["artifact_generation"]), str(row["source_fingerprint"])
    if not generation or not fingerprint:
        raise HistoryStoreError("history_relation_source_ineligible")
    return {"source_id": str(row["source_id"]), "generation": generation, "fingerprint": fingerprint}


def relation_scope(
    canonical: sqlite3.Connection,
    metadata: tuple[int, int, int, int, int, str],
    trigger_source_id: str,
    peer_source_id: str,
    phase: str,
) -> JsonObject:
    if phase not in {"frontier", "residual"}:
        raise HistoryStoreError("history_relation_cursor_invalid")
    trigger = relation_source(canonical, trigger_source_id)
    peer = relation_source(canonical, peer_source_id)
    if trigger["source_id"] == peer["source_id"] or trigger["fingerprint"] == peer["fingerprint"]:
        raise HistoryStoreError("history_relation_source_ineligible")
    return {
        "trigger_source_id": trigger["source_id"],
        "trigger_generation": trigger["generation"],
        "trigger_fingerprint": trigger["fingerprint"],
        "peer_source_id": peer["source_id"],
        "peer_generation": peer["generation"],
        "peer_fingerprint": peer["fingerprint"],
        "canonical_order_epoch": metadata[2],
        "relation_input_epoch": metadata[4],
        "relation_universe_digest": metadata[5],
        "cursor_state": phase,
    }


def scope_identity(scope: JsonObject) -> str:
    payload = json.dumps(scope, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return "rc-" + hashlib.sha256(payload).hexdigest()[:32]


def eligible_relation_sources(
    canonical: sqlite3.Connection,
    lens: sqlite3.Connection,
    trigger_source_id: str,
) -> list[JsonObject]:
    trigger = relation_source(canonical, trigger_source_id)
    supported = {
        (str(row[0]), str(row[1]))
        for row in lens.execute("SELECT DISTINCT source_id,generation FROM lens_node_refs")
    }
    return [
        {
            "source_id": str(row["source_id"]),
            "generation": str(row["artifact_generation"]),
            "fingerprint": str(row["source_fingerprint"]),
        }
        for row in canonical.execute(
            "SELECT source_id,artifact_generation,source_fingerprint FROM catalog_aliases "
            "WHERE source_type='pdf' AND studied=1 AND archived=0 AND source_id<>? ORDER BY source_id",
            (trigger["source_id"],),
        )
        if (str(row["source_id"]), str(row["artifact_generation"])) in supported
        and str(row["source_fingerprint"]) != trigger["fingerprint"]
    ]


def eligible_relation_peers(
    canonical: sqlite3.Connection,
    lens: sqlite3.Connection,
    trigger_source_id: str,
) -> list[str]:
    return [str(item["source_id"]) for item in eligible_relation_sources(canonical, lens, trigger_source_id)]


def node_count(lens: sqlite3.Connection, source_id: str, generation: str) -> int:
    return int(lens.execute(
        "SELECT COUNT(*) FROM lens_node_refs WHERE source_id=? AND generation=?",
        (source_id, generation),
    ).fetchone()[0])


def relation_dimensions(lens: sqlite3.Connection, scope: JsonObject) -> tuple[int, int, int]:
    current_count = node_count(lens, str(scope["trigger_source_id"]), str(scope["trigger_generation"]))
    peer_count = node_count(lens, str(scope["peer_source_id"]), str(scope["peer_generation"]))
    if not current_count or not peer_count:
        raise HistoryStoreError("history_relation_stream_empty")
    peer_shards = math.ceil(peer_count / PEER_SHARD)
    return math.ceil(current_count / CURRENT_SHARD), peer_shards, peer_shards * math.ceil(current_count / CURRENT_SHARD)


def _nodes(
    lens: sqlite3.Connection,
    source_id: str,
    generation: str,
    offset: int,
    limit: int,
) -> list[JsonObject]:
    return [
        json.loads(str(row[0]))
        for row in lens.execute(
            "SELECT n.payload_json FROM lens_node_refs r JOIN lens_nodes n ON n.node_id=r.node_id "
            "WHERE r.source_id=? AND r.generation=? ORDER BY n.node_id LIMIT ? OFFSET ?",
            (source_id, generation, limit, offset),
        )
    ]


def relation_slice(lens: sqlite3.Connection, scope: JsonObject, start: int) -> JsonObject:
    _, peer_shards, total = relation_dimensions(lens, scope)
    if isinstance(start, bool) or start < 0 or start >= total:
        raise HistoryStoreError("history_relation_cursor_invalid")
    stop = min(total, start + SCOUTS_PER_SLICE)
    shards: list[JsonObject] = []
    for index in range(start, stop):
        current_index, peer_index = divmod(index, peer_shards)
        shards.append({
            "current_nodes": _nodes(
                lens, str(scope["trigger_source_id"]), str(scope["trigger_generation"]),
                current_index * CURRENT_SHARD, CURRENT_SHARD,
            ),
            "peer_nodes": _nodes(
                lens, str(scope["peer_source_id"]), str(scope["peer_generation"]),
                peer_index * PEER_SHARD, PEER_SHARD,
            ),
        })
    if any(not shard["current_nodes"] or not shard["peer_nodes"] for shard in shards):
        raise HistoryStoreError("history_relation_stream_empty")
    return {"scout_index": start, "next_scout_index": stop, "total_scouts": total, "shards": shards}
