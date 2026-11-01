from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from collections.abc import Callable
from typing import Final

from paper_agent.models import JsonObject


VAULT_SCHEMA: Final = 1
RUNTIME_ITEMS: Final = ("state.json", "uploads", "requests", "sources")
VAULT_DIRECTORY: Final = ".research-vault"
ACTIVE_MANIFEST: Final = "active.json"
CAPSULE_DIRECTORY: Final = "capsules"
SWITCH_JOURNAL: Final = "switch.json"
SWITCH_CURRENT: Final = ".switch-current"
SWITCH_TARGET: Final = ".switch-target"
CAPSULE_MANIFEST: Final = "manifest.json"
TRANSIENT_AUTHORITY_LOCK: Final = ".history-authority.lock"
MAX_RESEARCH_NAME_CHARS: Final = 96
MAX_CAPSULES: Final = 2_048

_ID_RE: Final = re.compile(r"^[0-9a-f]{32}$")
_TIMESTAMP_RE: Final = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_SUMMARY_FIELDS: Final = frozenset({
    "papers", "requests", "knowledge_nodes", "knowledge_edges", "storage_bytes",
})
_MANIFEST_FIELDS: Final = frozenset({
    "version", "id", "name", "created_at", "updated_at", "research_scope_id", "summary",
})
_JOURNAL_FIELDS: Final = frozenset({
    "version", "operation", "phase", "target_kind", "from", "to", "items",
})


class ResearchVaultError(ValueError):
    pass


def vault_root(data_dir: Path) -> Path:
    return Path(data_dir) / VAULT_DIRECTORY


def capsule_root(data_dir: Path, capsule_id: str) -> Path:
    return vault_root(data_dir) / CAPSULE_DIRECTORY / _capsule_id(capsule_id)


def switch_in_progress(data_dir: Path) -> bool:
    root = vault_root(data_dir)
    return any(_path_exists(root / name) for name in (SWITCH_JOURNAL, SWITCH_CURRENT))


def read_runtime_scope(runtime_root: Path) -> str:
    state_path = Path(runtime_root) / "state.json"
    try:
        value = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ResearchVaultError("research_vault_runtime_invalid") from error
    scope = value.get("research_scope_id") if isinstance(value, dict) else None
    if not isinstance(scope, str) or _ID_RE.fullmatch(scope) is None:
        raise ResearchVaultError("research_vault_runtime_invalid")
    return scope


def create_manifest(
    *,
    name: str,
    research_scope_id: str,
    summary: JsonObject,
    capsule_id: str | None = None,
    created_at: str | None = None,
) -> JsonObject:
    now = _timestamp()
    return _manifest({
        "version": VAULT_SCHEMA,
        "id": capsule_id or secrets.token_hex(16),
        "name": _research_name(name),
        "created_at": created_at or now,
        "updated_at": now,
        "research_scope_id": _capsule_id(research_scope_id),
        "summary": _summary(summary),
    })


def ensure_active_manifest(
    data_dir: Path,
    *,
    default_name: str,
    summary: JsonObject,
) -> JsonObject:
    root = _ensure_vault(data_dir)
    scope = read_runtime_scope(data_dir)
    path = root / ACTIVE_MANIFEST
    current = _read_manifest(path, required=False)
    if current is not None and current["research_scope_id"] == scope:
        return current
    manifest = create_manifest(
        name=default_name,
        research_scope_id=scope,
        summary=summary,
    )
    _write_json(path, manifest)
    return manifest


def update_active_manifest(data_dir: Path, manifest: JsonObject) -> JsonObject:
    checked = _manifest(manifest)
    if checked["research_scope_id"] != read_runtime_scope(data_dir):
        raise ResearchVaultError("research_vault_runtime_mismatch")
    _write_json(_ensure_vault(data_dir) / ACTIVE_MANIFEST, checked)
    return checked


