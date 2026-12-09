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
REBOOT_PHASES = {"uninstall_restart", "wsl_preparation", "wsl_restart", "docker_installer", "docker_restart", "docker_download"}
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
            or type(value.get("native_ui", False)) is not bool
            or type(value.get("created_at")) is not int or type(value.get("expires_at")) is not int
            or type(value.get("resume_registered", False)) is not bool
            or ("resume_finished_ns" in value and (type(value["resume_finished_ns"]) is not int
                                                   or not 0 < value["resume_finished_ns"] < 2**63))
            or type(value.get("resume_count", 0)) is not int or not 0 <= value.get("resume_count", 0) <= 2):
        raise manager.ManageError("Invalid first-setup journal; the saved Docker approval cannot be used")
    return value


def save(root, request, phase):
    request["phase"] = phase
    if phase in TERMINAL and request.get("resume_count", 0) and "resume_finished_ns" not in request:
        # Cross-process monotonic time is comparable only on this Windows boot.
        request["resume_finished_ns"] = time.monotonic_ns()
    manager.write_json(root / "first-setup.json", request)
    emit(phase, request_id=request["id"])


def disarm(root, request):
    if request.get("resume_registered"):
        import docpin_setup_windows as windows
        windows.unregister_resume(request)
        request["resume_registered"] = False
        manager.write_json(root / "first-setup.json", request)


def outcome(state, request, **details):
    if state == "restart_pending" and request["phase"] == "uninstall_restart":
        details["restart_reason"] = "previous_docker_uninstall"
    return {"ok": True, "state": state, "request_id": request["id"], **details}


def write_outcome(value):
    if isinstance(value, int):  # Preserve the managed installer's exit code.
        return value
    print(json.dumps(value), flush=True)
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


@contextlib.contextmanager
def try_lock(path):
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(manager.locked(manager.safe_path(path)))
        except manager.ManageError as error:
            if not isinstance(error.__cause__, BlockingIOError):
                raise
            yield False
            return
        yield True


@contextlib.contextmanager
def native_setup_window(home):
    if not toolchain.tools_home(home).exists():
        if (home / "installation.json").exists():
            manager.installation(home)
        else:
            validate_target(home)
    root = toolchain.initialize(home)
    # Only Explorer entry points take this lock. The journal, cancellation and
    # logon recovery keep their own transaction locks and never wait for a dialog.
    with try_lock(root / "first-setup-ui.lock") as owned:
        yield owned


def active_window_notice():
    return {"ok": True, "state": "setup_window_active",
            "message": "The open DocPin Setup window is already handling this installation."}


@contextlib.contextmanager
def resume_lock(root, home, user, release, ports, request_id):
    delay = .1
    while True:
        with try_lock(root / "first-setup.lock") as owned:
            if owned:
                yield True
                return
        current = read_request(root)
        if not bound(current, home, user, release, ports) or current["id"] != request_id:
            raise manager.ManageError("The waiting Windows continuation no longer matches its approved request")
        if current["phase"] in TERMINAL - {"complete"}:
            raise manager.ManageError("The Windows setup ended before the continuation could claim it")
        if not fresh_consent(current):
            raise manager.ManageError("The Windows continuation expired while waiting for the setup transaction")
        time.sleep(min(delay, max(0, current["expires_at"] - time.time())))
        delay = min(1, delay * 2)


def ongoing_resume(home, user=None, *, entered_ns=None):
    """Classify this launch against the original owner's running or finished transaction."""
    root = toolchain.tools_home(home)
    busy = manager.lock_held(root / "first-setup.lock")
    if not busy and entered_ns is None:
        return None
    try:
        request = read_request(root)
    except (OSError, manager.ManageError):
        if busy:
            raise
        return None  # Optional old metadata does not prevent opening an installed app.
    if (request and request["home"] == str(home)
            and (request.get("resume_registered") or request.get("resume_count", 0) > 0)):
        if not busy:
            if request["phase"] not in TERMINAL or request.get("resume_finished_ns", 0) < entered_ns:
                return None
            import docpin_setup_windows as windows
            if request.get("boot") != windows.boot_id():
                return None
        if request["user"] != (user or user_key()):
            return {"ok": True, "state": request["phase"] if request["phase"] in TERMINAL else "setup_in_progress"}
        if request["phase"] in TERMINAL:
            return outcome(request["phase"], request)
        return outcome("setup_in_progress" if fresh_consent(request) else "expired", request)
    return None


