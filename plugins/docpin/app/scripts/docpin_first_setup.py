"""Consent and continuation for a fresh DocPin setup on the user's computer."""
from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import tempfile
import time
import webbrowser

import docpin_docker_desktop as desktop
import docpin_manage as manager
import docpin_toolchain as toolchain

TTL = 24 * 60 * 60
TERMINAL = {"complete", "failed", "cancelled", "expired", "superseded"}
REBOOT_PHASES = {"wsl_preparation", "wsl_restart", "docker_installer", "docker_restart", "docker_download"}
REQUEST_ID = re.compile(r"[0-9a-f]{32}")


def plugin_files(bundle: Path, release: dict) -> dict:
    """Bind consent to the installed plugin's bootstrap and skill as well as its verified app."""
    files = {"app/" + name: digest for name, digest in release["files"].items()}
    outer = 0
    total = 0
    def fail(error):
        raise error
    for parent, dirs, names in os.walk(bundle, onerror=fail):
        folder = Path(parent)
        if folder == bundle and "app" in dirs:
            dirs.remove("app")
        for name in dirs:
            manager.safe_path(folder / name)
        for name in names:
            path = manager.safe_path(folder / name)
            if not path.is_file():
                raise manager.ManageError("Unexpected file in the DocPin plugin")
            total += path.stat().st_size
            outer += 1
            if outer > 128 or total > 32 * 1024**2:
                raise manager.ManageError("Unexpected DocPin plugin metadata size")
            files[path.relative_to(bundle).as_posix()] = toolchain.digest(path)
    return files


def verified_package(bundle: Path):
    release = manager.verify_bundle(bundle)
    return {**release, "package_sha256": manager.payload_digest(plugin_files(bundle, release))}


@contextlib.contextmanager
def activation_bundle(root: Path, bundle: Path, approved: dict):
    """Keep the approved code available throughout activation, even if Codex updates its plugin cache."""
    files = plugin_files(bundle, approved)
    if manager.payload_digest(files) != approved["package_sha256"]:
        raise manager.ManageError("The DocPin package changed after approval")
    with tempfile.TemporaryDirectory(prefix=".first-setup-", dir=root) as temporary:
        staged = Path(temporary)
        for name in files:
            source = manager.safe_path(bundle / name)
            target = staged / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if not source.is_file() or source.stat().st_size > 128 * 1024**2:
                raise manager.ManageError("Invalid file in the approved DocPin package")
            shutil.copy(source, target)
        if verified_package(staged)["package_sha256"] != approved["package_sha256"]:
            raise manager.ManageError("The DocPin package changed during setup")
        yield staged


def emit(state, **details):
    print(json.dumps({"setup_phase": state, **details}), flush=True)


def user_key():
    if os.name == "nt":
        import docpin_setup_windows as windows
        return windows.user_sid()
    return str(os.getuid())


def read_request(root):
    path = manager.safe_path(root / "first-setup.json")
    if not path.exists():
        return None
    value = manager.read_json(path, maximum=8192)
    if (value.get("schema") != 1 or not REQUEST_ID.fullmatch(str(value.get("id", "")))
            or not manager.HEX.fullmatch(str(value.get("release", "")))
            or not manager.HEX.fullmatch(str(value.get("package_sha256", "")))
            or not isinstance(value.get("user"), str) or not isinstance(value.get("home"), str)
            or not isinstance(value.get("phase"), str) or type(value.get("open_browser")) is not bool
            or type(value.get("created_at")) is not int or type(value.get("expires_at")) is not int
            or type(value.get("resume_registered", False)) is not bool
            or type(value.get("resume_count", 0)) is not int or not 0 <= value.get("resume_count", 0) <= 2):
        raise manager.ManageError("Invalid first-setup journal; the saved Docker approval cannot be used")
    return value


def save(root, request, phase):
    request["phase"] = phase
    manager.write_json(root / "first-setup.json", request)
    emit(phase, request_id=request["id"])


