"""Commit a handoff record before acknowledging it; never create a missing scope."""
import os
import tempfile
from pathlib import Path


def sync_directory(path: Path) -> None:
    if os.name != "nt":
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def commit_bytes(path: Path, raw: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        tmp = Path(output.name)
        try:
            output.write(raw)
            output.flush()
            os.fsync(output.fileno())
        except BaseException:
            output.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
        sync_directory(path.parent)
    finally:
        tmp.unlink(missing_ok=True)
