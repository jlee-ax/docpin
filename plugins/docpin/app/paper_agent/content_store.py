from __future__ import annotations

import hashlib
import os
import secrets
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Final, Iterable

_LOCK: Final = threading.RLock()
_READ_SIZE: Final = 1024 * 1024


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(_READ_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def write_content_addressed(path: Path, body: bytes, objects_dir: Path) -> str:
    digest = hashlib.sha256(body).hexdigest()
    with _LOCK:
        object_path = _object_path(objects_dir, digest)
        if object_path.exists():
            _verify_object(object_path, digest, len(body))
        else:
            _atomic_write(object_path, body)
        if not _replace_with_link(path, object_path):
            _atomic_write(path, body)
    return digest


def deduplicate_files(paths: Iterable[Path], objects_dir: Path) -> dict[str, int]:
    files_seen = 0
    files_linked = 0
    bytes_reclaimed = 0
    with _LOCK:
        for path in sorted({Path(item) for item in paths}, key=str):
            if path.is_symlink() or not path.is_file():
                continue
            files_seen += 1
            size = path.stat().st_size
            digest = file_digest(path)
            object_path = _object_path(objects_dir, digest)
            if object_path.exists():
                _verify_object(object_path, digest, size)
            else:
                object_path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.link(path, object_path)
                except OSError:
                    _atomic_copy(path, object_path)
            already_linked = _same_file(path, object_path)
            if already_linked or _replace_with_link(path, object_path):
                files_linked += 1
                if not already_linked:
                    bytes_reclaimed += size
    return {
        "files_seen": files_seen,
        "files_linked": files_linked,
        "bytes_reclaimed": bytes_reclaimed,
    }


def prune_content_objects(objects_dir: Path) -> int:
    removed = 0
    if not objects_dir.is_dir():
        return removed
    with _LOCK:
        for path in objects_dir.rglob("*"):
            if path.is_symlink() or not path.is_file():
                continue
            try:
                if path.stat().st_nlink <= 1:
                    path.unlink()
                    removed += 1
            except FileNotFoundError:
                continue
        for directory in sorted(
            (item for item in objects_dir.rglob("*") if item.is_dir()),
            key=lambda item: len(item.parts),
            reverse=True,
        ):
            try:
                directory.rmdir()
            except OSError:
                pass
        try:
            objects_dir.rmdir()
        except OSError:
            pass
    return removed


def _object_path(objects_dir: Path, digest: str) -> Path:
    return Path(objects_dir) / digest[:2] / digest


def _verify_object(path: Path, digest: str, size: int) -> None:
    if path.is_symlink() or not path.is_file() or path.stat().st_size != size or file_digest(path) != digest:
        raise ValueError("content object is invalid")


def _same_file(left: Path, right: Path) -> bool:
    try:
        return os.path.samestat(left.stat(), right.stat())
    except FileNotFoundError:
        return False


def _replace_with_link(path: Path, object_path: Path) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    if _same_file(path, object_path):
        return True
    temporary = path.parent / f".{path.name}.{secrets.token_hex(8)}.link"
    try:
        os.link(object_path, temporary)
        os.replace(temporary, path)
        return True
    except OSError:
        temporary.unlink(missing_ok=True)
        return False


def _atomic_write(path: Path, body: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("wb", delete=False, dir=path.parent) as target:
        target.write(body)
        temporary = Path(target.name)
    temporary.replace(path)


def _atomic_copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as input_file, tempfile.NamedTemporaryFile(
        "wb", delete=False, dir=target.parent
    ) as output_file:
        shutil.copyfileobj(input_file, output_file, _READ_SIZE)
        temporary = Path(output_file.name)
    temporary.replace(target)
