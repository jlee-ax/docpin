from __future__ import annotations

import hashlib
import os
import sqlite3
import threading
from pathlib import Path
from typing import Final

from scripts.file_lock import lock_exclusive, open_lock_file, unlock
from paper_agent.history import HistoryStore, HistoryStoreError, _HISTORY_WRITE_LOCK
from paper_agent.history_capacity_policy import HistoryCapacityPolicy, require_history_capacity_policy
from paper_agent.history_authority_manifest import (
    MANIFEST_NAME,
    artifact_record,
    encoded,
    initial_manifest,
    load_manifest,
    save_manifest,
    write_initial_manifest,
)
from paper_agent.history_sqlite_safety import restore_history_database, sqlite_authority_snapshot
from paper_agent.models import JsonObject

SQLITE_NAME: Final = "history.sqlite3"
BACKUP_NAME: Final = "history.backup.sqlite3"
RESET_NAMES: Final = (".research-reset.json", ".research-reset-trash")
AUXILIARY_FILES: Final = {
    "exact_lens": "history.lens.sqlite3",
    "display_projection": "history.projection.sqlite3",
}
AUTHORITY_LOCK_NAME: Final = ".history-authority.lock"
AUTHORITY_LOCK: Final = threading.RLock()


class _AuthorityThreadState(threading.local):
    """Track same-thread nesting while one OS file lock remains held."""

    def __init__(self) -> None:
        self.depth = 0
        self.lock_path: Path | None = None


_AUTHORITY_THREAD_STATE: Final = _AuthorityThreadState()


class _AuthorityWriteLock:
    __slots__ = (
        "lock_path",
        "descriptor",
        "file_locked",
        "history_locked",
        "state_entered",
        "thread_locked",
    )

    def __init__(self, root: Path) -> None:
        self.lock_path = Path(root).parent / AUTHORITY_LOCK_NAME
        self.descriptor = -1
        self.file_locked = self.history_locked = self.state_entered = self.thread_locked = False

    def __enter__(self) -> None:
        AUTHORITY_LOCK.acquire()
        self.thread_locked = True
        try:
            state = _AUTHORITY_THREAD_STATE
            if state.depth:
                if state.lock_path != self.lock_path:
                    raise HistoryStoreError("history_database_locked")
                state.depth += 1
                self.state_entered = True
            else:
                self.lock_path.parent.mkdir(parents=True, exist_ok=True)
                self.descriptor = open_lock_file(self.lock_path)
                lock_exclusive(self.descriptor)
                self.file_locked = True
                state.depth = 1
                state.lock_path = self.lock_path
                self.state_entered = True
            _HISTORY_WRITE_LOCK.acquire()
            self.history_locked = True
        except HistoryStoreError:
            self._release()
            raise
        except OSError:
            self._release()
            raise HistoryStoreError("history_database_locked") from None

    def _release(self) -> None:
        if self.history_locked:
            _HISTORY_WRITE_LOCK.release()
            self.history_locked = False
        outermost = False
        if self.state_entered:
            state = _AUTHORITY_THREAD_STATE
            state.depth -= 1
            outermost = state.depth == 0
            if outermost:
                state.lock_path = None
            self.state_entered = False
        if outermost and self.file_locked:
            try:
                unlock(self.descriptor)
            except OSError:
                pass
            self.file_locked = False
        if self.descriptor >= 0:
            os.close(self.descriptor)
            self.descriptor = -1
        if self.thread_locked:
            AUTHORITY_LOCK.release()
            self.thread_locked = False

    def __exit__(self, _error_type: object, _error: object, _traceback: object) -> bool:
        self._release()
        return False


def authority_write_lock(root: Path) -> _AuthorityWriteLock:
    return _AuthorityWriteLock(root)


def state_identity(state: JsonObject) -> tuple[int, str]:
    knowledge = state.get("knowledge")
    if not isinstance(knowledge, dict) or not isinstance(knowledge.get("revision"), int):
        raise HistoryStoreError("history_artifact_invalid")
    return int(knowledge["revision"]), hashlib.sha256(encoded(state)).hexdigest()


def authority_paths(root: Path) -> tuple[Path, Path, Path, Path]:
    base = Path(root)
    return base / MANIFEST_NAME, base / "history.json", base / SQLITE_NAME, base / BACKUP_NAME


def assert_reset_clear(root: Path) -> None:
    parent = Path(root).parent
    if any((parent / name).exists() or (parent / name).is_symlink() for name in RESET_NAMES):
        raise HistoryStoreError("history_reset_recovery_required")


