"""Fail-closed release selection and restart invariants. No network, OS installs or Docker."""
from __future__ import annotations

import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from verify_release import PLUGIN, VERSION, tree, write_archive

sys.path.insert(0, str(PLUGIN / "app/scripts"))
import docpin_channel as ch
import docpin_manage as m
import docpin_registry as reg
import docpin_release as rel

OID = "b" * 40


class Distribution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        buf = BytesIO()
        write_archive(buf, tree(PLUGIN))
        cls.digest = hashlib.sha256(buf.getbuffer()).hexdigest()
        cls.length = buf.tell()
        cls.active = m.release_identity(m.verify_bundle(PLUGIN))

    def setUp(self):
        name = f"docpin-{VERSION}.zip"
        self.release = {"tag_name": "v" + VERSION, "immutable": True, "draft": False, "prerelease": False,
                        "published_at": "2026-12-14T00:00:00Z", "html_url": f"{rel.REPOSITORY}/releases/tag/v{VERSION}",
                        "assets": [{"name": name, "state": "uploaded", "size": self.length,
                                    "digest": "sha256:" + self.digest,
                                    "browser_download_url": f"{rel.REPOSITORY}/releases/download/v{VERSION}/{name}"}]}
        self.tag = {"ref": "refs/tags/v" + VERSION, "object": {"sha": OID, "type": "commit"}}
        self.remote = self.enterContext(patch.object(rel, "metadata", side_effect=lambda p:
            self.release if p.startswith("/releases/") else self.tag))

    def test_rebuilds_exact_zip_from_all_plugin_files(self):
        result = rel.verify_distribution(PLUGIN, self.active, OID)
        self.assertEqual(result["zip_sha256"], self.digest)
        self.assertEqual(result["license_title"], (PLUGIN / "LICENSE").read_text().splitlines()[0])

    def test_immutable_single_asset_and_exact_tag(self):
        for change in (dict(draft=True), dict(prerelease=True), dict(immutable=False), dict(published_at=None),
                       dict(tag_name="v0.0.0"), dict(html_url="https://example.invalid/"),
                       dict(assets=[]), dict(assets=self.release["assets"] * 2)):
            with self.subTest(change=change), self.assertRaises(m.ManageError):
                rel.asset_for({**self.release, **change}, VERSION)
        for change in (dict(name="other.zip"), dict(size=0), dict(state="new"), dict(digest=""),
                       dict(browser_download_url="https://example.invalid/a.zip")):
            asset = {**self.release["assets"][0], **change}
            with self.subTest(change=change), self.assertRaises(m.ManageError):
                rel.asset_for({**self.release, "assets": [asset]}, VERSION)
        with self.assertRaisesRegex(m.ManageError, "commit"):
            rel.verify_distribution(PLUGIN, self.active, "c" * 40)
        self.release["assets"][0]["digest"] = "sha256:" + "d" * 64
        with self.assertRaisesRegex(m.ManageError, "bytes"):
            rel.verify_distribution(PLUGIN, self.active, OID)

    def test_newer_installed_repackaged_or_incompatible_are_rejected_offline(self):
        for change in (dict(version="2.0.0"), dict(payload_sha256="0" * 64), dict(data_schema=2)):
            with self.assertRaises(m.ManageError):
                rel.verify_distribution(PLUGIN, {**self.active, **change}, OID)
        self.remote.assert_not_called()

    def test_plugin_permissions_cannot_expand(self):
        plugin = m.read_json(PLUGIN / "plugin.json")
        files = tree(PLUGIN)
        rel.check_permissions(plugin, files)
        for change in ("hooks/session-start.sh", ".mcp.json", "skills/extra/SKILL.md"):
            with self.assertRaises(m.ManageError):
                rel.check_permissions(plugin, {**files, change: b""})
        with self.assertRaises(m.ManageError):
            rel.check_permissions({**plugin, "hooks": {}}, files)


