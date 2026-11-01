from __future__ import annotations

import sqlite3
from pathlib import Path

from paper_agent.history import HistoryStoreError, _source_id
from paper_agent.history_relation_store import (
    active_terminal_count,
    advance_cursor,
    begin_cursor,
    coverage_complete,
    covered_peer_identities,
    finish_cursor,
    invalidate_source_coverage,
    load_cursor,
)
from paper_agent.history_relation_streams import (
    CURRENT_SHARD,
    FRONTIER_LIMIT,
    PEER_SHARD,
    SCOUTS_PER_SLICE,
    eligible_relation_peers,
    eligible_relation_sources,
    open_relation_streams,
    relation_dimensions,
    relation_scope,
    relation_slice,
    relation_source,
    relation_stream_metadata,
    scope_identity,
)
from paper_agent.history_relation_input_epoch import relation_digest_bytes
from paper_agent.models import JsonObject


def _cursor(
    canonical: sqlite3.Connection,
    metadata: tuple[int, int, int, int, int, str],
    cursor_id: str,
) -> tuple[sqlite3.Row, JsonObject]:
    row = load_cursor(canonical, cursor_id)
    if row is None:
        raise HistoryStoreError("history_relation_cursor_missing")
    if relation_stream_metadata(canonical) != metadata:
        raise HistoryStoreError("stale_relation_cursor")
    try:
        scope = relation_scope(
            canonical, metadata, str(row["trigger_source_id"]), str(row["peer_source_id"]),
            str(row["cursor_state"]),
        )
    except HistoryStoreError as error:
        if error.code == "history_relation_source_ineligible":
            raise HistoryStoreError("stale_relation_cursor") from None
        raise
    if bytes(row["relation_universe_digest"]) != relation_digest_bytes(
        str(scope["relation_universe_digest"])
    ) or any(
        row[key] != value
        for key, value in scope.items()
        if key != "relation_universe_digest"
    ) or scope_identity(scope) != cursor_id:
        raise HistoryStoreError("stale_relation_cursor")
    return row, scope


def _start(
    canonical: sqlite3.Connection,
    lens: sqlite3.Connection,
    metadata: tuple[int, int, int, int, int, str],
    trigger_source_id: str,
    peer_source_id: str,
    phase: str,
) -> str:
    if relation_stream_metadata(canonical) != metadata:
        raise HistoryStoreError("stale_relation_cursor")
    scope = relation_scope(canonical, metadata, trigger_source_id, peer_source_id, phase)
    relation_dimensions(lens, scope)
    return "" if coverage_complete(canonical, scope) else begin_cursor(canonical, scope, metadata)


def _next_slice(
    canonical: sqlite3.Connection,
    lens: sqlite3.Connection,
    metadata: tuple[int, int, int, int, int, str],
    cursor_id: str,
) -> JsonObject:
    row, scope = _cursor(canonical, metadata, cursor_id)
    payload = relation_slice(lens, scope, int(row["scout_index"]))
    _cursor(canonical, metadata, cursor_id)
    return {"cursor_id": cursor_id, **payload}


def _advance(
    canonical: sqlite3.Connection,
    lens: sqlite3.Connection,
    metadata: tuple[int, int, int, int, int, str],
    cursor_id: str,
    next_scout_index: int,
) -> None:
    row, scope = _cursor(canonical, metadata, cursor_id)
    current_shards, peer_shards, total = relation_dimensions(lens, scope)
    expected = min(total, int(row["scout_index"]) + SCOUTS_PER_SLICE)
    if isinstance(next_scout_index, bool) or next_scout_index != expected:
        raise HistoryStoreError("history_relation_cursor_invalid")
    current, peer = divmod(next_scout_index, peer_shards) if next_scout_index < total else (current_shards, 0)
    advance_cursor(canonical, cursor_id, current, peer, next_scout_index)


def _finish(
    canonical: sqlite3.Connection,
    lens: sqlite3.Connection,
    metadata: tuple[int, int, int, int, int, str],
    cursor_id: str,
) -> bool:
    row, scope = _cursor(canonical, metadata, cursor_id)
    if int(row["scout_index"]) != relation_dimensions(lens, scope)[2]:
        raise HistoryStoreError("history_relation_coverage_incomplete")
    return finish_cursor(canonical, row, metadata)


