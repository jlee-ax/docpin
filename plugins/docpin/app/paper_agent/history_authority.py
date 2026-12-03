from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections.abc import Callable
from collections.abc import Mapping
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Literal

from paper_agent.history import HistoryStore, HistoryStoreError, _HISTORY_WRITE_LOCK
from paper_agent.history_capacity_policy import (
    FROZEN_MANIFEST_SHA256,
    FROZEN_RECEIPT_SHA256,
    HistoryCapacityPolicy,
    default_history_capacity_policy,
    load_released_history_capacity_policy,
    require_history_capacity_policy,
)
from paper_agent.history_authority_manifest import ARTIFACT_ROLES, artifact_record, encoded, load_manifest, save_manifest
from paper_agent.history_authority_state import (
    AUTHORITY_LOCK,
    authority_write_lock,
    assert_reset_clear,
    authority_paths,
    initialize_history_authority,
    json_identity,
    recover_history_authority,
    recover_locked,
    sqlite_artifacts,
    state_identity,
)
from paper_agent.history_sqlite import (
    DEFAULT_BYTE_BUDGET,
    SQLiteHistoryStore,
    connect_history_database,
    import_history_state,
)
from paper_agent.history_relation_input_epoch import refresh_relation_identity, relation_metadata
from paper_agent.history_projection import HistoryProjection, build_history_projection
from paper_agent.history_sqlite_lens_build import (
    build_history_lenses,
    canonical_metadata,
    load_source_identity_rows,
    source_identity_digest,
)
from paper_agent.history_sqlite_lenses import SQLiteHistoryLenses
from paper_agent.history_sqlite_safety import (
    WriteBudget,
    backup_history_database,
    file_write_admission,
    sqlite_authority_snapshot,
    sqlite_write_admission,
)
from paper_agent.models import JsonObject


CanonicalHistoryMode = Literal["json", "sqlite_shadow", "sqlite"]
RelationHistoryMode = Literal["legacy_full", "sqlite_exact"]
AnswerHistoryMode = Literal["legacy_full", "sqlite_full_reassembly"]
UiHistoryMode = Literal["legacy_full", "sqlite_projection"]

HISTORY_CUTOVER_ENV: Final = {
    "canonical_authority": "DOCPIN_HISTORY_CANONICAL_AUTHORITY",
    "relation_transport": "DOCPIN_HISTORY_RELATION_TRANSPORT",
    "history_answer_navigation": "DOCPIN_HISTORY_ANSWER_NAVIGATION",
    "ui_projection": "DOCPIN_HISTORY_UI_PROJECTION",
}
HISTORY_CUTOVER_RECEIPT_ENV: Final = "DOCPIN_HISTORY_CUTOVER_RECEIPT"
ACTIVE_CUTOVER_NAME: Final = "history.cutover.json"
RELEASE_CUTOVER_PATH: Final = Path(__file__).with_name("history_release.json")
FROZEN_RUNTIME_MANIFEST_SHA256: Final = "2db55ac3b1d8baf6be73cc6ba8d60dc52b363600469ad7dc9ae350aa1e8c7629"
MAX_CUTOVER_RECEIPT_BYTES: Final = 64 * 1024
CUTOVER_RUNTIME_FILES: Final = (
    "server.py",
    "agent_settings.py",
    "index.html",
    "assets/history-priorities.js",
    "paper_agent/history_foundations.py",
    "paper_agent/foundation_scope.py",
    "paper_agent/foundation_input_revision.json",
    "scripts/foundation_recovery_import.py",
    "scripts/foundation_scope_import.py",
    "scripts/pi_history_foundations.py",
    "extensions/additional-context.js",
    "extensions/docpin-client.js",
    "extensions/evidence-resolver-schema.js",
    "extensions/history-mode.js",
    "extensions/history-answer.js",
    "extensions/history-retention.js",
    "extensions/history-originals.js",
    "extensions/history-local-search-hint.js",
    "extensions/history-support-usage.js",
    "extensions/history-citation-presentation.js",
    "extensions/history-relation-checkpoints.js",
    "extensions/external-sources.js",
    "extensions/paper-research-companion.js",
    "extensions/pi-agent-orchestrator.js",
    "extensions/reasoning-policy.js",
    "extensions/source-coverage.js",
    "extensions/review-references.js",
    "extensions/scholarly-search.js",
    "extensions/semantic-spine-builder.js",
    "extensions/spine-execution-gate.js",
    "skills/paper-research-companion/SKILL.md",
    "scripts/additional_context.py",
    "scripts/live_research_progress.py",
    "scripts/codex_loop.py",
    "scripts/file_lock.py",
    "scripts/windows_process.py",
    "scripts/pi_docpin_harness.py",
    "scripts/pi_agent_control.py",
    "scripts/pi_docpin_client.py",
    "scripts/pi_spine_builder.py",
    "scripts/pi_event_trace.py",
    "scripts/pi_history_trace.py",
    "scripts/pi_research_companion.py",
    "scripts/pi_resident_rpc.py",
    "scripts/pi_rpc_turn.py",
    "scripts/pi_runtime.py",
    "scripts/pi_stage_metrics.py",
    "scripts/pi_worker.py",
    "paper_agent/history.py",
    "paper_agent/history_answer.py",
    "paper_agent/history_answer_journal.py",
    "paper_agent/history_retention.py",
    "paper_agent/history_authority.py",
    "paper_agent/history_authority_manifest.py",
    "paper_agent/history_authority_state.py",
    "paper_agent/history_batch.py",
    "paper_agent/semantic_spine.py",
    "paper_agent/history_capacity_policy.py",
    "paper_agent/history_jobs.py",
    "paper_agent/history_memory.py",
    "paper_agent/research_context.py",
    "paper_agent/history_projection.py",
    "paper_agent/history_priorities.py",
    "paper_agent/history_projection_drilldown.py",
    "paper_agent/history_relation_checkpoints.py",
    "paper_agent/history_relation_checkpoint_types.py",
    "paper_agent/history_relation_coverage.py",
    "paper_agent/history_relation_input_epoch.py",
    "paper_agent/history_relation_store.py",
    "paper_agent/history_relation_streams.py",
    "paper_agent/history_semantic_epoch.py",
    "paper_agent/history_sqlite.py",
    "paper_agent/history_sqlite_graph_mutations.py",
    "paper_agent/history_sqlite_import.py",
    "paper_agent/history_sqlite_lens_build.py",
    "paper_agent/history_sqlite_lenses.py",
    "paper_agent/history_sqlite_migrations.py",
    "paper_agent/history_sqlite_mutations.py",
    "paper_agent/history_sqlite_rows.py",
    "paper_agent/history_sqlite_safety.py",
    "paper_agent/history_sqlite_schema.sql",
    "paper_agent/history_sqlite_sync.py",
)


