"""Owner-scoped Pi settings and a bounded host-worker control mailbox.

Credentials never cross this boundary. Settings live outside research capsules.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from agent_updates import PiUpdates


class AgentSettingsError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def default_settings():
    return {"model": "openai-codex/gpt-6-luna", "modes": {
        "quick": {"parent": "medium"},
        "evidence": {"parent": "medium", "scout": "medium", "planner": "high", "closure": "medium", "composition": "high", "review": "high", "visual": "high"},
        "history": {"parent": "medium", "review": "high"},
        "background": {"parent": "high", "scout": "medium", "knowledge": "high", "review": "high"},
    }}


def validate_settings(value):
    schema = default_settings()
    if not isinstance(value, dict) or set(value) != set(schema):
        raise AgentSettingsError(400, "Invalid agent settings.")
    if not isinstance(value["model"], str) or re.fullmatch(r"openai-codex/[a-zA-Z0-9._-]{1,100}", value["model"]) is None:
        raise AgentSettingsError(400, "Invalid model.")
    modes = value["modes"]
    if not isinstance(modes, dict) or set(modes) != set(schema["modes"]):
        raise AgentSettingsError(400, "All four reasoning profiles are required.")
    for mode, roles in schema["modes"].items():
        actual = modes[mode]
        if not isinstance(actual, dict) or set(actual) != set(roles):
            raise AgentSettingsError(400, "Invalid reasoning profile.")
        for role, effort in actual.items():
            allowed = ("low", "medium", "high") if mode == "quick" else ("medium", "high")
            if effort not in allowed:
                raise AgentSettingsError(400, "Unsupported reasoning level.")
    return copy.deepcopy(value)


class AgentSettings:
    def __init__(self, path: Path, writer):
        self.path, self.writer = path, writer
        self.lock = threading.RLock()
        self.settings, self.revision = default_settings(), 0
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.settings = validate_settings(saved["settings"])
            self.revision = saved["revision"]
            if type(self.revision) is not int or self.revision < 0:
                raise AgentSettingsError(500, "Invalid saved settings revision.")
        self.worker, self.seen = "", 0.0
        self.generation = secrets.token_hex(16)
        self.auth, self.models, self.operation = "unknown", [], None
        self.pi_version = ""
        self.update_version = ""
        self.update_context = ""
        self.host_context = ""
        self.updates = PiUpdates(path.with_name(".pi-agent-updates.json"), writer)
        self.update_retry_after = 0.0
        self.update_storage_failed = False
        self.verified = {}

    def snapshot(self):
        with self.lock:
            return copy.deepcopy({"revision": self.revision, "settings": self.settings})

    def view(self):
        with self.lock:
            if self.operation and self.operation["state"] in {"queued", "running", "waiting"} and time.monotonic() > self.operation["deadline"]:
                if self.operation["action"] == "check_update":
                    self._update_result(self.operation, "", failed=True)
                self.operation = {**self.operation, "state": "failed", "code": "operation_timed_out", "login_url": "", "user_code": ""}
            operation = {key: val for key, val in (self.operation or {}).items() if key not in {"deadline", "claimed", "context", "verified_version"}}
            receipt = self.updates.matching(self.update_context)
            self.update_version = receipt.get("version", "") if receipt.get("version") != self.pi_version else ""
            return copy.deepcopy({"ok": True, "revision": self.revision, "settings": self.settings,
                "worker_online": bool(self.worker) and time.monotonic() - self.seen < 20,
                "auth": self.auth, "models": self.models, "pi_version": self.pi_version,
                "pi_update_available": self.update_version,
                "pi_update_checked_at": receipt.get("checked_at", 0),
                "pi_update_status": "checking" if operation.get("action") == "check_update" and operation.get("state") in {"queued", "running"} else "failed" if receipt.get("failures") or self.update_storage_failed else "checked" if receipt.get("checked_at") else "unknown",
                "operation": operation or None})

    def _update_result(self, operation, version, failed=False):
        if operation.get("context") != self.update_context or not self.update_context:
            return False
        try:
            self.updates.finish(self.update_context, version, failed)
            self.update_storage_failed = False
            return True
        except OSError:
            self.update_retry_after = time.monotonic() + 300
            self.update_storage_failed = True
            return False

    def _update_context(self):
        self.update_context = hashlib.sha256(json.dumps([self.host_context, self.settings], sort_keys=True).encode()).hexdigest() if self.host_context else ""

    def check_update_if_due(self, foreground_busy=False):
        with self.lock:
            if (foreground_busy or not self.pi_version or not self.view()["worker_online"]
                    or time.monotonic() < self.update_retry_after
                    or not self.updates.due(self.update_context)
                    or self.operation and self.operation["state"] in {"queued", "running", "waiting"}):
                return self.view()
            self.start("check_update", "", automatic=True)
            return self.view()

    def _owner(self, worker):
        if not worker or worker != self.worker:
            raise AgentSettingsError(409, "This control operation belongs to another worker.")

    def poll(self, worker, baseline, ready=True, context=None, foreground_busy=False):
        with self.lock:
            if not isinstance(worker, str) or not 1 <= len(worker) <= 80:
                raise AgentSettingsError(400, "Invalid worker identity.")
            if context is not None and (not isinstance(context, str) or re.fullmatch(r"[0-9a-f]{64}", context) is None):
                raise AgentSettingsError(400, "Invalid Pi runtime context.")
            if self.worker and worker != self.worker and time.monotonic() - self.seen < 20:
                raise AgentSettingsError(409, "Another Pi control worker is connected.")
            if worker != self.worker:
                self.verified.clear()
                self.auth, self.models = "unknown", []
                self.pi_version = ""
                self.host_context = ""
                if self.operation and self.operation["state"] in ("running", "waiting"):
                    self.operation.update(state="failed", code="worker_failed", login_url="", user_code="")
            self.worker, self.seen = worker, time.monotonic()
            if context is not None:
                self.host_context = context
            if self.revision == 0 and not self.path.exists() and baseline:
                self.settings = validate_settings(baseline)
            self._update_context()
            if (self.operation and self.operation["action"] == "check_update"
                    and self.operation["state"] in {"queued", "running"}
                    and (self.operation.get("context") != self.update_context or foreground_busy and self.operation.get("automatic"))):
                self.operation.update(state="cancelled", code="", login_url="", user_code="")
                self.update_retry_after = time.monotonic() + 5
            self.check_update_if_due(foreground_busy)
            state = self.view()
            command = None
            if ready is True and self.operation and self.operation["state"] == "queued":
                self.operation.update(state="running", claimed=True)
                command = {key: self.operation[key] for key in ("id", "action", "model", "version", "verified_version")}
            state["command"] = command
            state["generation"] = self.generation
            return state

    def publish(self, worker, value):
        with self.lock:
            self._owner(worker)
            if not isinstance(value, dict):
                raise AgentSettingsError(400, "Invalid worker status.")
            if value.get("auth") not in ("connected", "signed_out", "unknown"):
                raise AgentSettingsError(400, "Invalid authentication status.")
            models = value.get("models", [])
            if not isinstance(models, list) or len(models) > 100:
                raise AgentSettingsError(400, "Invalid model catalog.")
            checked = []
            version = value.get("pi_version", "")
            if not isinstance(version, str) or (version and re.fullmatch(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}", version) is None):
                raise AgentSettingsError(400, "Invalid Pi version.")
            for model in models:
                if not isinstance(model, dict) or not isinstance(model.get("id"), str) or re.fullmatch(r"openai-codex/[a-zA-Z0-9._-]{1,100}", model["id"]) is None:
                    raise AgentSettingsError(400, "Invalid model catalog.")
                name, efforts = model.get("name"), model.get("efforts")
                if not isinstance(name, str) or not 1 <= len(name) <= 120 or not isinstance(efforts, list) or not efforts or len(efforts) > 3 or any(e not in ("low", "medium", "high") for e in efforts):
                    raise AgentSettingsError(400, "Invalid model capabilities.")
                checked.append({"id": model["id"], "name": name, "efforts": list(dict.fromkeys(efforts))})
            if self.auth != value["auth"]:
                self.verified.clear()
            self.auth, self.models = value["auth"], checked
            self.pi_version = version
            return self.view()

    def start(self, action, model, automatic=False):
        with self.lock:
            state = self.view()
            if not state["worker_online"]:
                raise AgentSettingsError(503, "The Pi worker is offline.")
            if action not in ("refresh", "probe", "login", "check_update", "install_update"):
                raise AgentSettingsError(400, "Unknown connection action.")
            joining = False
            if self.operation and self.operation["state"] in {"queued", "running", "waiting"}:
                if self.operation["action"] == action == "check_update":
                    joining = True
                    if not automatic:
                        self.operation["automatic"] = False
                if self.operation["action"] != "check_update":
                    raise AgentSettingsError(409, "A connection operation is already running.")
                self.update_retry_after = time.monotonic() + 5
            if action == "install_update" and not self.update_version:
                raise AgentSettingsError(409, "No accepted compatible Pi update is available.")
            if action == "probe" and (self.auth != "connected" or not isinstance(model, str) or model not in {m["id"] for m in self.models}):
                raise AgentSettingsError(400, "Sign in and select a listed model first.")
            if action == "login":
                self.verified.clear()
            elif action == "probe":
                self.verified.pop(model, None)
            if action in ("check_update", "install_update") and not self.update_context:
                raise AgentSettingsError(503, "Pi is still preparing its update information.")
            if joining:
                return self.view()["operation"]
            self.operation = {"id": secrets.token_hex(16), "action": action, "model": model if action == "probe" else self.settings["model"] if action in ("check_update", "install_update") else "",
                "version": self.update_version if action == "install_update" else "",
                "verified_version": self.updates.matching(self.update_context).get("version", ""),
                "context": self.update_context, "automatic": automatic,
                "state": "queued", "code": "", "login_url": "", "user_code": "", "claimed": False,
                "deadline": time.monotonic() + (180 if action == "login" else 185 if action == "install_update" else 135 if action == "check_update" else 45)}
            return self.view()["operation"]

    def publish_update(self, worker, value, operation_id=None):
        with self.lock:
            self._owner(worker)
            if not self.operation or self.operation["id"] != operation_id or self.operation["action"] != "check_update" or self.operation["state"] != "running":
                raise AgentSettingsError(409, "The Pi update check is no longer active.")
            version = value.get("version") if isinstance(value, dict) else None
            if not isinstance(version, str) or (version and re.fullmatch(r"0\.87\.[0-9]{1,4}", version) is None):
                raise AgentSettingsError(400, "Invalid Pi update candidate.")
            self.operation["candidate"] = version
            return self.view()

    def cancel(self, operation_id=None):
        with self.lock:
            if operation_id is not None and (not self.operation or self.operation["id"] != operation_id):
                raise AgentSettingsError(409, "The connection operation has changed.")
            if self.operation and self.operation["action"] == "install_update" and self.operation["state"] == "running":
                raise AgentSettingsError(409, "Pi update is already being applied.")
            if self.operation:
                if self.operation["action"] == "check_update":
                    self.update_retry_after = time.monotonic() + 300
                self.operation.update(state="cancelled", login_url="", user_code="")
            return self.view()

    def finish(self, worker, operation_id, value):
        with self.lock:
            self._owner(worker)
            self.view()
            if not self.operation or self.operation["id"] != operation_id or self.operation["state"] not in {"running", "waiting"}:
                raise AgentSettingsError(409, "The connection operation has expired.")
            if not isinstance(value, dict):
                raise AgentSettingsError(400, "Invalid connection result.")
            state, code, url = value.get("state"), value.get("code", ""), value.get("login_url", "")
            if not isinstance(url, str):
                raise AgentSettingsError(400, "Invalid login address.")
            if state not in ("waiting", "complete", "failed") or code not in ("", "connection_verified", "signed_in", "refreshed", "authentication_required", "model_unavailable", "provider_unavailable", "login_failed", "worker_failed", "update_checked", "updated", "update_failed"):
                raise AgentSettingsError(400, "Invalid connection result.")
            user_code = value.get("user_code", "")
            if not isinstance(user_code, str) or re.fullmatch(r"[A-Za-z0-9-]{0,32}", user_code) is None:
                raise AgentSettingsError(400, "Invalid device code.")
            if url:
                if not isinstance(url, str) or len(url) > 4096:
                    raise AgentSettingsError(400, "Invalid login address.")
                try:
                    parsed = urlsplit(url)
                    port = parsed.port
                except ValueError:
                    raise AgentSettingsError(400, "Invalid login address.") from None
                if self.operation["action"] != "login" or parsed.scheme != "https" or parsed.hostname != "auth.openai.com" or port not in {None, 443} or parsed.username or parsed.password or parsed.fragment or parsed.query or parsed.path != "/codex/device":
                    raise AgentSettingsError(400, "Invalid login address.")
            if state == "waiting" and (not url or not user_code):
                raise AgentSettingsError(400, "Device login information is required.")
            if self.operation["action"] == "check_update":
                if state == "complete" and (code != "update_checked" or "candidate" not in self.operation):
                    raise AgentSettingsError(400, "The Pi update check returned no result.")
                if not self._update_result(self.operation, self.operation.get("candidate", ""), failed=state != "complete"):
                    state, code = "failed", "update_failed"
            self.operation.update(state=state, code=code, login_url=url if state == "waiting" else "", user_code=user_code if state == "waiting" else "")
            if state == "complete" and code == "connection_verified" and self.operation["action"] == "probe":
                self.verified[self.operation["model"]] = time.monotonic()
            if state == "complete" and code == "updated" and self.operation["action"] == "install_update":
                self.pi_version = self.operation["version"]
                self.update_version = ""
                self.verified.clear()
            return self.view()

    def save(self, revision, value):
        value = validate_settings(value)
        with self.lock:
            if self.operation and self.operation["action"] == "install_update" and self.operation["state"] in {"queued", "running"}:
                raise AgentSettingsError(409, "Wait for the Pi update before changing model settings.")
            if type(revision) is not int or revision != self.revision:
                raise AgentSettingsError(409, "Settings changed in another window. Reload settings.")
            model = next((m for m in self.models if m["id"] == value["model"]), None)
            if model is None or any(e not in model["efforts"] for profile in value["modes"].values() for e in profile.values()):
                raise AgentSettingsError(400, "This model does not support the selected reasoning levels.")
            if not self.view()["worker_online"] or self.auth != "connected" or value["model"] not in self.verified or time.monotonic() - self.verified[value["model"]] > 300:
                raise AgentSettingsError(409, "Check this model's connection before applying settings.")
            record = {"revision": self.revision + 1, "settings": value}
            try:
                self.writer(self.path, record)
            except OSError:
                raise AgentSettingsError(503, "Settings could not be saved. Existing settings are unchanged.") from None
            self.revision, self.settings = record["revision"], value
            self._update_context()
            return self.view()
