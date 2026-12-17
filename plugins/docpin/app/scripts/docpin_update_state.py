"""Local installation preferences and the last check before a managed restart.

Only the owner process may select a release. Browser commands refer to an
already verified offer; no URL, path, process id or shell input is accepted.
"""
from __future__ import annotations

from contextlib import contextmanager
import copy
import os
from pathlib import Path
import re
import secrets
import threading
import time
from typing import NamedTuple

if __package__:
    from . import docpin_manage as manager
else:
    import docpin_manage as manager


CHECK_SECONDS = 6 * 60 * 60
TAB_GRACE_SECONDS = 100
# The monitor probes every three seconds. A stalled monitor must not
# leave background work paused; the final package check holds update.lock.
DRAIN_SECONDS = 12
VERIFY_SECONDS = 120
# A profile shares one stream. Limit per-tab fallback streams separately
# so they cannot exhaust the browser's HTTP/1 pool.
MAX_DRAFT_STREAMS = 2
MAX_UPDATE_CLIENTS = 128
POLICIES = ("auto", "notify", "manual")
PHASES = ("idle", "checking", "current", "available", "preparing", "waiting",
          "switching", "updated", "restored", "error")
OFFER_KEYS = {"version", "commit", "zip_sha256"}


class Changed(manager.ManageError):
    """Another client, the running app or the user's decision changed."""


def validate_offer(offer: dict) -> None:
    if (not isinstance(offer, dict) or set(offer) != OFFER_KEYS
            or not re.fullmatch(r"[a-f0-9]{40}", offer["commit"])
            or not manager.HEX.fullmatch(offer["zip_sha256"])):
        raise manager.ManageError("Invalid release reference")
    manager.version_tuple(offer["version"])


def fresh(owner: str) -> dict:
    return dict(schema=1, owner=owner, revision=0, mode="manual", selected=False,
                phase="idle", last_checked=0, next_check=0, offer=None,
                notice=None, issue=None, approved=None, hold=None, failed=None, requested=False,
                source=None, target=None, profile=None, instance=None, ticket=None, reason=None)


def load(home: Path, owner: str) -> dict:
    # A Windows reader can block os.replace even after cancellation has committed.
    # Close the journal under the writer's lock; never replay the user's command.
    with manager.locked(home / "run/app-preferences.lock", blocking=True):
        return _load_locked(home, owner)


def _load_locked(home: Path, owner: str) -> dict:
    path = manager.safe_path(home / "run/app-updates.json")
    if not path.exists():
        return fresh(owner)
    state = manager.read_json(path, maximum=16384)
    if (set(state) != set(fresh(owner)) or state["schema"] != 1 or state["owner"] != owner
            or state["mode"] not in POLICIES or state["phase"] not in PHASES
            or type(state["selected"]) is not bool or type(state["requested"]) is not bool
            or type(state["revision"]) is not int or state["revision"] < 0
            or type(state["next_check"]) is not int or type(state["last_checked"]) is not int
            or not state["selected"] and state["mode"] != "manual"
            or state["approved"] is not None and state["approved"] != state["offer"]
            or state["phase"] in {"preparing", "waiting", "switching", "restored", "available"}
            and not state["offer"]):
        raise manager.ManageError("Invalid update settings")
    if state["offer"] is not None:
        validate_offer(state["offer"])
    return state


@contextmanager
def edit(home: Path, owner: str, revision=None):
    # Never hold this lock during registry, download, server or launcher I/O.
    with manager.locked(home / "run/app-preferences.lock", blocking=True):
        before = _load_locked(home, owner)
        if revision is not None and before["revision"] != revision:
            raise Changed("Update settings changed")
        value = copy.deepcopy(before)
        yield value
        if value != before:
            value["revision"] = before["revision"] + 1
            manager.write_json(home / "run/app-updates.json", value)


def authorized(state: dict) -> bool:
    offer = state["offer"]
    if not offer or state["selected"] is not True:
        return False
    if state["approved"] == offer:
        return True
    return (state["mode"] == "auto" and state["failed"] != offer["zip_sha256"]
            and state["hold"] != offer["zip_sha256"])


