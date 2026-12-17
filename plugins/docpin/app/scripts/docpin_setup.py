#!/usr/bin/env python3
"""One setup transaction, followed by the existing data-preserving controller."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import webbrowser

sys.dont_write_bytecode = True

import docpin_docker_desktop as desktop
import docpin_first_setup as first_setup
import docpin_manage as manager
import docpin_toolchain as toolchain


def event(phase: str, **values) -> None:
    print(json.dumps({"setup_phase": phase, **values}), flush=True)


def command(args: list[str], env: dict, *, cwd: Path | None = None, timeout: int = 60) -> str:
    result = subprocess.run(args, env=env, cwd=cwd, text=True, encoding="utf-8", capture_output=True,
                            timeout=timeout, **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}))
    if result.returncode:
        # Do not relay subprocess output, which can include proxy/account configuration.
        raise manager.ManageError(f"{Path(args[0]).name} preparation exited with code {result.returncode}; existing installation was preserved")
    return result.stdout.strip()


def selected_pi(home: Path, baseline: str) -> str:
    path = home / "data/.pi-agent-runtime.json"
    version = manager.read_json(path).get("version") if path.exists() else baseline
    if not isinstance(version, str) or re.fullmatch(r"0\.87\.[0-9]{1,4}", version) is None:
        raise manager.ManageError("Existing Pi selection is outside the qualified 0.87.x family; it was not overwritten")
    return version


def prepare_pi(home: Path, bundle: Path, version: str, env: dict) -> dict:
    node = shutil.which("node", path=env["PATH"])
    if not node:
        raise manager.ManageError("Dedicated Node is unavailable")
    node_path = Path(node)
    npm = node_path.parent / ("node_modules/npm/bin/npm-cli.js" if os.name == "nt" else "../lib/node_modules/npm/bin/npm-cli.js")
    prefix = [node, str(npm), "exec", "--ignore-scripts", "--yes", "--package", "@earendil-works/pi-coding-agent@" + version, "--"]
    actual = command([*prefix, "pi", "--version"], env, cwd=bundle / "app", timeout=300)
    if actual != version:
        raise manager.ManageError("Dedicated Pi version probe did not match the retained exact version")
    result = json.loads(command([*prefix, "node", str(bundle / "app/scripts/docpin_setup_probe.mjs")],
                                env, cwd=bundle / "app", timeout=90))
    if result.get("ok") is not True or result.get("model_calls") != 0:
        raise manager.ManageError("Pi SDK/DocPin extension compatibility check failed")
    return {"version": version, **result}


def prepare_docker(bundle: Path, env: dict, engine: desktop.Engine, check=None) -> dict:
    docker = engine.executable
    prefix = [docker, "compose", "-f", str(bundle / "app/compose.yaml"), "-f", str(bundle / "app/compose.local.yaml"),
              "--profile", "parser", "--profile", "search"]
    config = json.loads(command([*prefix, "config", "--format", "json"], env, cwd=bundle / "app"))
    images = []
    for service in ("docling", "search"):
        if check:
            check()
        image = config["services"][service]["image"]
        if re.fullmatch(r"[a-z0-9./_-]+@sha256:[a-f0-9]{64}", image) is None:
            raise manager.ManageError("Only digest-pinned parser/search images may be prepared")
        probe = subprocess.run([docker, "image", "inspect", image], env=env, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=30)
        if probe.returncode:
            if check:
                check()
            event("image_download", service=service)
            command([docker, "pull", image], env, timeout=1800)
        images.append(image)
    return {"compose": engine.compose, "engine": engine.version, "images": images}


def prepare_install(home: Path, bundle: Path, python_archive: Path | None, *, check=None) -> dict:
    release = manager.verify_bundle(bundle)
    spec = bundle / "app/scripts/docpin_toolchain.json"
    toolchain.load_spec(spec)  # Reject unsupported architectures before mutation.
    if home.exists() and not (home / "installation.json").exists() and any(home.iterdir()):
        raise manager.ManageError("Refusing to prepare an unmanaged nonempty installation home")
    if (home / "installation.json").exists():
        current = manager.installation(home).get("current")
        if current and (manager.version_tuple(release["version"]) < manager.version_tuple(current["version"])
                        or release["version"] == current["version"] and release["payload_sha256"] != current["payload_sha256"]):
            raise manager.ManageError("Candidate is older or reuses an installed version with different bytes; no downloads started")
    root = toolchain.initialize(home)
    with manager.locked(root / "setup.lock"):
        journal = {"schema": 1, "release": release["payload_sha256"], "started_at": int(time.time()), "phase": "toolchain"}
        def checkpoint(phase: str, **receipt):
            if check:
                check()
            journal.update(phase=phase, **receipt)
            manager.write_json(root / "setup.json", journal)
            event(phase)
        try:
            checkpoint("toolchain")
            toolchain.prepare(home, spec, python_archive)
            env = toolchain.environment(home, spec, manager.host_environment())
            checkpoint("pi")
            version = selected_pi(home, release["pi_version"])
            pi = prepare_pi(home, bundle, version, env)
            checkpoint("docker", pi=pi)
            engine = desktop.probe(env)
            if engine.state != "ready":
                raise manager.ManageError(engine.detail or "A running local Docker Linux engine is required for this operation")
            env = desktop.pinned_environment(env, engine.endpoint)
            docker = prepare_docker(bundle, env, engine, check)
            if selected_pi(home, release["pi_version"]) != version:
                raise manager.ManageError("Pi selection changed during setup; rerun setup without modifying the selection")
            checkpoint("prepared", docker=docker)
            return {"env": env, "journal": root / "setup.json", "release": release, "pi_version": version}
        except BaseException:
            journal["failed_phase"] = journal["phase"]
            journal["phase"] = "interrupted"
            manager.write_json(root / "setup.json", journal)
            raise


def locations_path() -> Path:
    if sys.platform == "darwin":
        root = Path.home() / "Library/Application Support"
    elif os.name == "nt":
        root = Path(os.environ["LOCALAPPDATA"])
    else:
        root = Path.home() / ".local/share"
    return manager.safe_path(root / "DocPin-installations.json")


def read_locations(path: Path) -> list[dict]:
    if not path.exists():
        return []
    value = manager.read_json(path, maximum=64 * 1024)
    entries = value.get("installations")
    if value.get("schema") != 1 or value.get("product") != "docpin" or not isinstance(entries, list) or len(entries) > 32:
        raise manager.ManageError("Invalid DocPin installation locations; use an explicit --home")
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"home", "installation_id"}:
            raise manager.ManageError("Invalid DocPin installation location")
        home, identity = entry["home"], entry["installation_id"]
        if not isinstance(home, str) or not Path(home).is_absolute() or len(home) > 4096:
            raise manager.ManageError("Invalid DocPin installation path")
        if not isinstance(identity, str) or len(identity) != 32 or any(c not in "0123456789abcdef" for c in identity):
            raise manager.ManageError("Invalid DocPin installation identity")
        key = os.path.normcase(os.path.normpath(home))
        if key in seen:
            raise manager.ManageError("Duplicate DocPin installation location")
        seen.add(key)
    return entries


def resolve_home(explicit: Path | None) -> Path:
    selected = explicit or os.environ.get("DOCPIN_HOME")
    if selected:
        return manager.safe_path(Path(selected))
    default = manager.safe_path(manager.default_home())
    entries = read_locations(locations_path())
    candidates = {}
    unavailable = []
    for entry in entries:
        try:
            home = manager.safe_path(Path(entry["home"]))
            state = manager.installation(home)
            if state["installation_id"] != entry["installation_id"]:
                raise manager.ManageError("Installation identity changed")
            candidates[str(home)] = home
        except (manager.ManageError, OSError):
            unavailable.append(entry["home"])
    if (default / "installation.json").exists():
        manager.installation(default)
        candidates[str(default)] = default
    if unavailable or len(candidates) > 1:
        paths = sorted(set(candidates) | set(unavailable))
        raise manager.ManageError("Select an existing installation with --home; do not create another installation: " + json.dumps(paths))
    return next(iter(candidates.values()), default)


def remember_home(home: Path) -> None:
    # Host-owned locator only: never copy research, settings, accounts or runtime state.
    home = manager.safe_path(home)
    state = manager.installation(home)
    identity = state.get("installation_id")
    if not isinstance(identity, str) or re.fullmatch(r"[0-9a-f]{32}", identity) is None:
        raise manager.ManageError("Cannot record an unverified installation identity")
    path = locations_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with manager.locked(path.with_suffix(".lock"), blocking=True):
        entries = read_locations(path)
        key = os.path.normcase(str(home))
        entries = [entry for entry in entries if os.path.normcase(os.path.normpath(entry["home"])) != key]
        if len(entries) >= 32:
            raise manager.ManageError("DocPin installation location limit reached")
        entries.append({"home": str(home), "installation_id": identity})
        manager.write_json(path, {"schema": 1, "product": "docpin", "installations": entries})


def open_existing_window(home, release, state):
    view = first_setup.window_status(home, release, {
        "release": release["payload_sha256"], "ports": state["ports"], "installation_id": state["installation_id"]})
    try:
        opened = webbrowser.open(view["url"])
    except (webbrowser.Error, OSError):
        opened = False
    if not opened:
        raise manager.ManageError("DocPin is running. Open its verified address: " + view["url"])
    return view


def run_managed_action(args, home: Path, bundle: Path, *, fresh: bool = False, check=None) -> int:
    env = toolchain.docker_environment(manager.host_environment())
    prepared = None
    action = args.action
    existing = action == "setup" and not fresh and (home / "installation.json").exists()
    native_window = existing and getattr(args, "interactive_setup", False)
    if existing:
        # Plugin refresh is not permission to replace an installed app. The
        # installed controller owns pending-launch recovery, including offline.
        state = manager.installation(home)
        if native_window and (state["installation_id"] != args.existing_installation_id or
                              state["ports"] != {"app": args.port, "docling": args.docling_port, "search": args.search_port}):
            raise manager.ManageError("The selected DocPin installation changed before opening.")
        if state.get("current"):
            action = "start"
    if action in {"setup", "install", "prepare"}:
        if not (home / "installation.json").exists():
            manager.check_ports({"app": args.port, "docling": args.docling_port, "search": args.search_port})
        prepared = prepare_install(home, bundle, args.bootstrap_archive, check=check)
        env = prepared["env"]
        if action == "prepare":
            print(json.dumps({"ok": True, "state": "prepared", "app_started": False}))
            return 0
        if action == "setup":
            if fresh:
                first_setup.validate_target(home)
            action = "install"
    control = home / "control/docpin_manage.py"
    script = control if action != "install" and (existing or control.exists()) else bundle / "app/scripts/docpin_manage.py"
    if action == "start" and (home / "installation.json").exists():
        installed = manager.installation(home)
        if "activation_pending" not in installed and manager.pending_activation(home, installed):
            # Older controllers cannot recognize an interrupted pointer write.
            script = bundle / "app/scripts/docpin_manage.py"
    invocation = [env.get("DOCPIN_MANAGED_PYTHON", sys.executable), "-E", "-s", "-B", str(script), "--home", str(home), action]
    if action == "install":
        invocation += ["--bundle", str(bundle), "--port", str(args.port), "--docling-port", str(args.docling_port), "--search-port", str(args.search_port)]
    if action == "start" and args.open and not native_window:
        invocation.append("--open")
    if action == "stop" and args.cancel:
        invocation.append("--cancel")
    if os.environ.get("CODEX_HOME"):
        env["CODEX_HOME"] = os.environ["CODEX_HOME"]
    if check:
        check()
    result = subprocess.run(invocation, env=env, timeout=1900)
    if result.returncode:
        if prepared:
            journal = manager.read_json(prepared["journal"])
            manager.write_json(prepared["journal"], {**journal, "phase": "activation_failed", "finished_at": int(time.time())})
        return result.returncode
    try:
        remember_home(home)
    except (manager.ManageError, OSError) as error:
        print(json.dumps({"warning": "App operation succeeded, but installation location could not be saved; keep using --home",
                          "home": str(home), "detail": str(error)}), file=sys.stderr)
    if args.action == "setup" and action == "install":
        if check:
            check()
        event("start")
        result = subprocess.run([env["DOCPIN_MANAGED_PYTHON"], "-E", "-s", "-B", str(control),
                                 "--home", str(home), "start"], env=env, timeout=1600)
    if not result.returncode and action == "start":
        # A prior channel helper can retain an older controller across upgrades.
        manager.start_updates(home)
    if native_window:
        running = manager.installation(home)
        if running["installation_id"] != state["installation_id"] or running["ports"] != state["ports"]:
            raise manager.ManageError("Installation changed while opening")
        log = home / "run/window.json"
        manager.write_json(log, {"phase": "opening_browser"})
        try:
            view = open_existing_window(home, running["current"], running)
        except (manager.ManageError, OSError, ValueError):
            manager.write_json(log, {"phase": "window_failed", "finished_at": int(time.time())})
            raise
        manager.write_json(log, {"phase": "complete", "finished_at": int(time.time())})
        print(json.dumps({"ok": True, "state": "opened_in_browser", **view}), flush=True)
    if prepared:
        journal = manager.read_json(prepared["journal"])
        journal.update(phase="complete" if result.returncode == 0 else "startup_failed", finished_at=int(time.time()))
        manager.write_json(prepared["journal"], journal)
    return result.returncode


def show_setup_failure(detail):
    import docpin_setup_windows as windows
    try:
        windows.notify_failure(detail)
    except (OSError, manager.ManageError):
        print(json.dumps({"warning": "Windows could not display the setup message."}), file=sys.stderr)


def interactive_existing_setup(args, home, bundle, requested_ports):
    import docpin_setup_windows as windows
    with first_setup.native_setup_window(home) as owns_window:
        if not owns_window:
            return first_setup.write_outcome(first_setup.active_window_notice())
        running = first_setup.ongoing_resume(home, entered_ns=args.setup_entered_ns)
        if running:
            return first_setup.report_native_resume(running)
        recorded = manager.installation(home)
        args.existing_installation_id = recorded["installation_id"]
        saved = recorded["ports"]
        if saved != requested_ports:
            if not windows.confirm_existing_ports(home, requested_ports, saved):
                print(json.dumps({"ok": True, "state": "cancelled", "reason": "existing_installation_ports"}))
                return 0
            current = manager.installation(home)
            if current["installation_id"] != recorded["installation_id"] or current["ports"] != saved:
                raise manager.ManageError("The selected DocPin installation changed before setup could continue.")
        args.port, args.docling_port, args.search_port = saved["app"], saved["docling"], saved["search"]
        recovered = first_setup.pending_window(home, bundle, saved, interactive=True)
        if recovered is not None:
            return recovered
        code = run_managed_action(args, home, bundle)
        if code:
            show_setup_failure(f"The DocPin installer exited with code {code}.")
        return code


def main(argv=None) -> int:
    entered_ns = time.monotonic_ns()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=None)
    parser.add_argument("--bootstrap-archive", type=Path)
    parser.add_argument("action", choices=["setup", "install", "channel", "check-update", "update",
                                           "doctor", "start", "status", "stop", "uninstall", "rollback", "prepare"])
    parser.add_argument("--approve")
    parser.add_argument("--bundle", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--docling-port", type=int, default=5001)
    parser.add_argument("--search-port", type=int, default=8888)
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--interactive-setup", action="store_true",
                        help="Show a native Windows Docker consent dialog if needed and open DocPin")
    parser.add_argument("--native-entry-ns", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--cancel", action="store_true")
    parser.add_argument("--docker-decision", choices=["install", "later", "cancel", "resume", "opened"])
    parser.add_argument("--request-id")
    args = parser.parse_args(argv)
    interactive = False
    try:
        if os.name == "nt" and args.action == "setup":
            import docpin_setup_windows as windows
            try:
                restricted = windows.is_app_container()
            except (OSError, manager.ManageError):
                restricted = None
            if restricted is not False:
                guidance = windows.setup_handoff(args.home or os.environ.get("DOCPIN_HOME"),
                                                 {"app": args.port, "docling": args.docling_port, "search": args.search_port})
                if restricted is None:
                    guidance["error"] = "Windows could not verify the setup process token."
                ok = "error" not in guidance
                print(json.dumps({**guidance, "ok": ok}))
                return 0 if ok else 1
        platform = toolchain.platform_key()
        reply = args.docker_decision is not None or args.request_id is not None
        if args.native_entry_ns is not None and (not args.interactive_setup or not 0 < args.native_entry_ns <= entered_ns):
            raise manager.ManageError("Invalid native setup entry time")
        if args.interactive_setup:
            if platform != "win32-x64" or args.action != "setup" or reply or args.cancel:
                raise manager.ManageError("--interactive-setup requires Windows setup without a separate Docker decision or cancellation")
            interactive = args.open = True
            args.setup_entered_ns = args.native_entry_ns or entered_ns
        home = resolve_home(args.home)
        bundle = manager.safe_path(args.bundle)
        if reply and args.action != "setup":
            raise manager.ManageError("A Docker decision applies only to a fresh setup request")
        installed = (home / "installation.json").exists()
        if args.approve and args.action != "update":
            raise manager.ManageError("Approval applies only to an application update")
        if args.action in {"channel", "check-update", "update"}:
            if not installed:
                raise manager.ManageError("Install DocPin before configuring updates")
            import docpin_channel
            result = docpin_channel.dispatch(home, args.action, args.approve)
            print(json.dumps(result))
            return 0 if result["ok"] else 1
        ports = {"app": args.port, "docling": args.docling_port, "search": args.search_port}
        if args.action == "setup" and installed and not reply:
            if interactive:
                return interactive_existing_setup(args, home, bundle, ports)
            recovered = first_setup.pending_window(home, bundle, ports)
            if recovered is not None:
                return recovered
        if args.action == "setup" and (not installed or reply):
            release = first_setup.verified_package(bundle)
            toolchain.load_spec(bundle / "app/scripts/docpin_toolchain.json")

            def install_approved(check):
                with first_setup.activation_bundle(toolchain.tools_home(home), bundle, release) as approved_bundle:
                    return run_managed_action(args, home, approved_bundle, fresh=True, check=check)

            code = first_setup.run(home, bundle, release, ports, args.bootstrap_archive, args.docker_decision,
                                   args.request_id, args.open, install_approved, interactive=interactive)
        else:
            code = run_managed_action(args, home, bundle)
        if interactive and code:
            show_setup_failure(f"The DocPin installer exited with code {code}.")
        return code
    except (manager.ManageError, OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        print(json.dumps({"ok": False, "error": str(error)}), file=sys.stderr)
        if interactive:
            show_setup_failure(error)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