def json_identity(
    path: Path,
    capacity_policy: HistoryCapacityPolicy | None = None,
) -> tuple[int, str]:
    if path.is_symlink():
        raise HistoryStoreError("history_artifact_invalid")
    return state_identity(HistoryStore(path, capacity_policy=capacity_policy).load())


def _file_digest(path: Path) -> str:
    if not path.is_file() or path.is_symlink():
        return ""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sqlite_artifacts(artifacts: JsonObject, snapshot: JsonObject) -> JsonObject:
    updated = dict(artifacts)
    updated["sqlite_canonical"] = artifact_record("ready", str(snapshot["canonical_digest"]))
    updated["relation_queue"] = artifact_record("ready", str(snapshot["relation_queue_digest"]))
    updated["relation_coverage"] = artifact_record("ready", str(snapshot["relation_coverage_digest"]))
    updated["checkpoints"] = artifact_record("ready", str(snapshot["checkpoint_digest"]))
    return updated


def _refresh_auxiliary(root: Path, artifacts: JsonObject) -> JsonObject:
    updated = dict(artifacts)
    for role, name in AUXILIARY_FILES.items():
        record = updated[role]
        if record["status"] == "ready" and _file_digest(Path(root) / name) != record["digest"]:
            updated[role] = artifact_record("stale", str(record["digest"]))
    return updated


def initialize_history_authority(
    root: Path,
    *,
    capacity_policy: HistoryCapacityPolicy | None = None,
) -> JsonObject:
    policy = require_history_capacity_policy(capacity_policy)
    with authority_write_lock(root):
        assert_reset_clear(root)
        manifest_path, json_path, sqlite_path, backup_path = authority_paths(root)
        root_path = Path(root)
        root_path.mkdir(parents=True, exist_ok=True)
        candidates = [sqlite_path, backup_path, *(root_path / name for name in AUXILIARY_FILES.values())]
        candidates.extend(Path(f"{sqlite_path}{suffix}") for suffix in ("-wal", "-shm", "-journal"))
        if manifest_path.exists() or manifest_path.is_symlink() or any(
            path.exists() or path.is_symlink() for path in candidates
        ):
            raise HistoryStoreError("history_authority_initialization_ambiguous")
        revision, digest = json_identity(json_path, policy)
        return write_initial_manifest(manifest_path, initial_manifest(revision, digest))


def recover_locked(
    root: Path,
    capacity_policy: HistoryCapacityPolicy | None = None,
) -> JsonObject:
    policy = require_history_capacity_policy(capacity_policy)
    assert_reset_clear(root)
    manifest_path, json_path, sqlite_path, backup_path = authority_paths(root)
    manifest = load_manifest(manifest_path)
    if manifest["authority"] == "sqlite" and sqlite_path.is_file() and not sqlite_path.is_symlink():
        try:
            connection = sqlite3.connect(f"file:{sqlite_path}?mode=rw", uri=True)
            try:
                row = connection.execute(
                    "SELECT value FROM schema_meta WHERE key='schema_version'"
                ).fetchone()
            finally:
                connection.close()
            from paper_agent.history_sqlite_migrations import SQLITE_SCHEMA_VERSION

            if row is not None and str(row[0]) != SQLITE_SCHEMA_VERSION:
                from paper_agent.history_sqlite import connect_history_database

                migrated = connect_history_database(sqlite_path)
                migrated.close()
        except sqlite3.Error:
            pass
    sequence = int(manifest["sequence"])
    artifacts = dict(manifest["artifacts"])
    if manifest["phase"] == "activating":
        revision, digest = json_identity(json_path, policy)
        manifest = {
            **manifest,
            "authority": "json",
            "phase": "steady",
            "sqlite_written": False,
            "revision": revision,
            "authoritative_digest": digest,
            "json_foundation_digest": digest,
        }
        artifacts["json_authority"] = artifact_record("ready", digest)
    if manifest["authority"] == "json":
        revision, digest = json_identity(json_path, policy)
        artifacts["json_authority"] = artifact_record("ready", digest)
        if artifacts["sqlite_canonical"]["status"] == "ready":
            shadow_locked = False
            try:
                shadow = sqlite_authority_snapshot(sqlite_path, capacity_policy=policy)
            except HistoryStoreError as error:
                if error.code in {"history_artifact_unsafe", "history_schema_unsupported"}:
                    raise
                shadow_locked = error.code in {"history_database_locked", "history_database_unavailable"}
                shadow = None
            if not shadow_locked and (
                shadow is None
                or shadow["canonical_digest"] != digest
                or shadow["authority_digest"] != manifest["sqlite_foundation_digest"]
            ):
                for role in ("sqlite_canonical", "relation_queue", "relation_coverage", "checkpoints"):
                    artifacts[role] = artifact_record("stale", str(artifacts[role]["digest"]))
        refreshed = {
            **manifest,
            "revision": revision,
            "authoritative_digest": digest,
            "json_foundation_digest": digest,
        }
    else:
        refreshed, artifacts = _recover_sqlite(
            manifest,
            artifacts,
            json_path=json_path,
            sqlite_path=sqlite_path,
            backup_path=backup_path,
            capacity_policy=policy,
        )
    refreshed = {**refreshed, "artifacts": _refresh_auxiliary(root, artifacts)}
    return manifest if refreshed == manifest else save_manifest(manifest_path, refreshed, sequence)


