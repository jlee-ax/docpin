from __future__ import annotations

import errno
import hashlib
import json
import ntpath
import os
import re
import secrets
import shutil
import sqlite3
import stat
import tempfile
import zipfile
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Final

from paper_agent.models import JsonObject
from paper_agent.research_vault import (
    CAPSULE_MANIFEST,
    RUNTIME_ITEMS,
    TRANSIENT_AUTHORITY_LOCK,
    create_manifest,
    read_runtime_scope,
)


ARCHIVE_FORMAT: Final = "docpin-research"
ARCHIVE_SCHEMA: Final = 2
ARCHIVE_SCHEMA_V1: Final = 1
ARCHIVE_MANIFEST: Final = "manifest.json"
ARCHIVE_RUNTIME_PREFIX: Final = "runtime"
ARCHIVE_OBJECT_PREFIX: Final = "objects"
ARCHIVE_MIME: Final = "application/vnd.docpin.research+zip"
MAX_ARCHIVE_BYTES: Final = 4 * 1024 * 1024 * 1024
MAX_ARCHIVE_FILE_BYTES: Final = 1024 * 1024 * 1024
MAX_ARCHIVE_FILES: Final = 100_000
MAX_ARCHIVE_MANIFEST_BYTES: Final = 16 * 1024 * 1024
MAX_ARCHIVE_PATH_CHARS: Final = 512
MIN_DISK_HEADROOM_BYTES: Final = 256 * 1024 * 1024
MAX_ARCHIVE_CONTAINER_BYTES: Final = MAX_ARCHIVE_BYTES + MIN_DISK_HEADROOM_BYTES