def command(state: dict, body: dict, now: int) -> None:
    action = body["action"]
    extra = {"mode"} if action == "policy" else {"digest"} if action in {"later", "skip", "install", "cancel"} else set()
    if set(body) != {"action", "revision"} | extra or type(body["revision"]) is not int:
        raise ValueError("Invalid update action")
    if body["revision"] != state["revision"] or state["phase"] == "switching":
        raise Changed("Switch already started")
    offer = state["offer"]
    if "digest" in extra and (not offer or body["digest"] != offer["zip_sha256"]):
        raise Changed("Release changed")
    if action == "policy" and body["mode"] in POLICIES:
        state.update(mode=body["mode"], selected=True, approved=None, ticket=None,
                     issue=None, reason=None, requested=False, notice=None,
                     phase="idle" if body["mode"] == "manual" else "checking")
        state["offer"] = None
    elif action == "check" and state["phase"] not in {"preparing", "waiting", "checking"}:
        # Inspecting a skipped release is not consent to install it.
        state.update(phase="checking", approved=None, issue=None, requested=True, notice=None, reason=None)
    elif action == "install" and state["phase"] in {"available", "restored"}:
        state.update(phase="preparing", approved=offer, selected=True, notice=None,
                     issue=None, hold=None, reason=None)
    elif action == "cancel" and state["phase"] in {"waiting", "preparing"}:
        state.update(phase="available", approved=None, ticket=None, reason=None,
                     hold=body["digest"] if state["mode"] == "auto" else None)
    elif action in {"later", "skip"} and state["phase"] in {"available", "restored"}:
        state.update(phase="idle", hold=body["digest"] if action == "skip" else state["hold"],
                     approved=None, offer=None, notice=None, next_check=now + CHECK_SECONDS)
    elif action == "dismiss":
        state.update(notice=None)
    else:
        raise ValueError("Unsupported update action")


def view(state: dict, instance: str, version: str, online: bool) -> dict:
    values = {key: state[key] for key in ("mode", "selected", "revision", "phase", "issue",
                                         "last_checked", "notice", "offer", "reason")}
    return dict(values, enabled=True, version=version, instance=instance,
                online=online and state["instance"] == instance,
                ticket=state["ticket"] if state["phase"] == "waiting" else None,
                retry=bool(state["offer"] and state["failed"] == state["offer"]["zip_sha256"]))


class Tab(NamedTuple):
    updated: float
    busy: bool
    ticket: str | None
    pinned: bool
    sequence: int
    group: str | None

    def watcher(self, client):
        return self.group is not None, self.group or client


