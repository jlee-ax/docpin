from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from paper_agent.history import HistoryStoreError
from paper_agent.history_relation_input_epoch import relation_digest_bytes
from paper_agent.history_relation_streams import relation_stream_metadata, scope_identity
from paper_agent.history_sqlite import connect_history_database
from paper_agent.models import JsonObject


def _now() -> str:
    return datetime.now(tz=UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _generation_key(
    connection: sqlite3.Connection,
    scope: JsonObject,
    side: str,
    create: bool,
) -> int | None:
    identity = tuple(str(scope[f"{side}_{field}"]) for field in ("source_id", "generation", "fingerprint"))
    row = connection.execute(
        "SELECT generation_key FROM relation_generation_keys "
        "WHERE source_id=? AND generation=? AND source_fingerprint=?",
        identity,
    ).fetchone()
    if row is None and create:
        connection.execute(
            "INSERT INTO relation_generation_keys(source_id,generation,source_fingerprint) VALUES(?,?,?)",
            identity,
        )
        row = connection.execute(
            "SELECT generation_key FROM relation_generation_keys "
            "WHERE source_id=? AND generation=? AND source_fingerprint=?",
            identity,
        ).fetchone()
    return int(row[0]) if row is not None else None


def _scope_keys(
    connection: sqlite3.Connection,
    scope: JsonObject,
    *,
    create: bool,
) -> tuple[int, int] | None:
    trigger = _generation_key(connection, scope, "trigger", create)
    peer = _generation_key(connection, scope, "peer", create)
    return (trigger, peer) if trigger is not None and peer is not None else None


def coverage_complete(connection: sqlite3.Connection, scope: JsonObject) -> bool:
    keys = _scope_keys(connection, scope, create=False)
    if keys is None:
        return False
    return connection.execute(
        "SELECT 1 FROM relation_coverage WHERE trigger_generation_key=? AND peer_generation_key=? "
        "AND relation_input_epoch=? AND relation_universe_digest=? "
        "AND terminal_state='complete' LIMIT 1",
        (*keys, scope["relation_input_epoch"], relation_digest_bytes(str(scope["relation_universe_digest"]))),
    ).fetchone() is not None


def begin_cursor(
    connection: sqlite3.Connection,
    scope: JsonObject,
    metadata: tuple[int, int, int, int, int, str],
) -> str:
    keys = _scope_keys(connection, scope, create=True)
    if keys is None:
        raise HistoryStoreError("history_relation_cursor_invalid")
    cursor_id = scope_identity(scope)
    existing = connection.execute(
        "SELECT cursor_id,relation_universe_digest FROM relation_cursors WHERE trigger_generation_key=? "
        "AND peer_generation_key=? AND relation_input_epoch=? AND cursor_state=?",
        (*keys, metadata[4], scope["cursor_state"]),
    ).fetchone()
    if existing is not None:
        if bytes(existing[1]) != relation_digest_bytes(metadata[5]) or str(existing[0]) != cursor_id:
            raise HistoryStoreError("history_relation_cursor_invalid")
        return cursor_id
    order = int(connection.execute(
        "SELECT COALESCE(MAX(cursor_order),-1)+1 FROM relation_cursors"
    ).fetchone()[0])
    connection.execute(
        "INSERT INTO relation_cursors("
        "cursor_id,cursor_order,trigger_generation_key,peer_generation_key,graph_revision,catalog_epoch,"
        "canonical_order_epoch,semantic_input_epoch,relation_input_epoch,"
        "relation_universe_digest,current_shard,peer_shard,scout_index,cursor_state,updated_at"
        ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            cursor_id, order, *keys, *metadata[:5], relation_digest_bytes(metadata[5]),
            0, 0, 0, scope["cursor_state"], _now(),
        ),
    )
    return cursor_id


def load_cursor(connection: sqlite3.Connection, cursor_id: str) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT c.*,t.source_id trigger_source_id,t.generation trigger_generation,"
        "t.source_fingerprint trigger_fingerprint,p.source_id peer_source_id,"
        "p.generation peer_generation,p.source_fingerprint peer_fingerprint "
        "FROM relation_cursors c JOIN relation_generation_keys t ON t.generation_key=c.trigger_generation_key "
        "JOIN relation_generation_keys p ON p.generation_key=c.peer_generation_key WHERE c.cursor_id=?",
        (cursor_id,),
    ).fetchone()


