"""Local update policy, ownership and recovery. No network or personal profile."""
from pathlib import Path
from contextlib import nullcontext
import sys
import tempfile
import unittest
from unittest.mock import patch

from verify_release import PLUGIN

sys.path.insert(0, str(PLUGIN / "app/scripts"))
import docpin_manage as manager
import docpin_updates as updater
import docpin_update_state as prefs


OWNER, INSTANCE, TAB, TICKET = (k * 32 for k in "abcd")
PROFILE = "e" * 64
OLD = manager.release_identity(dict(version="1.0.1", payload_sha256="a" * 64, data_schema=1))
NEW = manager.release_identity(dict(version="1.0.2", payload_sha256="b" * 64, data_schema=1))
OFFER = dict(version="1.0.2", commit="e" * 40, zip_sha256="f" * 64)


class Settings(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        (self.home / "run").mkdir()
        self.app = prefs.LocalUpdates(self.home, OWNER, INSTANCE, OLD["version"])
        with prefs.edit(self.home, OWNER) as state:
            updater.reconcile(state, OLD, INSTANCE, PROFILE)
        # A locally held lease is the same file-lock contract as the host.
        self.enterContext(manager.locked(self.home / "run/app-monitor.lock"))
        self.host = updater.Monitor.__new__(updater.Monitor)
        self.host.home, self.host.owner, self.host.instance = self.home, OWNER, INSTANCE
        self.host.current, self.host.root = OLD, self.home

    def saved(self):
        return prefs.load(self.home, OWNER)

    def send(self, action, **params):
        return self.app.receive({"instance": self.app.instance, "action": action, "revision": self.saved()["revision"], **params})

    def offer(self):
        with patch.object(self.host, "enrollment"), patch.object(self.host, "live", return_value=True), \
                patch.object(updater, "discover", return_value=OFFER):
            self.host.step(self.saved())

    def waiting(self):
        self.send("policy", mode="auto")
        self.offer()
        with prefs.edit(self.home, OWNER) as value:
            self.assertEqual(value["phase"], "preparing")
            value.update(phase="waiting", ticket=TICKET, target=NEW["key"])

    def presence(self, busy=False, ticket=TICKET, client=TAB):
        self.app.receive(dict(instance=INSTANCE, action="presence", client=client, busy=busy, ticket=ticket))

    def test_initial_manual_is_silent_even_after_restart(self):
        self.assertFalse(self.saved()["selected"])
        with patch.object(updater, "discover", side_effect=AssertionError("no network")):
            self.host.step(self.saved())
            self.assertEqual(self.saved()["phase"], "idle")
            self.send("policy", mode="manual")
            self.host.step(self.saved())
        self.assertTrue(self.saved()["selected"])
        self.assertNotIn("profile", self.app.status())
        self.assertNotIn("owner", self.app.status())

    def test_notify_check_does_not_install_and_approval_is_exact(self):
        self.send("policy", mode="notify")
        self.offer()
        self.assertFalse(prefs.authorized(self.saved()))
        self.assertEqual(self.saved()["phase"], "available")
        with self.assertRaises(prefs.Changed):
            self.send("install", digest="0" * 64)
        self.send("install", digest=OFFER["zip_sha256"])
        self.assertTrue(prefs.authorized(self.saved()))
        self.assertFalse(prefs.authorized({**self.saved(), "offer": {**OFFER, "commit": "1" * 40}}))
        self.send("cancel", digest=OFFER["zip_sha256"])
        self.assertFalse(prefs.authorized(self.saved()))

    def test_cancel_then_manual_excludes_overlapping_status_reads(self):
        self.send("policy", mode="notify")
        self.offer()
        self.send("install", digest=OFFER["zip_sha256"])
        with prefs.edit(self.home, OWNER) as state:
            state.update(phase="waiting", ticket=TICKET, target=NEW["key"], reason="editing")
        canceled = self.send("cancel", digest=OFFER["zip_sha256"])
        self.assertEqual(canceled["phase"], "available")
        journal = self.home / "run/app-updates.json"
        guard = self.home / "run/app-preferences.lock"
        read = manager.read_json

        def check_reader(path, **kwargs):
            if path == journal:
                self.assertTrue(manager.lock_held(guard), "An open reader can deny replacement on Windows")
            return read(path, **kwargs)

        with patch.object(manager, "read_json", side_effect=check_reader):
            self.assertEqual(updater.load(self.home, OWNER)["mode"], "notify")
            saved = self.app.receive(dict(instance=INSTANCE, action="policy",
                                          revision=canceled["revision"], mode="manual"))
        self.assertEqual((saved["mode"], saved["revision"]), ("manual", canceled["revision"] + 1))
        self.assertEqual(prefs.LocalUpdates(self.home, OWNER, INSTANCE, OLD["version"]).status(), saved)
        with self.assertRaises(prefs.Changed):
            self.app.receive(dict(instance=INSTANCE, action="policy", revision=canceled["revision"], mode="auto"))
        self.assertEqual(self.saved()["mode"], "manual")

    def test_skip_is_not_reversed_by_check_or_mode_change(self):
        self.send("policy", mode="notify")
        self.offer()
        self.send("skip", digest=OFFER["zip_sha256"])
        self.send("policy", mode="auto")
        self.offer()
        self.assertIsNone(self.saved()["offer"])
        self.send("check")
        self.offer()
        self.assertEqual(self.saved()["phase"], "available")
        self.assertFalse(prefs.authorized(self.saved()))
        self.send("install", digest=OFFER["zip_sha256"])
        self.assertTrue(prefs.authorized(self.saved()))

    def test_concurrent_revoke_cannot_be_overwritten_by_a_slow_check(self):
        self.send("policy", mode="auto")
        stale = self.saved()
        self.send("policy", mode="manual")
        with patch.object(self.host, "enrollment"), patch.object(self.host, "live", return_value=True), \
                patch.object(updater, "discover", return_value=OFFER) as discover, self.assertRaises(prefs.Changed):
            self.host.step(stale)
        discover.assert_not_called()
        self.assertEqual(self.saved()["mode"], "manual")
        self.assertIsNone(self.saved()["offer"])
        with self.assertRaises(prefs.Changed):
            self.send("policy", mode="auto", revision=stale["revision"])

    def test_rediscovering_a_failed_candidate_preserves_backoff(self):
        self.send("policy", mode="auto")
        self.offer()
        self.host.failure_count = 2
        with prefs.edit(self.home, OWNER) as state:
            state.update(phase="checking", issue=None)
        self.offer()
        self.assertEqual(self.host.failure_count, 2)
        with prefs.edit(self.home, OWNER) as state:
            state.update(phase="checking", offer=None)
        self.offer()
        self.assertEqual(self.host.failure_count, 0)

    def test_no_url_or_untrusted_remote_command(self):
        initial = self.saved()
        for fields in (dict(action="check", url="untrusted"), dict(action="start"),
                       dict(action="policy", mode="silent"), dict(action="policy", mode="auto", approved=True)):
            with self.assertRaises(ValueError):
                self.send(**fields)
        with self.assertRaises(prefs.Changed):
            self.send("policy", mode="auto", instance="e" * 32)
        self.assertEqual(initial, self.saved())

    def test_periodic_check_waits_for_deadline_and_coalesces_wake(self):
        self.send("policy", mode="notify")
        self.offer()
        due = self.saved()["next_check"]
        self.assertEqual(due - self.saved()["last_checked"], 6 * 3600)
        with patch.object(updater.time, "time", return_value=due - 1):
            self.host.step(self.saved())
        self.assertEqual(self.saved()["phase"], "available")
        with patch.object(updater.time, "time", return_value=due + 2 * 86400):
            self.host.step(self.saved())
            self.assertEqual(self.saved()["phase"], "checking")
            self.offer()
            self.host.step(self.saved())
        self.assertEqual(self.saved()["phase"], "available")

    def test_every_tab_must_be_idle_and_confirm_current_ticket(self):
        self.waiting()
        self.presence(client="1" * 32)
        for busy, ticket in ((True, TICKET), (False, None), (False, "2" * 32)):
            self.presence(busy, ticket)
            with self.assertRaises(prefs.Changed):
                self.app.begin(TICKET)
        self.presence()
        self.app.begin(TICKET)
        self.assertEqual(self.saved()["phase"], "switching")
        with self.assertRaises(prefs.Changed):
            self.send("policy", mode="manual")

    def test_stale_tab_drafts_are_not_expired(self):
        self.waiting()
        with patch.object(prefs.time, "monotonic", return_value=1):
            self.presence(True)
        with patch.object(prefs.time, "monotonic", return_value=86400):
            self.assertTrue(self.app.busy(TICKET))
        self.app.receive(dict(instance=INSTANCE, action="leave", client=TAB))
        self.assertFalse(self.app.busy(TICKET))

    def activity(self, sequence, pinned=False, busy=True, client=TAB, ticket=TICKET):
        self.app.receive(dict(instance=INSTANCE, action="presence", client=client,
                              ticket=ticket, busy=busy, pinned=pinned, sequence=sequence))

    def draft(self, client=TAB, **extra):
        return self.app.watch_draft(dict(instance=INSTANCE, action="watch-draft", client=client, **extra))

    def test_crash_expires_transient_but_not_live_or_unconfirmed_edits(self):
        self.waiting()
        with patch.object(prefs.time, "monotonic", return_value=1) as clock:
            self.activity(1)
            clock.return_value = 100
            self.assertTrue(self.app.busy(TICKET))
            clock.return_value += 1
            self.assertFalse(self.app.busy(TICKET))
            self.activity(2)
            with self.draft():
                clock.return_value = 86400
                with self.assertRaises(prefs.Changed):
                    self.app.begin(TICKET)
            # Even after a lost socket, a live editor gets a fresh reconnect window.
            self.assertTrue(self.app.busy(TICKET))
            clock.return_value += 100
            self.assertFalse(self.app.busy(TICKET))
            self.activity(3, pinned=True)
            clock.return_value += 86400
            self.assertTrue(self.app.busy(TICKET))
            self.activity(4, busy=False)
            self.activity(3, pinned=True)
            self.app.begin(TICKET)

    def test_watch_ownership_limit_and_ticket(self):
        self.waiting()
        older = self.draft()
        newer = self.draft()
        older.__enter__()
        try:
            with newer:
                with self.assertRaises(prefs.Changed), self.draft("e"*32):
                    self.fail("too many open streams")
                older.__exit__(None, None, None)
                self.assertTrue(self.app.busy(TICKET))
                self.activity(1, busy=False, ticket=None)
        finally:
            if self.app.stream_count:
                older.__exit__(None, None, None)
        self.assertTrue(self.app.busy(TICKET))
        self.activity(2, busy=False)
        self.activity(1, busy=False, ticket=None)
        self.app.begin(TICKET)

    def test_overflow_stream_protects_a_frozen_editor_but_not_a_crashed_browser(self):
        self.waiting()
        other, third = "e" * 32, "f" * 32
        with patch.object(prefs.time, "monotonic", return_value=1) as clock:
            with self.draft(), self.draft(other):
                with self.assertRaises(prefs.Changed), self.draft(third):
                    self.fail("HTTP watch capacity is still bounded")
                self.activity(1, pinned=True, client=third)
                stream = self.app.watch_draft(dict(instance=INSTANCE, action="watch-draft", client=third),
                                              upgraded=True)
                stream.__enter__()
            try:
                clock.return_value += 86400
                self.assertTrue(self.app.busy(TICKET))
            finally:
                stream.__exit__(None, None, None)
            self.assertTrue(self.app.busy(TICKET))
            clock.return_value += prefs.TAB_GRACE_SECONDS
            self.assertFalse(self.app.busy(TICKET))
            self.app.begin(TICKET)

    def test_saturation_then_crash_before_fallback_handshake(self):
        self.waiting()
        third = "f" * 32
        with patch.object(prefs.time, "monotonic", return_value=1) as clock:
            with self.draft(), self.draft("e" * 32):
                with self.assertRaises(prefs.Changed), self.draft(third):
                    self.fail("third dedicated HTTP stream")
                self.activity(1, pinned=True, client=third)
                clock.return_value += 86400
                self.assertTrue(self.app.busy(TICKET))
            self.assertTrue(self.app.busy(TICKET))
            clock.return_value += prefs.TAB_GRACE_SECONDS
            self.assertFalse(self.app.busy(TICKET))

    def test_early_pin_is_released_after_saturation_and_crash(self):
        self.waiting()
        with patch.object(prefs.time, "monotonic", return_value=10) as clock:
            with self.draft("e" * 32), self.draft("f" * 32):
                self.activity(1, pinned=True)
                with self.assertRaises(prefs.Changed), self.draft():
                    self.fail("third dedicated HTTP stream")
                clock.return_value += 86400
                self.assertTrue(self.app.busy(TICKET))
            self.assertTrue(self.app.busy(TICKET))
            clock.return_value += prefs.TAB_GRACE_SECONDS
            self.assertFalse(self.app.busy(TICKET))

    def test_delayed_draft_or_leave_cannot_revive_closed_tab(self):
        self.waiting()
        self.activity(2)
        self.app.receive(dict(instance=INSTANCE, action="leave", client=TAB))
        self.activity(3, pinned=True)
        self.assertFalse(self.app.busy(TICKET))
        self.activity(4, client="e"*32)
        self.app.receive(dict(instance=INSTANCE, action="leave", client=TAB))
        self.assertTrue(self.app.busy(TICKET))
        with self.assertRaises(prefs.Changed), self.draft():
            self.fail("watch on stopped app")

    def test_shared_watch_holds_all_live_drafts_without_using_the_fallback_slots(self):
        self.waiting()
        group = dict(instance=INSTANCE, action="watch-editors", client="1" * 32)
        with patch.object(prefs.time, "monotonic", return_value=1) as clock:
            with self.app.watch_draft(group):
                for i in range(8):
                    self.app.receive(dict(instance=INSTANCE, client=f"{i:032x}", action="presence",
                                          sequence=1, group=group["client"], pinned=False, busy=True, ticket=TICKET))
                with self.draft(), self.draft(group["client"]):
                    self.assertEqual(len(self.app.drafts), 3)
                clock.return_value += 3600
                with self.assertRaises(prefs.Changed):
                    self.app.begin(TICKET)
                self.assertEqual(len(self.app.tabs), 8)
            self.assertTrue(self.app.busy(TICKET))
            clock.return_value += prefs.TAB_GRACE_SECONDS
            self.app.begin(TICKET)

    def test_worker_handoff_preserves_reconnect_window_for_suspended_tab(self):
        self.waiting()
        watch = dict(instance=INSTANCE, action="watch-editors")
        with patch.object(prefs.time, "monotonic", return_value=1) as clock:
            with self.app.watch_draft({**watch, "client": "1"*32}):
                self.app.receive(dict(instance=INSTANCE, client=TAB, action="presence", group="1"*32,
                                      sequence=1, pinned=False, busy=True, ticket=TICKET))
            with self.app.watch_draft({**watch, "client": "2"*32}):
                clock.return_value += 3600
                self.assertTrue(self.app.busy(TICKET))
            with self.assertRaises(prefs.Changed):
                self.app.begin(TICKET)
            clock.return_value += prefs.TAB_GRACE_SECONDS
            self.app.begin(TICKET)

    def test_frozen_editor_survives_group_crash_then_returns_to_finite_grace(self):
        self.waiting()
        group = dict(instance=INSTANCE, action="watch-editors", client="1"*32)
        direct = dict(instance=INSTANCE, action="watch-draft", client=TAB)
        with patch.object(prefs.time, "monotonic", return_value=1) as clock:
            with self.app.watch_draft(direct, upgraded=True):
                with self.app.watch_draft(group):
                    self.app.receive(dict(instance=INSTANCE, client=TAB, action="presence", group=group["client"],
                                          sequence=1, pinned=False, busy=True, ticket=TICKET))
                clock.return_value += 3600
                with self.assertRaises(prefs.Changed):
                    self.app.begin(TICKET)
                self.assertIn(TAB, self.app.tabs)
            self.assertTrue(self.app.busy(TICKET))
            clock.return_value += prefs.TAB_GRACE_SECONDS
            self.app.begin(TICKET)

    def test_drain_only_with_matching_approval_and_live_monitor(self):
        self.waiting()
        self.assertFalse(self.app.defer_background_claim())
        self.app.request_drain("0"*32, available=True)
        self.assertFalse(self.app.defer_background_claim())
        self.app.request_drain(TICKET, available=True)
        self.assertTrue(self.app.defer_background_claim())
        self.activity(1)
        self.assertFalse(self.app.defer_background_claim())
        self.activity(2, busy=False)
        self.app.request_drain(TICKET, available=True)
        self.assertTrue(self.app.defer_background_claim())
        with patch.object(manager, "lock_held", return_value=False):
            self.assertFalse(self.app.defer_background_claim())
        self.app.request_drain(TICKET, available=True)
        self.send("cancel", digest=OFFER["zip_sha256"])
        self.assertFalse(self.app.defer_background_claim())
        self.app.request_drain(TICKET, available=True)
        self.assertFalse(self.app.defer_background_claim())

    def test_disappearing_probe_cannot_leave_research_paused(self):
        self.waiting()
        with patch.object(prefs.time, "monotonic", return_value=12) as clock:
            self.app.request_drain(TICKET, available=True)
            clock.return_value += prefs.DRAIN_SECONDS
            self.assertFalse(self.app.defer_background_claim())
            with manager.locked(self.home / "run/update.lock"):
                self.app.request_drain(TICKET, available=True)
                clock.return_value += prefs.DRAIN_SECONDS
                self.assertTrue(self.app.defer_background_claim())
                clock.return_value += prefs.VERIFY_SECONDS
                self.assertFalse(self.app.defer_background_claim())

    def test_new_presence_is_bounded_and_cannot_carry_text(self):
        for params in (dict(sequence=True), dict(sequence=0), dict(sequence=2**53),
                       dict(sequence=1, pinned="no"), dict(sequence=1, pinned=True, busy=False)):
            with self.assertRaises(ValueError):
                self.activity(**params)
        with self.assertRaises(ValueError), self.draft(text="not accepted"):
            self.fail("draft contents accepted")
        for extra in (dict(group="draft text"), dict(group="a"*32, busy=False), dict(group="a"*32, pinned=True)):
            with self.assertRaises(ValueError):
                self.app.receive({**dict(instance=INSTANCE, action="presence", client=TAB, ticket=TICKET,
                                         busy=True, sequence=1, pinned=False), **extra})
        self.assertFalse(self.app.tabs)
        self.assertFalse(self.app.drafts)

    def test_user_can_revoke_after_preparation(self):
        self.waiting()
        self.send("policy", mode="manual")
        with self.assertRaises(prefs.Changed):
            self.app.begin(TICKET)
        self.assertFalse(prefs.authorized(self.saved()))
        self.assertFalse(self.app.stopping)

    def test_pi_changed_after_successful_preparation_never_installs(self):
        self.send("policy", mode="auto")
        self.offer()
        host = self.host
        host.installation = {"ports": {}}
        release = dict(**OFFER, data_schema=1, pi_version="0.87.1", payload_sha256="b" * 64,
                       package_sha256="2" * 64, license_sha256=updater.LICENSE_SHA256)
        runtime = self.home / "data/.pi-agent-runtime.json"
        runtime.parent.mkdir()
        manager.write_json(runtime, {"version": "0.87.1"})

        def prepared(*args, **kwargs):
            pin = updater.setup.selected_pi(self.home, release["pi_version"])
            manager.write_json(runtime, {"version": "0.87.2"})
            return {"release": release, "pi_version": pin}

        with (patch.object(host, "live", return_value=True),
              patch.object(host, "ready", return_value=None),
              patch.object(host, "enrollment"),
              patch.object(manager, "installation", return_value=host.installation),
              patch.object(updater.registry, "inspect", return_value=(self.home, release)),
              patch.object(updater.registry, "recheck"),
              patch.object(updater.first_setup, "activation_bundle", return_value=nullcontext(self.home)),
              patch.object(updater.first_setup, "verified_package", return_value=release),
              patch.object(updater.setup, "prepare_install", side_effect=prepared),
              patch.object(manager, "install", return_value={"release_key": NEW["key"]}) as install,
              patch.object(manager, "start_runtime") as start):
            with self.assertRaises(updater.Unavailable):
                host.prepare(self.saved())
            install.assert_not_called()
            start.assert_not_called()
            self.assertEqual(manager.read_json(runtime)["version"], "0.87.2")

    def test_stop_conflict_never_reuses_revoked_consent(self):
        self.waiting()
        host = self.host
        host.installation = {"ports": {}}
        package = {"package_sha256": "2" * 64}
        with (patch.object(host, "live", return_value=True),
              patch.object(host, "ready", return_value=None),
              patch.object(host, "enrollment"),
              patch.object(manager, "installation", return_value=host.installation),
              patch.object(updater.registry, "recheck"),
              patch.object(updater.first_setup, "verified_package", return_value=package),
              patch.object(updater.setup, "selected_pi", return_value="pin"),
              patch.object(manager, "install", side_effect=manager.WorkInProgress("active write")) as install,
              patch.object(manager, "start_runtime") as start,
              patch.object(updater.time, "sleep", side_effect=lambda _: self.send("policy", mode="manual")),
              self.assertRaises(prefs.Changed)):
            host.wait_and_apply(OFFER, {**package, "pi_version": "pin"}, NEW, self.home, TICKET, "pin")
        install.assert_called_once()
        self.assertEqual(install.call_args.kwargs["handoff"]["prepared_pi"], "pin")
        start.assert_not_called()
        self.assertEqual(self.saved()["mode"], "manual")
        self.assertFalse(prefs.authorized(self.saved()))

    def test_failed_stop_does_not_renew_the_research_reservation(self):
        self.waiting()
        host = self.host
        host.installation = {"ports": {}}
        package = {"package_sha256": "2" * 64, "pi_version": "pin"}
        with (patch.object(host, "live", return_value=True),
              patch.object(host, "ready", return_value=None) as probe,
              patch.object(host, "enrollment"),
              patch.object(manager, "installation", return_value=host.installation),
              patch.object(updater.registry, "recheck"),
              patch.object(updater.first_setup, "verified_package", return_value=package),
              patch.object(updater.setup, "selected_pi", return_value="pin"),
              patch.object(manager, "install", side_effect=manager.ResponseUnavailable("HTTP 503")) as install,
              patch.object(manager, "start_runtime") as start,
              patch.object(updater.time, "sleep", side_effect=AssertionError("unexpected immediate retry")),
              self.assertRaises(manager.ResponseUnavailable)):
            host.wait_and_apply(OFFER, package, NEW, self.home, TICKET, "pin")
        probe.assert_called_once()
        install.assert_called_once()
        start.assert_not_called()

    def test_failed_transition_backs_off_without_restarting(self):
        self.send("policy", mode="auto")
        self.offer()
        host = self.host
        host.profile, host.installation, host.failure_count = PROFILE, {"ports": {}}, 0

        def failed_transition(state):
            with prefs.edit(self.home, OWNER, state["revision"]) as value:
                value.update(phase="waiting", ticket=TICKET, target=NEW["key"])
            raise manager.ResponseUnavailable("stop returned HTTP 503")

        with (patch.object(host, "live", return_value=True),
              patch.object(manager, "pending_activation", return_value=False),
              patch.object(manager, "runtime_record", return_value={}),
              patch.object(manager, "owned_health"),
              patch.object(host, "prepare", side_effect=failed_transition) as prepare,
              patch.object(updater.time, "time", return_value=1000),
              patch.object(updater.time, "sleep", side_effect=[None, StopIteration]),
              patch.object(manager, "start_runtime") as start,
              self.assertRaises(StopIteration)):
            host.run()
        prepare.assert_called_once()
        start.assert_not_called()
        state = self.saved()
        self.assertEqual((state["phase"], state["ticket"], state["next_check"]), ("error", None, 1300))
        installed = dict(installation_id=OWNER, current=OLD, activation_pending=False)
        record = dict(installation_id=OWNER, instance_id=INSTANCE, release_key=OLD["key"], version=OLD["version"])
        with patch.object(manager, "installation", return_value=installed), \
                patch.object(manager, "runtime_record", return_value=record):
            self.assertTrue(self.app.accepting_requests())

    def test_write_failure_preserves_previous_instance(self):
        self.waiting()
        with patch.object(manager, "write_json", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.app.begin(TICKET)
        self.assertFalse(self.app.stopping)
        self.assertEqual(self.saved()["phase"], "waiting")

    def test_failure_reporting_survives_two_denied_writes(self):
        self.check_journal_recovery(cancel=False)

    def test_delayed_failure_record_cannot_override_manual_mode(self):
        self.check_journal_recovery(cancel=True)

    def check_journal_recovery(self, cancel):
        self.send("policy", mode="auto")
        self.offer()
        host = self.host
        host.profile, host.installation, host.failure_count = PROFILE, {"ports": {}}, 0
        write, failures, pauses = manager.write_json, [], []

        def blocked(path, data):
            if data["phase"] in {"switching", "error"} and len(failures) < 2:
                failures.append(data["phase"])
                raise PermissionError("temporary write conflict")
            write(path, data)

        def attempt(state):
            with prefs.edit(self.home, OWNER, state["revision"]) as value:
                value.update(phase="waiting", ticket=TICKET, target=NEW["key"])
            self.app.begin(TICKET)

        def clock(seconds):
            if self.saved()["phase"] != "waiting":
                raise StopIteration
            self.assertFalse(pauses)
            self.assertTrue(self.app.status()["online"])
            pauses.append(seconds)
            if cancel:
                self.send("policy", mode="manual")

        with (patch.object(host, "live", return_value=True),
              patch.object(manager, "pending_activation", return_value=False),
              patch.object(manager, "runtime_record", return_value={}),
              patch.object(manager, "owned_health"), patch.object(manager, "write_json", blocked),
              patch.object(host, "prepare", side_effect=attempt) as prepare,
              patch.object(updater.time, "time", return_value=1000),
              patch.object(updater.time, "sleep", side_effect=clock),
              self.assertRaises(StopIteration)):
            host.run()
        prepare.assert_called_once()
        self.assertEqual(failures, ["switching", "error"])
        self.assertEqual(len(pauses), 1)
        self.assertGreater(pauses[0], 0)
        self.assertFalse(self.app.stopping)
        state = self.saved()
        self.assertIsNone(state["ticket"])
        if cancel:
            self.assertEqual((state["mode"], state["phase"]), ("manual", "idle"))
        else:
            self.assertEqual((state["phase"], state["next_check"]), ("error", 1300))
            self.assertEqual(host.failure_count, 1)

    def test_restored_digest_is_quarantined_but_new_release_is_not(self):
        self.waiting()
        self.app.begin(TICKET)
        self.host.instance = "2" * 32
        with prefs.edit(self.home, OWNER) as value:
            updater.reconcile(value, OLD, self.host.instance, PROFILE)
        self.assertEqual(self.saved()["phase"], "restored")
        self.assertFalse(prefs.authorized(self.saved()))
        with self.assertRaises(prefs.Changed):
            self.send("check")
        self.app = prefs.LocalUpdates(self.home, OWNER, self.host.instance, OLD["version"])
        self.send("check")
        self.offer()
        self.assertTrue(self.app.status()["retry"])
        self.assertFalse(prefs.authorized(self.saved()))
        self.assertTrue(prefs.authorized({**self.saved(), "offer": {**OFFER, "version": "1.0.3", "zip_sha256": "1" * 64}}))

    def test_confirmed_return_does_not_freeze_reader_while_monitor_waits(self):
        self.waiting()
        self.app.begin(TICKET)
        new_instance = "2" * 32
        reopened = prefs.LocalUpdates(self.home, OWNER, new_instance, OLD["version"])
        original = self.saved()
        record = dict(installation_id=OWNER, instance_id=new_instance, release_key=OLD["key"], version=OLD["version"])
        installation = dict(installation_id=OWNER, current=OLD, activation_pending=True)
        with patch.object(manager, "installation", return_value=installation), \
                patch.object(manager, "runtime_record", return_value=record):
            self.assertEqual(reopened.status()["phase"], "switching")
            installation["activation_pending"] = False
            self.assertEqual(reopened.status()["phase"], "idle")
            self.assertFalse(reopened.status()["online"])
            record["release_key"] = NEW["key"]
            self.assertEqual(reopened.status()["phase"], "switching")
        self.assertEqual(self.saved(), original)

    def test_monitor_spawn_retries_a_failed_launch_but_not_a_success(self):
        with patch.object(manager, "_attach_updates", side_effect=[OSError("transient"), None]) as start:
            manager.start_updates(self.home)
            self.assertEqual(start.call_count, 2)
        with patch.object(manager, "_attach_updates") as start:
            manager.start_updates(self.home)
            start.assert_called_once_with(self.home)

    def test_pending_confirmation_and_manual_rollback(self):
        self.waiting()
        self.app.begin(TICKET)
        with prefs.edit(self.home, OWNER) as value:
            updater.reconcile(value, NEW, "2" * 32, PROFILE)
        self.assertEqual(self.saved()["phase"], "updated")
        self.assertEqual(self.saved()["mode"], "auto")
        with prefs.edit(self.home, OWNER) as value:
            updater.reconcile(value, OLD, "3" * 32, PROFILE)
        self.assertEqual(self.saved()["mode"], "manual")

    def test_profile_or_owner_change_cannot_transfer_consent(self):
        self.waiting()
        with self.assertRaises(manager.ManageError):
            prefs.load(self.home, TAB)
        with prefs.edit(self.home, OWNER) as value:
            updater.reconcile(value, OLD, INSTANCE, "3" * 64)
        self.assertEqual(self.saved()["mode"], "manual")
        self.assertFalse(self.saved()["selected"])
        self.assertFalse(prefs.authorized(self.saved()))

    def test_delivery_outbox_and_active_work_block_restart(self):
        root = self.home / "data/requests"
        for name in ("chat_transition.json", "terminal_result_outbox.json", "latest_request.json"):
            manager.write_json(root / name, {"status": "claimed"})
            with self.assertRaises(manager.ManageError):
                manager.ensure_delivery_idle(self.home)
            (root / name).unlink()
        manager.write_json(root / "latest_request.json", {"status": "processed"})
        manager.ensure_delivery_idle(self.home)


if __name__ == "__main__":
    unittest.main()