@dataclass(frozen=True, slots=True)
class HistoryCutoverModes:
    canonical_authority: CanonicalHistoryMode = "json"
    relation_transport: RelationHistoryMode = "legacy_full"
    history_answer_navigation: AnswerHistoryMode = "legacy_full"
    ui_projection: UiHistoryMode = "legacy_full"

    def __post_init__(self) -> None:
        if (
            self.canonical_authority not in {"json", "sqlite_shadow", "sqlite"}
            or self.relation_transport not in {"legacy_full", "sqlite_exact"}
            or self.history_answer_navigation not in {"legacy_full", "sqlite_full_reassembly"}
            or self.ui_projection not in {"legacy_full", "sqlite_projection"}
        ):
            raise HistoryStoreError("history_cutover_invalid")

    def to_json(self) -> JsonObject:
        return {
            "canonical_authority": self.canonical_authority,
            "relation_transport": self.relation_transport,
            "history_answer_navigation": self.history_answer_navigation,
            "ui_projection": self.ui_projection,
        }


DEFAULT_HISTORY_CUTOVER: Final = HistoryCutoverModes()
PRODUCTION_HISTORY_CUTOVER: Final = HistoryCutoverModes(
    canonical_authority="sqlite",
    relation_transport="sqlite_exact",
    history_answer_navigation="sqlite_full_reassembly",
    ui_projection="sqlite_projection",
)


def _artifact_digest(path: Path) -> str:
    target = Path(path)
    if not target.is_file() or target.is_symlink():
        return ""
    digest = hashlib.sha256()
    with target.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _cutover_modes(values: Mapping[str, str]) -> HistoryCutoverModes:
    return HistoryCutoverModes(
        canonical_authority=values.get(HISTORY_CUTOVER_ENV["canonical_authority"], "json"),
        relation_transport=values.get(HISTORY_CUTOVER_ENV["relation_transport"], "legacy_full"),
        history_answer_navigation=values.get(
            HISTORY_CUTOVER_ENV["history_answer_navigation"],
            "legacy_full",
        ),
        ui_projection=values.get(HISTORY_CUTOVER_ENV["ui_projection"], "legacy_full"),
    )


def _cutover_manifest(
    root: Path,
    modes: HistoryCutoverModes,
    capacity_policy: HistoryCapacityPolicy | None = None,
) -> JsonObject:
    base = Path(root)
    manifest = recover_history_authority(base, capacity_policy=capacity_policy)
    artifacts = manifest["artifacts"]
    exact_required = (
        modes.relation_transport == "sqlite_exact"
        or modes.history_answer_navigation == "sqlite_full_reassembly"
        or modes.ui_projection == "sqlite_projection"
    )
    sqlite_required = modes.canonical_authority != "json" or exact_required
    if not isinstance(artifacts, dict) or manifest["phase"] != "steady":
        raise HistoryStoreError("history_cutover_invalid")
    canonical = modes.canonical_authority
    if (
        canonical == "json" and manifest["authority"] != "json"
        or canonical == "sqlite_shadow" and (
            manifest["authority"] != "json"
            or artifacts["sqlite_canonical"]["status"] != "ready"
        )
        or canonical == "sqlite" and (
            manifest["authority"] != "sqlite"
            or artifacts["sqlite_canonical"]["status"] != "ready"
        )
        or sqlite_required and artifacts["sqlite_canonical"]["status"] != "ready"
        or exact_required and artifacts["exact_lens"]["status"] != "ready"
        or modes.ui_projection == "sqlite_projection"
        and artifacts["display_projection"]["status"] != "ready"
    ):
        raise HistoryStoreError("history_cutover_invalid")
    try:
        if exact_required:
            lens_path = base / "history.lens.sqlite3"
            if _artifact_digest(lens_path) != artifacts["exact_lens"]["digest"]:
                raise HistoryStoreError("history_cutover_invalid")
            SQLiteHistoryLenses(base / "history.sqlite3", lens_path).graph_page(limit=1)
        if modes.ui_projection == "sqlite_projection":
            projection_path = base / "history.projection.sqlite3"
            if _artifact_digest(projection_path) != artifacts["display_projection"]["digest"]:
                raise HistoryStoreError("history_cutover_invalid")
            HistoryProjection(base / "history.sqlite3", projection_path).overview()
    except HistoryStoreError:
        raise HistoryStoreError("history_cutover_invalid") from None
    return manifest