def report_native_resume(result):
    import docpin_setup_windows as windows
    state = result["state"]
    if state in {"failed", "expired"}:
        raise manager.ManageError("The original DocPin installation " + state + ". Open setup again to retry.")
    if state != "restart_pending":
        windows.notify_resume_result(state)
    return write_outcome(result)


def cancel(root, request, decision):
    with try_lock(root / "first-setup.lock") as owned:
        current = read_request(root)
        keys = ("id", "home", "user", "release", "package_sha256", "ports")
        if not current or any(current[key] != request[key] for key in keys):
            raise manager.ManageError("This cancellation no longer matches the saved setup")
        if current["phase"] in TERMINAL:
            if owned and current["phase"] == "cancelled":
                disarm(root, current)
            return outcome(current["phase"], current)
        if not owned:
            if decision == "cancel":
                # Only explicit cancellation can signal an active download or engine wait.
                manager.write_json(root / "first-setup-cancel.json", {"id": current["id"]})
                return outcome("cancellation_requested", current)
            return outcome("setup_in_progress", current)
        if decision == "later" and current["phase"] != "awaiting_consent":
            return outcome("setup_in_progress", current)
        save(root, current, "cancelled")
        disarm(root, current)
        return outcome("cancelled", current)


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


def pending_window(home, bundle, ports, *, interactive=False):
    """Recover a lost UI reply without running setup or updating the installed app."""
    root = toolchain.tools_home(home)
    try:
        request = read_request(root)
    except (manager.ManageError, OSError):
        return None  # An unusable optional UI receipt cannot interfere with a managed update.
    if not request or request["phase"] not in {"awaiting_window", "opening_browser"} or not fresh_consent(request):
        return None
    release = verified_package(bundle)
    user = user_key()
    if not bound(request, home, user, release, ports):
        return None
    with manager.locked(root / "first-setup.lock"):
        current = read_request(root)
        if (not bound(current, home, user, release, ports) or current["id"] != request["id"]
                or current["phase"] not in {"awaiting_window", "opening_browser"} or not fresh_consent(current)):
            return None
        view = window_status(home, release, current)
        if interactive and current["phase"] == "awaiting_window":
            return write_outcome(open_window(root, current, view))
        handoff = "open_in_codex" if current["phase"] == "awaiting_window" else "verify_open_window"
    if interactive:
        import docpin_setup_windows as windows
        windows.notify_window(view["url"])
    return write_outcome(outcome(handoff, current, **view))


def open_window(root, request, view):
    save(root, request, "opening_browser")
    if not webbrowser.open(view["url"]):
        raise manager.ManageError("DocPin is running. Open its verified address: " + view["url"])
    save(root, request, "complete")
    return outcome("opened_in_browser", request, **view)


def install_missing(home, bundle, release, root, platform, archive, request, decision, check, note):
    def windows_prerequisite():
        state = desktop.require_missing_engine(check, allow_uninstall_restart=True)
        if decision == "resume" and state == "uninstall_restart":
            raise manager.ManageError("Windows still has not finished the previous Docker Desktop uninstall after restarting")
        return state

    try:
        if platform == "win32-x64":
            import docpin_setup_windows as windows
            state = windows_prerequisite()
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
                if windows.prepare_wsl(action, windows_prerequisite):
                    note("uninstall_restart" if state == "uninstall_restart" else "wsl_restart")
                    return "restart"
                if windows.wsl_action():
                    raise manager.ManageError("Windows has not finished preparing WSL")
            if windows_prerequisite() == "uninstall_restart":
                note("uninstall_restart")
                return "restart"
        desktop.require_missing_engine(check)
        result = desktop.install_desktop(root, platform, check, note)
        if result == "restart":
            note("docker_restart")
        return result
    except desktop.EngineBecameReady:
        return "reused"


