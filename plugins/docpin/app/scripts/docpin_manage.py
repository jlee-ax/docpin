#!/usr/bin/env python3
"""Local, data-preserving DocPin installation and process ownership.

This controller is copied outside the plugin cache so uninstalling a plugin
does not remove the user's ability to stop the app. It never calls a model.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import webbrowser

# This entry point runs from the sealed plugin payload before installation.
sys.dont_write_bytecode = True
if __name__ == "__main__":
    sys.modules.setdefault("docpin_manage", sys.modules[__name__])

from file_lock import lock_exclusive, open_lock_file, unlock

PRODUCT = "docpin"
SCHEMA = 1
MAX_MANIFEST = 2 * 1024 * 1024
VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
HEX = re.compile(r"[0-9a-f]{64}")
NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class ManageError(RuntimeError):
    pass


def read_json(path: Path, maximum: int = MAX_MANIFEST):
    path = safe_path(path)
    if not path.is_file() or path.stat().st_size > maximum:
        raise ManageError(f"Invalid local metadata: {path.name}")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError) as error:
        raise ManageError(f"Invalid JSON: {path.name}") from error
    if not isinstance(value, dict):
        raise ManageError(f"Expected an object: {path.name}")
    return value


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor, name = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, sort_keys=True, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(name)


def safe_path(path: Path) -> Path:
    path = Path(os.path.abspath(path.expanduser()))
    for item in (path, *path.parents):
        if item.is_symlink() or item.is_junction():
            raise ManageError("Installation paths must not contain symbolic links or junctions")
    return path


def default_home() -> Path:
    if os.environ.get("DOCPIN_HOME"):
        return Path(os.environ["DOCPIN_HOME"])
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "DocPin"
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        if not local:
            raise ManageError("LOCALAPPDATA is unavailable")
        return Path(local) / "DocPin"
    return Path.home() / ".local" / "share" / "docpin"


@contextlib.contextmanager
def locked(path: Path, *, blocking: bool = False):
    descriptor = open_lock_file(path)
    try:
        try:
            lock_exclusive(descriptor, blocking=blocking)
        except BlockingIOError as error:
            raise ManageError("Another DocPin management operation is active") from error
        try:
            yield
        finally:
            unlock(descriptor)
    finally:
        os.close(descriptor)


def lock_held(path: Path) -> bool:
    if not path.exists():
        return False
    descriptor = open_lock_file(path)
    try:
        try:
            lock_exclusive(descriptor, blocking=False)
        except BlockingIOError:
            return True
        unlock(descriptor)
        return False
    finally:
        os.close(descriptor)


def version_tuple(version: str):
    if not isinstance(version, str) or VERSION.fullmatch(version) is None:
        raise ManageError("Release version must be an exact major.minor.patch version")
    return tuple(map(int, version.split(".")))


def payload_digest(files: dict) -> str:
    return hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def verify_bundle(bundle: Path) -> dict:
    bundle = safe_path(bundle)
    manifest = read_json(bundle / "docpin-release.json")
    if manifest.get("schema") != SCHEMA or manifest.get("product") != PRODUCT or manifest.get("data_schema") != 1:
        raise ManageError("Unsupported release or research data compatibility contract")
    version_tuple(manifest.get("version"))
    if manifest.get("pi_version") != "0.87.1":
        raise ManageError("Release Pi baseline has not been qualified by this controller")
    files = manifest.get("files")
    if not isinstance(files, dict) or not 1 <= len(files) <= 10000:
        raise ManageError("Invalid release inventory")
    app = safe_path(bundle / "app")
    total = 0
    folded = set()
    for relative, digest in files.items():
        pure = PurePosixPath(relative)
        if (not relative or pure.is_absolute() or str(pure) != relative or "\\" in relative
                or any(part in {".", ".."} or ":" in part for part in pure.parts)
                or relative.casefold() in folded or not isinstance(digest, str) or HEX.fullmatch(digest) is None):
            raise ManageError("Invalid or ambiguous release file path")
        folded.add(relative.casefold())
        path = safe_path(app / relative)
        if not path.is_file():
            raise ManageError(f"Missing release file: {relative}")
        size = path.stat().st_size
        total += size
        if size > 128 * 1024 * 1024 or total > 512 * 1024 * 1024:
            raise ManageError("Release payload exceeds the supported bound")
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ManageError(f"Release checksum mismatch: {relative}")
    actual = set()
    for path in app.rglob("*"):
        if path.is_symlink() or path.is_junction():
            raise ManageError("Release payload contains a symbolic link or junction")
        if path.is_file():
            actual.add(path.relative_to(app).as_posix())
        elif not path.is_dir():
            raise ManageError("Release payload contains a special file")
    if actual != set(files):
        raise ManageError("Release payload does not match its complete inventory")
    required = {"server.py", "index.html", "package.json", ".pi/settings.json", "AGENTS.md",
                "scripts/run_local.py", "scripts/docpin_manage.py", "scripts/file_lock.py", "scripts/windows_process.py", "scripts/owned_process.py"}
    if not required <= set(files):
        raise ManageError("Release is missing required runtime files")
    digest = payload_digest(files)
    if manifest.get("payload_sha256", digest) != digest:
        raise ManageError("Release inventory digest mismatch")
    return {**manifest, "payload_sha256": digest, "payload_bytes": total}


def installation(home: Path) -> dict:
    value = read_json(home / "installation.json")
    if (value.get("schema") != SCHEMA or value.get("product") != PRODUCT
            or re.fullmatch(r"[0-9a-f]{32}", str(value.get("installation_id"))) is None):
        raise ManageError("Directory is not a managed DocPin installation")
    ports = value.get("ports")
    if (not isinstance(ports, dict) or set(ports) != {"app", "docling", "search"}
            or any(type(port) is not int or not 1024 <= port <= 65535 for port in ports.values())
            or len(set(ports.values())) != 3):
        raise ManageError("Installation port metadata is invalid")
    for part in ("run", "data", "releases", "control", "logs"):
        safe_path(home / part)
    return value


def current_release(home: Path, state: dict) -> Path:
    current = state.get("current")
    if not isinstance(current, dict) or re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+-[0-9a-f]{16}", str(current.get("key"))) is None:
        raise ManageError("DocPin runtime is not installed; install a verified bundle")
    return safe_path(home / "releases" / current["key"])


def runtime_record(home: Path):
    path = home / "run" / "runtime.json"
    return read_json(path) if path.exists() else None


def request_json(url: str, *, payload=None, headers=None, timeout: float = 3):
    encoded = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(url, data=encoded, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with NO_PROXY.open(request, timeout=timeout) as response:
            return json.loads(response.read(256 * 1024))
    except urllib.error.HTTPError as error:
        error.close()
        if error.code == 409:
            raise ManageError("DocPin has active work or an account operation; finish it before updating or removing") from error
        raise ManageError(f"Local app request returned HTTP {error.code}") from error


def owned_health(state: dict, record: dict):
    value = request_json(f"http://127.0.0.1:{state['ports']['app']}/healthz")
    expected = {"installation_id": state["installation_id"], "instance_id": record["instance_id"], "version": record["version"]}
    if value.get("runtime") != expected:
        raise ManageError("The port belongs to another app or DocPin instance; no process was stopped")
    return value


def status(home: Path) -> dict:
    state = installation(home)
    record = runtime_record(home)
    held = lock_held(home / "run" / "supervisor.lock")
    health = False
    if record:
        try:
            owned_health(state, record)
            health = True
        except (OSError, ValueError, ManageError):
            pass
    return {"ok": True, "installation_id": state["installation_id"], "version": (state.get("current") or {}).get("version"),
            "state": "running" if health and held else "orphaned" if health else "starting" if held and record and record.get("state") == "starting" else "unhealthy" if held else "stopped",
            "url": f"http://127.0.0.1:{state['ports']['app']}/", "data_preserved": (home / "data").is_dir()}


def check_ports(ports: dict) -> None:
    if set(ports) != {"app", "docling", "search"} or len(set(ports.values())) != 3:
        raise ManageError("App, parser and search ports must be different")
    for value in ports.values():
        if type(value) is not int or not 1024 <= value <= 65535:
            raise ManageError("Local ports must be between 1024 and 65535")
    sockets = []
    try:
        for value in ports.values():
            connection = socket.socket()
            sockets.append(connection)
            if os.name == "nt":
                connection.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                # TIME_WAIT is not a listening owner. A live listener still conflicts.
                connection.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            connection.bind(("127.0.0.1", value))
    except OSError as error:
        raise ManageError("A required local port is in use; no existing process was modified") from error
    finally:
        for connection in sockets:
            connection.close()


def host_environment() -> dict:
    allowed = {"PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL", "LC_CTYPE",
               "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "USERPROFILE", "LOCALAPPDATA", "APPDATA",
               "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS",
               "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "SSH_AUTH_SOCK", "XDG_CONFIG_HOME", "XDG_CACHE_HOME",
               "PI_CODING_AGENT_DIR"}
    return {key: value for key, value in os.environ.items() if key.upper() in allowed}


def cleanup_owned_services(home: Path, state: dict) -> None:
    record = runtime_record(home)
    if not record or record.get("installation_id") != state["installation_id"]:
        return
    project = "docpin-" + state["installation_id"]
    command = ["docker", "ps", "--filter", "label=com.docker.compose.project=" + project,
               "--format", '{"id":"{{.ID}}","service":"{{.Label "com.docker.compose.service"}}"}']
    result = subprocess.run(command, capture_output=True, text=True, timeout=15, env=host_environment())
    if result.returncode:
        raise ManageError("Could not verify this installation's container cleanup; no release was removed")
    containers = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
    if any(item.get("service") not in {"docling", "search"}
           or re.fullmatch(r"[0-9a-f]{12,64}", str(item.get("id"))) is None for item in containers):
        raise ManageError("Unexpected container in this installation; no container was stopped")
    if containers:
        stopped = subprocess.run(["docker", "stop", "--time", "5", *[item["id"] for item in containers]],
                                 capture_output=True, text=True, timeout=30, env=host_environment())
        if stopped.returncode:
            raise ManageError("Owned containers did not finish stopping; no release was removed")


def runtime_environment(home: Path, release: Path | None = None) -> dict:
    env = host_environment()
    if release is None:
        state = installation(home)
        if not state.get("current"):
            return env
        release = current_release(home, state)
    manifest = release / "app/scripts/docpin_toolchain.json"
    if manifest.exists():
        from docpin_toolchain import environment
        return environment(home, manifest, env)
    return env  # Qualified legacy releases retain their original host-runtime contract.


def doctor(env: dict | None = None) -> dict:
    env = env if env is not None else host_environment()
    checks = [{"name": "python", "version": sys.version.split()[0], "ok": sys.version_info >= (3, 12)}]
    for name, args in (("node", ["node", "--version"]), ("npm", ["npm", "--version"]), ("docker_compose", ["docker", "compose", "version", "--short"]),
                       ("docker_engine", ["docker", "info", "--format", "{{.OSType}}"])):
        executable = shutil.which(args[0], path=env.get("PATH"))
        try:
            if not executable:
                raise OSError("not installed")
            command = [executable, *args[1:]]
            if os.name == "nt" and name == "npm":
                from windows_process import _direct_command
                command = _direct_command(command)
            result = subprocess.run(command, capture_output=True, text=True, timeout=30, env=env)
            value = result.stdout.strip()[:200]
            ok = result.returncode == 0
            if name == "node":
                ok = ok and re.fullmatch(r"v24\.[0-9]+\.[0-9]+", value) is not None
            if name == "docker_engine":
                ok = ok and value == "linux"
            checks.append({"name": name, "version": value, "ok": ok})
        except (OSError, subprocess.TimeoutExpired):
            checks.append({"name": name, "ok": False})
    if env.get("DOCPIN_MANAGED_PYTHON"):
        try:
            endpoint = env.get("DOCKER_HOST", "") if not env.get("DOCKER_CONTEXT") else ""
            if not endpoint:
                result = subprocess.run(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
                                        capture_output=True, text=True, timeout=15, env=env)
                endpoint = result.stdout.strip() if result.returncode == 0 else ""
            local = endpoint.startswith("unix:///") or endpoint.startswith("npipe:////./pipe/")
            checks.append({"name": "local_docker_context", "ok": local})
        except (OSError, subprocess.TimeoutExpired):
            checks.append({"name": "local_docker_context", "ok": False})
    return {"ok": all(item["ok"] for item in checks), "checks": checks,
            "requirements": "Python >=3.12, Node 24 LTS with npm, Docker Compose and a running Linux container engine"}


def cleanup_staging(home: Path) -> None:
    # Under management.lock, only our mkdtemp namespace can be an abandoned copy.
    for path in (home / "releases").iterdir():
        if re.fullmatch(r"\.staging-[a-z0-9_]{8}", path.name):
            if path.is_symlink() or path.is_junction() or not path.is_dir():
                raise ManageError("Unexpected staging entry; nothing was removed")
            shutil.rmtree(path)


def install(home: Path, bundle: Path, *, ports: dict, update: bool = False) -> dict:
    home = safe_path(home)
    manifest = verify_bundle(bundle)
    env = runtime_environment(home, bundle)  # Dependencies must be staged before activation.
    marker = home / "installation.json"
    if not marker.exists():
        if update:
            raise ManageError("Install DocPin before updating")
        if home.exists() and any(home.iterdir()):
            raise ManageError("Refusing to install into an unmanaged nonempty directory")
        check_ports(ports)
        home.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = Path(tempfile.mkdtemp(prefix=".docpin-install-", dir=home.parent))
        try:
            for part in ("run", "data", "releases", "control", "logs"):
                (temporary / part).mkdir(mode=0o700)
            write_json(temporary / "installation.json", {"schema": SCHEMA, "product": PRODUCT, "installation_id": secrets.token_hex(16),
                                                          "ports": ports, "current": None, "previous": None})
            if home.exists():
                home.rmdir()  # Only the explicitly selected, still-empty target.
            os.rename(temporary, home)
        finally:
            if temporary.exists():
                shutil.rmtree(temporary)
    with locked(home / "run" / "management.lock"):
        state = installation(home)
        cleanup_staging(home)
        old = state.get("current")
        if old:
            comparison = (version_tuple(manifest["version"]), version_tuple(old["version"]))
            if comparison[0] < comparison[1]:
                raise ManageError("An older plugin cannot downgrade the installed DocPin runtime")
            if comparison[0] == comparison[1] and old["payload_sha256"] != manifest["payload_sha256"]:
                raise ManageError("This version already identifies different bytes; publish a new version")
            if old["payload_sha256"] == manifest["payload_sha256"] and old["version"] == manifest["version"]:
                verify_bundle(current_release(home, state))
                return {"ok": True, "state": "already_installed", "version": old["version"]}
            if not update:
                raise ManageError("Use update to activate a newer runtime")
            if old["data_schema"] != manifest["data_schema"]:
                raise ManageError("Data migration requires a separately qualified release")
        was_running = lock_held(home / "run" / "supervisor.lock") or lock_held(home / "run" / "launcher.lock")
        if status(home)["state"] == "orphaned":
            raise ManageError("An orphaned runtime still serves this installation; code was not replaced")
        key = f"{manifest['version']}-{manifest['payload_sha256'][:16]}"
        target = home / "releases" / key
        staging = Path(tempfile.mkdtemp(prefix=".staging-", dir=home / "releases"))
        try:
            if shutil.disk_usage(home).free < manifest["payload_bytes"] * 2 + 64 * 1024 * 1024:
                raise ManageError("Not enough disk space to stage the release safely")
            shutil.copytree(bundle / "app", staging / "app")
            write_json(staging / "docpin-release.json", manifest)
            verify_bundle(staging)
            if target.exists():
                verified = verify_bundle(target)
                if verified["payload_sha256"] != manifest["payload_sha256"]:
                    raise ManageError("Existing release directory is not the expected payload")
            else:
                os.replace(staging, target)
            if was_running:
                stop_runtime(home, cancel=False)
            pin = home / "data" / ".pi-agent-runtime.json"
            if not pin.exists():
                write_json(pin, {"version": manifest["pi_version"]})
            # The persistent controller remains usable after plugin removal.
            for name in ("docpin_manage.py", "file_lock.py", "windows_process.py", "owned_process.py"):
                source = target / "app" / "scripts" / name
                temp = home / "control" / f".{name}.new"
                shutil.copyfile(source, temp)
                os.replace(temp, home / "control" / name)
            toolchain = target / "app/scripts/docpin_toolchain.py"
            if toolchain.exists():
                temp = home / "control/.docpin_toolchain.py.new"
                shutil.copyfile(toolchain, temp)
                os.replace(temp, home / "control/docpin_toolchain.py")
            current = {"key": key, "version": manifest["version"], "payload_sha256": manifest["payload_sha256"], "data_schema": manifest["data_schema"]}
            write_json(home / "run" / "activation.json", {"schema": 1, "previous": old, "candidate": current, "phase": "prepared"})
            write_json(marker, {**state, "current": current, "previous": old,
                                "controller_python": env.get("DOCPIN_MANAGED_PYTHON", sys.executable)})
            write_json(home / "run" / "activation.json", {"schema": 1, "previous": old, "candidate": current, "phase": "activated"})
        finally:
            if staging.exists():
                shutil.rmtree(staging)
        return {"ok": True, "state": "installed", "version": manifest["version"], "data_preserved": True,
                "start_required": True, "restart_required": was_running, "release_key": key,
                "controller_python": env.get("DOCPIN_MANAGED_PYTHON", sys.executable),
                "controller": str(home / "control" / "docpin_manage.py")}


def rollback(home: Path, *, expected_key: str | None = None) -> dict:
    with locked(home / "run" / "management.lock"):
        state = installation(home)
        if expected_key is not None and (state.get("current") or {}).get("key") != expected_key:
            raise ManageError("Another operation changed the active release; it was not rolled back")
        previous = state.get("previous")
        if not isinstance(previous, dict) or previous.get("data_schema") != (state.get("current") or {}).get("data_schema"):
            raise ManageError("There is no schema-compatible previous runtime")
        verify_bundle(current_release(home, {**state, "current": previous}))
        stop_runtime(home)
        write_json(home / "installation.json", {**state, "current": previous, "previous": None})
        write_json(home / "run" / "activation.json", {"schema": 1, "phase": "rolled_back", "current": previous})
        return {"ok": True, "state": "rolled_back", "version": previous["version"], "data_preserved": True, "start_required": True}


def start_runtime(home: Path, *, timeout: float = 660, open_browser: bool = False, expected_key: str | None = None) -> dict:
    with locked(home / "run" / "management.lock"):
        state = installation(home)
        if expected_key is not None and (state.get("current") or {}).get("key") != expected_key:
            raise ManageError("Another operation changed the active release; no stale restart was performed")
        current = status(home)
        if current["state"] == "running":
            if open_browser:
                webbrowser.open(current["url"])
            return {**current, "reused": True}
        if current["state"] == "orphaned":
            raise ManageError("An orphaned owned app is still running; no duplicate runtime was launched")
        if lock_held(home / "run" / "supervisor.lock") or lock_held(home / "run" / "launcher.lock"):
            raise ManageError("DocPin is starting or stopping; no duplicate runtime was launched")
        release = current_release(home, state)
        verify_bundle(release)
        env = runtime_environment(home, release)
        verified = doctor(env)
        if not verified["ok"]:
            raise ManageError(json.dumps(verified))
        cleanup_owned_services(home, state)
        check_ports(state["ports"])
        instance = secrets.token_hex(16)
        record = {"schema": 1, "installation_id": state["installation_id"], "instance_id": instance,
                  "version": state["current"]["version"], "release_key": state["current"]["key"],
                  "state": "starting", "control_token": secrets.token_hex(32)}
        write_json(home / "run" / "runtime.json", record)
        script = home / "control" / "docpin_manage.py"
        command = [env.get("DOCPIN_MANAGED_PYTHON", sys.executable), "-B", str(script), "--home", str(home), "_serve", "--instance", instance]
        kwargs = {"start_new_session": True} if os.name != "nt" else {
            "creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
        log = home / "logs" / "runtime.log"
        if log.exists() and log.stat().st_size > 8 * 1024 * 1024:
            os.replace(log, log.with_suffix(".previous.log"))
        with log.open("ab", buffering=0) as handle:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=handle, stderr=handle,
                                       env=env, cwd=home, **kwargs)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise ManageError("DocPin startup exited; inspect the local runtime log")
            current = status(home)
            if current["state"] == "running":
                if open_browser:
                    webbrowser.open(current["url"])
                return current
            time.sleep(0.25)
        write_json(home / "run" / "cancel.json", {"instance_id": instance})
        try:
            process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            raise ManageError("Startup exceeded its deadline; cleanup remains in progress") from None
        raise ManageError("DocPin startup exceeded its deadline and was stopped")


def stop_runtime(home: Path, *, cancel: bool = False) -> dict:
    state = installation(home)
    record = runtime_record(home)
    if not lock_held(home / "run" / "supervisor.lock"):
        if lock_held(home / "run" / "launcher.lock"):
            raise ManageError("An orphaned launcher still owns this installation; no code or data was removed")
        if status(home)["state"] == "orphaned":
            raise ManageError("An orphaned owned app is still running; no code or data was removed")
        cleanup_owned_services(home, state)
        return {"ok": True, "state": "stopped", "already_stopped": True}
    if not record or record.get("installation_id") != state["installation_id"]:
        raise ManageError("Runtime ownership could not be established")
    if cancel:
        write_json(home / "run" / "cancel.json", {"instance_id": record["instance_id"]})
    else:
        try:
            owned_health(state, record)
        except OSError as error:
            raise ManageError("Runtime is not ready; stop --cancel explicitly cancels only this owned launch") from error
        request_json(f"http://127.0.0.1:{state['ports']['app']}/api/local-runtime/stop",
                     payload={"instance_id": record["instance_id"]}, headers={"X-DocPin-Control": record["control_token"]}, timeout=45)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if not lock_held(home / "run" / "supervisor.lock") and not lock_held(home / "run" / "launcher.lock"):
            cleanup_owned_services(home, state)
            return {"ok": True, "state": "stopped", "data_preserved": True}
        time.sleep(0.1)
    raise ManageError("Owned runtime cleanup has not finished; no installation files were removed")


def supervise(home: Path, instance: str) -> int:
    from owned_process import start_process
    from windows_process import stop_process
    with locked(home / "run" / "supervisor.lock"):
        state = installation(home)
        record = runtime_record(home)
        if not record or record.get("instance_id") != instance or record.get("release_key") != state["current"]["key"]:
            raise ManageError("Launch ownership changed")
        release = current_release(home, state) / "app"
        env = runtime_environment(home, release.parent)
        env.update({"DOCPIN_HOME": str(home), "DOCPIN_INSTALL_ID": state["installation_id"], "DOCPIN_INSTANCE_ID": instance,
                    "DOCPIN_RELEASE_VERSION": record["version"], "DOCPIN_CONTROL_TOKEN": record["control_token"],
                    "DATA_DIR": str(home / "data"), "DOCPIN_PI_RUNTIME_FILE": str(home / "data" / ".pi-agent-runtime.json"),
                    "PORT": str(state["ports"]["app"]), "DOCPIN_DOCLING_PORT": str(state["ports"]["docling"]),
                    "DOCPIN_SEARCH_PORT": str(state["ports"]["search"]), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1"})
        stopping = False

        def interrupted(_signum, _frame):
            nonlocal stopping
            stopping = True

        signal.signal(signal.SIGTERM, interrupted)
        signal.signal(signal.SIGINT, interrupted)
        child = start_process([sys.executable, str(release / "scripts" / "run_local.py")], cwd=release, env=env,
                              start_new_session=True, grace_seconds=15)
        try:
            while child.poll() is None:
                path = home / "run" / "cancel.json"
                cancel = path.exists() and read_json(path).get("instance_id") == instance
                if stopping or cancel:
                    if os.name == "nt":
                        stop_process(child, 15, 3)
                    else:
                        os.killpg(child.pid, signal.SIGTERM)
                        try:
                            child.wait(timeout=20)
                        except subprocess.TimeoutExpired:
                            os.killpg(child.pid, signal.SIGKILL)
                            child.wait(timeout=3)
                    break
                if record["state"] == "starting":
                    try:
                        owned_health(state, record)
                        record["state"] = "running"
                        write_json(home / "run" / "runtime.json", record)
                    except (OSError, ValueError, ManageError):
                        pass
                time.sleep(0.2)
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=20)
            record.update(state="stopped" if child.returncode == 0 or stopping else "failed", exit_code=child.returncode)
            record.pop("control_token", None)
            write_json(home / "run" / "runtime.json", record)
        return child.returncode or 0


def uninstall(home: Path) -> dict:
    with locked(home / "run" / "management.lock"):
        state = installation(home)
        stop_runtime(home)
        cleanup_staging(home)
        # Delete only manifest-owned releases, never research, accounts or global caches.
        for path in (home / "releases").iterdir():
            if path.is_symlink() or path.is_junction() or not path.is_dir():
                raise ManageError("Unexpected release entry; nothing was removed")
            verify_bundle(path)
        write_json(home / "installation.json", {**state, "current": None, "previous": None})
        for path in (home / "releases").iterdir():
            shutil.rmtree(path)
        return {"ok": True, "state": "uninstalled", "data_preserved": True, "accounts_unchanged": True,
                "plugin_removal_separate": True, "private_runtimes_retained": True,
                "controller_python": state.get("controller_python", sys.executable),
                "controller": str(home / "control" / "docpin_manage.py")}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=None)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor")
    for name in ("install", "update"):
        item = commands.add_parser(name)
        item.add_argument("--bundle", type=Path, required=True)
        item.add_argument("--port", type=int, default=8765)
        item.add_argument("--docling-port", type=int, default=5001)
        item.add_argument("--search-port", type=int, default=8888)
    start = commands.add_parser("start")
    start.add_argument("--open", action="store_true")
    start.add_argument("--timeout", type=float, default=660)
    commands.add_parser("status")
    stop = commands.add_parser("stop")
    stop.add_argument("--cancel", action="store_true", help="Explicitly cancel this owned launch instead of waiting for a safe checkpoint")
    commands.add_parser("uninstall", help="Keep all research and settings; remove runtime releases only")
    undo = commands.add_parser("rollback", help="Restore the retained compatible runtime without replacing research data")
    undo.add_argument("--expected-key", default=None, help=argparse.SUPPRESS)
    internal = commands.add_parser("_serve", help=argparse.SUPPRESS)
    internal.add_argument("--instance", required=True)
    args = parser.parse_args(argv)
    try:
        home = safe_path(args.home or default_home())
        if args.command == "doctor":
            result = doctor(runtime_environment(home) if (home / "installation.json").exists() else None)
        elif args.command in {"install", "update"}:
            result = install(home, safe_path(args.bundle), ports={"app": args.port, "docling": args.docling_port, "search": args.search_port}, update=args.command == "update")
            if result.get("restart_required"):
                try:
                    running = start_runtime(home, expected_key=result["release_key"])
                    result.update(start_required=False, runtime=running)
                except (ManageError, OSError) as error:
                    rollback(home, expected_key=result["release_key"])
                    restored = start_runtime(home)
                    raise ManageError(f"Update startup failed; previous runtime restored ({restored['version']}): {error}") from error
        elif args.command == "start":
            result = start_runtime(home, timeout=max(1, min(900, args.timeout)), open_browser=args.open)
        elif args.command == "status":
            result = status(home)
        elif args.command == "stop":
            with locked(home / "run" / "management.lock"):
                result = stop_runtime(home, cancel=args.cancel)
        elif args.command == "uninstall":
            result = uninstall(home)
        elif args.command == "rollback":
            result = rollback(home, expected_key=args.expected_key)
        else:
            return supervise(home, args.instance)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("ok") else 1
    except (ManageError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
