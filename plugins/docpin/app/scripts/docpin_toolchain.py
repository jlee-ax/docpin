"""Pinned, per-installation runtimes. Never alters system Python, Node or Docker."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlsplit
import zipfile

sys.dont_write_bytecode = True

from docpin_manage import ManageError, locked, read_json, safe_path, write_json

MAX_EXPANDED = 768 * 1024 * 1024


def platform_key() -> str:
    machine = platform.machine().lower()
    if sys.platform == "darwin":
        if machine == "arm64":
            return "darwin-arm64"
        if machine == "x86_64":
            # Rosetta reports x86_64, so confirm the underlying ARM hardware.
            arm = subprocess.run(["/usr/sbin/sysctl", "-n", "hw.optional.arm64"],
                                 capture_output=True, text=True, timeout=5)
            if arm.returncode == 0 and arm.stdout.strip() == "1":
                return "darwin-arm64"
    elif sys.platform == "win32":
        native = os.environ.get("PROCESSOR_ARCHITEW6432", os.environ.get("PROCESSOR_ARCHITECTURE", machine)).lower()
        if native in {"amd64", "x86_64"} and machine in {"amd64", "x86_64"}:
            return "win32-x64"
    raise ManageError("Supported hosts: Apple Silicon macOS and Windows x64 only")


def load_spec(path: Path) -> dict:
    value = read_json(path)
    if value.get("schema") != 1 or set(value.get("platforms", {})) != {"darwin-arm64", "win32-x64"}:
        raise ManageError("Unsupported toolchain manifest")
    selected = value["platforms"][platform_key()]
    if set(selected) != {"python", "node"}:
        raise ManageError("Incomplete toolchain manifest")
    for item in selected.values():
        url = urlsplit(item.get("url", ""))
        relative = item.get("executable", "")
        if (url.scheme != "https" or url.hostname not in {"github.com", "nodejs.org"}
                or url.username or url.password or url.query or url.fragment
                or re.fullmatch(r"[0-9a-f]{64}", item.get("sha256", "")) is None
                or re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", item.get("version", "")) is None
                or type(item.get("size")) is not int or not 0 < item["size"] <= 100 * 1024 * 1024
                or item.get("format") not in {"tar.gz", "zip"}
                or not relative or "\\" in relative or ":" in relative
                or PurePosixPath(relative).is_absolute() or ".." in PurePosixPath(relative).parts):
            raise ManageError("Invalid pinned toolchain artifact")
    return selected


def tools_home(home: Path) -> Path:
    home = safe_path(home)
    return safe_path(home.with_name(home.name + ".runtime"))


def initialize(home: Path) -> Path:
    root = tools_home(home)
    expected = {"schema": 1, "product": "docpin-toolchain", "home": str(safe_path(home))}
    if not root.exists():
        root.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(prefix=".docpin-tools-", dir=root.parent))
        try:
            write_json(temporary / "ownership.json", expected)
            try:
                os.rename(temporary, root)
            except FileExistsError:
                pass
        finally:
            if temporary.exists():
                shutil.rmtree(temporary)
    if read_json(root / "ownership.json") != expected:
        raise ManageError("Toolchain directory belongs to a different installation")
    return root


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def archive_valid(path: Path, item: dict) -> bool:
    path = safe_path(path)
    return path.is_file() and path.stat().st_size == item["size"] and digest(path) == item["sha256"]


def fetch_archive(root: Path, item: dict, supplied: Path | None = None) -> Path:
    folder = safe_path(root / "archives")
    folder.mkdir(exist_ok=True)
    target = safe_path(folder / item["sha256"])
    if archive_valid(target, item):
        return target
    fd, temporary = tempfile.mkstemp(prefix=".download-", dir=folder)
    os.close(fd)
    temp = Path(temporary)
    try:
        if supplied is not None:
            if not archive_valid(supplied, item):
                raise ManageError("Bootstrap Python archive checksum mismatch")
            shutil.copyfile(supplied, temp)
        else:
            curl = (Path(os.environ["SYSTEMROOT"]) / "System32/curl.exe") if os.name == "nt" else Path("/usr/bin/curl")
            subprocess.run([str(curl), "--fail", "--location", "--silent", "--show-error",
                            "--proto", "=https", "--proto-redir", "=https", "--connect-timeout", "20",
                            "--max-time", "900", "--max-filesize", str(item["size"]),
                            "--output", str(temp), item["url"]], check=True, timeout=920)
        if not archive_valid(temp, item):
            raise ManageError("Runtime download checksum or size mismatch; no runtime was activated")
        os.replace(temp, target)
        return target
    finally:
        temp.unlink(missing_ok=True)


def unpack(archive: Path, destination: Path, kind: str) -> None:
    if kind == "tar.gz":
        with tarfile.open(archive, "r:gz") as handle:
            members = handle.getmembers()
            if len(members) > 30000 or sum(m.size for m in members) > MAX_EXPANDED:
                raise ManageError("Runtime archive exceeds extraction limits")
            # Pinned Python/Node distributions contain internal symlinks.
            handle.extractall(destination, members=members, filter="data")
    else:
        with zipfile.ZipFile(archive) as handle:
            members = handle.infolist()
            if len(members) > 30000 or sum(m.file_size for m in members) > MAX_EXPANDED:
                raise ManageError("Runtime archive exceeds extraction limits")
            seen = set()
            for member in members:
                if member.orig_filename != member.filename:
                    raise ManageError("Runtime archive member was normalized unexpectedly")
                name = member.orig_filename.rstrip("/")
                path = PurePosixPath(name)
                if (not name or path.is_absolute() or str(path) != name or ".." in path.parts
                        or "\\" in name or ":" in name or name.casefold() in seen
                        or (member.external_attr >> 16) & 0o170000 == 0o120000):
                    raise ManageError("Unsafe runtime archive member")
                seen.add(name.casefold())
            handle.extractall(destination)


def inventory(root: Path) -> dict:
    files = {}
    for path in sorted(root.rglob("*")):
        if path.name == ".receipt.json" and path.parent == root:
            continue
        name = path.relative_to(root).as_posix()
        if path.is_junction():
            raise ManageError("Unexpected runtime junction")
        if path.is_symlink():
            if not path.resolve().is_relative_to(root.resolve()):
                raise ManageError("Runtime symlink escapes its immutable root")
            files[name] = {"link": os.readlink(path)}
        elif path.is_file():
            files[name] = digest(path)
        elif not path.is_dir():
            raise ManageError("Unexpected special runtime file")
    return files


def runtime_folder(root: Path, name: str, item: dict) -> Path:
    return safe_path(root / (name + "-" + item["sha256"]))


def verify_runtime(root: Path, name: str, item: dict) -> Path:
    folder = runtime_folder(root, name, item)
    receipt = read_json(folder / ".receipt.json", 8 * 1024 * 1024)
    if receipt.get("artifact") != item or receipt.get("files") != inventory(folder):
        raise ManageError(f"Dedicated {name} files changed; no system runtime was substituted")
    executable = safe_path(folder / item["executable"])
    if not executable.is_file():
        raise ManageError(f"Dedicated {name} executable is missing")
    return executable


def prepare(home: Path, manifest: Path, python_archive: Path | None = None) -> dict:
    spec = load_spec(manifest)
    root = initialize(home)
    with locked(root / "prepare.lock"):
        for parent, prefix in ((root, r"\.extract-[a-z0-9_]{8}"), (root / "archives", r"\.download-[a-z0-9_]{8}")):
            if parent.exists():
                for abandoned in parent.iterdir():
                    if re.fullmatch(prefix, abandoned.name):
                        safe_path(abandoned)
                        if abandoned.is_dir():
                            shutil.rmtree(abandoned)
                        else:
                            abandoned.unlink()
        if shutil.disk_usage(root).free < 1024 * 1024 * 1024:
            raise ManageError("At least 1 GiB free space is needed for safe runtime preparation")
        for name, item in spec.items():
            target = runtime_folder(root, name, item)
            if target.exists():
                verify_runtime(root, name, item)
                continue
            archive = fetch_archive(root, item, python_archive if name == "python" else None)
            stage = Path(tempfile.mkdtemp(prefix=".extract-", dir=root))
            try:
                unpack(archive, stage, item["format"])
                executable = safe_path(stage / item["executable"])
                result = subprocess.run([str(executable), "--version"], capture_output=True, text=True, timeout=20)
                if result.returncode or result.stdout.strip().removeprefix("Python ").removeprefix("v") != item["version"]:
                    raise ManageError(f"Dedicated {name} version probe failed")
                write_json(stage / ".receipt.json", {"artifact": item, "files": inventory(stage)})
                os.replace(stage, target)
            finally:
                if stage.exists():
                    shutil.rmtree(stage)
        # An empty user/global config avoids inheriting registry and script overrides.
        for name in ("npm-user-config", "npm-global-config"):
            safe_path(root / name).touch(exist_ok=True)
        return environment(home, manifest, {})


def windows_system_docker_root() -> Path:
    return Path(os.environ["PROGRAMFILES"]) / "Docker/Docker"


def windows_docker_roots() -> tuple[list[Path], bool]:
    import winreg
    roots = [Path(os.environ["LOCALAPPDATA"]) / "Programs/DockerDesktop", windows_system_docker_root()]
    registered = False
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Docker Desktop") as key:
                registered = True
                location, kind = winreg.QueryValueEx(key, "InstallLocation")
            if kind == winreg.REG_SZ and isinstance(location, str) and Path(location).is_absolute():
                roots.append(Path(location))
        except FileNotFoundError:
            pass
    return list(dict.fromkeys(roots)), registered


def docker_roots() -> list[Path]:
    if os.name == "nt":
        return windows_docker_roots()[0]
    return [Path("/Applications/Docker.app"), Path.home() / "Applications/Docker.app"]


def docker_environment(inherited: dict) -> dict:
    env = dict(inherited)
    suffix = "resources/bin" if os.name == "nt" else "Contents/Resources/bin"
    candidates = [root / suffix for root in docker_roots()]
    if sys.platform == "darwin":
        candidates.extend([Path.home() / ".docker/bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin")])
    paths = [env.get("PATH", os.defpath), *(str(p) for p in candidates if p.is_dir())]
    env["PATH"] = os.pathsep.join(paths)
    return env


def environment(home: Path, manifest: Path, inherited: dict) -> dict:
    spec = load_spec(manifest)
    root = tools_home(home)
    python = verify_runtime(root, "python", spec["python"])
    node = verify_runtime(root, "node", spec["node"])
    config = safe_path(root / "npm-user-config")
    global_config = safe_path(root / "npm-global-config")
    if any(not p.is_file() or p.stat().st_size for p in (config, global_config)):
        raise ManageError("Dedicated npm configs must remain empty")
    env = docker_environment(inherited)
    paths = [str(python.parent), str(node.parent), env["PATH"]]
    env.update({"PATH": os.pathsep.join(paths),
                "NPM_CONFIG_CACHE": str(safe_path(root / "npm-cache")),
                "NPM_CONFIG_USERCONFIG": str(config), "NPM_CONFIG_GLOBALCONFIG": str(global_config),
                "NPM_CONFIG_REGISTRY": "https://registry.npmjs.org", "NPM_CONFIG_IGNORE_SCRIPTS": "true",
                "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1",
                "DOCPIN_MANAGED_PYTHON": str(python), "DOCPIN_PYTHON": str(python)})
    return env
