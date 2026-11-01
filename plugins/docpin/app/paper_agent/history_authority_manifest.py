from __future__ import annotations

import json
from pathlib import Path
from typing import Final

from paper_agent.history import HistoryStoreError, _atomic_write
from paper_agent.models import JsonObject, JsonValue

MANIFEST_VERSION: Final = 1
MANIFEST_NAME: Final = "history.authority.json"
ARTIFACT_ROLES: Final = (
    "json_authority", "sqlite_canonical", "exact_lens", "display_projection",
    "relation_queue", "relation_coverage", "checkpoints", "backup", "reset_journal",
)
STATUSES: Final = frozenset({"absent", "pending", "ready", "stale"})


def encoded(value: JsonValue) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def artifact_record(status: str = "absent", digest: str = "") -> JsonObject:
    return {"status": status, "digest": digest}


def validate_manifest(manifest: JsonObject) -> None:
    keys = {
        "version", "sequence", "authority", "phase", "sqlite_written", "revision",
        "authoritative_digest", "json_foundation_digest", "sqlite_foundation_digest", "artifacts",
    }
    artifacts = manifest.get("artifacts")
    if (
        set(manifest) != keys or manifest.get("version") != MANIFEST_VERSION
        or not isinstance(manifest.get("sequence"), int) or int(manifest["sequence"]) < 1
        or manifest.get("authority") not in {"json", "sqlite"}
        or manifest.get("phase") not in {"steady", "activating"}
        or not isinstance(manifest.get("sqlite_written"), bool)
        or not isinstance(manifest.get("revision"), int) or int(manifest["revision"]) < 0
        or not isinstance(artifacts, dict) or set(artifacts) != set(ARTIFACT_ROLES)
    ):
        raise HistoryStoreError("history_authority_manifest_invalid")
    for field in ("authoritative_digest", "json_foundation_digest", "sqlite_foundation_digest"):
        value = manifest.get(field)
        if not isinstance(value, str) or (value and len(value) != 64):
            raise HistoryStoreError("history_authority_manifest_invalid")
    for value in artifacts.values():
        if not isinstance(value, dict) or set(value) != {"status", "digest"}:
            raise HistoryStoreError("history_authority_manifest_invalid")
        status, digest = value.get("status"), value.get("digest")
        if status not in STATUSES or not isinstance(digest, str) or (digest and len(digest) != 64):
            raise HistoryStoreError("history_authority_manifest_invalid")
        if (status in {"absent", "pending"} and digest) or (status in {"ready", "stale"} and not digest):
            raise HistoryStoreError("history_authority_manifest_invalid")
    authority, phase = manifest["authority"], manifest["phase"]
    if (
        not manifest["authoritative_digest"] or not manifest["json_foundation_digest"]
        or phase == "activating" and (authority != "json" or manifest["sqlite_written"] or not manifest["sqlite_foundation_digest"])
        or authority == "json" and (manifest["sqlite_written"] or artifacts["json_authority"]["status"] != "ready")
        or authority == "sqlite" and (
            not manifest["sqlite_foundation_digest"] or artifacts["sqlite_canonical"]["status"] != "ready"
            or manifest["sqlite_written"] and artifacts["json_authority"]["status"] != "stale"
        )
    ):
        raise HistoryStoreError("history_authority_manifest_invalid")


def load_manifest(path: Path) -> JsonObject:
    if not path.is_file() or path.is_symlink():
        raise HistoryStoreError("history_authority_manifest_missing" if not path.exists() else "history_authority_manifest_invalid")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise HistoryStoreError("history_authority_manifest_invalid") from None
    if not isinstance(value, dict):
        raise HistoryStoreError("history_authority_manifest_invalid")
    validate_manifest(value)
    return value


def initial_manifest(revision: int, digest: str) -> JsonObject:
    artifacts = {role: artifact_record() for role in ARTIFACT_ROLES}
    artifacts["json_authority"] = artifact_record("ready", digest)
    return {
        "version": MANIFEST_VERSION, "sequence": 1, "authority": "json", "phase": "steady",
        "sqlite_written": False, "revision": revision, "authoritative_digest": digest,
        "json_foundation_digest": digest, "sqlite_foundation_digest": "", "artifacts": artifacts,
    }


def write_initial_manifest(path: Path, manifest: JsonObject) -> JsonObject:
    if path.exists() or path.is_symlink():
        raise HistoryStoreError("history_authority_manifest_exists")
    validate_manifest(manifest)
    _atomic_write(path, encoded(manifest) + b"\n")
    return manifest


def save_manifest(path: Path, manifest: JsonObject, expected_sequence: int) -> JsonObject:
    current = load_manifest(path)
    if current["sequence"] != expected_sequence:
        raise HistoryStoreError("history_authority_sequence_conflict")
    updated = {**manifest, "sequence": expected_sequence + 1}
    validate_manifest(updated)
    _atomic_write(path, encoded(updated) + b"\n")
    return updated