_SQLITE_HEADER: Final = b"SQLite format 3\0"
_SHA256_RE: Final = re.compile(r"^[0-9a-f]{64}$")
_OBJECT_ID_RE: Final = re.compile(r"^[0-9a-f]{16}$")
_ARCHIVE_V1_FIELDS: Final = frozenset({"format", "version", "research", "total_bytes", "files"})
_ARCHIVE_V2_FIELDS: Final = frozenset({"format", "version", "research", "total_bytes", "files", "objects"})
_RESEARCH_FIELDS: Final = frozenset({"name", "created_at"})
_FILE_V1_FIELDS: Final = frozenset({"path", "size", "sha256"})
_FILE_V2_FIELDS: Final = frozenset({"path", "object"})
_OBJECT_FIELDS: Final = frozenset({"id", "size", "sha256"})
_STORED_SUFFIXES: Final = frozenset({".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".zip", ".gz"})
_TRANSIENT_NAMES: Final = frozenset({".DS_Store", TRANSIENT_AUTHORITY_LOCK})
_TRANSIENT_SUFFIXES: Final = ("-wal", "-shm", "-journal")
_SNAPSHOT_IO_WORKERS: Final = 2
_SNAPSHOT_PENDING_FILES: Final = 16
_WINDOWS: Final = os.name == "nt"


class ResearchVaultArchiveError(ValueError):
    pass


def _snapshot_regular_file(source: Path, target: Path) -> bool:
    try:
        os.link(source, target)
        return False
    except OSError as error:
        if error.errno not in {errno.EXDEV, errno.EPERM, errno.EACCES, errno.ENOTSUP}:
            raise
        shutil.copy2(source, target, follow_symlinks=False)
        return True


def snapshot_research_runtime(runtime_root: Path, destination: Path) -> JsonObject:
    """Create a stable same-filesystem snapshot while the caller holds the write barrier."""
    runtime_root = Path(runtime_root)
    destination = Path(destination)
    if destination.exists() or destination.is_symlink():
        raise ResearchVaultArchiveError("research_archive_destination_conflict")
    destination.mkdir(mode=0o700, parents=True)
    created_parents = {destination}
    for name in RUNTIME_ITEMS:
        if name != "state.json":
            parent = destination / name
            parent.mkdir(mode=0o700)
            created_parents.add(parent)
    sqlite_count = 0
    regular_count = 0
    copied_count = 0
    sqlite_by_identity: dict[tuple[int, int] | tuple[str, str], bool] = {}
    try:
        # Keep the caller's write barrier until bounded I/O drains, including on failure.
        with ThreadPoolExecutor(max_workers=_SNAPSHOT_IO_WORKERS, thread_name_prefix="docpin-snapshot") as pool:
            pending: deque[Future[bool]] = deque()
            for relative, source, source_stat in _runtime_files(runtime_root):
                target = destination.joinpath(*relative.parts)
                if target.parent not in created_parents:
                    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    created_parents.add(target.parent)
                identity = _file_identity(source, source_stat)
                is_sqlite = sqlite_by_identity.get(identity)
                if is_sqlite is None:
                    is_sqlite = _sqlite_database(source, size=source_stat.st_size)
                    sqlite_by_identity[identity] = is_sqlite
                if is_sqlite:
                    _backup_sqlite_database(source, target)
                    sqlite_count += 1
                    continue
                pending.append(pool.submit(_snapshot_regular_file, source, target))
                regular_count += 1
                if len(pending) >= _SNAPSHOT_PENDING_FILES:
                    copied_count += pending.popleft().result()
            copied_count += sum(future.result() for future in pending)
        if read_runtime_scope(destination) != read_runtime_scope(runtime_root):
            raise ResearchVaultArchiveError("research_archive_runtime_changed")
    except BaseException:
        shutil.rmtree(destination, ignore_errors=True)
        raise
    return {
        "files": regular_count + sqlite_count,
        "linked": regular_count - copied_count,
        "copied": copied_count,
        "sqlite": sqlite_count,
    }


def export_research_archive(runtime_root: Path, manifest: JsonObject, destination: Path) -> JsonObject:
    """Write schema v2, preserving source hard-link groups as one archive object."""
    runtime_root = Path(runtime_root)
    files = _runtime_files(runtime_root)
    identities: dict[tuple[int, int] | tuple[str, str], str] = {}
    objects: list[tuple[str, Path, int]] = []
    file_records: list[JsonObject] = []
    total = 0
    for relative, source, source_stat in files:
        if source_stat.st_size > MAX_ARCHIVE_FILE_BYTES:
            raise ResearchVaultArchiveError("research_archive_too_large")
        identity = _file_identity(source, source_stat)
        object_id = identities.get(identity)
        if object_id is None:
            object_id = f"{len(objects) + 1:016x}"
            identities[identity] = object_id
            objects.append((object_id, source, source_stat.st_size))
            total += source_stat.st_size
            if total > MAX_ARCHIVE_BYTES:
                raise ResearchVaultArchiveError("research_archive_too_large")
        file_records.append({"path": relative.as_posix(), "object": object_id})

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(destination.parent).free < total + MIN_DISK_HEADROOM_BYTES:
        raise ResearchVaultArchiveError("research_archive_insufficient_storage")
    with tempfile.NamedTemporaryFile(delete=False, dir=destination.parent) as file:
        temporary = Path(file.name)
    archive_manifest: JsonObject | None = None
    try:
        object_records: list[JsonObject] = []
        with zipfile.ZipFile(temporary, "w", allowZip64=True, strict_timestamps=False) as archive:
            for object_id, source, expected_size in objects:
                info = zipfile.ZipInfo(f"{ARCHIVE_OBJECT_PREFIX}/{object_id}")
                info.compress_type = zipfile.ZIP_STORED if source.suffix.lower() in _STORED_SUFFIXES else zipfile.ZIP_DEFLATED
                info.external_attr = (stat.S_IFREG | 0o600) << 16
                digest = hashlib.sha256()
                written = 0
                with source.open("rb", buffering=0) as input_file, archive.open(info, "w", force_zip64=True) as output:
                    while written < expected_size:
                        chunk = input_file.read(min(expected_size - written, 1024 * 1024))
                        if not chunk:
                            break
                        written += len(chunk)
                        digest.update(chunk)
                        output.write(chunk)
                    if written != expected_size or os.fstat(input_file.fileno()).st_size != expected_size:
                        raise ResearchVaultArchiveError("research_archive_runtime_changed")
                object_records.append({"id": object_id, "size": written, "sha256": digest.hexdigest()})
            archive_manifest = {
                "format": ARCHIVE_FORMAT,
                "version": ARCHIVE_SCHEMA,
                "research": {
                    "name": _research_name(manifest.get("name")),
                    "created_at": _timestamp_value(manifest.get("created_at")),
                },
                "total_bytes": total,
                "files": file_records,
                "objects": object_records,
            }
            archive.writestr(ARCHIVE_MANIFEST, _encoded_manifest(archive_manifest), compress_type=zipfile.ZIP_DEFLATED)
        os.chmod(temporary, 0o600)
        temporary.replace(destination)
    except ResearchVaultArchiveError:
        raise
    except (OSError, zipfile.BadZipFile, RuntimeError, ValueError) as error:
        raise ResearchVaultArchiveError("research_archive_write_failed") from error
    finally:
        temporary.unlink(missing_ok=True)
    if archive_manifest is None:
        raise ResearchVaultArchiveError("research_archive_write_failed")
    return archive_manifest


def import_research_archive(archive_path: Path, destination: Path) -> JsonObject:
    archive_path = Path(archive_path)
    destination = Path(destination)
    if archive_path.is_symlink() or not archive_path.is_file() or archive_path.stat().st_size > MAX_ARCHIVE_CONTAINER_BYTES:
        raise ResearchVaultArchiveError("research_archive_invalid")
    if destination.exists() or destination.is_symlink():
        raise ResearchVaultArchiveError("research_archive_destination_conflict")
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = destination.parent / f".import-{secrets.token_hex(16)}"
    staging.mkdir(mode=0o700)
    for name in RUNTIME_ITEMS:
        if name != "state.json":
            (staging / name).mkdir(mode=0o700)
    try:
        with zipfile.ZipFile(archive_path, "r", allowZip64=True) as archive:
            infos = archive.infolist()
            if not infos or len(infos) > MAX_ARCHIVE_FILES + 1:
                raise ResearchVaultArchiveError("research_archive_invalid")
            by_name: dict[str, zipfile.ZipInfo] = {}
            for info in infos:
                name = _archive_member_name(info)
                if name in by_name:
                    raise ResearchVaultArchiveError("research_archive_invalid")
                by_name[name] = info
            manifest_info = by_name.get(ARCHIVE_MANIFEST)
            if manifest_info is None or manifest_info.file_size > MAX_ARCHIVE_MANIFEST_BYTES:
                raise ResearchVaultArchiveError("research_archive_invalid")
            try:
                archive_manifest = _archive_manifest(json.loads(archive.read(manifest_info).decode("utf-8")))
            except (UnicodeError, json.JSONDecodeError, RuntimeError, zipfile.BadZipFile) as error:
                raise ResearchVaultArchiveError("research_archive_invalid") from error
            if int(archive_manifest["version"]) == ARCHIVE_SCHEMA_V1:
                _import_v1(archive, by_name, archive_manifest, staging)
            else:
                _import_v2(archive, by_name, archive_manifest, staging)

        for name in RUNTIME_ITEMS:
            path = staging / name
            if path.is_symlink() or not path.exists():
                raise ResearchVaultArchiveError("research_archive_runtime_incomplete")
        scope = read_runtime_scope(staging)
        research = archive_manifest["research"]
        manifest = create_manifest(
            name=str(research["name"]),
            research_scope_id=scope,
            summary={
                "papers": 0,
                "requests": 0,
                "knowledge_nodes": 0,
                "knowledge_edges": 0,
                "storage_bytes": int(archive_manifest["total_bytes"]),
            },
            capsule_id=destination.name,
            created_at=str(research["created_at"]),
        )
        _write_json(staging / CAPSULE_MANIFEST, manifest)
        staging.replace(destination)
        _fsync_directory(destination.parent)
        return manifest
    except ResearchVaultArchiveError:
        raise
    except (OSError, zipfile.BadZipFile, RuntimeError, ValueError) as error:
        raise ResearchVaultArchiveError("research_archive_invalid") from error
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def _import_v1(
    archive: zipfile.ZipFile,
    by_name: dict[str, zipfile.ZipInfo],
    manifest: JsonObject,
    staging: Path,
) -> None:
    expected = {
        f"{ARCHIVE_RUNTIME_PREFIX}/{record['path']}": record
        for record in manifest["files"]
        if isinstance(record, dict)
    }
    if set(by_name) != {ARCHIVE_MANIFEST, *expected}:
        raise ResearchVaultArchiveError("research_archive_manifest_mismatch")
    total = sum(by_name[name].file_size for name in expected)
    if total != manifest["total_bytes"]:
        raise ResearchVaultArchiveError("research_archive_manifest_mismatch")
    _require_import_space(staging, total)
    for name, record in expected.items():
        relative = PurePosixPath(str(record["path"]))
        target = staging.joinpath(*relative.parts)
        _extract_checked(archive, by_name[name], target, int(record["size"]), str(record["sha256"]))


def _import_v2(
    archive: zipfile.ZipFile,
    by_name: dict[str, zipfile.ZipInfo],
    manifest: JsonObject,
    staging: Path,
) -> None:
    objects = {
        str(record["id"]): record
        for record in manifest["objects"]
        if isinstance(record, dict)
    }
    expected = {f"{ARCHIVE_OBJECT_PREFIX}/{object_id}" for object_id in objects}
    if set(by_name) != {ARCHIVE_MANIFEST, *expected}:
        raise ResearchVaultArchiveError("research_archive_manifest_mismatch")
    total = sum(by_name[name].file_size for name in expected)
    if total != manifest["total_bytes"]:
        raise ResearchVaultArchiveError("research_archive_manifest_mismatch")
    logical_total = sum(
        int(objects[str(record["object"])]["size"])
        for record in manifest["files"]
        if isinstance(record, dict)
    )
    _require_import_space(staging, logical_total)
    object_root = staging / ".objects"
    object_root.mkdir(mode=0o700)
    try:
        for object_id, record in objects.items():
            _extract_checked(
                archive,
                by_name[f"{ARCHIVE_OBJECT_PREFIX}/{object_id}"],
                object_root / object_id,
                int(record["size"]),
                str(record["sha256"]),
            )
        paths_by_object: dict[str, list[PurePosixPath]] = {object_id: [] for object_id in objects}
        for record in manifest["files"]:
            if isinstance(record, dict):
                paths_by_object[str(record["object"])].append(PurePosixPath(str(record["path"])))
        for object_id, paths in paths_by_object.items():
            paths.sort(key=lambda item: item.as_posix())
            first = staging.joinpath(*paths[0].parts)
            first.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            (object_root / object_id).replace(first)
            for relative in paths[1:]:
                target = staging.joinpath(*relative.parts)
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                try:
                    os.link(first, target)
                except OSError as error:
                    if error.errno not in {errno.EPERM, errno.EACCES, errno.ENOTSUP}:
                        raise
                    shutil.copyfile(first, target)
    finally:
        shutil.rmtree(object_root, ignore_errors=True)


def _extract_checked(
    archive: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    target: Path,
    expected_size: int,
    expected_digest: str,
) -> None:
    if info.file_size != expected_size:
        raise ResearchVaultArchiveError("research_archive_manifest_mismatch")
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    digest = hashlib.sha256()
    written = 0
    with archive.open(info, "r") as source, target.open("xb") as output:
        while chunk := source.read(1024 * 1024):
            written += len(chunk)
            if written > expected_size:
                raise ResearchVaultArchiveError("research_archive_manifest_mismatch")
            digest.update(chunk)
            output.write(chunk)
        output.flush()
        os.fsync(output.fileno())
    if written != expected_size or digest.hexdigest() != expected_digest:
        raise ResearchVaultArchiveError("research_archive_manifest_mismatch")


def _file_identity(path: Path, metadata: os.stat_result) -> tuple[int, int] | tuple[str, str]:
    # Filesystems without a file id must never merge unrelated content.
    return (metadata.st_dev, metadata.st_ino) if metadata.st_ino else ("path", str(path))


def _redirected(metadata: os.stat_result) -> bool:
    # The Windows name-surrogate bit covers junctions as well as symbolic links.
    return stat.S_ISLNK(metadata.st_mode) or bool(getattr(metadata, "st_reparse_tag", 0) & 0x20000000)


def _runtime_files(root: Path) -> list[tuple[PurePosixPath, Path, os.stat_result]]:
    result: list[tuple[PurePosixPath, Path, os.stat_result]] = []
    paths: dict[str, tuple[str, bool]] = {}
    if _redirected(root.lstat()):
        raise ResearchVaultArchiveError("research_archive_symlink_forbidden")

    def append_file(relative: PurePosixPath, candidate: Path, metadata: os.stat_result) -> None:
        # Windows DirEntry.stat() omits file ids; lstat preserves hard-link identity.
        if not metadata.st_ino:
            metadata = candidate.lstat()
        if _redirected(metadata):
            raise ResearchVaultArchiveError("research_archive_symlink_forbidden")
        if not stat.S_ISREG(metadata.st_mode) or _transient_runtime_file(candidate):
            return
        _checked_runtime_path(relative.as_posix(), paths)
        result.append((relative, candidate, metadata))
        if len(result) > MAX_ARCHIVE_FILES:
            raise ResearchVaultArchiveError("research_archive_too_many_files")

    for name in RUNTIME_ITEMS:
        path = root / name
        try:
            metadata = path.lstat()
        except FileNotFoundError as error:
            raise ResearchVaultArchiveError("research_archive_runtime_incomplete") from error
        if _redirected(metadata):
            raise ResearchVaultArchiveError("research_archive_runtime_incomplete")
        start = len(result)
        if not stat.S_ISDIR(metadata.st_mode):
            append_file(PurePosixPath(name), path, metadata)
            continue
        directories = [(PurePosixPath(name), path)]
        while directories:
            parent_relative, directory = directories.pop()
            with os.scandir(directory) as entries:
                for entry in entries:
                    relative = parent_relative / entry.name
                    metadata = entry.stat(follow_symlinks=False)
                    if _WINDOWS and stat.S_ISDIR(metadata.st_mode):
                        metadata = Path(entry.path).lstat()
                    if _redirected(metadata):
                        raise ResearchVaultArchiveError("research_archive_symlink_forbidden")
                    if stat.S_ISDIR(metadata.st_mode):
                        directories.append((relative, Path(entry.path)))
                    else:
                        append_file(relative, Path(entry.path), metadata)
        result[start:] = sorted(result[start:], key=lambda item: item[0].as_posix())
    return result


def _transient_runtime_file(path: Path) -> bool:
    return path.name in _TRANSIENT_NAMES or path.name.endswith(_TRANSIENT_SUFFIXES)


def _archive_member_name(info: zipfile.ZipInfo) -> str:
    name = info.filename
    if info.is_dir() or not name or len(name) > MAX_ARCHIVE_PATH_CHARS or "\\" in name or "\0" in name:
        raise ResearchVaultArchiveError("research_archive_invalid")
    path = PurePosixPath(name)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in name.split("/")):
        raise ResearchVaultArchiveError("research_archive_invalid")
    mode = (info.external_attr >> 16) & 0xFFFF
    file_type = stat.S_IFMT(mode)
    if file_type and file_type != stat.S_IFREG:
        raise ResearchVaultArchiveError("research_archive_symlink_forbidden")
    if info.flag_bits & 0x1:
        raise ResearchVaultArchiveError("research_archive_encrypted")
    if name == ARCHIVE_MANIFEST:
        return name
    if path.parts[0] == ARCHIVE_RUNTIME_PREFIX:
        if len(path.parts) < 2:
            raise ResearchVaultArchiveError("research_archive_invalid")
        _runtime_relative_path(PurePosixPath(*path.parts[1:]))
        return name
    if (
        len(path.parts) == 2
        and path.parts[0] == ARCHIVE_OBJECT_PREFIX
        and _OBJECT_ID_RE.fullmatch(path.parts[1]) is not None
    ):
        return name
    raise ResearchVaultArchiveError("research_archive_invalid")


def _runtime_relative_path(path: PurePosixPath) -> None:
    if path.is_absolute() or not path.parts or len(path.as_posix()) > MAX_ARCHIVE_PATH_CHARS:
        raise ResearchVaultArchiveError("research_archive_invalid")
    if any(part in {"", ".", ".."} for part in path.parts):
        raise ResearchVaultArchiveError("research_archive_invalid")
    if any("\\" in part or "\0" in part for part in path.parts):
        raise ResearchVaultArchiveError("research_archive_invalid")
    if _WINDOWS and any(
        part.endswith((" ", ".")) or _windows_reserved(part)
        or any(char in '<>:"|?*' or ord(char) < 32 for char in part)
        for part in path.parts
    ):
        raise ResearchVaultArchiveError("research_archive_invalid")
    if path.parts[0] not in RUNTIME_ITEMS:
        raise ResearchVaultArchiveError("research_archive_invalid")
    if path.parts[0] == "state.json" and len(path.parts) != 1:
        raise ResearchVaultArchiveError("research_archive_invalid")


def _windows_reserved(part: str) -> bool:
    check = getattr(ntpath, "isreserved", None)
    return check(part) if check is not None else PureWindowsPath(part).is_reserved()


def _archive_manifest(value: object) -> JsonObject:
    if not isinstance(value, dict) or value.get("format") != ARCHIVE_FORMAT:
        raise ResearchVaultArchiveError("research_archive_invalid")
    version = value.get("version")
    if version == ARCHIVE_SCHEMA_V1:
        return _archive_manifest_v1(value)
    if version == ARCHIVE_SCHEMA:
        return _archive_manifest_v2(value)
    raise ResearchVaultArchiveError("research_archive_schema_unsupported")


def _archive_manifest_v1(value: JsonObject) -> JsonObject:
    if set(value) != _ARCHIVE_V1_FIELDS:
        raise ResearchVaultArchiveError("research_archive_invalid")
    research = _checked_research(value.get("research"))
    total = _checked_total(value.get("total_bytes"))
    files = value.get("files")
    if not isinstance(files, list) or not files or len(files) > MAX_ARCHIVE_FILES:
        raise ResearchVaultArchiveError("research_archive_invalid")
    checked_files: list[JsonObject] = []
    paths: dict[str, tuple[str, bool]] = {}
    computed_total = 0
    for item in files:
        if not isinstance(item, dict) or set(item) != _FILE_V1_FIELDS:
            raise ResearchVaultArchiveError("research_archive_invalid")
        path = _checked_runtime_path(item.get("path"), paths)
        size = _checked_size(item.get("size"))
        digest = _checked_digest(item.get("sha256"))
        computed_total += size
        checked_files.append({"path": path, "size": size, "sha256": digest})
    if computed_total != total:
        raise ResearchVaultArchiveError("research_archive_manifest_mismatch")
    return {
        "format": ARCHIVE_FORMAT,
        "version": ARCHIVE_SCHEMA_V1,
        "research": research,
        "total_bytes": total,
        "files": checked_files,
    }


def _archive_manifest_v2(value: JsonObject) -> JsonObject:
    if set(value) != _ARCHIVE_V2_FIELDS:
        raise ResearchVaultArchiveError("research_archive_invalid")
    research = _checked_research(value.get("research"))
    total = _checked_total(value.get("total_bytes"))
    objects = value.get("objects")
    files = value.get("files")
    if (
        not isinstance(objects, list)
        or not objects
        or len(objects) > MAX_ARCHIVE_FILES
        or not isinstance(files, list)
        or not files
        or len(files) > MAX_ARCHIVE_FILES
    ):
        raise ResearchVaultArchiveError("research_archive_invalid")
    checked_objects: list[JsonObject] = []
    object_ids: set[str] = set()
    computed_total = 0
    for item in objects:
        if not isinstance(item, dict) or set(item) != _OBJECT_FIELDS:
            raise ResearchVaultArchiveError("research_archive_invalid")
        object_id = item.get("id")
        if not isinstance(object_id, str) or _OBJECT_ID_RE.fullmatch(object_id) is None or object_id in object_ids:
            raise ResearchVaultArchiveError("research_archive_invalid")
        object_ids.add(object_id)
        size = _checked_size(item.get("size"))
        digest = _checked_digest(item.get("sha256"))
        computed_total += size
        checked_objects.append({"id": object_id, "size": size, "sha256": digest})
    if computed_total != total:
        raise ResearchVaultArchiveError("research_archive_manifest_mismatch")
    checked_files: list[JsonObject] = []
    paths: dict[str, tuple[str, bool]] = {}
    referenced: set[str] = set()
    size_by_object = {str(item["id"]): int(item["size"]) for item in checked_objects}
    logical_total = 0
    for item in files:
        if not isinstance(item, dict) or set(item) != _FILE_V2_FIELDS:
            raise ResearchVaultArchiveError("research_archive_invalid")
        path = _checked_runtime_path(item.get("path"), paths)
        object_id = item.get("object")
        if not isinstance(object_id, str) or object_id not in object_ids:
            raise ResearchVaultArchiveError("research_archive_invalid")
        referenced.add(object_id)
        logical_total += size_by_object[object_id]
        if logical_total > MAX_ARCHIVE_BYTES:
            raise ResearchVaultArchiveError("research_archive_too_large")
        checked_files.append({"path": path, "object": object_id})
    if referenced != object_ids:
        raise ResearchVaultArchiveError("research_archive_manifest_mismatch")
    return {
        "format": ARCHIVE_FORMAT,
        "version": ARCHIVE_SCHEMA,
        "research": research,
        "total_bytes": total,
        "files": checked_files,
        "objects": checked_objects,
    }


def _checked_research(value: object) -> JsonObject:
    if not isinstance(value, dict) or set(value) != _RESEARCH_FIELDS:
        raise ResearchVaultArchiveError("research_archive_invalid")
    return {
        "name": _research_name(value.get("name")),
        "created_at": _timestamp_value(value.get("created_at")),
    }


def _checked_total(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0 or value > MAX_ARCHIVE_BYTES:
        raise ResearchVaultArchiveError("research_archive_invalid")
    return value


def _checked_size(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0 or value > MAX_ARCHIVE_FILE_BYTES:
        raise ResearchVaultArchiveError("research_archive_invalid")
    return value


def _checked_digest(value: object) -> str:
    if not isinstance(value, str) or _SHA256_RE.fullmatch(value) is None:
        raise ResearchVaultArchiveError("research_archive_invalid")
    return value


def _checked_runtime_path(value: object, paths: dict[str, tuple[str, bool]]) -> str:
    if not isinstance(value, str) or any(part in {"", ".", ".."} for part in value.split("/")):
        raise ResearchVaultArchiveError("research_archive_invalid")
    relative = PurePosixPath(value)
    _runtime_relative_path(relative)
    normalized = relative.as_posix()
    # Validate all directory prefixes too: case aliases must not merge two trees,
    # and a file cannot also be a parent directory, regardless of manifest order.
    for length in range(1, len(relative.parts) + 1):
        prefix = "/".join(relative.parts[:length])
        key = prefix.casefold() if _WINDOWS else prefix
        is_file = length == len(relative.parts)
        prior = paths.get(key)
        if prior is not None and (is_file or prior[1] or prior[0] != prefix):
            raise ResearchVaultArchiveError("research_archive_invalid")
        paths[key] = (prefix, is_file)
    return normalized


def _encoded_manifest(value: JsonObject) -> bytes:
    body = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(body) > MAX_ARCHIVE_MANIFEST_BYTES:
        raise ResearchVaultArchiveError("research_archive_manifest_too_large")
    return body


def _sqlite_database(path: Path, *, size: int | None = None) -> bool:
    try:
        if (path.stat().st_size if size is None else size) < len(_SQLITE_HEADER):
            return False
        with path.open("rb") as file:
            return file.read(len(_SQLITE_HEADER)) == _SQLITE_HEADER
    except OSError as error:
        raise ResearchVaultArchiveError("research_archive_runtime_changed") from error


def _backup_sqlite_database(source: Path, target: Path) -> None:
    temporary = target.with_name(f".{target.name}.snapshot")
    temporary.unlink(missing_ok=True)
    try:
        uri = f"{source.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=30)) as origin, closing(sqlite3.connect(temporary)) as copy:
            origin.execute("PRAGMA busy_timeout=30000")
            origin.backup(copy)
            result = copy.execute("PRAGMA integrity_check").fetchone()
            if result is None or str(result[0]) != "ok":
                raise ResearchVaultArchiveError("research_archive_sqlite_invalid")
            copy.execute("PRAGMA journal_mode=DELETE")
        temporary.replace(target)
    except ResearchVaultArchiveError:
        raise
    except (OSError, sqlite3.Error) as error:
        raise ResearchVaultArchiveError("research_archive_sqlite_invalid") from error
    finally:
        temporary.unlink(missing_ok=True)
        for suffix in ("-wal", "-shm", "-journal"):
            Path(f"{temporary}{suffix}").unlink(missing_ok=True)


def _require_import_space(staging: Path, total: int) -> None:
    if shutil.disk_usage(staging.parent).free < total + MIN_DISK_HEADROOM_BYTES:
        raise ResearchVaultArchiveError("research_archive_insufficient_storage")


def _research_name(value: object) -> str:
    if not isinstance(value, str):
        raise ResearchVaultArchiveError("research_archive_invalid")
    name = " ".join(value.split())
    if not name or len(name) > 96:
        raise ResearchVaultArchiveError("research_archive_invalid")
    return name


def _timestamp_value(value: object) -> str:
    if not isinstance(value, str):
        raise ResearchVaultArchiveError("research_archive_invalid")
    try:
        parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError as error:
        raise ResearchVaultArchiveError("research_archive_invalid") from error
    return parsed.strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_json(path: Path, value: JsonObject) -> None:
    body = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    with path.open("xb") as file:
        file.write(body)
        file.flush()
        os.fsync(file.fileno())


def _fsync_directory(path: Path) -> None:
    if _WINDOWS:
        # Windows cannot open directories with os.open; extracted files are fsynced.
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    descriptor = os.open(path, flags)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