def _recover_sqlite(
    manifest: JsonObject,
    artifacts: JsonObject,
    *,
    json_path: Path,
    sqlite_path: Path,
    backup_path: Path,
    capacity_policy: HistoryCapacityPolicy,
) -> tuple[JsonObject, JsonObject]:
    try:
        snapshot = sqlite_authority_snapshot(sqlite_path, capacity_policy=capacity_policy)
    except HistoryStoreError as error:
        if error.code in {
            "history_artifact_unsafe", "history_database_locked",
            "history_database_unavailable", "history_schema_unsupported",
        }:
            raise
        if error.code not in {"history_artifact_corrupt", "history_artifact_missing"}:
            raise
        if not manifest["sqlite_written"]:
            revision, digest = json_identity(json_path, capacity_policy)
            if digest != manifest["json_foundation_digest"]:
                raise HistoryStoreError("history_authority_unrecoverable") from None
            artifacts["json_authority"] = artifact_record("ready", digest)
            for role in ("sqlite_canonical", "relation_queue", "relation_coverage", "checkpoints"):
                artifacts[role] = artifact_record("stale", str(artifacts[role]["digest"]))
            return {
                **manifest,
                "authority": "json",
                "phase": "steady",
                "revision": revision,
                "authoritative_digest": digest,
            }, artifacts
        if artifacts["backup"]["status"] != "ready":
            raise HistoryStoreError("history_authority_unrecoverable") from None
        backup = sqlite_authority_snapshot(backup_path, capacity_policy=capacity_policy)
        if (
            backup["recovery_digest"] != artifacts["backup"]["digest"]
            or backup["authority_digest"] != manifest["authoritative_digest"]
        ):
            raise HistoryStoreError("history_backup_mismatch") from None
        restore_history_database(backup_path, sqlite_path)
        snapshot = sqlite_authority_snapshot(sqlite_path, capacity_policy=capacity_policy)
        if (
            snapshot["recovery_digest"] != artifacts["backup"]["digest"]
            or snapshot["authority_digest"] != manifest["authoritative_digest"]
        ):
            raise HistoryStoreError("history_backup_mismatch") from None
    changed = snapshot["authority_digest"] != manifest["authoritative_digest"]
    checkpoint_changed = (
        artifacts["checkpoints"]["status"] == "ready"
        and artifacts["checkpoints"]["digest"] != snapshot["checkpoint_digest"]
    )
    artifacts = sqlite_artifacts(artifacts, snapshot)
    if changed or checkpoint_changed:
        artifacts["json_authority"] = artifact_record("stale", str(manifest["json_foundation_digest"]))
    if artifacts["backup"]["status"] == "ready" and artifacts["backup"]["digest"] != snapshot["recovery_digest"]:
        artifacts["backup"] = artifact_record("stale", str(artifacts["backup"]["digest"]))
    return {
        **manifest,
        "sqlite_written": bool(manifest["sqlite_written"] or changed or checkpoint_changed),
        "revision": snapshot["revision"],
        "authoritative_digest": snapshot["authority_digest"],
        "sqlite_foundation_digest": snapshot["authority_digest"],
    }, artifacts


def recover_history_authority(
    root: Path,
    *,
    capacity_policy: HistoryCapacityPolicy | None = None,
) -> JsonObject:
    policy = require_history_capacity_policy(capacity_policy)
    with authority_write_lock(root):
        return recover_locked(root, policy)
