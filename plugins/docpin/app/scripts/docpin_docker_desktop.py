"""First-setup Docker prerequisite. Probe before making any shared-software change."""
from __future__ import annotations

import contextlib
from dataclasses import dataclass
import hashlib
import json
import ntpath
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import subprocess
import tempfile
import time

from docpin_manage import ManageError, host_environment
import docpin_toolchain as toolchain


@dataclass(frozen=True)
class Engine:
    state: str
    detail: str = ""
    executable: str = ""
    compose: str = ""
    version: str = ""
    endpoint: str = ""


# Docker Desktop 4.102.0, build 247973. SHA-256 values from the two official
# checksums.txt files linked by https://docs.docker.com/desktop/release-notes/#41020.
INSTALLERS = {
    "darwin-arm64": ("mac/main/arm64/247973/Docker.dmg", 574231534,
                     "c9a34fff8702323ded38d525421d4f3e95530413f7ce540f975d1713193f4567"),
    "win32-x64": ("win/main/amd64/247973/Docker%20Desktop%20Installer.exe", 605010864,
                  "2316010b90643b9b762b57bb3b1711994a1b508478513d24cb63d6b24a9e2862"),
}


def windows_path_type(path: Path) -> int | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return stat.S_IFLNK
    return stat.S_IFMT(info.st_mode)


def windows_uninstall_residue(root: Path) -> str | None:
    with os.scandir(root) as entries:
        entry = next(entries, None)
        if entry is None:
            return "empty"
        if (root != toolchain.windows_system_docker_root() or entry.name != "tmp-delete"
                or next(entries, None) is not None):
            return None
    retired = root / "tmp-delete"
    if windows_path_type(retired) != stat.S_IFDIR:
        return None
    # The official all-users uninstaller can leave these four renamed files
    # after its successful exit. They are never opened, executed or removed.
    names = {"Docker Desktop Installer.exe", "Docker.Core.dll", "Newtonsoft.Json.dll", "NLog.dll"}
    found = set()
    with os.scandir(retired) as entries:
        for entry in entries:
            name, _, suffix = entry.name.rpartition(".")
            if (name not in names or name in found or not re.fullmatch(r"[0-9a-f]{32}", suffix)
                    or windows_path_type(retired / entry.name) != stat.S_IFREG):
                return None
            found.add(name)
    if not found:
        return "empty"
    return "retired" if found == names else None


WINDOWS_INSTALLER_BUSY = "Finish and close the running Docker Desktop installer or uninstaller before continuing setup"
PENDING_RENAME_UNKNOWN = "Could not verify pending Windows file operations for the Docker Desktop installation"
UNINSTALL_RESTART = "Restart Windows to finish the previous Docker Desktop uninstall before installing it again"


class WindowsUninstallRestart(ManageError):
    """The absent app's verified retired system directory is awaiting deletion at boot."""


def windows_rename_path(value: str, targets) -> PureWindowsPath:
    value = value.replace("/", "\\")
    if value.startswith(("*1\\??\\", "*2\\??\\")):
        value = value[2:]
    for prefix in ("\\??\\", "\\\\?\\", "\\DosDevices\\"):
        if value.casefold().startswith(prefix.casefold()):
            value = value[len(prefix):]
            if value.casefold().startswith("unc\\"):
                value = "\\\\" + value[4:]
            break
    if value.casefold().startswith("\\systemroot\\"):
        value = ntpath.join(os.environ["SYSTEMROOT"], value[12:])
    path = PureWindowsPath(ntpath.normpath(value))
    if (not path.is_absolute() or any(ord(char) < 32 for char in value)
            or any(re.search(r'[<>:"|?*]|[. ]$', part) for part in path.parts[1:])):
        raise ManageError(PENDING_RENAME_UNKNOWN)
    # A short local DOS name can identify the same installation directory.
    if (not path.drive.startswith("\\\\") and any(path.drive.casefold() == root.drive.casefold() for root in targets)
            and re.search(r"~\d+(?:[.\\]|$)", str(path))):
        path = PureWindowsPath(os.path.realpath(str(path)))
        if not path.is_absolute() or re.search(r"~\d+(?:[.\\]|$)", str(path)):
            raise ManageError(PENDING_RENAME_UNKNOWN)
    return path


