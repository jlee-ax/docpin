"""User-requested stable enrollment, check and bound application update."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time

import docpin_first_setup as first_setup
import docpin_manage as manager
import docpin_registry as registry
import docpin_setup as setup
from docpin_manage import ManageError

ACTIONS = ("channel", "check-update", "update")
BRIDGE = ("docpin_channel", "docpin_registry", "docpin_release", "docpin_manage", "docpin_setup",
          "docpin_toolchain", "docpin_docker_desktop", "docpin_first_setup", "docpin_setup_windows",
          "file_lock", "owned_process", "windows_process")
APPROVAL_SECONDS = 15 * 60


def bridge(home: Path) -> tuple[Path, str]:
    # Run from a trusted, fixed location even if Codex evicts its plugin cache.
    source = Path(__file__).resolve().parent
    files = {name + ".py": manager.safe_path(source / (name + ".py")).read_bytes() for name in BRIDGE}
    digest = manager.payload_digest({k: hashlib.sha256(v).hexdigest() for k, v in files.items()})
    parent = manager.safe_path(home / "control/updates")
    parent.mkdir(exist_ok=True, mode=0o700)
    target = manager.safe_path(parent / digest[:16])
    if not target.exists():
        temporary = Path(tempfile.mkdtemp(prefix="new-", dir=parent))
        try:
            for name, raw in files.items():
                (temporary / name).write_bytes(raw)
            os.rename(temporary, target)
        finally:
            if temporary.exists():
                shutil.rmtree(temporary)
    if ({p.name for p in target.iterdir()} != set(files)
            or any(manager.safe_path(target / name).read_bytes() != raw for name, raw in files.items())):
        raise ManageError("The fixed update helper changed; reconnect from a trusted release")
    return target / "docpin_channel.py", digest


def trusted_helper(home: Path) -> Path:
    marker = home / "run/stable-channel.json"
    if not marker.is_file():
        raise ManageError("Connect this installation with channel before checking for updates")
    channel = manager.read_json(marker)
    digest = channel.get("sha256")
    if not isinstance(digest, str) or not manager.HEX.fullmatch(digest):
        raise ManageError("Invalid stable channel record")
    folder = manager.safe_path(home / "control/updates" / digest[:16])
    script = folder / "docpin_channel.py"
    files = {p.name: hashlib.sha256(manager.safe_path(p).read_bytes()).hexdigest() for p in folder.iterdir()}
    if (channel.get("installation_id") != manager.installation(home)["installation_id"]
            or channel.get("root") != str(registry.codex_root()) or channel.get("helper") != str(script)
            or manager.payload_digest(files) != digest):
        raise ManageError("The update helper or Codex profile changed; reconnect from a trusted package")
    return script


def dispatch(home: Path, action: str, token: str | None) -> dict:
    if action == "channel":
        return run(home, action)
    # A newer plugin need not understand the enrollment's protocol. Delegate
    # to the exact code approved on enrollment, outside the replaceable cache.
    script = trusted_helper(home)
    command = [sys.executable, "-E", "-s", "-B", str(script), "--home", str(home), action]
    if token:
        command += ["--approve", token]
    completed = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, timeout=3600)
    lines = completed.stdout.splitlines()
    if not lines:
        raise ManageError("The update helper exited without confirmation; check the installed app status")
    result = json.loads(lines[-1].decode("utf-8"))
    if not isinstance(result, dict) or (completed.returncode == 0) != (result.get("ok") is True):
        raise ManageError("Unconfirmed update outcome; check the installed app status")
    if action == "update" and result.get("running_version"):
        manager.start_updates(home)
    return result


def describe(home, state, release):
    status = manager.status(home)
    if status["installation_id"] != state["installation_id"] or status["version"] != state["current"]["version"]:
        raise ManageError("Installation changed; check again")
    return {"ok": True, "plugin_version": release["version"], "installed_version": status["version"],
            "running_version": status["running_version"], "activation_pending": status["activation_pending"],
            "available": status["version"] != release["version"], "commit": release["commit"],
            "license": release["license_title"], "release_url": release["release_url"],
            "zip_sha256": release["zip_sha256"]}


def identity(state, release):
    return {"installation_id": state["installation_id"], "ports": state["ports"], "from": state["current"],
            "to": manager.release_identity(release), "commit": release["commit"], "zip_sha256": release["zip_sha256"],
            "package_sha256": release["package_sha256"]}


def validate_approval(receipt, token, expected):
    now = time.time()
    if (not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{32}", token)
            or not secrets.compare_digest(receipt["approval"], token)
            or not 0 <= now - receipt["issued_at"] <= APPROVAL_SECONDS or receipt["identity"] != expected):
        raise ManageError("Approval is missing, expired or belongs to another release; check again")


def apply(home, state, bundle, release, token, archive):
    path = home / "run/update-offer.json"
    expected = identity(state, release)
    if not path.is_file():
        raise ManageError("Check for an update and approve its exact release first")
    validate_approval(manager.read_json(path), token, expected)
    with first_setup.activation_bundle(home / "run", bundle, release) as frozen:
        prepared = setup.prepare_install(home, frozen, archive)
        if manager.release_identity(prepared["release"]) != expected["to"]:
            raise ManageError("Prepared runtime changed")
        # A new publication or a replaced cache during dependency preparation
        # cannot inherit approval. The controller rechecks the old key under lock.
        registry.recheck(registry.codex_root(), release)
        validate_approval(manager.read_json(path), token, identity(manager.installation(home), release))
        if first_setup.verified_package(frozen)["package_sha256"] != expected["package_sha256"]:
            raise ManageError("Prepared files no longer match the approved package")
        approval = {k: expected[k] for k in ("installation_id", "from", "to")}
        path.unlink()  # A power loss or rollback must not make an old grant usable again.
        result = manager.install(home, frozen, ports=state["ports"], update=True, approval=approval)
    if result.get("restart_required"):
        running = manager.start_runtime(home, expected_key=result["release_key"])
        if running.get("recovered"):
            return {**describe(home, manager.installation(home), release), "ok": False, "state": "restored",
                    "error": "The approved runtime did not start; the previous release is running"}
    outcome = describe(home, manager.installation(home), release)
    if outcome["installed_version"] != release["version"]:
        raise ManageError("Another operation changed the active release")
    return {**outcome, "state": "awaiting_start" if outcome["activation_pending"] else "confirmed"}


def run(home: Path, action: str, token: str | None = None, archive: Path | None = None) -> dict:
    home = manager.safe_path(home)
    manager.installation(home)
    with manager.locked(home / "run/update.lock"):
        state = manager.installation(home)
        if not state["current"]:
            raise ManageError("Install DocPin first")
        manager.checked_release(home, state)
        if action == "channel":
            helper, digest = bridge(home)
            release = registry.connect(home, state)
            if manager.installation(home)["installation_id"] != state["installation_id"]:
                raise ManageError("Installation changed during enrollment")
            (home / "run/update-offer.json").unlink(missing_ok=True)
            manager.write_json(home / "run/stable-channel.json", {
                "installation_id": state["installation_id"], "root": str(registry.codex_root()),
                "helper": str(helper), "sha256": digest})
            return {**describe(home, state, release), "state": "connected", "helper": str(helper),
                    "python": state["controller_python"]}
        if trusted_helper(home) != Path(__file__).resolve():
            raise ManageError("Run check-update or update through this installation's fixed helper")
        if action == "update":
            offer = home / "run/update-offer.json"
            if not token or not offer.is_file():
                raise ManageError("Explicit approval is required. Run check-update first")
            receipt = manager.read_json(offer)
            validate_approval(receipt, token, receipt["identity"])
        elif action == "check-update":
            (home / "run/update-offer.json").unlink(missing_ok=True)
        else:
            raise ManageError("Unknown update operation")
        if manager.pending_activation(home, state):
            raise ManageError("Open DocPin to confirm the pending launch before updating again")
        bundle, release = registry.inspect(registry.codex_root(), state["current"], refresh=action == "check-update")
        status = describe(home, state, release)
        if not status["available"]:
            return {**status, "state": "up_to_date"}
        if action == "check-update":
            receipt = {"identity": identity(state, release), "issued_at": time.time(),
                       "approval": secrets.token_hex(16)}
            manager.write_json(home / "run/update-offer.json", receipt)
            return {**status, "state": "approval_required", "approval": receipt["approval"]}
        return apply(home, state, bundle, release, token, archive)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path)
    parser.add_argument("action", choices=ACTIONS)
    parser.add_argument("--approve")
    args = parser.parse_args()
    try:
        result = run(setup.resolve_home(args.home), args.action, args.approve)
    except (OSError, ValueError, TypeError, KeyError, ManageError, subprocess.SubprocessError) as error:
        result = {"ok": False, "error": str(error)}
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
