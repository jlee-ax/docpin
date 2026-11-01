from __future__ import annotations

import argparse
import hashlib
import json
import platform
import queue
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from pi_docpin_client import post_json
from pi_docpin_harness import start_tracked_pi_process, stop_pi_process, release_tracked_pi_process
from pi_errors import DocPinTransportError, PiCompanionError
from pi_runtime import ROOT, pi_extension_revision, pi_package

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from agent_settings import default_settings, validate_settings


def update_context() -> str:
    digest = hashlib.sha256()
    node = shutil.which("node")
    if node:
        binary = Path(node).resolve()
        info = binary.stat()
        digest.update(str((binary, info.st_size, info.st_mtime_ns)).encode())
    digest.update(str((sys.platform, platform.machine(), pi_package())).encode())
    digest.update(pi_extension_revision().encode())
    paths = sorted((ROOT / "scripts").glob("pi_*.*"))
    for path in paths:
        if path.is_file():
            digest.update(str(path.relative_to(ROOT)).encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def request_arguments(args, claim):
    # Archived legacy requests predate server-owned settings snapshots.
    if "agent_settings_snapshot" not in claim:
        return args
    snapshot = claim["agent_settings_snapshot"]
    try:
        if not isinstance(snapshot, dict) or set(snapshot) != {"revision", "settings"} or type(snapshot["revision"]) is not int or snapshot["revision"] < 0:
            raise ValueError("Invalid snapshot")
        settings = validate_settings(snapshot["settings"])
        profile = settings["modes"][claim.get("chat_mode") or "quick"]
    except (ValueError, KeyError, TypeError) as error:
        raise PiCompanionError("Invalid request model settings.") from error
    result = argparse.Namespace(**vars(args))
    result.model, result.thinking = settings["model"], profile["parent"]
    result.reasoning_policy = tuple(sorted(profile.items()))
    return result


class PiAgentControl:
    def __init__(self, args, token):
        self.args, self.token = args, token
        self.worker = secrets.token_hex(16)
        self.settings = default_settings()
        self.settings["model"] = args.model
        for mode in ("quick", "evidence", "history"):
            self.settings["modes"][mode]["parent"] = args.thinking
        validate_settings(self.settings)
        self.auth, self.seen = "unknown", 0.0
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, name="docpin-agent-control", daemon=True)

    def snapshot(self, mode):
        with self.lock:
            if self.auth != "connected" or time.monotonic() - self.seen > 20:
                return None
            profile = self.settings["modes"][mode]
            args = argparse.Namespace(**vars(self.args))
            args.model, args.thinking = self.settings["model"], profile["parent"]
            args.reasoning_policy = tuple(sorted(profile.items()))
            return args

    def post(self, action, **body):
        return post_json(self.args.base_url, "/api/agent-control/worker", {"action": action, "worker": self.worker, **body}, self.token, timeout=5)

    def run(self):
        process, reader, active = None, None, None
        records = queue.Queue(maxsize=8)
        initial = True
        generation, refresh_attempts, refresh_after = None, 0, 0.0
        signed_out, pending = False, None
        context, context_deadline = "", 0.0

        def collect(stream, output):
            try:
                for line in iter(lambda: stream.readline(32769), ""):
                    if len(line) > 32768:
                        break
                    try:
                        value = json.loads(line)
                        if isinstance(value, dict):
                            output.put(value, timeout=1)
                    except (ValueError, queue.Full):
                        break
            finally:
                stream.close()

        def clean():
            nonlocal process, reader, active, pending
            if process is not None:
                stop_pi_process(process)
                if reader is not None:
                    reader.join(timeout=5)
                release_tracked_pi_process(process)
            process, reader, active = None, None, None
            pending = None

        try:
            while not self.stop.is_set():
                try:
                    if not context or time.monotonic() >= context_deadline:
                        context, context_deadline = update_context(), time.monotonic() + 60
                    state = self.post("poll", baseline=self.settings, ready=process is None, context=context)
                    if self.stop.is_set():
                        break
                    if state.get("generation") != generation:
                        clean()
                        generation = state.get("generation")
                        initial, signed_out, refresh_attempts, refresh_after = True, False, 0, 0.0
                    with self.lock:
                        self.settings = validate_settings(state["settings"])
                        self.auth, self.seen = state["auth"], time.monotonic()
                    if self.auth in ("connected", "signed_out"):
                        signed_out = self.auth == "signed_out"
                    operation = state.get("operation") or {}
                    busy = operation.get("state") in ("running", "waiting", "queued")
                    if process and ((active.get("id") and (operation.get("id") != active["id"] or not busy)) or (not active.get("id") and busy)):
                        clean()
                    command = state.get("command")
                    # Only a new server generation renews this automatic retry budget.
                    refresh = (initial or self.auth == "unknown") and not signed_out and not busy and refresh_attempts < 3 and time.monotonic() >= refresh_after
                    if process is None and not self.stop.is_set() and (command or refresh):
                        active = command or {"action": "refresh", "model": ""}
                        initial = False
                        if not command:
                            refresh_attempts += 1
                            refresh_after = time.monotonic() + 10 * 2 ** (refresh_attempts - 1)
                        records = queue.Queue(maxsize=8)
                        updating = active["action"] in ("check_update", "install_update")
                        invocation = (["node", str(ROOT / "scripts/pi_update_manager.mjs"), "install" if active["action"] == "install_update" else "check", active["model"], active.get("version", "") if active["action"] == "install_update" else active.get("verified_version", "")]
                            if updating else ["npm", "exec", "--ignore-scripts", "--yes", "--package", pi_package(), "--", "node", str(ROOT / "scripts/pi_account_bridge.mjs"), active["action"], active.get("model", "")])
                        process = start_tracked_pi_process(
                            invocation,
                            cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, start_new_session=True)
                        reader = threading.Thread(target=collect, args=(process.stdout, records), daemon=True)
                        reader.start()
                        deadline = time.monotonic() + (175 if active["action"] == "login" else 175 if active["action"] == "install_update" else 125 if updating else 35)
                    while process and not self.stop.is_set() and (pending is not None or not records.empty()):
                        if pending is None:
                            pending = records.get_nowait()
                        value = pending
                        if value.get("type") == "status":
                            if value.get("auth") in ("connected", "signed_out"):
                                signed_out = value["auth"] == "signed_out"
                            self.post("publish", value=value)
                        elif value.get("type") == "update":
                            self.post("update", id=active.get("id"), value=value)
                        elif value.get("type") == "result" and active.get("id"):
                            result = self.post("result", id=active["id"], value=value)
                            operation = result.get("operation") or {}
                            if active["action"] == "install_update" and value.get("code") == "updated":
                                initial = True
                                context_deadline = 0.0
                        pending = None
                    if process and (time.monotonic() > deadline or (process.poll() is not None and not reader.is_alive() and records.empty())):
                        if active.get("id") and operation.get("state") in ("running", "waiting"):
                            try:
                                self.post("result", id=active["id"], value={"state": "failed", "code": "worker_failed"})
                            except DocPinTransportError:
                                pass
                        clean()
                except DocPinTransportError as error:
                    with self.lock:
                        self.auth = "unknown"
                    # A lost HTTP response does not revoke the current account operation.
                    if (error.status_code is not None and 400 <= error.status_code < 500) or (process and time.monotonic() > deadline):
                        clean()
                except (ValueError, KeyError, OSError):
                    with self.lock:
                        self.auth = "unknown"
                    clean()
                self.stop.wait(2)
        finally:
            clean()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=12)