def disarm(root, request):
    if request.get("resume_registered"):
        import docpin_setup_windows as windows
        windows.unregister_resume(request)
        request["resume_registered"] = False
        manager.write_json(root / "first-setup.json", request)


def outcome(state, request, **details):
    print(json.dumps({"ok": True, "state": state, "request_id": request["id"], **details}), flush=True)
    return 0


def validate_target(home):
    if (home / "installation.json").exists():
        raise manager.ManageError("A managed installation already exists; this first-setup request cannot alter it")
    if home.exists() and any(home.iterdir()):
        raise manager.ManageError("Refusing first setup in a nonempty unmanaged directory")


def bound(request, home, user, release, ports):
    return (request and request.get("schema") == 1 and request.get("home") == str(home)
            and request.get("user") == user and request.get("release") == release["payload_sha256"]
            and request.get("package_sha256") == release["package_sha256"]
            and request.get("ports") == ports and REQUEST_ID.fullmatch(str(request.get("id", ""))))


def fresh_consent(request):
    now = int(time.time())
    return 0 < request["expires_at"] - request["created_at"] <= TTL and request["created_at"] <= now < request["expires_at"]


def cancel(root, request, decision):
    if decision == "later" and request["phase"] != "awaiting_consent":
        raise manager.ManageError("The original consent question is no longer pending")
    if request["phase"] in TERMINAL:
        return outcome(request["phase"], request)
    # Signal a running download/engine wait without killing any vendor process.
    manager.write_json(root / "first-setup-cancel.json", {"id": request["id"]})
    if manager.lock_held(root / "first-setup.lock"):
        return outcome("cancellation_requested", request)
    with manager.locked(root / "first-setup.lock"):
        current = read_request(root)
        if current and current["id"] == request["id"]:
            if current["phase"] not in TERMINAL:
                save(root, current, "cancelled")
            disarm(root, current)
            return outcome(current["phase"], current)
    return outcome("cancelled", request)


class Cancelled(manager.ManageError):
    pass


def window_status(home, release, request):
    state = manager.installation(home)
    current = state.get("current") or {}
    record = manager.runtime_record(home) or {}
    expected_key = f"{release['version']}-{request['release'][:16]}"
    if (current.get("key") != expected_key or current.get("payload_sha256") != request["release"]
            or current.get("version") != release["version"] or record.get("release_key") != expected_key
            or record.get("version") != release["version"] or record.get("installation_id") != state["installation_id"]
            or not REQUEST_ID.fullmatch(str(record.get("instance_id", "")))
            or (request.get("installation_id") and request["installation_id"] != state["installation_id"])
            or state["ports"] != request["ports"] or not manager.lock_held(home / "run/supervisor.lock")):
        raise manager.ManageError("DocPin is not running with the approved installation, port and release")
    manager.owned_health(state, record)  # Exact live installation, instance and version.
    return {"installation_id": state["installation_id"], "url": f"http://127.0.0.1:{state['ports']['app']}/",
            "version": release["version"]}


def pending_window(home, bundle, ports):
    """Recover a lost UI reply without running setup or updating the installed app."""
    root = toolchain.tools_home(home)
    try:
        request = read_request(root)
    except (manager.ManageError, OSError):
        return None  # An unusable optional UI receipt cannot interfere with a managed update.
    if not request or request["phase"] not in {"awaiting_window", "opening_browser"} or not fresh_consent(request):
        return None
    release = verified_package(bundle)
    if not bound(request, home, user_key(), release, ports):
        return None
    with manager.locked(root / "first-setup.lock"):
        current = read_request(root)
        if current and current["id"] == request["id"] and current["phase"] in {"awaiting_window", "opening_browser"}:
            handoff = "open_in_codex" if current["phase"] == "awaiting_window" else "verify_open_window"
            return outcome(handoff, current, **window_status(home, release, current))
    return None