def check_windows_pending_renames(roots, retired_system_root) -> bool:
    import winreg
    targets = [PureWindowsPath(root) for root in roots]
    retired = PureWindowsPath(retired_system_root) if retired_system_root is not None else None
    restart = False
    try:
        try:
            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager")
        except FileNotFoundError:
            return False
        with key as opened:
            for field in ("PendingFileRenameOperations", "PendingFileRenameOperations2"):
                try:
                    paths, kind = winreg.QueryValueEx(opened, field)
                except FileNotFoundError:
                    continue
                if kind != winreg.REG_MULTI_SZ or not isinstance(paths, list):
                    raise ManageError(PENDING_RENAME_UNKNOWN)
                for i, raw in enumerate(paths):
                    # A deletion has an empty destination. Windows can encode the
                    # final one using the MULTI_SZ terminator after the source.
                    if raw == "":
                        if i % 2:
                            continue
                        if all(value == "" for value in paths[i:]):
                            break
                    if not isinstance(raw, str) or not raw:
                        raise ManageError(PENDING_RENAME_UNKNOWN)
                    path = windows_rename_path(raw.removeprefix("!") if i % 2 else raw, targets)
                    if path == retired and i % 2 == 0 and i + 1 < len(paths) and paths[i + 1] == "":
                        # Check both queues for conflicts before allowing a restart.
                        restart = True
                        continue
                    for root in targets:
                        if path == root or (path.is_relative_to(root) and path.suffix.lower() == ".exe"
                                            and not path.is_relative_to(root / "tmp-delete")):
                            raise ManageError("A pending Windows restart will change a Docker installation path")
    except (OSError, ValueError, KeyError):
        raise ManageError(PENDING_RENAME_UNKNOWN) from None
    return restart


def check_windows_docker_absent(roots, residue, retired_system_root):
    import winreg
    for service in ("com.docker.service", "docker"):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, "SYSTEM\\CurrentControlSet\\Services\\" + service):
                raise ManageError("An existing Docker service needs attention before installation")
        except FileNotFoundError:
            pass
    if residue and check_windows_pending_renames(roots, retired_system_root):
        raise WindowsUninstallRestart(UNINSTALL_RESTART)


def windows_installer_running() -> bool:
    result = run_ps("if ([System.Diagnostics.Process]::GetProcessesByName('Docker Desktop Installer').Length) {exit 2}",
                    timeout=12)
    if result.returncode not in (0, 2):
        raise ManageError("Could not check whether the Docker Desktop installer is running")
    return result.returncode == 2


def wait_windows_installer_exit(check, timeout=120):
    deadline = time.monotonic() + timeout
    delay = 1
    while True:
        check()
        if not windows_installer_running():
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ManageError(WINDOWS_INSTALLER_BUSY)
        time.sleep(min(delay, remaining))
        delay = min(10, delay * 2)


def desktop_app() -> Path | None:
    if os.name != "nt":
        for app in toolchain.docker_roots():
            if app.is_dir():
                return app
            if app.exists():
                raise ManageError("An incomplete Docker Desktop installation needs attention")
        return None

    roots, incomplete = toolchain.windows_docker_roots()
    unreadable = False
    residue = False
    retired_system_root = None
    for root in roots:
        try:
            kind = windows_path_type(root)
            if kind is None:
                continue
            if kind == stat.S_IFDIR:
                app = root / "Docker Desktop.exe"
                if windows_path_type(app) == stat.S_IFREG:
                    return app
                footprint = windows_uninstall_residue(root)
                if footprint:
                    residue = True
                    if footprint == "retired":
                        retired_system_root = root
                    continue
            incomplete = True
        except OSError:
            unreadable = True
    if unreadable:
        raise ManageError("Could not inspect a Docker Desktop installation directory. Check its permissions")
    if incomplete:
        raise ManageError("An incomplete Docker Desktop installation needs attention")
    check_windows_docker_absent(roots, residue, retired_system_root)
    return None