def covered_peer_identities(
    connection: sqlite3.Connection,
    trigger: JsonObject,
    metadata: tuple[int, int, int, int, int, str],
) -> set[tuple[str, str, str]]:
    row = connection.execute(
        "SELECT generation_key FROM relation_generation_keys WHERE source_id=? AND generation=? "
        "AND source_fingerprint=?",
        (trigger["source_id"], trigger["generation"], trigger["fingerprint"]),
    ).fetchone()
    if row is None:
        return set()
    return {
        (str(item[0]), str(item[1]), str(item[2]))
        for item in connection.execute(
            "SELECT p.source_id,p.generation,p.source_fingerprint FROM relation_coverage c "
            "JOIN relation_generation_keys p ON p.generation_key=c.peer_generation_key "
            "WHERE c.trigger_generation_key=? AND c.relation_input_epoch=? "
            "AND c.relation_universe_digest=? "
            "AND c.terminal_state='complete'",
            (row[0], metadata[4], relation_digest_bytes(metadata[5])),
        )
    }


def advance_cursor(
    connection: sqlite3.Connection,
    cursor_id: str,
    current_shard: int,
    peer_shard: int,
    scout_index: int,
) -> None:
    connection.execute(
        "UPDATE relation_cursors SET current_shard=?,peer_shard=?,scout_index=?,updated_at=? "
        "WHERE cursor_id=?",
        (current_shard, peer_shard, scout_index, _now(), cursor_id),
    )


def finish_cursor(
    connection: sqlite3.Connection,
    row: sqlite3.Row,
    metadata: tuple[int, int, int, int, int, str],
) -> bool:
    existing = connection.execute(
        "SELECT terminal_state FROM relation_coverage WHERE trigger_generation_key=? "
        "AND peer_generation_key=? AND relation_input_epoch=? AND relation_universe_digest=?",
        (
            row["trigger_generation_key"], row["peer_generation_key"], metadata[4],
            relation_digest_bytes(metadata[5]),
        ),
    ).fetchone()
    changed = existing is None or str(existing[0]) != "complete"
    if existing is None:
        order = int(connection.execute(
            "SELECT COALESCE(MAX(coverage_order),-1)+1 FROM relation_coverage"
        ).fetchone()[0])
        connection.execute(
            "INSERT INTO relation_coverage("
            "trigger_generation_key,peer_generation_key,graph_revision,catalog_epoch,canonical_order_epoch,"
            "semantic_input_epoch,relation_input_epoch,relation_universe_digest,"
            "coverage_order,terminal_state,completed_at"
            ") VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                row["trigger_generation_key"], row["peer_generation_key"], *metadata[:5],
                relation_digest_bytes(metadata[5]), order, "complete", _now(),
            ),
        )
    elif changed:
        connection.execute(
            "UPDATE relation_coverage SET terminal_state='complete',completed_at=? "
            "WHERE trigger_generation_key=? AND peer_generation_key=? AND relation_input_epoch=? "
            "AND relation_universe_digest=?",
            (
                _now(), row["trigger_generation_key"], row["peer_generation_key"], metadata[4],
                relation_digest_bytes(metadata[5]),
            ),
        )
    connection.execute("DELETE FROM relation_cursors WHERE cursor_id=?", (row["cursor_id"],))
    return changed


def invalidate_source_coverage(path: Path, source_id: str) -> int:
    with closing(connect_history_database(path, initialize=False)) as connection:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            keys = "SELECT generation_key FROM relation_generation_keys WHERE source_id=?"
            removed = connection.execute(
                f"DELETE FROM relation_cursors WHERE trigger_generation_key IN ({keys}) "
                f"OR peer_generation_key IN ({keys})",
                (source_id, source_id),
            ).rowcount
            connection.execute(
                f"UPDATE relation_coverage SET terminal_state='superseded' WHERE terminal_state='complete' "
                f"AND (trigger_generation_key IN ({keys}) OR peer_generation_key IN ({keys}))",
                (source_id, source_id),
            )
            return removed


def active_terminal_count(path: Path) -> int:
    with closing(connect_history_database(path, initialize=False)) as connection:
        metadata = relation_stream_metadata(connection)
        return int(connection.execute(
            "SELECT COUNT(*) FROM (SELECT c.trigger_generation_key,c.peer_generation_key "
            "FROM relation_coverage c JOIN relation_generation_keys t ON t.generation_key=c.trigger_generation_key "
            "JOIN relation_generation_keys p ON p.generation_key=c.peer_generation_key "
            "JOIN catalog_aliases ta ON ta.source_id=t.source_id JOIN catalog_aliases pa ON pa.source_id=p.source_id "
            "WHERE c.terminal_state='complete' AND c.relation_input_epoch=? "
            "AND c.relation_universe_digest=? "
            "AND ta.source_type='pdf' AND pa.source_type='pdf' "
            "AND ta.archived=0 AND ta.studied=1 AND pa.archived=0 AND pa.studied=1 "
            "AND ta.artifact_generation=t.generation AND ta.source_fingerprint=t.source_fingerprint "
            "AND pa.artifact_generation=p.generation AND pa.source_fingerprint=p.source_fingerprint "
            "GROUP BY c.trigger_generation_key,c.peer_generation_key)",
            (metadata[4], relation_digest_bytes(metadata[5])),
        ).fetchone()[0])