def run(home: Path, bundle: Path, release: dict, ports: dict, archive: Path | None,
        decision: str | None, request_id: str | None, open_browser: bool, install_app, *, interactive=False) -> int:
    if not interactive:
        return write_outcome(_run(home, bundle, release, ports, archive, decision, request_id, open_browser, install_app))
    import docpin_setup_windows as windows
    with native_setup_window(home) as owned:
        if not owned:
            return write_outcome(active_window_notice())
        result = _run(home, bundle, release, ports, archive, decision, request_id, open_browser, install_app,
                      manage_pending=True)
        if isinstance(result, dict) and result["state"] == "inspect_resume":
            result = inspect_resume(home, release, ports, result["request_id"])
        if isinstance(result, dict) and result["state"] == "docker_consent_required":
            accepted = windows.confirm_desktop_install(result.get("restart_reason") == "previous_docker_uninstall")
            if accepted and verified_package(bundle)["package_sha256"] != release["package_sha256"]:
                raise manager.ManageError("The DocPin package changed while the Docker question was open")
            result = _run(home, bundle, release, ports, archive, "install" if accepted else "later",
                          result["request_id"], open_browser, install_app, native_approval=accepted)
        elif isinstance(result, dict) and result["state"] == "restart_pending":
            if windows.confirm_cancel_restart(home):
                if verified_package(bundle)["package_sha256"] != release["package_sha256"]:
                    raise manager.ManageError("The DocPin package changed while the cancellation question was open")
                result = _run(home, bundle, release, ports, archive, "withdraw", result["request_id"], open_browser, install_app)
            else:
                result = restart_status(home, release, ports, result["request_id"])
            return report_native_resume(result)
        elif isinstance(result, dict) and result["state"] in TERMINAL | {"setup_in_progress"}:
            return report_native_resume(result)
    if isinstance(result, dict) and result["state"] == "restart_pending":
        windows.notify_restart(result.get("restart_reason") == "previous_docker_uninstall")
        result = restart_status(home, release, ports, result["request_id"])
        return report_native_resume(result)
    return write_outcome(result)


def restart_status(home, release, ports, request_id, *, unavailable=None, withdraw=False):
    """Resolve an observation or a user's withdrawal against the current journal."""
    import docpin_setup_windows as windows
    root = toolchain.tools_home(home)
    user = user_key()
    with try_lock(root / "first-setup.lock") as owned:
        current = read_request(root)
        if current is None or current["home"] != str(home) or current["user"] != user:
            raise manager.ManageError("Windows could not find the original DocPin setup for this user and folder")
        if current["id"] != request_id:
            if withdraw:
                raise manager.ManageError("Docker cancellation does not match this setup")
            return {"ok": True, "state": "superseded", "request_id": request_id}
        if not bound(current, home, user, release, ports):
            raise manager.ManageError("The saved Windows continuation no longer matches its approved settings")
        if current["phase"] in TERMINAL:
            if owned and current["phase"] in {"expired", "cancelled"}:
                disarm(root, current)
            return outcome(current["phase"], current)
        state = "setup_in_progress"
        if owned and fresh_consent(current) and current.get("resume_registered") and current["phase"] in REBOOT_PHASES:
            if current == unavailable:
                state = "failed"
            elif windows.boot_id() == current.get("boot"):
                state = "cancelled" if withdraw else "restart_pending"
        # Inspecting the scheduler, checking the boot, or waiting for a user can
        # cross the deadline. Classify at commit, after checking owner and ID.
        if not fresh_consent(current):
            state = "expired"
        if owned and state in {"failed", "expired", "cancelled"}:
            save(root, current, state)
            disarm(root, current)
        if state == "failed":
            raise manager.ManageError("The scheduled Windows continuation is unavailable. Open DocPin Setup again.")
        return outcome(state, current)


def inspect_resume(home, release, ports, request_id):
    import docpin_setup_windows as windows
    root = toolchain.tools_home(home)
    current = read_request(root)
    if (bound(current, home, user_key(), release, ports) and current["id"] == request_id
            and fresh_consent(current) and current.get("resume_registered") and current["phase"] in REBOOT_PHASES
            and not manager.lock_held(root / "first-setup.lock")):
        # Task inspection / hashing can take time. The scheduled worker must be
        # able to claim, finish and remove its registration throughout this read.
        if not windows.resume_available(current):
            return restart_status(home, release, ports, request_id, unavailable=current)
    return restart_status(home, release, ports, request_id)