def inactive_desktop() -> Engine:
    try:
        state = Engine("stopped" if desktop_app() else "missing")
    except WindowsUninstallRestart as pending:
        state = Engine("uninstall_restart", str(pending))
    if os.name == "nt" and windows_installer_running():
        return Engine("unavailable", WINDOWS_INSTALLER_BUSY)
    return state


def query(argv, env, timeout=12):
    return subprocess.run(argv, env=env, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def local_endpoint(value: str) -> bool:
    return bool(re.fullmatch(r"unix:///[^/].*|npipe:////\./pipe/[^/]+", value))


def pinned_environment(env: dict, endpoint: str) -> dict:
    if not local_endpoint(endpoint):
        raise ManageError("A local Docker socket or named pipe is required")
    result = dict(env)
    result.pop("DOCKER_CONTEXT", None)
    result["DOCKER_HOST"] = endpoint
    return result


def desktop_endpoint(value: str) -> bool:
    if os.name == "nt":
        return value in {"npipe:////./pipe/docker_engine", "npipe:////./pipe/dockerDesktopLinuxEngine"}
    own = Path.home() / ".docker/run/docker.sock"
    system = Path("/var/run/docker.sock")
    if value == "unix://" + str(system):
        return not system.is_symlink() or system.resolve() == own.resolve()
    return value == "unix://" + str(own) and not own.is_symlink()


def other_docker_settings(env: dict) -> bool:
    if env.get("DOCKER_HOST") or env.get("DOCKER_CONTEXT", "") not in ("", "default", "desktop-linux"):
        return True
    config = Path(env.get("DOCKER_CONFIG") or Path.home() / ".docker")
    settings = config / "config.json"
    # Docker's uninstaller can leave CLI preferences. Only a selected non-Desktop
    # context affects the decision. Never include the contents in logs or events.
    if not env.get("DOCKER_CONTEXT"):
        try:
            info = settings.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_size > 1024 * 1024:
                return True
            value = json.loads(settings.read_bytes())
            if not isinstance(value, dict) or value.get("currentContext", "") not in ("", "default", "desktop-linux"):
                return True
        except FileNotFoundError:
            pass
        except (ValueError, OSError):
            return True
    if os.name == "nt":
        for name in (r"\\.\pipe\docker_engine", r"\\.\pipe\dockerDesktopLinuxEngine"):
            try:
                Path(name).stat()
            except FileNotFoundError:
                continue
            except OSError:
                return True  # A busy or inaccessible pipe cannot establish absence.
            return True
        return False
    markers = [Path("/var/run/docker.sock"), Path.home() / ".docker/run/docker.sock",
               Path.home() / ".colima/default/docker.sock", Path.home() / ".orbstack/run/docker.sock"]
    return any(p.exists() for p in markers)


def probe(inherited: dict) -> Engine:
    env = toolchain.docker_environment(inherited)
    explicit = env.get("DOCKER_HOST", "") if not env.get("DOCKER_CONTEXT") else ""
    if explicit and not local_endpoint(explicit):
        return Engine("unavailable", "Docker is configured to use a remote endpoint")
    binary = shutil.which("docker", path=env["PATH"])
    if not binary:
        if other_docker_settings(env):
            return Engine("unavailable", "Existing Docker configuration or socket found, but its CLI is unavailable")
        return inactive_desktop()
    endpoint = explicit
    if not endpoint:
        result = query([binary, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], env)
        if result.returncode:
            return Engine("unavailable", "The selected Docker context could not be inspected")
        endpoint = result.stdout.strip()
    if not local_endpoint(endpoint):
        return Engine("unavailable", "A local Docker socket or named pipe is required")
    pinned = pinned_environment(env, endpoint)
    result = query([binary, "info", "--format", "{{json .}}"], pinned)
    if result.returncode:
        context = query([binary, "context", "show"], env)
        error = result.stderr.lower()
        normal_stop = any(s in error for s in ("cannot connect to the docker daemon", "no such file",
                          "cannot find the file", "connection refused", "pipe has been ended"))
        denied = any(s in error for s in ("permission denied", "access is denied", "operation not permitted"))
        if (normal_stop and not denied and context.returncode == 0 and
                context.stdout.strip() in {"default", "desktop-linux"} and
                desktop_endpoint(endpoint)):
            state = inactive_desktop()
            if state.state not in ("missing", "uninstall_restart"):
                return state
        return Engine("unavailable", "The selected local Docker engine is unavailable; check its state and permissions")
    info = json.loads(result.stdout)
    if info.get("OSType") != "linux":
        return Engine("unavailable", "The selected Docker engine must run Linux containers")
    result = query([binary, "compose", "version", "--short"], pinned)
    compose = result.stdout.strip()
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.\d+(?:[-+].*)?", compose)
    if result.returncode or not match or tuple(map(int, match.groups())) < (2, 20):
        return Engine("unavailable", "Docker Compose 2.20 or later is required")
    return Engine("ready", executable=binary, compose=compose, version=info.get("ServerVersion", ""), endpoint=endpoint)


def download(folder: Path, platform: str, check):
    relative, expected_size, digest = INSTALLERS[platform]
    if shutil.disk_usage(folder).free < expected_size + 1024**3:
        raise ManageError("There is not enough free space for the Docker installer")
    name = "Docker.dmg" if platform == "darwin-arm64" else "Docker Desktop Installer.exe"
    path = folder / name
    check()
    curl = str(Path(os.environ["SYSTEMROOT"]) / "System32/curl.exe") if os.name == "nt" else "/usr/bin/curl"
    # Use the OS TLS trust store, including on hosts without a Python CA bundle.
    # -q disables user curlrc, which could otherwise change URL or TLS options.
    args = [curl, "-q", "--fail", "--location", "--max-redirs", "0", "--proto", "=https",
            "--silent", "--show-error", "--connect-timeout", "20", "--max-time", "1800",
            "--max-filesize", str(expected_size), "--output", str(path), "https://desktop.docker.com/" + relative]
    with subprocess.Popen(args, stdin=subprocess.DEVNULL) as child:
        try:
            while child.poll() is None:
                check()
                try:
                    child.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    continue
            if child.returncode:
                raise ManageError(f"The official Docker download failed (exit {child.returncode})")
        except BaseException:
            if child.poll() is None:
                child.kill()
            raise
    check()
    if path.stat().st_size != expected_size:
        raise ManageError("The Docker installer size did not match the qualified release")
    h = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(4 * 1024 * 1024):
            check()
            h.update(chunk)
    if h.hexdigest() != digest:
        raise ManageError("The Docker installer did not match the qualified release checksum")
    return path


def verify_mac(executable: Path):
    requirement = '=anchor apple generic and certificate leaf[subject.OU] = "9BNSXJN65R"'
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", "-R", requirement, str(executable)], check=True, timeout=300)


def ps_command():
    return str(Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe")


def run_ps(script, extra_env=None, *, timeout=120):
    env = dict(os.environ)
    env.update(extra_env or {})
    return query([ps_command(), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command",
                  "$ErrorActionPreference='Stop'; " + script], env, timeout)


def verify_windows(path: Path):
    result = run_ps(
        "$s=Get-AuthenticodeSignature -LiteralPath $env:DOCPIN_SIGNED_FILE; "
        "if ($s.Status -ne 'Valid' -or $null -eq $s.SignerCertificate) {exit 1}; "
        "$n=$s.SignerCertificate.GetNameInfo('SimpleName',$false); "
        "if ($n -notin @('Docker Inc','Docker Inc.','Docker, Inc.')) {exit 1}",
        {"DOCPIN_SIGNED_FILE": str(path)})
    if result.returncode:
        raise ManageError("Docker publisher signature verification failed")


class EngineBecameReady(Exception):
    """A local engine became available while the user was arranging installation."""


def require_missing_engine(check, *, allow_uninstall_restart=False):
    check()
    observed = probe(host_environment())
    if observed.state == "ready":
        raise EngineBecameReady()
    if observed.state == "missing" or (allow_uninstall_restart is True and observed.state == "uninstall_restart"):
        return observed.state
    raise ManageError(observed.detail or "The Docker environment changed during setup")


def detach_installer(mount: Path):
    for attempt in range(5):
        try:
            result = subprocess.run(["/usr/bin/hdiutil", "detach", str(mount)], capture_output=True, timeout=45)
            if result.returncode == 0:
                return
        except subprocess.TimeoutExpired:
            pass
        if not mount.is_mount():  # Finder may already have ejected this image.
            return
        if attempt < 4:
            time.sleep(1 + attempt)
    raise ManageError("The read-only Docker installer volume is still in use. Eject it in Finder: " + str(mount))


@contextlib.contextmanager
def installer_workspace(root: Path):
    # Never recursively traverse an image. Gatekeeper or the vendor's installer
    # can still hold a mounted volume after its calling process has exited.
    folder = Path(tempfile.mkdtemp(prefix="docker-download-", dir=root))
    try:
        yield folder
    finally:
        mount = folder / "volume"
        if not mount.is_mount():
            if mount.exists():
                mount.rmdir()
            (folder / "Docker.dmg").unlink(missing_ok=True)
            (folder / "Docker Desktop Installer.exe").unlink(missing_ok=True)
            folder.rmdir()


def install_desktop(root: Path, platform: str, check, note):
    with installer_workspace(root) as folder:
        note("docker_download")
        installer = download(folder, platform, check)
        require_missing_engine(check)
        if platform == "win32-x64":
            verify_windows(installer)
            note("docker_installer")
            require_missing_engine(check)
            # Per-user WSL backend. Docker's interactive installer and first-run
            # license prompt retain their own decisions.
            result = subprocess.run([str(installer), "install", "--user", "--backend=wsl-2"], timeout=1800)
            if result.returncode in (3010, 1641):
                return "restart"
            if result.returncode:
                raise ManageError(f"Docker installer cancelled or failed (exit {result.returncode})")
            wait_windows_installer_exit(check)
        else:
            mount = folder / "volume"
            mount.mkdir()
            subprocess.run(["/usr/bin/hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", str(mount),
                            str(installer)], check=True, stdout=subprocess.DEVNULL, timeout=180)
            try:
                app = mount / "Docker.app"
                native = app / "Contents/MacOS/install"
                verify_mac(app)
                verify_mac(native)
                subprocess.run(["/usr/sbin/spctl", "--assess", "--type", "execute", str(app)], check=True, timeout=300)
                require_missing_engine(check)
                note("docker_installer")
                # Apple displays its own authorization UI for this single vendor command.
                script = ('on run argv\n'
                          'do shell script (quoted form of (item 1 of argv)) with administrator privileges\n'
                          'end run')
                result = subprocess.run(["/usr/bin/osascript", "-e", script, str(native)],
                                        capture_output=True, timeout=1800)
                if result.returncode:
                    raise ManageError("Docker installation was cancelled or the official installer failed")
            finally:
                detach_installer(mount)
        if not desktop_app():
            raise ManageError("Docker installation ended without a locally installed Docker Desktop application")
        return "installed"


def start_desktop():
    app = desktop_app()
    if not app:
        raise ManageError("The Docker Desktop application could not be located")
    if os.name == "nt":
        verify_windows(app)
        if windows_installer_running():
            raise ManageError(WINDOWS_INSTALLER_BUSY)
        os.startfile(str(app))
    else:
        verify_mac(app)
        subprocess.run(["/usr/bin/open", "-a", str(app)], check=True, timeout=30)


def wait_ready(env, check, note, timeout=900):
    deadline = time.monotonic() + timeout
    delay = 1
    note("docker_waiting_for_engine")
    while time.monotonic() < deadline:
        check()
        try:
            state = probe(env)
        except subprocess.TimeoutExpired:
            state = Engine("stopped", "Docker did not respond in time")
        if state.state == "ready":
            return
        if state.state == "unavailable":
            raise ManageError(state.detail)
        time.sleep(min(delay, max(0, deadline - time.monotonic())))
        delay = min(10, delay * 2)
    raise ManageError("Docker did not become ready. Check the Docker window for its license or engine status")