def list_capsules(data_dir: Path) -> list[JsonObject]:
    root = _ensure_vault(data_dir)
    capsules = root / CAPSULE_DIRECTORY
    result: list[JsonObject] = []
    for path in sorted(capsules.iterdir(), key=lambda item: item.name):
        if path.name.startswith(".delete-"):
            continue
        if path.is_symlink() or not path.is_dir() or _ID_RE.fullmatch(path.name) is None:
            raise ResearchVaultError("research_vault_catalog_invalid")
        manifest = _read_manifest(path / CAPSULE_MANIFEST)
        if manifest is None or manifest["id"] != path.name:
            raise ResearchVaultError("research_vault_catalog_invalid")
        _require_runtime(path)
        result.append(manifest)
        if len(result) > MAX_CAPSULES:
            raise ResearchVaultError("research_vault_capacity_exceeded")
    result.sort(key=lambda item: (str(item["updated_at"]), str(item["id"])), reverse=True)
    return result


def rename_research(data_dir: Path, capsule_id: str, name: str) -> JsonObject:
    checked_id = _capsule_id(capsule_id)
    checked_name = _research_name(name)
    root = _ensure_vault(data_dir)
    active = _read_manifest(root / ACTIVE_MANIFEST)
    if active is not None and active["id"] == checked_id:
        updated = {**active, "name": checked_name, "updated_at": _timestamp()}
        return update_active_manifest(data_dir, updated)
    path = capsule_root(data_dir, checked_id) / CAPSULE_MANIFEST
    manifest = _read_manifest(path)
    if manifest is None:
        raise ResearchVaultError("research_vault_capsule_missing")
    updated = _manifest({**manifest, "name": checked_name, "updated_at": _timestamp()})
    _write_json(path, updated)
    return updated


def update_capsule_summary(data_dir: Path, capsule_id: str, summary: JsonObject) -> JsonObject:
    checked_id = _capsule_id(capsule_id)
    path = capsule_root(data_dir, checked_id) / CAPSULE_MANIFEST
    manifest = _read_manifest(path)
    if manifest is None or manifest["id"] != checked_id:
        raise ResearchVaultError("research_vault_capsule_missing")
    updated = _manifest({**manifest, "summary": _summary(summary), "updated_at": _timestamp()})
    _write_json(path, updated)
    return updated


def delete_capsule(data_dir: Path, capsule_id: str) -> None:
    checked_id = _capsule_id(capsule_id)
    root = _ensure_vault(data_dir)
    active = _read_manifest(root / ACTIVE_MANIFEST)
    if active is not None and active["id"] == checked_id:
        raise ResearchVaultError("research_vault_active_delete_forbidden")
    if switch_in_progress(data_dir):
        raise ResearchVaultError("research_vault_switch_in_progress")
    source = capsule_root(data_dir, checked_id)
    if source.is_symlink() or not source.is_dir():
        raise ResearchVaultError("research_vault_capsule_missing")
    destination = root / CAPSULE_DIRECTORY / f".delete-{checked_id}"
    if _path_exists(destination):
        raise ResearchVaultError("research_vault_delete_recovery_required")
    source.replace(destination)
    _fsync_directory(destination.parent)
    shutil.rmtree(destination)
    _fsync_directory(destination.parent)


def prepare_new_target(
    data_dir: Path,
    *,
    name: str,
    summary: JsonObject,
    install_empty: Callable[[Path], None],
) -> JsonObject:
    root = _ensure_vault(data_dir)
    if switch_in_progress(data_dir):
        raise ResearchVaultError("research_vault_switch_in_progress")
    target = root / SWITCH_TARGET
    target.mkdir()
    try:
        install_empty(target)
        scope = read_runtime_scope(target)
        manifest = create_manifest(name=name, research_scope_id=scope, summary=summary)
        _write_json(target / CAPSULE_MANIFEST, manifest)
        _require_runtime(target)
        return manifest
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)
        raise


def switch_to_new(
    data_dir: Path,
    *,
    current: JsonObject,
    target: JsonObject,
) -> JsonObject:
    root = _ensure_vault(data_dir)
    if not (root / SWITCH_TARGET).is_dir():
        raise ResearchVaultError("research_vault_target_missing")
    return _switch(
        data_dir,
        operation="new",
        target_kind="staged",
        current=current,
        target=target,
    )