def install_missing(home, bundle, release, root, platform, archive, request, decision, check, note):
    def before_shared_change():
        desktop.require_missing_engine(check)

    try:
        before_shared_change()
        if platform == "win32-x64":
            import docpin_setup_windows as windows
            if decision == "resume" and request["phase"] in {"docker_installer", "docker_restart"}:
                raise manager.ManageError("Docker Desktop was not installed after its installer restarted Windows")
            if decision == "install":
                request["boot"] = windows.boot_id()
                request["resume_registered"] = True
                note("registering_resume")
                windows.register_resume(home, bundle, release, request, archive)
            action = windows.wsl_action()
            if action:
                if decision == "resume":
                    raise manager.ManageError("WSL did not become ready after the Windows restart")
                note("wsl_preparation")
                if windows.prepare_wsl(action, before_shared_change):
                    note("wsl_restart")
                    return "restart"
                if windows.wsl_action():
                    raise manager.ManageError("Windows has not finished preparing WSL")
        before_shared_change()
        result = desktop.install_desktop(root, platform, check, note)
        if result == "restart":
            note("docker_restart")
        return result
    except desktop.EngineBecameReady:
        return "reused"


def run(home: Path, bundle: Path, release: dict, ports: dict, archive: Path | None,
        decision: str | None, request_id: str | None, open_browser: bool, install_app) -> int:
    """Return a structured waiting/terminal state. Only the skill asks for consent."""
    if bool(decision) != bool(request_id) or (request_id and not REQUEST_ID.fullmatch(request_id)):
        raise manager.ManageError("A Docker decision requires its exact first-setup request ID")
    if not decision:
        validate_target(home)
    root = toolchain.tools_home(home)
    if decision and not root.is_dir():
        raise manager.ManageError("No first-setup request exists for this installation")
    root = toolchain.initialize(home)
    user = user_key()
    if decision in {"cancel", "later"}:
        current = read_request(root)
        if not bound(current, home, user, release, ports) or current["id"] != request_id:
            raise manager.ManageError("Docker cancellation does not match this setup")
        return cancel(root, current, decision)

    with manager.locked(root / "first-setup.lock"):
        request = read_request(root)
        if decision:
            if not bound(request, home, user, release, ports) or request["id"] != request_id:
                raise manager.ManageError("Docker approval does not match this user, home, release and request")
        elif request and (request.get("home") != str(home) or request.get("user") != user):
            raise manager.ManageError("First-setup state belongs to another user or installation")
        if request and (request["phase"] in TERMINAL or not fresh_consent(request)):
            expired = request["phase"] not in TERMINAL
            if expired:
                save(root, request, "expired")
            disarm(root, request)
            if decision:
                if request["phase"] == "complete":
                    return outcome("already_completed", request)
                raise manager.ManageError("This first-setup request has ended")
            request = None
        if request and not bound(request, home, user, release, ports):
            # Only a new setup can supersede these parameters. A delayed reply
            # has already failed its exact binding above.
            save(root, request, "superseded")
            disarm(root, request)
            request = None
        if request and request["phase"] in {"awaiting_window", "opening_browser"}:
            view = window_status(home, release, request)
            if decision == "opened":
                save(root, request, "complete")
                return outcome("already_completed", request)
            handoff = "open_in_codex" if request["phase"] == "awaiting_window" else "verify_open_window"
            return outcome(handoff, request, **view)
        if decision == "opened":
            raise manager.ManageError("No verified DocPin window is awaiting acknowledgement")
        if decision and request["phase"] == "awaiting_consent" and decision != "install":
            raise manager.ManageError("The Docker installation has not been approved")
        if decision == "install" and request["phase"] != "awaiting_consent":
            raise manager.ManageError("This Docker consent has already been used")
        if decision == "install" and request["open_browser"] != open_browser:
            raise manager.ManageError("This Docker consent belongs to a different browser choice")
        env = manager.host_environment()
        platform = toolchain.platform_key()
        if decision == "resume":
            if platform != "win32-x64" or not request.get("resume_registered") or request["phase"] not in REBOOT_PHASES:
                raise manager.ManageError("No approved Windows restart is pending")
            import docpin_setup_windows as windows
            boot = windows.boot_id()
            if boot == request.get("boot"):
                return outcome("restart_pending", request)
            count = request.get("resume_count", 0)
            if count >= 2 or (count == 1 and request["phase"] not in {"docker_installer", "docker_restart"}):
                raise manager.ManageError("This Windows setup has used its authorized restart continuations")
            request.update(boot=boot, resume_count=count + 1)
            manager.write_json(root / "first-setup.json", request)
        elif request and not decision and request["phase"] != "awaiting_consent":
            if request.get("resume_registered") and request["phase"] in REBOOT_PHASES:
                import docpin_setup_windows as windows
                if windows.resume_available(request):
                    return outcome("restart_pending", request)
                save(root, request, "failed")
                disarm(root, request)
                request = None
            else:
                raise manager.ManageError("First setup was interrupted; cancel its request before starting another: " + request["id"])

        try:
            validate_target(home)
            manager.check_ports(ports)
            engine = desktop.probe(env)
            if engine.state == "unavailable":
                raise manager.ManageError(engine.detail)
        except BaseException:
            if decision:
                save(root, request, "failed")
                disarm(root, request)
            raise
        if not request:
            now = int(time.time())
            request = {"schema": 1, "id": secrets.token_hex(16), "home": str(home), "user": user,
                       "release": release["payload_sha256"], "package_sha256": release["package_sha256"],
                       "ports": ports, "created_at": now,
                       "expires_at": now + TTL, "open_browser": open_browser}
            save(root, request, "started")
        if engine.state == "missing" and not decision:
            # The native bootstrap already verified these Python bytes. Retain them
            # so the affirmative or negative reply needn't download Python again.
            if archive:
                spec = toolchain.load_spec(bundle / "app/scripts/docpin_toolchain.json")
                toolchain.fetch_archive(root, spec["python"], archive)
            save(root, request, "awaiting_consent")
            return outcome("docker_consent_required", request, platform=platform)

        preparing_app = False

        def check():
            marker = root / "first-setup-cancel.json"
            if marker.exists() and manager.read_json(marker).get("id") == request["id"]:
                raise Cancelled("The user cancelled this first setup")
            if not fresh_consent(request):
                raise manager.ManageError("This first-setup request expired")
            if not preparing_app:
                validate_target(home)

        def note(phase):
            check()
            save(root, request, phase)

        try:
            check()
            if engine.state == "missing":
                result = install_missing(home, bundle, release, root, platform, archive, request, decision, check, note)
                if result == "restart":
                    return outcome("restart_pending", request)
                check()
                engine = desktop.probe(env)
                if engine.state != "ready":
                    if engine.state != "stopped":
                        raise manager.ManageError(engine.detail or "The installed Docker Desktop could not be identified")
                    desktop.start_desktop()
                    desktop.wait_ready(env, check, note)
            elif engine.state == "stopped":
                note("starting_docker_desktop")
                desktop.start_desktop()
                desktop.wait_ready(env, check, note)
            check()
            # No further OS restart is needed. Disarm before changing the DocPin home.
            disarm(root, request)
            validate_target(home)
            note("preparing_docpin")
            preparing_app = True
            result = install_app(check)
            if result:
                save(root, request, "failed")
                return result
            check()
            view = window_status(home, release, request)
            request["installation_id"] = view["installation_id"]
            if decision != "resume" and not open_browser:
                save(root, request, "awaiting_window")
                return outcome("open_in_codex", request, **view)
            note("opening_browser")
            if not webbrowser.open(view["url"]):
                raise manager.ManageError("DocPin is running. Open its verified address: " + view["url"])
            save(root, request, "complete")
            return outcome("opened_in_browser", request, **view)
        except BaseException as error:
            save(root, request, "cancelled" if isinstance(error, (Cancelled, KeyboardInterrupt)) else "failed")
            disarm(root, request)
            raise