class LocalUpdates:
    """Keep tab activity transient. Never receive a document or draft."""
    def __init__(self, home: Path, owner: str, instance: str, version: str):
        self.home, self.owner, self.instance, self.version = home, owner, instance, version
        self.lock = threading.Lock()
        self.tabs = {}
        self.drafts = {}
        self.departed = {}
        self.overflow = {}
        self.stream_count = 0
        self.dedicated_count = 0
        self.group_count = 0
        self.drain = None
        self.stopping = False

    def accepting_requests(self):
        # A healthy HTTP server can still be an unconfirmed candidate.
        installation = manager.installation(self.home)
        record = manager.runtime_record(self.home) or {}
        current = installation["current"]
        return (not self.stopping and installation["installation_id"] == self.owner == record.get("installation_id")
                and record.get("instance_id") == self.instance and record.get("release_key") == current["key"]
                and record.get("version") == current["version"] == self.version
                and not manager.pending_activation(self.home, installation))

    def status(self):
        state = load(self.home, self.owner)
        # A confirmed replacement may serve research while its optional
        # monitor waits for the old lease. Never unlock a pending candidate.
        if state["phase"] == "switching" and state["instance"] != self.instance:
            if (self.accepting_requests()
                    and manager.installation(self.home)["current"]["key"] in (state["source"], state["target"])):
                # Read-only view: only the new monitor may commit the outcome.
                state = {**state, "phase": "idle", "offer": None, "notice": None}
        return view(state, self.instance, self.version, manager.lock_held(self.home / "run/app-monitor.lock"))

    @contextmanager
    def watch_draft(self, body, *, upgraded=False):
        """Tie a draft to a live loopback stream, independent of JS timers."""
        if (set(body) != {"action", "client", "instance"} or body["action"] not in ("watch-draft", "watch-editors")
                or upgraded and body["action"] != "watch-draft"
                or not re.fullmatch(r"[a-f0-9]{32}", body["client"])):
            raise ValueError("Invalid draft watch")
        shared = body["action"] == "watch-editors"
        dedicated = not shared and not upgraded
        key = shared, body["client"]
        watch = object()
        with self.lock:
            self.prune()
            if self.stopping or body["instance"] != self.instance or body["client"] in self.departed:
                raise Changed("App restarted")
            if upgraded and body["client"] not in self.overflow:
                raise Changed("No pending draft fallback")
            if dedicated and self.dedicated_count >= MAX_DRAFT_STREAMS:
                # Also recognize a pending pin from an older page. It is
                # protected by the cohort until the last HTTP watch ends.
                client = body["client"]
                if client in self.overflow or len(self.overflow) < MAX_UPDATE_CLIENTS:
                    self.overflow[client] = time.monotonic()
                    previous = self.tabs.get(client)
                    if previous and previous.sequence and previous.pinned:
                        self.tabs[client] = previous._replace(pinned=False)
                raise Changed("No draft stream available")
            if self.stream_count >= MAX_UPDATE_CLIENTS:
                raise Changed("No draft stream available")
            self.stream_count += 1
            self.dedicated_count += int(dedicated)
            self.group_count += int(shared)
            self.drafts[key] = watch
            self.drain = None
        try:
            yield
        finally:
            with self.lock:
                self.stream_count -= 1
                self.dedicated_count -= int(dedicated)
                self.group_count -= int(shared)
                now = time.monotonic()
                if dedicated and not self.dedicated_count:
                    for client in self.overflow:
                        self.overflow[client] = now
                        if client in self.tabs:
                            self.tabs[client] = self.tabs[client]._replace(updated=now)
                # A late disconnect must not release a newer edit.
                if self.drafts.get(key) is watch:
                    del self.drafts[key]
                    for client, tab in self.tabs.items():
                        if tab.watcher(client) == key or (shared and not self.group_count and tab.group):
                            self.tabs[client] = tab._replace(updated=now, pinned=tab.pinned and not tab.sequence)

    def receive(self, body):
        if not isinstance(body, dict):
            raise ValueError("Expected update command")
        with self.lock:
            if self.stopping or body.get("instance") != self.instance:
                raise Changed("App restarted")
            body = {key: value for key, value in body.items() if key != "instance"}
            if body.get("action") == "presence":
                # Pre-watch clients cannot distinguish an edit from a recent click.
                legacy = "pinned" not in body and "sequence" not in body
                pinned = body.get("busy") if legacy else body.pop("pinned", None)
                sequence = 0 if legacy else body.pop("sequence", None)
                group = body.pop("group", None)
                if (set(body) != {"action", "client", "busy", "ticket"}
                        or group is not None and (legacy or pinned or not body["busy"]
                            or not isinstance(group, str) or not re.fullmatch(r"[a-f0-9]{32}", group))
                        or type(pinned) is not bool or (pinned and not body["busy"])
                        or not legacy and (type(sequence) is not int or not 0 < sequence < 2**53)
                        or not re.fullmatch(r"[a-f0-9]{32}", body["client"])
                        or type(body["busy"]) is not bool
                        or body["ticket"] is not None and not re.fullmatch(r"[a-f0-9]{32}", body["ticket"])):
                    raise ValueError("Invalid presence")
                self.prune()
                if body["client"] in self.departed:
                    return self.status()
                if not legacy and body["client"] in self.overflow:
                    pinned = False
                if len(self.tabs) >= MAX_UPDATE_CLIENTS and body["client"] not in self.tabs:
                    raise ValueError("Too many clients")
                previous = self.tabs.get(body["client"])
                if not previous or previous.sequence == 0 or sequence > previous.sequence:
                    self.tabs[body["client"]] = Tab(time.monotonic(), body["busy"], body["ticket"], pinned, sequence, group)
                    if self.drain and (body["busy"] or body["ticket"] != self.drain[0]):
                        self.drain = None
                    if group and (True, group) not in self.drafts:
                        return {**self.status(), "watch_missing": True}
            elif (body.get("action") == "leave" and set(body) == {"action", "client"}
                  and re.fullmatch(r"[a-f0-9]{32}", body["client"])):
                self.tabs.pop(body["client"], None)
                self.overflow.pop(body["client"], None)
                # A bfcache return uses a fresh identity. A keepalive leave
                # may overtake a presence POST sent before pagehide.
                if len(self.departed) >= MAX_UPDATE_CLIENTS:
                    self.departed.pop(next(iter(self.departed)))
                self.departed[body["client"]] = time.monotonic()
            else:
                if not self.status()["online"]:
                    raise Changed("Update manager unavailable")
                with edit(self.home, self.owner, body["revision"]) as state:
                    if state["instance"] != self.instance:
                        raise Changed("Installation changed")
                    command(state, body, int(time.time()))
                self.drain = None
            return self.status()

    def prune(self):
        # Only transient activity expires. Live drafts do not need a timer tick.
        # After leader loss a suspended document may still name the old
        # connection. Preserve its reconnect grace across that handover.
        now = time.monotonic()
        self.departed = {k: t for k, t in self.departed.items() if now - t < TAB_GRACE_SECONDS}
        self.overflow = {k: t for k, t in self.overflow.items()
                         if self.dedicated_count or now - t < TAB_GRACE_SECONDS}
        self.tabs = {k: v for k, v in self.tabs.items()
                     if v.pinned or (v.busy and k in self.overflow)
                     or (v.group and self.group_count) or v.watcher(k) in self.drafts
                     or now - v.updated < TAB_GRACE_SECONDS}

    def busy(self, ticket):
        self.prune()
        return bool(self.drafts) or any(tab.busy or tab.ticket != ticket for tab in self.tabs.values())

    def request_drain(self, ticket, *, available):
        """Only a control-token probe can reserve the next background job boundary."""
        with self.lock:
            self.drain = (ticket, time.monotonic()) if available and not self.busy(ticket) else None

    def defer_background_claim(self):
        # Never persist a pause, revoke a running job or affect its heartbeat.
        with self.lock:
            if not self.drain:
                return False
            ticket, since = self.drain
            age = time.monotonic() - since
            try:
                if (age < VERIFY_SECONDS and (age < DRAIN_SECONDS or manager.lock_held(self.home / "run/update.lock"))
                        and manager.lock_held(self.home / "run/app-monitor.lock") and not self.busy(ticket)):
                    state = load(self.home, self.owner)
                    if (state["instance"] == self.instance and state["ticket"] == ticket
                            and state["phase"] == "waiting" and authorized(state)):
                        return True
            except (OSError, ValueError, manager.ManageError):
                pass  # A failed update check cannot take ownership of research.
            self.drain = None
            return False

    def begin(self, ticket: str) -> None:
        # Called inside the research barrier, after draining all other app writes.
        with self.lock:
            with edit(self.home, self.owner) as state:
                if (not ticket or self.busy(ticket) or state["ticket"] != ticket or state["phase"] != "waiting"
                        or not authorized(state) or state["instance"] != self.instance):
                    raise Changed("Update deferred")
                state.update(phase="switching", ticket=None, reason=None)
            self.stopping = True


def managed(config):
    if config.app_token or config.public_base_url or config.host not in {"127.0.0.1", "::1", "localhost"}:
        return None
    env = os.environ
    if not all(env.get(k) for k in ("DOCPIN_CONTROL_TOKEN", "DOCPIN_HOME", "DOCPIN_INSTANCE_ID",
                                    "DOCPIN_RELEASE_VERSION", "DOCPIN_INSTALL_ID")):
        return None
    home = manager.safe_path(Path(env["DOCPIN_HOME"]))
    if config.data_dir.resolve() != home / "data":
        return None
    return LocalUpdates(home, env["DOCPIN_INSTALL_ID"], env["DOCPIN_INSTANCE_ID"], env["DOCPIN_RELEASE_VERSION"])