def switch_to_capsule(
    data_dir: Path,
    capsule_id: str,
    *,
    current: JsonObject,
) -> JsonObject:
    checked_id = _capsule_id(capsule_id)
    root = _ensure_vault(data_dir)
    target_path = capsule_root(data_dir, checked_id)
    target = _read_manifest(target_path / CAPSULE_MANIFEST)
    if target is None or target["id"] != checked_id:
        raise ResearchVaultError("research_vault_capsule_missing")
    if current["id"] == checked_id:
        raise ResearchVaultError("research_vault_capsule_active")
    _require_runtime(target_path)
    return _switch(
        data_dir,
        operation="open",
        target_kind="capsule",
        current=current,
        target=target,
    )


def recover_switch(data_dir: Path) -> JsonObject | None:
    root = vault_root(data_dir)
    if not root.exists():
        return None
    _require_directory(root, "research_vault_invalid")
    _cleanup_deletions(root)
    journal_path = root / SWITCH_JOURNAL
    if not journal_path.exists():
        if _path_exists(root / SWITCH_CURRENT):
            raise ResearchVaultError("research_vault_recovery_required")
        target = root / SWITCH_TARGET
        if _path_exists(target):
            if target.is_symlink() or not target.is_dir():
                raise ResearchVaultError("research_vault_recovery_required")
            shutil.rmtree(target)
            _fsync_directory(root)
        return None
    journal = _journal(_read_json(journal_path))
    current = _manifest(journal["from"])
    target = _manifest(journal["to"])
    staging = root / SWITCH_CURRENT
    target_path = (
        root / SWITCH_TARGET
        if journal["target_kind"] == "staged"
        else capsule_root(data_dir, str(target["id"]))
    )
    destination = capsule_root(data_dir, str(current["id"]))

    phase = str(journal["phase"])
    if phase == "moving_current":
        if staging.is_symlink():
            raise ResearchVaultError("research_vault_recovery_required")
        staging.mkdir(exist_ok=True)
        _move_runtime(data_dir, staging)
        phase = "moving_target"
        journal = {**journal, "phase": phase}
        _write_journal(journal_path, journal)

    if phase == "moving_target":
        _require_directory(target_path, "research_vault_target_missing")
        _move_runtime(target_path, data_dir)
        if read_runtime_scope(data_dir) != target["research_scope_id"]:
            raise ResearchVaultError("research_vault_runtime_mismatch")
        phase = "storing_current"
        journal = {**journal, "phase": phase}
        _write_journal(journal_path, journal)

    if phase == "storing_current":
        if _path_exists(staging):
            _write_json(staging / CAPSULE_MANIFEST, current)
            if _path_exists(destination):
                raise ResearchVaultError("research_vault_capsule_conflict")
            staging.replace(destination)
            _fsync_directory(destination.parent)
        elif not destination.is_dir():
            raise ResearchVaultError("research_vault_recovery_required")
        _remove_target_shell(target_path)
        _write_json(root / ACTIVE_MANIFEST, target)
        phase = "cleaning"
        journal = {**journal, "phase": phase}
        _write_journal(journal_path, journal)

    if phase != "cleaning":
        raise ResearchVaultError("research_vault_journal_invalid")
    journal_path.unlink()
    _fsync_directory(root)
    return target


def _switch(
    data_dir: Path,
    *,
    operation: str,
    target_kind: str,
    current: JsonObject,
    target: JsonObject,
) -> JsonObject:
    checked_current = _manifest(current)
    checked_target = _manifest(target)
    if checked_current["id"] == checked_target["id"]:
        raise ResearchVaultError("research_vault_capsule_active")
    if checked_current["research_scope_id"] != read_runtime_scope(data_dir):
        raise ResearchVaultError("research_vault_runtime_mismatch")
    if operation == "new" and len(list_capsules(data_dir)) >= MAX_CAPSULES:
        raise ResearchVaultError("research_vault_capacity_exceeded")
    root = _ensure_vault(data_dir)
    if switch_in_progress(data_dir):
        raise ResearchVaultError("research_vault_switch_in_progress")
    if target_kind == "staged" and not (root / SWITCH_TARGET).is_dir():
        raise ResearchVaultError("research_vault_target_missing")
    if target_kind == "capsule" and _path_exists(root / SWITCH_TARGET):
        raise ResearchVaultError("research_vault_recovery_required")
    now = _timestamp()
    checked_current = _manifest({**checked_current, "updated_at": now})
    checked_target = _manifest({**checked_target, "updated_at": now})
    journal: JsonObject = {
        "version": VAULT_SCHEMA,
        "operation": operation,
        "phase": "moving_current",
        "target_kind": target_kind,
        "from": checked_current,
        "to": checked_target,
        "items": list(RUNTIME_ITEMS),
    }
    _write_journal(root / SWITCH_JOURNAL, journal)
    try:
        recovered = recover_switch(data_dir)
    except BaseException as error:
        try:
            recovered = recover_switch(data_dir)
        except BaseException as recovery_error:
            raise ResearchVaultError("research_vault_recovery_failed") from recovery_error
        if recovered is None:
            raise ResearchVaultError("research_vault_recovery_failed") from error
    if recovered is None:
        raise ResearchVaultError("research_vault_recovery_failed")
    return recovered


