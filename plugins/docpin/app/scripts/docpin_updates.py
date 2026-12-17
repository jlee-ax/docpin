"""User-scoped DocPin updater. Lives for one managed app instance, never an OS service."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import http.client
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time

import docpin_channel as channel
import docpin_first_setup as first_setup
import docpin_manage as manager
import docpin_registry as registry
import docpin_release as distribution
import docpin_setup as setup
from docpin_update_state import CHECK_SECONDS, Changed, authorized, edit, load

# Existing consent covers these exact terms only. A different license requires
# the release-specific CLI path even when the displayed license title matches.
LICENSE_SHA256 = "5f3eab096dbdc5f50e11664bad3d8507774efa2005bb9a88612978f8b7c9d890"
ERRORS = (manager.ManageError, OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError, http.client.HTTPException)


class Unavailable(manager.ManageError):
    def __init__(self, issue):
        self.issue = issue
        super().__init__(issue)


def discover(root: Path, current: dict) -> dict | None:
    # Notification-only checks never clone, install, invoke Codex or touch its cache.
    head = registry.remote_head(root)
    tags = subprocess.run(["git", "ls-remote", "--tags", registry.GIT, "refs/tags/v*"],
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
                          cwd=root, capture_output=True, text=True, timeout=35, stdin=subprocess.DEVNULL)
    if tags.returncode:
        raise Unavailable("check")
    versions = set(re.findall(r"^" + head + r"\trefs/tags/v([0-9]+\.[0-9]+\.[0-9]+)(?:\^\{\})?$",
                              tags.stdout, re.MULTILINE))
    if len(versions) != 1:
        raise Unavailable("verification")
    version = versions.pop()
    asset = distribution.release_asset(version, head)
    if manager.version_tuple(version) < manager.version_tuple(current["version"]):
        raise Unavailable("verification")
    if version == current["version"]:
        return None
    return {"version": version, "commit": head, "zip_sha256": asset["digest"][7:]}


def reconcile(state, current, instance, profile):
    """Only a confirmed, matching app may finish the interrupted transaction."""
    if state["profile"] != profile and (state["selected"] or state["profile"] is not None):
        state.update(mode="manual", selected=False, approved=None, offer=None,
                     phase="error", issue="profile", notice=None, requested=False, source=current["key"])
    offer = state["offer"]
    if state["phase"] == "switching" and offer:
        if current["key"] == state["target"]:
            state.update(phase="updated", notice="updated", issue=None, failed=None, offer=None)
        else:
            state.update(phase="restored", notice="restored", issue=None, failed=offer["zip_sha256"])
        state.update(approved=None, next_check=int(time.time()) + CHECK_SECONDS)
    elif state["source"] != current["key"]:
        old = state["source"]
        state.update(approved=None, offer=None, phase="idle", notice=None, issue=None, next_check=0)
        if old and manager.version_tuple(old.split("-")[0]) > manager.version_tuple(current["version"]):
            # Respect an explicit rollback made outside this updater.
            state.update(mode="manual", selected=True, requested=False, notice="restored")
    elif state["phase"] == "waiting":
        state["phase"] = "preparing" if authorized(state) else "available"
    state.update(instance=instance, source=current["key"], profile=profile, reason=None, ticket=None)


class Monitor:
    def __init__(self, home, instance):
        self.home = home
        self.instance = instance
        self.root = registry.codex_root()
        self.installation = manager.installation(home)
        self.current = self.installation["current"]
        self.owner = self.installation["installation_id"]
        self.profile = hashlib.sha256(os.fsencode(self.root)).hexdigest()
        self.failure_count = 0

    def live(self):
        record = manager.runtime_record(self.home)
        return bool(record and record.get("instance_id") == self.instance
                    and record.get("installation_id") == self.owner
                    and record.get("release_key") == self.current["key"]
                    and record.get("control_token")
                    and manager.lock_held(self.home / "run/supervisor.lock"))

    def enrollment(self):
        try:
            entry = registry.configuration(self.root).get("marketplaces", {}).get("docpin")
            if (not isinstance(entry, dict) or entry.get("source_type") != "git"
                    or entry.get("ref") != registry.STABLE
                    or entry.get("source") not in (distribution.REPOSITORY, registry.GIT)):
                raise Unavailable("channel")
            if (self.home / "run/stable-channel.json").exists():
                channel.trusted_helper(self.home)
        except ERRORS as error:
            raise Unavailable("channel") from error

    def check(self, state):
        self.enrollment()
        if load(self.home, self.owner)["revision"] != state["revision"]:
            raise Changed("Update settings changed")
        offer = discover(self.root, self.current)
        if not self.live():
            raise Changed()
        now = int(time.time())
        with edit(self.home, self.owner, state["revision"]) as value:
            value.update(offer=offer, issue=None, reason=None, approved=None, last_checked=now, requested=False,
                         next_check=now + CHECK_SECONDS, phase="current" if not offer else "available")
            if offer and value["hold"] == offer["zip_sha256"] and not state["requested"]:
                value.update(offer=None, phase="idle")
            elif authorized(value):
                value["phase"] = "preparing"
        # Rediscovery of a repeatedly failing installation is not a recovery.
        if value["phase"] != "preparing" or offer != state["offer"]:
            self.failure_count = 0

    def authorized(self, offer, revision):
        state = load(self.home, self.owner)
        if (state["revision"] != revision or state["instance"] != self.instance or not self.live()
                or state["offer"] != offer or not authorized(state)
                or state["phase"] not in {"preparing", "waiting"}
                or manager.installation(self.home) != self.installation):
            raise Changed("Consent or app changed")

    def prepare(self, state):
        offer, revision = state["offer"], state["revision"]

        def check():
            self.authorized(offer, revision)

        def gate(release):
            check()
            if any(release[k] != v for k, v in offer.items()):
                raise Unavailable("verification")
            if release["license_sha256"] != LICENSE_SHA256:
                raise Unavailable("license")

        check()
        self.enrollment()
        if not sys.executable or not self.root.is_dir():
            raise Unavailable("channel")
        with manager.locked(self.home / "run/update.lock"):
            bundle, release = registry.inspect(self.root, self.current, refresh=True, authorize=gate)
        gate(release)
        target = manager.release_identity(release)
        if manager.version_tuple(target["version"]) <= manager.version_tuple(self.current["version"]):
            raise Unavailable("verification")
        with first_setup.activation_bundle(self.home / "run", bundle, release) as frozen:
            try:
                prepared = setup.prepare_install(self.home, frozen, None, check=check)
            except Changed:
                raise
            except ERRORS as error:
                raise Unavailable("prepare") from error
            pin = prepared["pi_version"]
            if (manager.release_identity(prepared["release"]) != target
                    or setup.selected_pi(self.home, release["pi_version"]) != pin):
                raise Unavailable("verification")
            check()
            ticket = secrets.token_hex(16)
            with edit(self.home, self.owner, revision) as value:
                value.update(phase="waiting", ticket=ticket, target=target["key"], reason="checking")
            self.wait_and_apply(offer, release, target, frozen, ticket, pin)

    def ready(self, handoff):
        try:
            manager.ensure_delivery_idle(self.home)
        except manager.ManageError:
            return "research"
        record = manager.runtime_record(self.home)
        if not record or not self.live():
            raise Changed()
        port = self.installation["ports"]["app"]
        response = manager.request_json(
            f"http://127.0.0.1:{port}/api/local-runtime/update-ready", payload=handoff,
            headers={"X-DocPin-Control": record["control_token"]}, timeout=8)
        if response.get("ready") is True:
            return None
        return "editing" if response.get("reason") == "editing" else "research"

    def wait_and_apply(self, offer, release, target, frozen, ticket, pin):
        handoff = {"instance_id": self.instance, "update_ticket": ticket}
        deadline = time.monotonic() + CHECK_SECONDS
        while self.live():
            state = load(self.home, self.owner)
            self.authorized(offer, state["revision"])
            if state["ticket"] != ticket:
                raise Changed()
            if time.monotonic() >= deadline:
                raise Unavailable("expired")
            reason = self.ready(handoff)
            if reason:
                if state["reason"] != reason:
                    with edit(self.home, self.owner, state["revision"]) as value:
                        value["reason"] = reason
                time.sleep(3)
                continue
            with manager.locked(self.home / "run/update.lock"):
                self.enrollment()
                registry.recheck(self.root, release)
                if (first_setup.verified_package(frozen)["package_sha256"] != release["package_sha256"]
                        or setup.selected_pi(self.home, release["pi_version"]) != pin):
                    raise Unavailable("verification")
                self.authorized(offer, state["revision"])
                # The server rechecks the ticket under its research barrier.
                # No fabricated CLI approval or forced stop is involved.
                approval = {"installation_id": self.owner, "from": self.current, "to": target}
                try:
                    result = manager.install(self.home, frozen, ports=self.installation["ports"],
                                             update=True, approval=approval, handoff={**handoff, "prepared_pi": pin})
                except manager.ManageError as error:
                    # Work can finish between the stop conflict and another
                    # probe. Recheck consent and ownership on the next pass.
                    if (isinstance(error, manager.ResponseUnavailable) or not self.live()
                            or (not isinstance(error, manager.WorkInProgress) and not self.ready(handoff))):
                        raise
                else:
                    manager.start_runtime(self.home, expected_key=result["release_key"], monitor_handoff=True)
                    return
            time.sleep(2)

    def step(self, state):
        if state["instance"] != self.instance:
            raise Changed()
        if state["phase"] == "checking":
            self.check(state)
        elif state["phase"] == "preparing":
            self.prepare(state)
        elif state["phase"] == "waiting":
            # A concurrent action can invalidate the revision inside the wait
            # loop. Never install from a stale ticket or strand a waiting state.
            with edit(self.home, self.owner, state["revision"]) as value:
                value.update(phase="preparing" if authorized(value) else "available", ticket=None, reason=None)
        elif state["phase"] != "switching" and state["mode"] != "manual":
            now = int(time.time())
            if now >= state["next_check"] or state["next_check"] > now + CHECK_SECONDS:
                with edit(self.home, self.owner, state["revision"]) as value:
                    value.update(phase="checking", issue=None, approved=None, requested=False, notice=None)

    def record_failure(self, attempt, issue):
        count = min(self.failure_count + 1, 7)
        retry_at = int(time.time()) + min(CHECK_SECONDS, 300 * 2 ** (count - 1))
        revision, pause = None, 2
        # A sharing violation can block both handoff and reporting. Retry
        # only this journal write, never staging or the stop request.
        while self.live():
            try:
                with edit(self.home, self.owner, revision) as state:
                    if state["instance"] != self.instance:
                        return
                    if not (state["revision"] == attempt["revision"] and state["phase"] in {"checking", "preparing"}
                            or state["phase"] == "waiting" and state["offer"] == attempt["offer"]):
                        return
                    revision = state["revision"]
                    state.update(phase="error", issue=issue, ticket=None, approved=None, reason=None,
                                 requested=False, next_check=retry_at)
                self.failure_count = count
                return
            except Changed:
                return  # A newer preference or a different handoff owns the journal.
            except OSError:
                time.sleep(pause)
                pause = min(30, pause * 2)

    def run(self):
        if not self.live() or manager.pending_activation(self.home, self.installation):
            return
        while self.live():
            try:
                manager.owned_health(self.installation, manager.runtime_record(self.home))
                break
            except (OSError, http.client.HTTPException):
                time.sleep(1)
        if not self.live():
            return
        with edit(self.home, self.owner) as state:
            reconcile(state, self.current, self.instance, self.profile)
        while self.live():
            attempt = load(self.home, self.owner)
            try:
                self.step(attempt)
            except Changed:
                pass
            except ERRORS as error:
                # Errors never authorize a second install. A later check can
                # rediscover the same verified candidate after a transient outage.
                issue = error.issue if isinstance(error, Unavailable) else "check"
                self.record_failure(attempt, issue)
            if self.live():
                time.sleep(2)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--instance", required=True)
    args = parser.parse_args()
    home = manager.safe_path(args.home)
    monitor = Monitor(home, args.instance)
    # A plugin and an older pinned controller can both request attachment.
    # Wait only for the outgoing instance, not another copy of this monitor.
    lock = home / "run/app-monitor.lock"
    with contextlib.ExitStack() as stack:
        while monitor.live():
            try:
                stack.enter_context(manager.locked(lock))
            except manager.ManageError as error:
                if not isinstance(error.__cause__, BlockingIOError):
                    raise
                # The old instance may still be draining a download.
                # Wait for it only while this launch is still the owner.
                if load(home, monitor.owner)["instance"] == args.instance:
                    return
                time.sleep(.5)
            else:
                monitor.run()
                return


if __name__ == "__main__":
    main()