class Channel(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.home / "profile"
        self.root.mkdir()
        self.state = {"installation_id": "2" * 32, "current": {"version": "0.1.46"}}
        self.enterContext(patch.object(reg, "codex_root", return_value=self.root))

    def test_disabled_or_managed_registrations_are_not_replaced(self):
        for entry in ('[plugins."docpin@docpin"]\nenabled=false', '[marketplaces.docpin]\nsource_type="local"',
                      '[marketplaces.docpin]\nsource="https://example.invalid"\nref="main"\nsource_type="git"'):
            (self.root / "config.toml").write_text(entry)
            with patch.object(reg, "cli", return_value={"marketplaces": []}) as cli, self.assertRaises(m.ManageError):
                reg.connect(self.home, self.state)
            self.assertTrue(all(call.args[1:] == ("marketplace", "list") for call in cli.call_args_list))

    def test_incompatible_or_changed_remote_preserves_the_pin(self):
        with patch.object(reg, "registered_ref", return_value="v0.1.46"), patch.object(reg, "check_pinned"), \
                patch.object(reg, "cli") as cli, patch.object(reg, "remote_head", return_value="a" * 40):
            for info in ({"version": "0.1.45"}, {"version": VERSION, "commit": OID}):
                with patch.object(reg, "preflight", return_value=info), self.assertRaises(m.ManageError):
                    reg.connect(self.home, self.state)
            cli.assert_not_called()

    def test_broken_conversion_restores_before_clearing_journal(self):
        with patch.object(reg, "registered_ref", return_value="v0.1.46"), patch.object(reg, "check_pinned"), \
                patch.object(reg, "remote_head", return_value=OID), patch.object(reg, "cli"), \
                patch.object(reg, "preflight", return_value={"version": VERSION, "commit": OID}), \
                patch.object(reg, "_register", side_effect=m.ManageError("failed")), patch.object(reg, "_restore") as restore:
            restore.side_effect = OSError("crash")
            with self.assertRaises(OSError):
                reg.connect(self.home, self.state)
            journal = self.home / "run/channel-transition.json"
            self.assertEqual(m.read_json(journal)["previous"], "v0.1.46")
            restore.side_effect = None
            with self.assertRaisesRegex(m.ManageError, "failed"):
                reg.connect(self.home, self.state)
            self.assertEqual(restore.call_count, 3)
            self.assertFalse(journal.exists())

    def test_exact_consent_and_expiry(self):
        ident = {"installation_id": "b" * 32, "from": "previous", "to": "target", "commit": OID,
                 "ports": [4400], "zip_sha256": "a" * 64, "package_sha256": "d" * 64}
        token = "9" * 32
        receipt = {"issued_at": 1, "identity": ident, "approval": token}
        with patch("time.time", return_value=800):
            ch.validate_approval(receipt, token, ident)
            for key in ident:
                with self.assertRaises(m.ManageError):
                    ch.validate_approval(receipt, token, {**ident, key: "changed"})
            for other in (None, "", "a" * 32, "not-a-grant"):
                with self.assertRaises(m.ManageError):
                    ch.validate_approval(receipt, other, ident)
        for now in (0, 902):
            with patch("time.time", return_value=now), self.assertRaises(m.ManageError):
                ch.validate_approval(receipt, token, ident)

    def test_helper_tamper_prevents_dispatch(self):
        (self.home / "control").mkdir()
        helper, digest = ch.bridge(self.home)
        m.write_json(self.home / "run/stable-channel.json", {
            "installation_id": self.state["installation_id"], "root": str(self.root),
            "helper": str(helper), "sha256": digest})
        with patch.object(m, "installation", return_value=self.state), patch.object(ch.subprocess, "run") as run:
            self.assertEqual(ch.trusted_helper(self.home), helper)
            helper.with_name("docpin_release.py").write_bytes(b"# changed")
            with self.assertRaises(m.ManageError):
                ch.dispatch(self.home, "check-update", None)
            run.assert_not_called()


class Activation(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.root / "home"
        self.ports = {"app": 41111, "docling": 41112, "search": 41113}
        for name, out in (("runtime_environment", {}), ("check_ports", None), ("cleanup_owned_services", None)):
            self.enterContext(patch.object(m, name, return_value=out))
        self.controller = self.home / "installation.json"
        self.old, self.new = [self.fixture(v) for v in ("0.1.45", "0.1.47")]
        m.install(self.home, self.old, ports=self.ports)
        self.initial = m.installation(self.home)
        self.approval = {"installation_id": self.initial["installation_id"], "from": self.initial["current"],
                         "to": m.release_identity(m.verify_bundle(self.new))}
        self.worker = self.enterContext(patch.object(m, "confirm_worker"))

    def fixture(self, version):
        folder = self.root / version
        files = {}
        for name in ("server.py", "index.html", "package.json", ".pi/settings.json", "AGENTS.md",
                     "scripts/run_local.py", "scripts/docpin_manage.py", "scripts/file_lock.py",
                     "scripts/windows_process.py", "scripts/owned_process.py"):
            path = folder / "app" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(version.encode())
            files[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        m.write_json(folder / "docpin-release.json", {"schema": 1, "product": "docpin", "version": version,
                    "data_schema": 1, "pi_version": "0.87.1", "files": files})
        return folder

    def install(self):
        return m.install(self.home, self.new, ports=self.ports, update=True, approval=self.approval)

    def test_lower_same_or_unapproved(self):
        for malformed in (None, {**self.approval, "from": {}}, {**self.approval, "to": {}}):
            with self.assertRaises(m.ManageError):
                m.install(self.home, self.new, ports=self.ports, update=True, approval=malformed)
        self.assertEqual(m.installation(self.home), self.initial)
        self.install()
        with self.assertRaises(m.ManageError):
            m.install(self.home, self.old, ports=self.ports, update=True, approval=self.approval)
        self.assertEqual(self.install()["state"], "awaiting_start")

    def test_stopped_does_not_mean_safe_to_switch(self):
        queue = self.home / "data/requests"
        queue.mkdir()
        for name, payload in (("terminal_result_outbox", b'{"message":"pending"}'),
                              ("chat_transition", b'{}'), ("latest_request", b'{"status":"queued"}'),
                              ("latest_request", b'{"status":"claimed"}'), ("latest_request", b"{")):
            with self.subTest(name=name, payload=payload):
                item = queue / (name + ".json")
                item.write_bytes(payload)
                with self.assertRaises(m.ManageError):
                    self.install()
                self.assertEqual(item.read_bytes(), payload)
                self.assertEqual(m.installation(self.home), self.initial)
                item.unlink()
        m.write_json(queue / "latest_request.json", {"status": "processed"})
        self.assertTrue(self.install()["activation_pending"])

    def test_result_between_stop_and_swap_reopens_original_without_cancellation(self):
        queue = self.home / "data/requests"
        queue.mkdir()

        def finish(home, *, cancel):
            self.assertFalse(cancel)
            m.write_json(queue / "terminal_result_outbox.json", {"message": "pending"})
            return {"state": "stopped"}

        with patch.object(m, "lock_held", return_value=True), patch.object(m, "stop_runtime", side_effect=finish), \
                patch.object(m, "_launch_locked") as restart, self.assertRaisesRegex(m.ManageError, "pending delivery"):
            self.install()
        restart.assert_called_once_with(self.home, self.initial, 780)
        self.assertEqual(m.installation(self.home), self.initial)
        self.assertEqual(m.read_json(queue / "terminal_result_outbox.json"), {"message": "pending"})

    def test_crash_at_each_pointer_boundary(self):
        original = m.write_json
        for phase in ("prepared", "pointer", "awaiting_start"):
            def cut(path, value):
                if (path == self.controller and phase == "pointer") or value.get("phase") == phase:
                    raise OSError("crash")
                original(path, value)

            with self.subTest(phase=phase), patch.object(m, "write_json", side_effect=cut), self.assertRaises(OSError):
                self.install()
            state = m.installation(self.home)
            self.assertEqual(m.pending_activation(self.home, state), phase == "awaiting_start")
            self.assertEqual(state["current"], self.approval["to" if phase == "awaiting_start" else "from"])
        with patch.object(m, "_launch_locked", return_value={"state": "running"}) as launch:
            m.start_runtime(self.home)
        self.worker.assert_called_once()
        launch.assert_called_once()
        self.assertFalse(m.installation(self.home)["activation_pending"])

    def test_legacy_torn_journal_and_failed_first_launch(self):
        self.install()
        state = m.installation(self.home)
        del state["activation_pending"]
        m.write_json(self.controller, state)
        m.write_json(self.home / "run/activation.json", {"phase": "prepared", "previous": state["previous"],
                                                       "candidate": state["current"]})
        with patch.object(m, "_launch_locked", side_effect=[m.ManageError("broken"), {"state": "running"}]) as launch:
            result = m.start_runtime(self.home)
        self.assertTrue(result["recovered"])
        self.assertEqual(launch.call_args_list[1].args[1]["current"], self.initial["current"])
        self.assertEqual(m.installation(self.home)["current"], self.initial["current"])

    def test_corrupt_previous_never_becomes_active(self):
        self.install()
        (m.current_release(self.home, self.initial) / "app/index.html").write_text("bad")
        with patch.object(m, "_launch_locked", side_effect=m.ManageError("broken")) as launch, self.assertRaises(m.ManageError):
            m.start_runtime(self.home)
        launch.assert_called_once()
        self.assertTrue(m.installation(self.home)["activation_pending"])

    def test_retry_after_rollback_only_replaces_an_inactive_corrupt_release(self):
        self.install()
        target = m.current_release(self.home, m.installation(self.home))
        (target / "app/index.html").unlink()
        m.rollback(self.home)
        previous = m.checked_release(self.home, m.installation(self.home))
        self.install()
        installed = m.installation(self.home)
        self.assertEqual(m.checked_release(self.home, installed), target)
        self.assertEqual(installed["previous"], self.initial["current"])
        self.assertEqual(m.checked_release(self.home, self.initial), previous)
        quarantined, = self.home.glob(".damaged-*")
        self.assertFalse((quarantined / "app/index.html").exists())
        m.confirm_activation(self.home, installed, 60)
        self.assertEqual(m.uninstall(self.home)["state"], "uninstalled")
        self.assertFalse(target.exists())
        self.assertTrue((quarantined / "app/server.py").is_file())

    def test_retry_never_quarantines_a_verified_previous_or_a_bad_staging_source(self):
        self.install()
        target = m.current_release(self.home, m.installation(self.home))
        m.rollback(self.home)
        (target / "app/index.html").unlink()
        (self.new / "app/index.html").write_text("mismatch")
        with self.assertRaises(m.ManageError):
            self.install()
        self.assertEqual(m.installation(self.home)["current"], self.initial["current"])
        self.assertTrue(target.is_dir())
        self.assertFalse(list(target.parent.glob(".damaged-*")))
        self.assertFalse(list(self.home.glob(".damaged-*")))

    def test_lost_confirmation_write_can_resume(self):
        self.install()
        original = m.write_json

        def cut(path, value):
            if path == self.controller:
                raise OSError("interrupted")
            original(path, value)

        with patch.object(m, "_launch_locked", return_value={"state": "running"}):
            with patch.object(m, "write_json", side_effect=cut), self.assertRaises(OSError):
                m.start_runtime(self.home)
            self.assertTrue(m.installation(self.home)["activation_pending"])
            m.start_runtime(self.home)
        self.assertFalse(m.installation(self.home)["activation_pending"])

    def pending_monitor(self):
        self.install()
        state = m.installation(self.home)
        owner = dict(installation_id=state["installation_id"], instance_id="original",
                     release_key=state["current"]["key"], version=state["current"]["version"])
        self.enterContext(m.locked(self.home / "run/supervisor.lock"))
        m.write_json(self.home / "run/runtime.json", owner)
        self.worker.return_value = owner
        return state, owner

    def test_commit_outage_then_worker_reconnect_does_not_block_management(self):
        state, owner = self.pending_monitor()
        original = m.write_json
        delays, failures = [], []

        def record(path, value):
            if path == self.controller and not failures:
                failures.append(True)
                raise OSError("interrupted")
            original(path, value)

        def wait(seconds):
            self.assertFalse(m.lock_held(self.home / "run/management.lock"))
            self.assertTrue(m.installation(self.home)["activation_pending"])
            delays.append(seconds)
            self.assertLess(len(delays), 15)

        with patch.object(m, "_launch_locked", return_value={"state": "running"}) as launch, \
                patch.object(m, "write_json", side_effect=record), patch.object(m, "stop_runtime") as stop, \
                patch.object(m, "owned_health") as health, patch.object(m.time, "sleep", side_effect=wait), \
                patch.object(m, "worker_online", side_effect=lambda _: sum(delays) >= 62):
            m.start_runtime(self.home, expected_key=owner["release_key"], monitor_handoff=True)
            health.assert_called_with(state, owner)
            stop.assert_not_called()
            launch.assert_called_once()
        self.assertGreaterEqual(sum(delays), 62)
        self.assertEqual(m.installation(self.home), {**state, "activation_pending": False})

    def test_commit_retry_rejects_changed_launch_or_installation_during_worker_probe(self):
        state, owner = self.pending_monitor()
        for change in ("instance", "release", "port"):
            def switched(_):
                if change == "release":
                    m.write_json(self.controller, self.initial)
                elif change == "instance":
                    m.write_json(self.home / "run/runtime.json", {**owner, "instance_id": "other"})
                return True

            m.write_json(self.controller, state)
            m.write_json(self.home / "run/runtime.json", owner)
            healthy = {"runtime": {key: owner[key] for key in ("installation_id", "instance_id", "version")}}
            responses = [healthy, {"runtime": {}} if change == "port" else healthy]
            with self.subTest(change=change), patch.object(m, "request_json", side_effect=responses), \
                    patch.object(m.time, "sleep", side_effect=[None]), patch.object(m, "worker_online", side_effect=switched), \
                    patch.object(m, "confirm_activation") as commit, self.assertRaises(m.ManageError):
                m.resume_confirmation(self.home, state, owner, 60)
            commit.assert_not_called()
            self.assertEqual(m.installation(self.home), self.initial if change == "release" else state)

    def test_incomplete_loopback_response_cannot_confirm_a_worker(self):
        for body in (b"", b'{"worker_', b'{"worker_online":true}'):
            sock = Mock()
            sock.makefile.return_value = BytesIO(b"HTTP/1.1 200 OK\r\nContent-Length: 35\r\n\r\n" + body)
            response = m.http.client.HTTPResponse(sock)
            response.begin()
            with self.subTest(size=len(body)), patch.object(m.NO_PROXY, "open", return_value=response):
                with self.assertRaises(m.http.client.IncompleteRead):
                    m.request_json("http://127.0.0.1:19999/api/agent-settings")

    def test_supervisor_rechecks_truncated_startup_health_without_killing_the_child(self):
        owner = "a" * 32
        record = dict(installation_id=self.initial["installation_id"], instance_id=owner, state="starting",
                      release_key=self.initial["current"]["key"], version=self.initial["current"]["version"],
                      control_token="test")
        m.write_json(self.home / "run/runtime.json", record)
        child = Mock(returncode=0)
        child.poll.side_effect = [None, None, 0, 0]
        states = []
        with patch("owned_process.start_process", return_value=child), patch.object(m, "signal"), \
                patch.object(m, "owned_health", side_effect=[m.http.client.IncompleteRead(b"", 100), {}]) as probe, \
                patch.object(m.time, "sleep", side_effect=lambda _: states.append(m.runtime_record(self.home)["state"])):
            self.assertEqual(m.supervise(self.home, owner), 0)
        self.assertEqual(probe.call_count, 2)
        self.assertEqual(states, ["starting", "running"])
        child.terminate.assert_not_called()

    def test_pending_launch_can_resume_after_lost_idle_health_response(self):
        state, owner = self.pending_monitor()
        self.worker.side_effect = lambda *args: m.stop_runtime(self.home)
        with patch.object(m, "_launch_locked", return_value={"state": "running"}) as launch, \
                patch.object(m, "owned_health", side_effect=[None, ConnectionResetError(), None, None]), \
                patch.object(m, "request_json", return_value={"worker_online": True}) as request, \
                patch.object(m, "start_updates") as attach, patch.object(m.time, "sleep", side_effect=[None]):
            result = m.start_runtime(self.home, expected_key=owner["release_key"], monitor_handoff=True)
        self.assertFalse(result["activation_pending"])
        self.assertEqual(m.installation(self.home), {**state, "activation_pending": False})
        request.assert_called_once_with(f"http://127.0.0.1:{self.ports['app']}/api/agent-settings")
        launch.assert_called_once()
        attach.assert_called_once_with(self.home)

    def test_lost_response_is_distinct_from_mismatched_owner(self):
        state, owner = self.pending_monitor()
        self.worker.side_effect = lambda *args: m.stop_runtime(self.home)
        with patch.object(m, "_launch_locked", return_value={"state": "running"}), \
                patch.object(m, "status", return_value={"state": "running"}), \
                patch.object(m, "request_json", return_value={"runtime": {}}) as request, \
                patch.object(m, "resume_confirmation") as resume, self.assertRaises(m.ManageError):
            m.start_runtime(self.home, expected_key=owner["release_key"], monitor_handoff=True)
        resume.assert_not_called()
        request.assert_called_once_with(f"http://127.0.0.1:{self.ports['app']}/healthz")
        self.assertEqual(m.installation(self.home), state)

    def test_first_worker_timeout_resumes_after_idle_only_stop_refusal(self):
        state, owner = self.pending_monitor()
        self.worker.side_effect = m.WorkInProgress("research active")
        with patch.object(m, "_launch_locked", return_value={"state": "running"}) as launch, \
                patch.object(m, "owned_health"), patch.object(m, "start_updates") as attach, \
                patch.object(m, "worker_online", side_effect=[False, True]), \
                patch.object(m, "stop_runtime", side_effect=m.WorkInProgress("busy")) as stop, \
                patch.object(m.time, "sleep", side_effect=[None, None]):
            result = m.start_runtime(self.home, expected_key=owner["release_key"], monitor_handoff=True)
        self.assertFalse(result["activation_pending"])
        self.assertEqual(m.installation(self.home), {**state, "activation_pending": False})
        stop.assert_called_once_with(self.home, cancel=False)
        launch.assert_called_once()
        attach.assert_called_once_with(self.home)

    def test_failed_candidate_restores_but_does_not_stop_a_slow_previous_worker(self):
        self.install()
        state = m.installation(self.home)
        owner = dict(installation_id=state["installation_id"], instance_id="failed-launch",
                     release_key=state["current"]["key"], version=state["current"]["version"])
        path = self.home / "run/runtime.json"
        m.write_json(path, {**owner, "state": "failed", "exit_code": 1})
        self.worker.side_effect = m.WorkerOffline("reconnecting")
        with patch.object(m, "_launch_locked", return_value={"state": "running"}) as launch, \
                patch.object(m, "status", side_effect=[{"state": "stopped"}, {"state": "stopped"},
                                                       {"state": "running"}]), \
                patch.object(m.time, "sleep", side_effect=[None]), patch.object(m, "stop_runtime") as stop:
            result = m.resume_confirmation(self.home, state, owner, 60)
        self.assertTrue(result["recovered"])
        self.assertFalse(result["worker_online"])
        self.assertEqual(m.installation(self.home)["current"], self.initial["current"])
        self.assertEqual(launch.call_args.args[1]["current"], self.initial["current"])
        self.assertFalse(self.worker.call_args.kwargs["stop_on_timeout"])
        stop.assert_not_called()

    def test_no_automatic_restart_for_intentional_stop_cancel_or_ambiguous_owner(self):
        self.install()
        state = m.installation(self.home)
        owner = dict(installation_id=state["installation_id"], instance_id="original",
                     release_key=state["current"]["key"], version=state["current"]["version"])
        for reason in ("stopped", "unknown", "changed", "cancelled"):
            record = {**owner, "state": "failed", "exit_code": 1}
            if reason == "stopped":
                record.update(state="stopped", exit_code=0)
            if reason == "unknown":
                record.pop("exit_code")
            if reason == "changed":
                record.update(instance_id="replacement")
            if reason == "cancelled":
                m.write_json(self.home / "run/cancel.json", {"instance_id": owner["instance_id"]})
            m.write_json(self.home / "run/runtime.json", record)
            with self.subTest(reason=reason), patch.object(m, "_launch_locked") as launch, \
                    patch.object(m.time, "sleep", side_effect=[None]), self.assertRaises(m.ManageError):
                m.resume_confirmation(self.home, state, owner, 60)
            launch.assert_not_called()
            self.assertEqual(m.installation(self.home), state)

    def test_orphan_and_unknown_owner_do_not_authorize_cancellation(self):
        self.install()
        before = self.controller.read_bytes()
        with patch.object(m, "_launch_locked", side_effect=m.ManageError("no reply")), \
                patch.object(m, "status", return_value={"state": "orphaned"}), \
                patch.object(m, "stop_runtime") as stop, self.assertRaises(m.ManageError):
            m.start_runtime(self.home)
        self.assertEqual(self.controller.read_bytes(), before)
        stop.assert_not_called()

    def test_owner_and_release_key_are_required_before_health(self):
        with patch.object(m, "request_json") as query, self.assertRaises(m.ManageError):
            m.owned_health(self.initial, {"installation_id": self.initial["installation_id"],
                                         "version": "0.1.45", "release_key": "other"})
        query.assert_not_called()


if __name__ == "__main__":
    unittest.main()