def _ensure_vault(data_dir: Path) -> Path:
    root = vault_root(data_dir)
    if root.is_symlink():
        raise ResearchVaultError("research_vault_invalid")
    root.mkdir(parents=True, exist_ok=True)
    capsules = root / CAPSULE_DIRECTORY
    if capsules.is_symlink():
        raise ResearchVaultError("research_vault_invalid")
    capsules.mkdir(exist_ok=True)
    _cleanup_deletions(root)
    _cleanup_imports(root)
    return root


def _cleanup_deletions(root: Path) -> None:
    capsules = root / CAPSULE_DIRECTORY
    if not capsules.is_dir() or capsules.is_symlink():
        return
    for path in capsules.glob(".delete-*"):
        if path.is_symlink():
            raise ResearchVaultError("research_vault_invalid")
        if path.is_dir():
            shutil.rmtree(path)


def _cleanup_imports(root: Path) -> None:
    capsules = root / CAPSULE_DIRECTORY
    for parent in (root, capsules):
        if not parent.is_dir() or parent.is_symlink():
            continue
        for path in parent.glob(".import-*"):
            if path.is_symlink() or not path.is_dir():
                raise ResearchVaultError("research_vault_invalid")
            shutil.rmtree(path)


def _remove_target_shell(path: Path) -> None:
    authority_lock = path / TRANSIENT_AUTHORITY_LOCK
    if authority_lock.is_symlink() or (
        authority_lock.exists() and not authority_lock.is_file()
    ):
        raise ResearchVaultError("research_vault_target_invalid")
    authority_lock.unlink(missing_ok=True)
    manifest = path / CAPSULE_MANIFEST
    manifest.unlink(missing_ok=True)
    try:
        path.rmdir()
    except FileNotFoundError:
        pass
    except OSError as error:
        raise ResearchVaultError("research_vault_target_invalid") from error
    _fsync_directory(path.parent)


def _move_runtime(source_root: Path, destination_root: Path) -> None:
    source_root = Path(source_root)
    destination_root = Path(destination_root)
    destination_root.mkdir(parents=True, exist_ok=True)
    for name in RUNTIME_ITEMS:
        source = source_root / name
        destination = destination_root / name
        source_exists = _path_exists(source)
        destination_exists = _path_exists(destination)
        if source_exists and destination_exists:
            raise ResearchVaultError("research_vault_transaction_ambiguous")
        if source_exists:
            if source.is_symlink():
                raise ResearchVaultError("research_vault_runtime_invalid")
            source.replace(destination)
            _fsync_directory(source_root)
            _fsync_directory(destination_root)
        elif not destination_exists:
            raise ResearchVaultError("research_vault_runtime_incomplete")


def _require_runtime(root: Path) -> None:
    for name in RUNTIME_ITEMS:
        path = Path(root) / name
        if path.is_symlink() or not path.exists():
            raise ResearchVaultError("research_vault_runtime_incomplete")
        if name == "state.json" and not path.is_file():
            raise ResearchVaultError("research_vault_runtime_invalid")
        if name != "state.json" and not path.is_dir():
            raise ResearchVaultError("research_vault_runtime_invalid")
    read_runtime_scope(root)


def _read_manifest(path: Path, *, required: bool = True) -> JsonObject | None:
    if not path.exists():
        if required:
            raise ResearchVaultError("research_vault_manifest_missing")
        return None
    return _manifest(_read_json(path))