def _run(home, bundle, release, ports, archive, decision, request_id, open_browser, install_app, *,
         native_approval=False, manage_pending=False):
    if bool(decision) != bool(request_id) or (request_id and not REQUEST_ID.fullmatch(request_id)):
        raise manager.ManageError("A Docker decision requires its exact first-setup request ID")
    if not decision and not manage_pending:
        validate_target(home)
    root = toolchain.tools_home(home)
    if decision and not root.is_dir():
        raise manager.ManageError("No first-setup request exists for this installation")
    root = toolchain.initialize(home)
    user = user_key()
    if decision == "withdraw":
        return restart_status(home, release, ports, request_id, withdraw=True)
    if decision in {"cancel", "later"}:
        current = read_request(root)
        if not bound(current, home, user, release, ports) or current["id"] != request_id:
            raise manager.ManageError("Docker cancellation does not match this setup")
        return cancel(root, current, decision)

    path = root / "first-setup.lock"
    # A real logon has already spent a scheduler claim. Wait out a short status
    # read, then revalidate the exact request, expiry, phase and boot under lock.
    if decision == "resume":
        transaction = resume_lock(root, home, user, release, ports, request_id)
    else:
        transaction = try_lock(path) if manage_pending else manager.locked(path)
    with transaction as owned:
        if owned is False:
            active = ongoing_resume(home, user)
            if active:
                return active
            current = read_request(root)
            if (bound(current, home, user, release, ports)
                    and (current.get("resume_registered") or current.get("resume_count", 0) > 0)):
                return outcome(current["phase"] if current["phase"] in TERMINAL else "setup_in_progress", current)
            raise manager.ManageError("Another DocPin management operation is active")
        request = read_request(root)
        if decision:
            if not bound(request, home, user, release, ports) or request["id"] != request_id:
                raise manager.ManageError("Docker approval does not match this user, home, release and request")
        elif request and (request.get("home") != str(home) or request.get("user") != user):
            raise manager.ManageError("First-setup state belongs to another user or installation")
        if (manage_pending and request and request.get("resume_count", 0) > 0 and request["phase"] in TERMINAL
                and (home / "installation.json").exists() and bound(request, home, user, release, ports)):
            return outcome(request["phase"], request)
        if request and (request["phase"] in TERMINAL or not fresh_consent(request)):
            expired = request["phase"] not in TERMINAL
            if expired:
                save(root, request, "expired")
            disarm(root, request)
            if decision:
                if request["phase"] == "complete":
                    return outcome("already_completed", request)
                if native_approval and request["phase"] == "cancelled":
                    return outcome("cancelled", request)
                raise manager.ManageError("This first-setup request has ended")
            request = None
        if request and (not bound(request, home, user, release, ports)
                        or not decision and request["phase"] == "awaiting_consent"
                        and request["open_browser"] != open_browser):
            if manage_pending and request.get("resume_registered") and request["phase"] in REBOOT_PHASES:
                raise manager.ManageError("This Windows restart was approved for a different release or ports. "
                                          "Open the original DocPin installer with those settings to manage it.")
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
        if native_approval:
            request["native_ui"] = True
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
                if manage_pending:
                    return outcome("inspect_resume", request)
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
            if platform == "win32-x64" and engine.state in {"missing", "uninstall_restart"} and decision in (None, "install"):
                import docpin_setup_windows as windows
                windows.require_standard_resume()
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
        needs_desktop = engine.state in {"missing", "uninstall_restart"}
        if needs_desktop and not decision:
            # The native bootstrap already verified these Python bytes. Retain them
            # so the affirmative or negative reply needn't download Python again.
            if archive:
                spec = toolchain.load_spec(bundle / "app/scripts/docpin_toolchain.json")
                toolchain.fetch_archive(root, spec["python"], archive)
            save(root, request, "awaiting_consent")
            detail = {"restart_reason": "previous_docker_uninstall"} if engine.state == "uninstall_restart" else {}
            return outcome("docker_consent_required", request, platform=platform, **detail)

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
            if needs_desktop:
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
            check()
            return open_window(root, request, view)
        except BaseException as error:
            phase = "cancelled" if isinstance(error, (Cancelled, KeyboardInterrupt)) else "failed"
            save(root, request, phase if fresh_consent(request) else "expired")
            disarm(root, request)
            raise