def _cutover_runtime_digest() -> str:
    repository = Path(__file__).resolve().parents[1]
    digest = hashlib.sha256()
    for relative in CUTOVER_RUNTIME_FILES:
        path = repository / relative
        if not path.is_file() or path.is_symlink():
            raise HistoryStoreError("history_cutover_invalid")
        digest.update(relative.encode("ascii"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def history_cutover_receipt(
    root: Path,
    modes: HistoryCutoverModes,
    *,
    capacity_policy: HistoryCapacityPolicy | None = None,
) -> JsonObject:
    manifest = _cutover_manifest(root, modes, capacity_policy)
    return {
        "schema": 1,
        "status": "candidate",
        "automatic_activation": False,
        "measurement_contract_sha256": FROZEN_MANIFEST_SHA256,
        "measurement_receipt_sha256": FROZEN_RECEIPT_SHA256,
        "runtime_manifest_sha256": FROZEN_RUNTIME_MANIFEST_SHA256,
        "runtime_snapshot_sha256": _cutover_runtime_digest(),
        "authority_manifest_sha256": hashlib.sha256(encoded(manifest)).hexdigest(),
        "authority_snapshot": {
            "sequence": manifest["sequence"],
            "authority": manifest["authority"],
            "phase": manifest["phase"],
            "sqlite_written": manifest["sqlite_written"],
            "revision": manifest["revision"],
            "authoritative_digest": manifest["authoritative_digest"],
        },
        "modes": modes.to_json(),
    }


def load_history_cutover(root: Path, values: Mapping[str, str]) -> HistoryCutoverModes:
    modes = _cutover_modes(values)
    manifest_path = Path(root) / "history.authority.json"
    if modes == DEFAULT_HISTORY_CUTOVER:
        if manifest_path.exists() or manifest_path.is_symlink():
            manifest = load_manifest(manifest_path)
            if manifest["authority"] != "json" or manifest["phase"] != "steady":
                raise HistoryStoreError("history_cutover_invalid")
        return modes
    receipt_path = Path(values.get(HISTORY_CUTOVER_RECEIPT_ENV, ""))
    if not receipt_path.is_file() or receipt_path.is_symlink():
        raise HistoryStoreError("history_cutover_invalid")
    try:
        raw = receipt_path.read_bytes()
        if len(raw) > MAX_CUTOVER_RECEIPT_BYTES:
            raise HistoryStoreError("history_cutover_invalid")
        receipt = json.loads(raw)
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise HistoryStoreError("history_cutover_invalid") from None
    expected = history_cutover_receipt(root, modes)
    if not isinstance(receipt, dict) or receipt != expected:
        raise HistoryStoreError("history_cutover_invalid")
    return modes


def _read_cutover_json(path: Path) -> JsonObject:
    target = Path(path)
    if not target.is_file() or target.is_symlink():
        raise HistoryStoreError("history_cutover_invalid")
    try:
        raw = target.read_bytes()
        if len(raw) > MAX_CUTOVER_RECEIPT_BYTES:
            raise HistoryStoreError("history_cutover_invalid")
        value = json.loads(raw)
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise HistoryStoreError("history_cutover_invalid") from None
    if not isinstance(value, dict):
        raise HistoryStoreError("history_cutover_invalid")
    return value


def _write_cutover_json(path: Path, value: JsonObject) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp")
    try:
        with temporary.open("wb") as handle:
            handle.write(encoded(value))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def _active_cutover_receipt(
    status: str,
    modes: HistoryCutoverModes,
    capacity_policy: HistoryCapacityPolicy,
) -> JsonObject:
    if status not in {"activating", "active"}:
        raise HistoryStoreError("history_cutover_invalid")
    policy = require_history_capacity_policy(capacity_policy)
    if modes != PRODUCTION_HISTORY_CUTOVER or policy.mode != "production-scale":
        raise HistoryStoreError("history_cutover_invalid")
    return {
        "schema": 1,
        "status": status,
        "modes": modes.to_json(),
        "capacity": {
            "mode": policy.mode,
            "nodes": policy.node_limit,
            "edges": policy.edge_limit,
            "measurement_contract_sha256": policy.manifest_sha256,
            "measurement_receipt_sha256": policy.receipt_sha256,
        },
    }


def _released_policy(value: JsonObject) -> HistoryCapacityPolicy:
    capacity = value.get("capacity")
    if not isinstance(capacity, dict):
        raise HistoryStoreError("history_cutover_invalid")
    try:
        policy = load_released_history_capacity_policy(
            str(capacity.get("measurement_contract_sha256") or ""),
            str(capacity.get("measurement_receipt_sha256") or ""),
        )
    except HistoryStoreError:
        raise HistoryStoreError("history_cutover_invalid") from None
    status = str(value.get("status") or "")
    expected = _active_cutover_receipt(status, PRODUCTION_HISTORY_CUTOVER, policy)
    if value != expected:
        raise HistoryStoreError("history_cutover_invalid")
    return policy


def _released_cutover_marker(path: Path) -> HistoryCapacityPolicy:
    value = _read_cutover_json(path)
    gate_digest = value.get("gate_receipt_sha256")
    if (
        value.get("schema") != 1
        or value.get("status") != "approved"
        or value.get("automatic_activation") is not True
        or value.get("modes") != PRODUCTION_HISTORY_CUTOVER.to_json()
        or value.get("runtime_snapshot_sha256") != _cutover_runtime_digest()
        or not isinstance(gate_digest, str)
        or len(gate_digest) != 64
        or any(character not in "0123456789abcdef" for character in gate_digest)
    ):
        raise HistoryStoreError("history_cutover_invalid")
    capacity = value.get("capacity")
    if not isinstance(capacity, dict):
        raise HistoryStoreError("history_cutover_invalid")
    try:
        policy = load_released_history_capacity_policy(
            str(capacity.get("measurement_contract_sha256") or ""),
            str(capacity.get("measurement_receipt_sha256") or ""),
        )
    except HistoryStoreError:
        raise HistoryStoreError("history_cutover_invalid") from None
    if capacity != {
        "mode": policy.mode,
        "nodes": policy.node_limit,
        "edges": policy.edge_limit,
        "measurement_contract_sha256": policy.manifest_sha256,
        "measurement_receipt_sha256": policy.receipt_sha256,
    }:
        raise HistoryStoreError("history_cutover_invalid")
    if value != history_release_marker(gate_digest):
        raise HistoryStoreError("history_cutover_invalid")
    return policy


def history_release_marker(gate_receipt_sha256: str) -> JsonObject:
    if (
        len(gate_receipt_sha256) != 64
        or any(character not in "0123456789abcdef" for character in gate_receipt_sha256)
    ):
        raise HistoryStoreError("history_cutover_invalid")
    policy = load_released_history_capacity_policy(FROZEN_MANIFEST_SHA256, FROZEN_RECEIPT_SHA256)
    capacity = _active_cutover_receipt("active", PRODUCTION_HISTORY_CUTOVER, policy)["capacity"]
    return {
        "schema": 1,
        "status": "approved",
        "automatic_activation": True,
        "gate_receipt_sha256": gate_receipt_sha256,
        "runtime_snapshot_sha256": _cutover_runtime_digest(),
        "modes": PRODUCTION_HISTORY_CUTOVER.to_json(),
        "capacity": capacity,
    }


@dataclass(frozen=True, slots=True)
class HistoryAdmission:
    queue_depth: int
    queue_limit: int
    write_budget: WriteBudget
    capacity_policy: HistoryCapacityPolicy = field(default_factory=default_history_capacity_policy)

    def __post_init__(self) -> None:
        object.__setattr__(self, "capacity_policy", require_history_capacity_policy(self.capacity_policy))


def stage_sqlite_shadow(
    root: Path,
    *,
    byte_budget: int = DEFAULT_BYTE_BUDGET,
    capacity_policy: HistoryCapacityPolicy | None = None,
) -> JsonObject:
    policy = require_history_capacity_policy(capacity_policy)
    with authority_write_lock(root):
        manifest_path, json_path, sqlite_path, _backup = authority_paths(root)
        manifest = recover_locked(root, policy)
        if manifest["authority"] != "json" or manifest["phase"] != "steady":
            raise HistoryStoreError("history_authority_transition_invalid")
        state = HistoryStore(json_path, capacity_policy=policy).load()
        revision, digest = state_identity(state)
        temporary = sqlite_path.with_name(f".{sqlite_path.stem}.next.sqlite3")
        temporary_files = (temporary, *(Path(f"{temporary}{suffix}") for suffix in ("-wal", "-shm", "-journal")))
        for path in temporary_files:
            path.unlink(missing_ok=True)
        try:
            connection = connect_history_database(temporary)
            try:
                import_history_state(
                    connection,
                    state,
                    byte_budget=byte_budget,
                    capacity_policy=policy,
                )
            finally:
                connection.close()
            snapshot = sqlite_authority_snapshot(temporary, capacity_policy=policy)
            if snapshot["canonical_digest"] != digest:
                raise HistoryStoreError("history_shadow_mismatch")
            if any(Path(f"{sqlite_path}{suffix}").exists() for suffix in ("-wal", "-shm", "-journal")):
                raise HistoryStoreError("history_database_busy")
            temporary.replace(sqlite_path)
        finally:
            for path in temporary_files:
                path.unlink(missing_ok=True)
        artifacts = sqlite_artifacts(dict(manifest["artifacts"]), snapshot)
        updated = {
            **manifest,
            "revision": revision,
            "authoritative_digest": digest,
            "json_foundation_digest": digest,
            "sqlite_foundation_digest": snapshot["authority_digest"],
            "artifacts": artifacts,
        }
        return save_manifest(manifest_path, updated, int(manifest["sequence"]))


def _exact_view_required(modes: HistoryCutoverModes) -> bool:
    return (
        modes.relation_transport == "sqlite_exact"
        or modes.history_answer_navigation == "sqlite_full_reassembly"
        or modes.ui_projection == "sqlite_projection"
    )


def _sqlite_view_identity(path: Path) -> tuple[object, ...]:
    connection = connect_history_database(path, initialize=False)
    try:
        return (
            *canonical_metadata(connection),
            *relation_metadata(connection),
            source_identity_digest(load_source_identity_rows(connection)),
        )
    finally:
        connection.close()


def _required_views_ready(manifest: JsonObject, modes: HistoryCutoverModes) -> bool:
    artifacts = manifest["artifacts"]
    assert isinstance(artifacts, dict)
    return (
        not _exact_view_required(modes) or artifacts["exact_lens"]["status"] == "ready"
    ) and (
        modes.ui_projection != "sqlite_projection"
        or artifacts["display_projection"]["status"] == "ready"
    )


def _inactive_artifact(record: JsonObject) -> JsonObject:
    digest = record.get("digest")
    return artifact_record("stale", str(digest)) if isinstance(digest, str) and digest else artifact_record()


def refresh_history_cutover_artifacts(
    root: Path,
    modes: HistoryCutoverModes,
    *,
    capacity_policy: HistoryCapacityPolicy | None = None,
) -> JsonObject:
    policy = require_history_capacity_policy(capacity_policy)
    base = Path(root)
    exact_required = _exact_view_required(modes)
    projection_required = modes.ui_projection == "sqlite_projection"
    with authority_write_lock(base):
        manifest = recover_locked(base, policy)
        if manifest["authority"] == "json" and (
            modes.canonical_authority == "sqlite_shadow" or exact_required
        ):
            manifest = stage_sqlite_shadow(base, capacity_policy=policy)

        artifacts = dict(manifest["artifacts"])
        artifacts["exact_lens"] = artifact_record("pending") if exact_required else _inactive_artifact(
            artifacts["exact_lens"]
        )
        artifacts["display_projection"] = (
            artifact_record("pending")
            if projection_required
            else _inactive_artifact(artifacts["display_projection"])
        )
        manifest = save_manifest(
            base / "history.authority.json",
            {**manifest, "artifacts": artifacts},
            int(manifest["sequence"]),
        )
        if not exact_required:
            return manifest

        canonical_path = base / "history.sqlite3"
        lens_path = base / "history.lens.sqlite3"
        projection_path = base / "history.projection.sqlite3"
        build_history_lenses(canonical_path, lens_path)
        if projection_required:
            build_history_projection(canonical_path, lens_path, projection_path)
        manifest = recover_locked(base, policy)
        artifacts = dict(manifest["artifacts"])
        artifacts["exact_lens"] = artifact_record("ready", _artifact_digest(lens_path))
        if projection_required:
            artifacts["display_projection"] = artifact_record("ready", _artifact_digest(projection_path))
        return save_manifest(
            base / "history.authority.json",
            {**manifest, "artifacts": artifacts},
            int(manifest["sequence"]),
        )


class CutoverHistoryStore(HistoryStore):
    __slots__ = ("root", "modes")

    def __init__(
        self,
        root: Path,
        modes: HistoryCutoverModes,
        *,
        capacity_policy: HistoryCapacityPolicy | None = None,
    ) -> None:
        self.root, self.modes = Path(root), modes
        super().__init__(self.root / "history.json", capacity_policy=capacity_policy)

    def note_source(self, state: JsonObject) -> JsonObject:
        with authority_write_lock(self.root):
            return super().note_source(state)

    def mark_studied(
        self,
        source_id: str,
        metadata: JsonObject,
        *,
        knowledge_patch: JsonObject | None = None,
        operation_id: str = "",
    ) -> JsonObject:
        with authority_write_lock(self.root):
            return super().mark_studied(
                source_id,
                metadata,
                knowledge_patch=knowledge_patch,
                operation_id=operation_id,
            )

    def merge_studied(self, items: list[tuple[JsonObject, JsonObject]]) -> JsonObject:
        with authority_write_lock(self.root):
            return super().merge_studied(items)

    def reconcile(
        self,
        patch: JsonObject,
        *,
        operation_id: str = "",
        support_evidence_allowlist: dict[tuple[str, str], set[str]] | None = None,
    ) -> JsonObject:
        with authority_write_lock(self.root):
            return super().reconcile(
                patch,
                operation_id=operation_id,
                support_evidence_allowlist=support_evidence_allowlist,
            )

    def _set_archived(self, source_id: str, archived: bool) -> JsonObject:
        with authority_write_lock(self.root):
            return super()._set_archived(source_id, archived)

    def _commit(self, state: JsonObject) -> JsonObject:
        result = super()._commit(state)
        refresh_history_cutover_artifacts(self.root, self.modes, capacity_policy=self.capacity_policy)
        return result


class CutoverSQLiteHistoryStore(SQLiteHistoryStore):
    __slots__ = ("root", "modes")

    def __init__(
        self,
        root: Path,
        modes: HistoryCutoverModes,
        *,
        capacity_policy: HistoryCapacityPolicy | None = None,
    ) -> None:
        self.root, self.modes = Path(root), modes
        super().__init__(self.root / "history.sqlite3", capacity_policy=capacity_policy)

    def merge_studied(self, items: list[tuple[JsonObject, JsonObject]]) -> JsonObject:
        with authority_write_lock(self.root):
            return super().merge_studied(items)

    def reconcile(
        self,
        patch: JsonObject,
        *,
        operation_id: str = "",
        support_evidence_allowlist: dict[tuple[str, str], set[str]] | None = None,
        resolve_coverage_support: bool = False,
    ) -> JsonObject:
        with authority_write_lock(self.root):
            return super().reconcile(
                patch,
                operation_id=operation_id,
                support_evidence_allowlist=support_evidence_allowlist,
                resolve_coverage_support=resolve_coverage_support,
            )

    def _mutate(self, action: Callable[[sqlite3.Connection], None]) -> JsonObject:
        with authority_write_lock(self.root):
            exact_required = _exact_view_required(self.modes)
            before = _sqlite_view_identity(self.path) if exact_required else None
            result = super()._mutate(action)
            if exact_required and before != _sqlite_view_identity(self.path):
                refresh_history_cutover_artifacts(self.root, self.modes, capacity_policy=self.capacity_policy)
            else:
                manifest = recover_history_authority(self.root, capacity_policy=self.capacity_policy)
                if not _required_views_ready(manifest, self.modes):
                    refresh_history_cutover_artifacts(self.root, self.modes, capacity_policy=self.capacity_policy)
            return result

    def _commit(self, state: JsonObject) -> JsonObject:
        result = super()._commit(state)
        refresh_history_cutover_artifacts(self.root, self.modes, capacity_policy=self.capacity_policy)
        return result


def history_store_for_cutover(
    root: Path,
    modes: HistoryCutoverModes,
    *,
    capacity_policy: HistoryCapacityPolicy | None = None,
) -> HistoryStore:
    if modes.canonical_authority == "sqlite":
        return CutoverSQLiteHistoryStore(root, modes, capacity_policy=capacity_policy)
    if modes == DEFAULT_HISTORY_CUTOVER:
        return HistoryStore(Path(root) / "history.json", capacity_policy=capacity_policy)
    return CutoverHistoryStore(root, modes, capacity_policy=capacity_policy)


def begin_sqlite_activation(
    root: Path,
    *,
    capacity_policy: HistoryCapacityPolicy | None = None,
) -> JsonObject:
    policy = require_history_capacity_policy(capacity_policy)
    with authority_write_lock(root):
        manifest_path, json_path, sqlite_path, _backup = authority_paths(root)
        manifest = recover_locked(root, policy)
        snapshot = sqlite_authority_snapshot(sqlite_path, capacity_policy=policy)
        if (
            manifest["authority"] != "json"
            or manifest["phase"] != "steady"
            or json_identity(json_path, policy)[1] != snapshot["canonical_digest"]
            or snapshot["authority_digest"] != manifest["sqlite_foundation_digest"]
        ):
            raise HistoryStoreError("history_shadow_mismatch")
        return save_manifest(manifest_path, {**manifest, "phase": "activating"}, int(manifest["sequence"]))


def finish_sqlite_activation(
    root: Path,
    *,
    capacity_policy: HistoryCapacityPolicy | None = None,
) -> JsonObject:
    policy = require_history_capacity_policy(capacity_policy)
    with authority_write_lock(root):
        assert_reset_clear(root)
        manifest_path, json_path, sqlite_path, _backup = authority_paths(root)
        manifest = load_manifest(manifest_path)
        snapshot = sqlite_authority_snapshot(sqlite_path, capacity_policy=policy)
        if (
            manifest["authority"] != "json"
            or manifest["phase"] != "activating"
            or json_identity(json_path, policy)[1] != snapshot["canonical_digest"]
            or snapshot["authority_digest"] != manifest["sqlite_foundation_digest"]
        ):
            raise HistoryStoreError("history_authority_transition_invalid")
        updated = {
            **manifest,
            "authority": "sqlite",
            "phase": "steady",
            "revision": snapshot["revision"],
            "authoritative_digest": snapshot["authority_digest"],
            "artifacts": sqlite_artifacts(dict(manifest["artifacts"]), snapshot),
        }
        return save_manifest(manifest_path, updated, int(manifest["sequence"]))
def _record_sqlite_write_locked(
    root: Path,
    manifest: JsonObject,
    capacity_policy: HistoryCapacityPolicy | None = None,
) -> JsonObject:
    policy = require_history_capacity_policy(capacity_policy)
    manifest_path, _json, sqlite_path, _backup = authority_paths(root)
    snapshot = sqlite_authority_snapshot(sqlite_path, capacity_policy=policy)
    artifacts = sqlite_artifacts(dict(manifest["artifacts"]), snapshot)
    artifacts["json_authority"] = artifact_record("stale", str(manifest["json_foundation_digest"]))
    if artifacts["backup"]["status"] == "ready" and artifacts["backup"]["digest"] != snapshot["recovery_digest"]:
        artifacts["backup"] = artifact_record("stale", str(artifacts["backup"]["digest"]))
    updated = {
        **manifest,
        "sqlite_written": True,
        "revision": snapshot["revision"],
        "authoritative_digest": snapshot["authority_digest"],
        "sqlite_foundation_digest": snapshot["authority_digest"],
        "artifacts": artifacts,
    }
    return save_manifest(manifest_path, updated, int(manifest["sequence"]))


def _arm_sqlite_write_locked(root: Path, manifest: JsonObject) -> JsonObject:
    manifest_path, _json, _sqlite, _backup = authority_paths(root)
    artifacts = dict(manifest["artifacts"])
    artifacts["json_authority"] = artifact_record("stale", str(manifest["json_foundation_digest"]))
    if artifacts["backup"]["status"] == "ready":
        artifacts["backup"] = artifact_record("stale", str(artifacts["backup"]["digest"]))
    updated = {**manifest, "sqlite_written": True, "artifacts": artifacts}
    return save_manifest(manifest_path, updated, int(manifest["sequence"]))


class _CheckpointSQLiteWrite:
    __slots__ = ("path", "root", "managed", "armed", "locks", "capacity_policy")

    def __init__(
        self,
        path: Path,
        *,
        managed: bool,
        capacity_policy: HistoryCapacityPolicy | None,
    ) -> None:
        self.path, self.root, self.managed, self.armed = Path(path), Path(path).parent, managed, None
        self.locks = ExitStack()
        self.capacity_policy = require_history_capacity_policy(capacity_policy)

    def __enter__(self) -> None:
        if self.managed:
            self.locks.enter_context(authority_write_lock(self.root))
        else:
            self.locks.enter_context(AUTHORITY_LOCK)
            self.locks.enter_context(_HISTORY_WRITE_LOCK)
        try:
            manifest_path, _json, sqlite_path, _backup = authority_paths(self.root)
            if not self.managed:
                return
            if self.path != sqlite_path:
                raise HistoryStoreError("history_authority_transition_invalid")
            manifest = recover_locked(self.root, self.capacity_policy)
            if manifest["authority"] != "sqlite" or manifest["phase"] != "steady":
                raise HistoryStoreError("history_authority_transition_invalid")
            self.armed = _arm_sqlite_write_locked(self.root, manifest)
        except BaseException:
            self.locks.close()
            raise

    def __exit__(self, error_type: object, _error: object, _traceback: object) -> bool:
        try:
            if error_type is None and self.armed is not None:
                _record_sqlite_write_locked(self.root, self.armed, self.capacity_policy)
        finally:
            self.locks.close()
        return False


def checkpoint_sqlite_write(
    path: Path,
    *,
    managed: bool = True,
    capacity_policy: HistoryCapacityPolicy | None = None,
) -> _CheckpointSQLiteWrite:
    return _CheckpointSQLiteWrite(path, managed=managed, capacity_policy=capacity_policy)


def backup_sqlite_authority(
    root: Path,
    *,
    capacity_policy: HistoryCapacityPolicy | None = None,
) -> JsonObject:
    policy = require_history_capacity_policy(capacity_policy)
    with authority_write_lock(root):
        manifest_path, _json, sqlite_path, backup_path = authority_paths(root)
        manifest = recover_locked(root, policy)
        if manifest["authority"] != "sqlite":
            raise HistoryStoreError("history_authority_transition_invalid")
        before = sqlite_authority_snapshot(sqlite_path, capacity_policy=policy)
        backup_history_database(sqlite_path, backup_path)
        copy = sqlite_authority_snapshot(backup_path, capacity_policy=policy)
        after = sqlite_authority_snapshot(sqlite_path, capacity_policy=policy)
        artifacts = dict(manifest["artifacts"])
        if before["recovery_digest"] != copy["recovery_digest"] or before["recovery_digest"] != after["recovery_digest"]:
            artifacts["backup"] = artifact_record("stale", str(copy["recovery_digest"]))
            _record_sqlite_write_locked(root, {**manifest, "artifacts": artifacts}, policy)
            raise HistoryStoreError("history_backup_stale")
        artifacts["backup"] = artifact_record("ready", str(copy["recovery_digest"]))
        return save_manifest(manifest_path, {**manifest, "artifacts": artifacts}, int(manifest["sequence"]))


def activate_released_history_cutover(
    root: Path,
    *,
    capacity_policy: HistoryCapacityPolicy,
) -> JsonObject:
    base = Path(root)
    policy = require_history_capacity_policy(capacity_policy)
    active_path = base / ACTIVE_CUTOVER_NAME
    _active_cutover_receipt("active", PRODUCTION_HISTORY_CUTOVER, policy)
    try:
        with authority_write_lock(base):
            manifest_path = base / "history.authority.json"
            if not manifest_path.exists() and not manifest_path.is_symlink():
                initialize_history_authority(base, capacity_policy=policy)
            manifest = recover_locked(base, policy)
            if manifest["authority"] == "json":
                refresh_history_cutover_artifacts(
                    base,
                    PRODUCTION_HISTORY_CUTOVER,
                    capacity_policy=policy,
                )
                _write_cutover_json(
                    active_path,
                    _active_cutover_receipt("activating", PRODUCTION_HISTORY_CUTOVER, policy),
                )
                begin_sqlite_activation(base, capacity_policy=policy)
                finish_sqlite_activation(base, capacity_policy=policy)
            elif manifest["authority"] != "sqlite" or manifest["phase"] != "steady":
                raise HistoryStoreError("history_authority_transition_invalid")
            connection = connect_history_database(base / "history.sqlite3")
            try:
                before = relation_metadata(connection)
                with connection:
                    connection.execute("BEGIN IMMEDIATE")
                    after = refresh_relation_identity(connection)
            finally:
                connection.close()
            manifest = recover_locked(base, policy)
            if after != before:
                manifest = refresh_history_cutover_artifacts(
                    base,
                    PRODUCTION_HISTORY_CUTOVER,
                    capacity_policy=policy,
                )
            try:
                if not _required_views_ready(manifest, PRODUCTION_HISTORY_CUTOVER):
                    raise HistoryStoreError("history_cutover_invalid")
                _cutover_manifest(base, PRODUCTION_HISTORY_CUTOVER, policy)
            except HistoryStoreError:
                manifest = refresh_history_cutover_artifacts(
                    base,
                    PRODUCTION_HISTORY_CUTOVER,
                    capacity_policy=policy,
                )
            if manifest["artifacts"]["backup"]["status"] != "ready":
                manifest = backup_sqlite_authority(base, capacity_policy=policy)
            _write_cutover_json(
                active_path,
                _active_cutover_receipt("active", PRODUCTION_HISTORY_CUTOVER, policy),
            )
            return manifest
    except BaseException:
        try:
            recovered = recover_history_authority(base, capacity_policy=policy)
            if recovered["authority"] == "json":
                active_path.unlink(missing_ok=True)
        except (OSError, HistoryStoreError):
            pass
        raise


def load_history_runtime(
    root: Path,
    values: Mapping[str, str],
    *,
    release_path: Path | None = None,
) -> tuple[HistoryCutoverModes, HistoryCapacityPolicy]:
    base = Path(root)
    explicit = any(
        str(values.get(name, "")).strip()
        for name in (*HISTORY_CUTOVER_ENV.values(), HISTORY_CUTOVER_RECEIPT_ENV)
    )
    if explicit:
        return load_history_cutover(base, values), default_history_capacity_policy()

    active_path = base / ACTIVE_CUTOVER_NAME
    if active_path.exists() or active_path.is_symlink():
        selection = _read_cutover_json(active_path)
        policy = _released_policy(selection)
        manifest = recover_history_authority(base, capacity_policy=policy)
        if manifest["authority"] == "sqlite" and manifest["phase"] == "steady":
            activate_released_history_cutover(base, capacity_policy=policy)
            return PRODUCTION_HISTORY_CUTOVER, policy
        active_path.unlink(missing_ok=True)

    marker_path = RELEASE_CUTOVER_PATH if release_path is None else Path(release_path)
    if marker_path.exists() or marker_path.is_symlink():
        policy = _released_cutover_marker(marker_path)
        activate_released_history_cutover(base, capacity_policy=policy)
        return PRODUCTION_HISTORY_CUTOVER, policy
    return load_history_cutover(base, values), default_history_capacity_policy()


def rollback_history_authority(
    root: Path,
    *,
    capacity_policy: HistoryCapacityPolicy | None = None,
) -> JsonObject:
    policy = require_history_capacity_policy(capacity_policy)
    with authority_write_lock(root):
        manifest_path, json_path, _sqlite, _backup = authority_paths(root)
        manifest = recover_locked(root, policy)
        if manifest["authority"] == "json" or manifest["sqlite_written"]:
            return manifest
        revision, digest = json_identity(json_path, policy)
        if digest != manifest["json_foundation_digest"]:
            raise HistoryStoreError("history_authority_unrecoverable")
        artifacts = dict(manifest["artifacts"])
        artifacts["json_authority"] = artifact_record("ready", digest)
        updated = {
            **manifest,
            "authority": "json",
            "phase": "steady",
            "revision": revision,
            "authoritative_digest": digest,
            "artifacts": artifacts,
        }
        return save_manifest(manifest_path, updated, int(manifest["sequence"]))


def apply_admitted_history_mutation(
    root: Path,
    mutation: Callable[[HistoryStore], object],
    admission: HistoryAdmission,
) -> JsonObject:
    with authority_write_lock(root):
        if admission.queue_limit < 1 or admission.queue_depth < 0:
            raise HistoryStoreError("history_admission_invalid")
        _manifest, json_path, sqlite_path, _backup = authority_paths(root)
        try:
            manifest = recover_locked(root, admission.capacity_policy)
        except HistoryStoreError as error:
            if error.code == "history_database_locked":
                return {"status": "paused", "retryable": True, "reason": "writer_locked"}
            if error.code == "history_database_unavailable":
                return {"status": "paused", "retryable": True, "reason": "storage_unavailable"}
            raise
        if admission.queue_depth >= admission.queue_limit:
            return {"status": "paused", "retryable": True, "reason": "queue_full"}
        if manifest["authority"] == "json":
            result = file_write_admission(json_path, admission.write_budget)
            store: HistoryStore = HistoryStore(json_path, capacity_policy=admission.capacity_policy)
        else:
            result = sqlite_write_admission(sqlite_path, admission.write_budget)
            store = SQLiteHistoryStore(
                sqlite_path,
                byte_budget=admission.write_budget.byte_budget,
                capacity_policy=admission.capacity_policy,
            )
        if result["status"] != "admitted":
            return result
        if manifest["authority"] == "sqlite" and not manifest["sqlite_written"]:
            _arm_sqlite_write_locked(root, manifest)
        mutation(store)
        current = recover_locked(root, admission.capacity_policy)
        return {
            "status": "committed",
            "retryable": False,
            "reason": "",
            "authority": current["authority"],
            "revision": current["revision"],
        }