def _manifest(value: object) -> JsonObject:
    if not isinstance(value, dict) or set(value) != _MANIFEST_FIELDS:
        raise ResearchVaultError("research_vault_manifest_invalid")
    if value.get("version") != VAULT_SCHEMA:
        raise ResearchVaultError("research_vault_schema_unsupported")
    capsule_id = value.get("id")
    scope = value.get("research_scope_id")
    created_at = value.get("created_at")
    updated_at = value.get("updated_at")
    if not isinstance(capsule_id, str) or _ID_RE.fullmatch(capsule_id) is None:
        raise ResearchVaultError("research_vault_manifest_invalid")
    if not isinstance(scope, str) or _ID_RE.fullmatch(scope) is None:
        raise ResearchVaultError("research_vault_manifest_invalid")
    if not isinstance(created_at, str) or _TIMESTAMP_RE.fullmatch(created_at) is None:
        raise ResearchVaultError("research_vault_manifest_invalid")
    if not isinstance(updated_at, str) or _TIMESTAMP_RE.fullmatch(updated_at) is None:
        raise ResearchVaultError("research_vault_manifest_invalid")
    return {
        "version": VAULT_SCHEMA,
        "id": capsule_id,
        "name": _research_name(value.get("name")),
        "created_at": created_at,
        "updated_at": updated_at,
        "research_scope_id": scope,
        "summary": _summary(value.get("summary")),
    }


def _summary(value: object) -> JsonObject:
    if not isinstance(value, dict) or set(value) != _SUMMARY_FIELDS:
        raise ResearchVaultError("research_vault_summary_invalid")
    result: JsonObject = {}
    for field in sorted(_SUMMARY_FIELDS):
        item = value.get(field)
        if not isinstance(item, int) or isinstance(item, bool) or item < 0:
            raise ResearchVaultError("research_vault_summary_invalid")
        result[field] = item
    return result


def _journal(value: object) -> JsonObject:
    if not isinstance(value, dict) or set(value) != _JOURNAL_FIELDS:
        raise ResearchVaultError("research_vault_journal_invalid")
    if (
        value.get("version") != VAULT_SCHEMA
        or value.get("operation") not in {"new", "open"}
        or value.get("phase") not in {"moving_current", "moving_target", "storing_current", "cleaning"}
        or value.get("target_kind") not in {"staged", "capsule"}
        or value.get("items") != list(RUNTIME_ITEMS)
    ):
        raise ResearchVaultError("research_vault_journal_invalid")
    return {
        "version": VAULT_SCHEMA,
        "operation": value["operation"],
        "phase": value["phase"],
        "target_kind": value["target_kind"],
        "from": _manifest(value.get("from")),
        "to": _manifest(value.get("to")),
        "items": list(RUNTIME_ITEMS),
    }


def _research_name(value: object) -> str:
    if not isinstance(value, str):
        raise ResearchVaultError("research_vault_name_invalid")
    name = " ".join(value.split())
    if not name or len(name) > MAX_RESEARCH_NAME_CHARS or any(ord(char) < 32 for char in name):
        raise ResearchVaultError("research_vault_name_invalid")
    return name


def _capsule_id(value: str) -> str:
    if not isinstance(value, str) or _ID_RE.fullmatch(value) is None:
        raise ResearchVaultError("research_vault_id_invalid")
    return value


def _read_json(path: Path) -> JsonObject:
    if path.is_symlink() or not path.is_file():
        raise ResearchVaultError("research_vault_artifact_invalid")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ResearchVaultError("research_vault_artifact_invalid") from error
    if not isinstance(value, dict):
        raise ResearchVaultError("research_vault_artifact_invalid")
    return value


def _write_journal(path: Path, value: JsonObject) -> None:
    _write_json(path, _journal(value))


def _write_json(path: Path, value: JsonObject) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    with tempfile.NamedTemporaryFile("wb", delete=False, dir=path.parent) as file:
        file.write(body)
        file.flush()
        os.fsync(file.fileno())
        temporary = Path(file.name)
    try:
        temporary.replace(path)
        _fsync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def _require_directory(path: Path, code: str) -> None:
    if path.is_symlink() or not path.is_dir():
        raise ResearchVaultError(code)


def _path_exists(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def _timestamp() -> str:
    return datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fsync_directory(path: Path) -> None:
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    with contextlib.suppress(OSError):
        descriptor = os.open(path, flags)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