class RelationCoverage:
    __slots__ = ("canonical_path", "lens_path")

    def __init__(self, canonical_path: Path, lens_path: Path) -> None:
        self.canonical_path, self.lens_path = Path(canonical_path), Path(lens_path)

    def _open(self) -> tuple[sqlite3.Connection, sqlite3.Connection, tuple[int, int, int, int, int, str]]:
        return open_relation_streams(self.canonical_path, self.lens_path)

    def eligible_peers(self, trigger_source_id: str) -> list[str]:
        canonical, lens, metadata = self._open()
        try:
            peers = eligible_relation_peers(canonical, lens, trigger_source_id)
            if relation_stream_metadata(canonical) != metadata:
                raise HistoryStoreError("stale_relation_cursor")
            return peers
        finally:
            canonical.close()
            lens.close()

    def pending_peers(self, trigger_source_id: str) -> list[str]:
        canonical, lens, metadata = self._open()
        try:
            trigger = relation_source(canonical, trigger_source_id)
            peers = eligible_relation_sources(canonical, lens, trigger_source_id)
            covered = covered_peer_identities(canonical, trigger, metadata)
            pending = [str(peer["source_id"]) for peer in peers if (
                str(peer["source_id"]), str(peer["generation"]), str(peer["fingerprint"]),
            ) not in covered]
            if relation_stream_metadata(canonical) != metadata:
                raise HistoryStoreError("stale_relation_cursor")
            return pending
        finally:
            canonical.close()
            lens.close()

    def residual_status(self, trigger_source_id: str) -> JsonObject:
        canonical, lens, metadata = self._open()
        try:
            trigger = relation_source(canonical, trigger_source_id)
            peers = eligible_relation_sources(canonical, lens, trigger_source_id)
            covered = covered_peer_identities(canonical, trigger, metadata)
            complete = sum(
                (
                    str(peer["source_id"]),
                    str(peer["generation"]),
                    str(peer["fingerprint"]),
                ) in covered
                for peer in peers
            )
            if relation_stream_metadata(canonical) != metadata:
                raise HistoryStoreError("stale_relation_cursor")
            return {
                "generation": metadata[4],
                "residual_total": len(peers),
                "residual_complete": complete,
                "residual_pending": len(peers) - complete,
            }
        finally:
            canonical.close()
            lens.close()

    def start(self, trigger_source_id: str, peer_source_id: str, phase: str) -> str:
        canonical, lens, metadata = self._open()
        try:
            with canonical:
                canonical.execute("BEGIN IMMEDIATE")
                return _start(canonical, lens, metadata, trigger_source_id, peer_source_id, phase)
        except sqlite3.Error:
            raise HistoryStoreError("history_write_failed") from None
        finally:
            canonical.close()
            lens.close()

    def next_slice(self, cursor_id: str) -> JsonObject:
        canonical, lens, metadata = self._open()
        try:
            return _next_slice(canonical, lens, metadata, cursor_id)
        finally:
            canonical.close()
            lens.close()

    def advance(self, cursor_id: str, next_scout_index: int) -> None:
        canonical, lens, metadata = self._open()
        try:
            with canonical:
                canonical.execute("BEGIN IMMEDIATE")
                _advance(canonical, lens, metadata, cursor_id, next_scout_index)
        except sqlite3.Error:
            raise HistoryStoreError("history_write_failed") from None
        finally:
            canonical.close()
            lens.close()

    def finish(self, cursor_id: str) -> bool:
        canonical, lens, metadata = self._open()
        try:
            with canonical:
                canonical.execute("BEGIN IMMEDIATE")
                return _finish(canonical, lens, metadata, cursor_id)
        except sqlite3.Error:
            raise HistoryStoreError("history_write_failed") from None
        finally:
            canonical.close()
            lens.close()

    def invalidate_source(self, source_id: str) -> int:
        try:
            return invalidate_source_coverage(self.canonical_path, _source_id(source_id))
        except sqlite3.Error:
            raise HistoryStoreError("history_write_failed") from None

    def terminal_count(self) -> int:
        return active_terminal_count(self.canonical_path)
