"""First-setup decisions through the real setup dispatcher and on-disk journal.

The OS installer, browser and application launcher are test doubles here;
native first-install qualification runs separately against the sealed ZIP.
"""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/docpin/app/scripts"))
import docpin_docker_desktop as desktop
import docpin_first_setup as first
import docpin_manage as manager
import docpin_setup as setup
import docpin_setup_windows as windows


class FirstSetup(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.home = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve() / "app"
        self.release = {"payload_sha256": "b" * 64, "version": "0.1.44", "files": {"test": "c"*64}}
        self.identity = "a" * 32
        self.ports = {"app": 8765, "docling": 5001, "search": 8888}
        self.status = {"state": "running", "installation_id": self.identity, "version": "0.1.44",
                       "url": "http://127.0.0.1:8765/"}
        self.env_platform = self.mock(first.toolchain, "platform_key", return_value="darwin-arm64")
        self.user = self.mock(first, "user_key", return_value="test-owner")
        self.mock(manager, "check_ports")
        self.mock(manager, "verify_bundle", side_effect=lambda *args: dict(self.release))
        self.mock(first, "activation_bundle", side_effect=lambda root, bundle, approval: contextlib.nullcontext(bundle))
        self.probe = self.mock(desktop, "probe", return_value=desktop.Engine("missing"))
        self.vendor = self.mock(desktop, "install_desktop", side_effect=self.finish_vendor)
        self.launch = self.mock(desktop, "start_desktop")
        self.wait = self.mock(desktop, "wait_ready")
        self.app = self.mock(setup, "run_managed_action", side_effect=self.finish_app)
        self.mock(manager, "request_json", side_effect=lambda url: {"runtime": {
            "installation_id": self.status["installation_id"], "version": self.status["version"],
            "instance_id": "e" * 32}})
        self.browser = self.mock(first.webbrowser, "open", return_value=True)
        self.register = self.mock(windows, "register_resume")
        self.unregister = self.mock(windows, "unregister_resume")
        self.wsl_action = self.mock(windows, "wsl_action", return_value=None)
        self.wsl_install = self.mock(windows, "prepare_wsl", return_value=True)
        self.boot = self.mock(windows, "boot_id", return_value="boot-one")
        self.mock(windows, "is_app_container", return_value=False)
        self.logon = self.mock(windows, "require_standard_resume")
        self.confirm = self.mock(windows, "confirm_desktop_install", return_value=False)
        self.withdraw = self.mock(windows, "confirm_cancel_restart", return_value=False)
        self.resume_note = self.mock(windows, "notify_resume_result")
        self.restart_note = self.mock(windows, "notify_restart")
        self.error_note = self.mock(windows, "notify_failure")

    def mock(self, target, name, **kwargs):
        return self.stack.enter_context(patch.object(target, name, **kwargs))

    def finish_vendor(self, root, platform, check, note):
        check()
        note("docker_download")
        note("docker_installer")
        self.probe.return_value = desktop.Engine("stopped")
        return "installed"

    def finish_app(self, args, home, bundle, *, fresh=False, check=None):
        self.assertTrue(fresh)
        check()
        key = self.release["version"] + "-" + self.release["payload_sha256"][:16]
        manager.write_json(home / "installation.json", {
            "schema": 1, "product": "docpin", "installation_id": self.identity, "ports": self.ports,
            "current": {"key": key, "version": self.release["version"], "payload_sha256": self.release["payload_sha256"]}})
        manager.write_json(home / "run/runtime.json", {"release_key": key, "installation_id": self.identity,
                           "instance_id": "e" * 32, "version": self.release["version"]})
        self.stack.enter_context(manager.locked(home / "run/supervisor.lock"))
        return 0

    def command(self, *args):
        return self.invoke("--home", str(self.home), *args)

    def invoke(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = setup.main(args)
        lines = [json.loads(line) for line in stdout.getvalue().splitlines()]
        return code, lines[-1] if lines else {}, stderr.getvalue()

    def pending(self, *args):
        code, result, error = self.command("setup", *args)
        self.assertEqual(code, 0, error)
        self.assertEqual(result["state"], "docker_consent_required")
        for call in (self.vendor, self.launch, self.app, self.register, self.browser):
            call.assert_not_called()
        return result["request_id"]

    def reply(self, decision, nonce, *args):
        return self.command("setup", "--docker-decision", decision, "--request-id", nonce, *args)

    def journal(self):
        return first.read_request(first.toolchain.tools_home(self.home))

    def test_docker_missing_prompt_then_refusal_without_vendor_activity(self):
        nonce = self.pending()
        self.assertEqual(self.pending(), nonce)
        code, result, error = self.reply("later", nonce)
        self.assertEqual((code, result.get("state")), (0, "cancelled"), error)
        self.assertNotEqual(self.pending(), nonce)

    def test_native_yes_consumes_displayed_request_in_same_invocation(self):
        self.env_platform.return_value = "win32-x64"
        requests = []
        def yes(previous_uninstall):
            self.assertFalse(previous_uninstall)
            pending = self.journal()
            self.assertEqual(pending["phase"], "awaiting_consent")
            self.assertTrue(pending["open_browser"])
            requests.append(pending["id"])
            for call in (self.vendor, self.register, self.wsl_action, self.app, self.browser):
                call.assert_not_called()
            return True
        self.confirm.side_effect = yes
        code, result, error = self.command("setup", "--interactive-setup")
        self.assertEqual((code, result.get("state"), result.get("url")), (0, "opened_in_browser", self.status["url"]), error)
        self.assertEqual(requests, [result["request_id"]])
        self.assertTrue(self.register.call_args.args[3]["native_ui"])
        for call in (self.confirm, self.vendor, self.register, self.app, self.browser):
            call.assert_called_once()
        self.error_note.assert_not_called()
        self.restart_note.assert_not_called()

    def test_native_no_cancels_original_request_without_windows_or_installer_work(self):
        self.env_platform.return_value = "win32-x64"
        for state in ("missing", "uninstall_restart"):
            with self.subTest(state=state):
                self.probe.return_value = desktop.Engine(state)
                code, result, error = self.command("setup", "--interactive-setup")
                self.assertEqual((code, result.get("state")), (0, "cancelled"), error)
                self.assertEqual(self.journal()["id"], result["request_id"])
                self.assertNotIn("native_ui", self.journal())
                self.confirm.assert_called_with(state == "uninstall_restart")
        for call in (self.register, self.vendor, self.wsl_action, self.wsl_install, self.launch, self.app,
                     self.browser, self.restart_note, self.error_note):
            call.assert_not_called()

    def test_native_dialog_rejects_changed_package_expired_or_cancelled_request(self):
        self.env_platform.return_value = "win32-x64"
        def change_release(_):
            self.release["payload_sha256"] = "d" * 64
            self.release["files"]["test"] = "e" * 64
            return True
        def expire(_):
            root = first.toolchain.tools_home(self.home)
            request = self.journal()
            request["expires_at"] = request["created_at"]
            manager.write_json(root / "first-setup.json", request)
            return True
        def cancel(_):
            self.assertEqual(self.reply("cancel", self.journal()["id"])[1]["state"], "cancelled")
            return True
        for change, expected in ((change_release, 1), (expire, 1), (cancel, 0)):
            with self.subTest(change=change.__name__):
                self.confirm.side_effect = change
                code, result, _ = self.command("setup", "--interactive-setup")
                self.assertEqual(code, expected)
                if change is cancel:
                    self.assertEqual(result["state"], "cancelled")
        for call in (self.register, self.vendor, self.wsl_action, self.app, self.browser):
            call.assert_not_called()
        self.assertEqual(self.error_note.call_count, 2)

    def test_native_user_can_open_after_a_chat_question_without_reusing_its_browser_choice(self):
        self.env_platform.return_value = "win32-x64"
        old = self.pending()
        self.confirm.return_value = True
        code, result, error = self.command("setup", "--interactive-setup")
        self.assertEqual((code, result.get("state")), (0, "opened_in_browser"), error)
        self.assertNotEqual(result["request_id"], old)
        self.assertEqual(self.reply("install", old)[0], 1)
        self.vendor.assert_called_once()
        self.browser.assert_called_once()

    def test_native_restart_resumes_same_request_without_another_consent(self):
        self.env_platform.return_value = "win32-x64"
        self.probe.return_value = desktop.Engine("uninstall_restart")
        self.confirm.return_value = True
        code, result, error = self.command("setup", "--interactive-setup")
        self.assertEqual((code, result.get("state"), result.get("restart_reason")),
                         (0, "restart_pending", "previous_docker_uninstall"), error)
        self.restart_note.assert_called_once_with(True)
        self.vendor.assert_not_called()
        self.boot.return_value = "next-boot"
        self.probe.return_value = desktop.Engine("missing")
        code, resumed, error = self.reply("resume", result["request_id"], "--open")
        self.assertEqual((code, resumed.get("state"), resumed.get("request_id")),
                         (0, "opened_in_browser", result["request_id"]), error)
        for call in (self.register, self.vendor, self.browser, self.confirm):
            call.assert_called_once()

    def test_native_existing_ready_stopped_and_unavailable_engines_never_ask_for_install(self):
        self.env_platform.return_value = "win32-x64"
        root = self.home.parent
        for state in ("ready", "stopped", "unavailable"):
            self.home = root / state
            with self.subTest(state=state):
                self.probe.return_value = desktop.Engine(state, "unavailable engine")
                code, result, error = self.command("setup", "--interactive-setup")
                if state == "unavailable":
                    self.assertEqual(code, 1)
                    self.assertIn("unavailable engine", error)
                    self.error_note.assert_called_once()
                else:
                    self.assertEqual((code, result.get("state")), (0, "opened_in_browser"), error)
        for call in (self.vendor, self.register, self.confirm):
            call.assert_not_called()
        self.logon.assert_not_called()
        self.assertEqual(self.browser.call_count, 2)
        self.launch.assert_called_once()

    def test_native_existing_installation_keeps_managed_open_and_exit_code(self):
        self.env_platform.return_value = "win32-x64"
        self.home.mkdir()
        data = self.home / "research"
        data.write_bytes(b"existing research")
        manager.write_json(self.home / "installation.json", {"schema": 1, "product": "docpin",
                           "installation_id": self.identity, "ports": self.ports})
        self.app.side_effect = None
        self.app.return_value = 7
        code, _, _ = self.command("setup", "--interactive-setup")
        self.assertEqual(code, 7)
        self.assertEqual(data.read_bytes(), b"existing research")
        self.assertTrue(self.app.call_args.args[0].open)
        self.probe.assert_not_called()
        self.confirm.assert_not_called()
        self.error_note.assert_called_once()

    def test_native_recovery_opens_verified_pending_address(self):
        self.env_platform.return_value = "win32-x64"
        self.probe.return_value = desktop.Engine("ready")
        code, original, error = self.command("setup")
        self.assertEqual((code, original.get("state")), (0, "open_in_codex"), error)
        code, result, error = self.command("setup", "--interactive-setup")
        self.assertEqual((code, result.get("state"), result.get("request_id")),
                         (0, "opened_in_browser", original["request_id"]), error)
        self.browser.assert_called_once_with(self.status["url"])
        self.app.assert_called_once()
        self.confirm.assert_not_called()

    def test_interactive_flag_is_windows_setup_only_and_cannot_supply_the_answer(self):
        self.assertEqual(self.command("setup", "--interactive-setup")[0], 1)
        self.env_platform.return_value = "win32-x64"
        for argv in (("update",), ("setup", "--docker-decision", "install"),
                     ("setup", "--request-id", "a"*32), ("setup", "--cancel")):
            self.assertEqual(self.command(*argv, "--interactive-setup")[0], 1)
        self.confirm.assert_not_called()
        self.register.assert_not_called()
        self.probe.assert_not_called()
        self.app.assert_not_called()
        self.assertFalse(first.toolchain.tools_home(self.home).exists())

    def test_app_container_and_unreadable_token_hand_off_before_reading_user_installation(self):
        with patch.object(setup, "os", SimpleNamespace(name="nt", environ={})), patch.object(setup, "resolve_home") as resolve:
            for code, token in ((0, None), (1, OSError("query denied"))):
                with patch.object(windows, "is_app_container", return_value=True, side_effect=token):
                    for flags in ((), ("--interactive-setup",), ("--docker-decision", "install", "--request-id", "a"*32)):
                        actual, result, _ = self.invoke("setup", *flags)
                        self.assertEqual((actual, result.get("ok"), result.get("state"), result.get("launcher")),
                                         (code, not code, "windows_user_setup_required", "DocPin Setup.cmd"))
                        actual, result, _ = self.invoke("setup", "--home", r"D:\Research & Notes", "--port", "61172",
                                                        "--docling-port", "61173", "--search-port", "61174", *flags)
                        manifest = Path(windows.__file__).resolve().parents[2] / "docpin-release.json"
                        self.assertEqual((actual, result["launcher"]), (code, "DocPin Setup with Settings.cmd"))
                        self.assertEqual(result["settings"], {"schema": 1, "release_manifest_sha256": hashlib.sha256(
                            manifest.read_bytes()).hexdigest(), "home": r"D:\Research & Notes", "port": 61172,
                            "docling_port": 61173, "search_port": 61174})
            resolve.assert_not_called()
        self.env_platform.assert_not_called()
        for call in (self.confirm, self.error_note, self.probe, self.vendor, self.app):
            call.assert_not_called()

    def test_one_native_question_across_two_processes(self):
        self.env_platform.return_value = "win32-x64"
        # Run a second real Python dispatcher while the first holds the modal
        # dialog. Its prohibited actions fail the test if the UI lock is missed.
        child = """
import sys
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
import docpin_setup as setup
import docpin_setup_windows as windows
with patch.object(setup.toolchain, 'platform_key', return_value='win32-x64'), \\
     patch.object(windows, 'is_app_container', return_value=False), \\
     patch.object(setup.first_setup, 'verified_package', return_value={}), \\
     patch.object(setup.first_setup, '_run', side_effect=AssertionError('duplicate setup')):
    raise SystemExit(setup.main(['setup', '--interactive-setup', '--home', sys.argv[2]]))
"""
        def show_once(previous_uninstall):
            proc = subprocess.run([sys.executable, "-B", "-c", child, str(Path(setup.__file__).parent), str(self.home)],
                                  capture_output=True, text=True, timeout=20)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["state"], "setup_window_active")
            return accepted
        self.confirm.side_effect = show_once
        for accepted, expected in ((False, "cancelled"), (True, "opened_in_browser")):
            code, result, error = self.command("setup", "--interactive-setup")
            self.assertEqual((code, result.get("state")), (0, expected), error)
        self.assertEqual(self.confirm.call_count, 2)
        self.vendor.assert_called_once()
        self.browser.assert_called_once()

    def test_late_native_yes_or_no_preserves_an_already_declined_decision(self):
        self.env_platform.return_value = "win32-x64"
        def answer(_):
            nonce = self.journal()["id"]
            for attempt in range(2):
                self.assertEqual(self.reply("later", nonce)[1]["state"], "cancelled")
            return accepted
        self.confirm.side_effect = answer
        for accepted in (False, True):
            code, result, error = self.command("setup", "--interactive-setup")
            self.assertEqual((code, result.get("state")), (0, "cancelled"), error)
        for call in (self.vendor, self.register, self.error_note):
            call.assert_not_called()

    def test_native_entry_clock_does_not_grant_install_or_resume(self):
        self.env_platform.return_value = "win32-x64"
        for flags in (("--native-entry-ns", "1"), ("--interactive-setup", "--native-entry-ns", "0"),
                      ("--interactive-setup", "--native-entry-ns", str(2**63))):
            self.assertEqual(self.command("setup", *flags)[0], 1)
        self.confirm.assert_not_called()
        code, result, error = self.command("setup", "--interactive-setup", "--native-entry-ns", "1")
        self.assertEqual((code, result.get("state")), (0, "cancelled"), error)
        self.confirm.assert_called_once()
        for call in (self.vendor, self.register, self.browser):
            call.assert_not_called()

    def test_reopen_same_native_request_can_keep_or_withdraw_restart(self):
        self.env_platform.return_value = "win32-x64"
        self.probe.return_value = desktop.Engine("uninstall_restart")
        self.confirm.return_value = True
        self.mock(windows, "resume_available", return_value=True)
        code, initial, error = self.command("setup", "--interactive-setup")
        self.assertEqual((code, initial.get("state")), (0, "restart_pending"), error)
        nonce = initial["request_id"]
        self.assertEqual(self.command("setup", "--port", "61172", "--interactive-setup")[0], 1)
        self.withdraw.assert_not_called()
        self.unregister.assert_not_called()
        for withdraw, expected in ((False, "restart_pending"), (True, "cancelled")):
            self.withdraw.return_value = withdraw
            code, result, error = self.command("setup", "--interactive-setup")
            self.assertEqual((code, result.get("state"), result.get("request_id")), (0, expected, nonce), error)
        self.withdraw.assert_called_with(self.home)
        self.assertFalse(self.journal()["resume_registered"])
        self.assertEqual(self.reply("resume", nonce, "--open")[0], 1)
        for call in (self.register, self.unregister, self.confirm):
            call.assert_called_once()
        self.vendor.assert_not_called()

    def test_reboot_is_free_to_resume_while_the_native_withdrawal_dialog_is_open(self):
        self.env_platform.return_value = "win32-x64"
        self.probe.return_value = desktop.Engine("uninstall_restart")
        self.confirm.return_value = True
        self.mock(windows, "resume_available", return_value=True)
        nonce = self.command("setup", "--interactive-setup")[1]["request_id"]
        def withdraw(_):
            self.boot.return_value = "next-boot"
            self.probe.return_value = desktop.Engine("stopped")
            self.assertEqual(self.reply("resume", nonce, "--open")[1]["state"], "opened_in_browser")
            return True
        self.withdraw.side_effect = withdraw
        code, result, error = self.command("setup", "--interactive-setup")
        self.assertEqual((code, result.get("state")), (0, "complete"), error)
        self.resume_note.assert_called_once_with("complete")
        for call in (self.unregister, self.app, self.browser):
            call.assert_called_once()

    def test_changed_candidate_during_withdrawal_preserves_original_registration(self):
        self.env_platform.return_value = "win32-x64"
        self.probe.return_value = desktop.Engine("uninstall_restart")
        self.confirm.return_value = True
        self.mock(windows, "resume_available", return_value=True)
        nonce = self.command("setup", "--interactive-setup")[1]["request_id"]
        def changed(_):
            self.release["files"]["test"] = "f" * 64
            return True
        self.withdraw.side_effect = changed
        code, _, error = self.command("setup", "--interactive-setup")
        self.assertEqual(code, 1)
        self.assertIn("package changed", error)
        self.assertEqual(self.journal()["id"], nonce)
        self.assertTrue(self.journal()["resume_registered"])
        self.unregister.assert_not_called()
        self.vendor.assert_not_called()

    def approved_native_restart(self):
        self.env_platform.return_value = "win32-x64"
        self.probe.return_value = desktop.Engine("uninstall_restart")
        self.confirm.return_value = True
        code, initial, error = self.command("setup", "--interactive-setup")
        self.assertEqual((code, initial.get("state")), (0, "restart_pending"), error)
        return initial["request_id"]

    def peer(self, action, nonce, *, boot="next-boot", entered=None):
        # The peer runs the real dispatcher against this exact journal and OS
        # lock in a separate process. Only operating-system effects use doubles.
        child = """
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import test_first_setup_flow as f
t = f.FirstSetup()
t.setUp()
try:
    t.home = Path(sys.argv[2])
    t.env_platform.return_value = 'win32-x64'
    t.boot.return_value = sys.argv[5]
    t.probe.return_value = f.desktop.Engine('stopped')
    t.mock(f.windows, 'resume_available', return_value=True)
    if sys.argv[6]:
        lock = f.manager.locked
        def arriving(path, **options):
            if path.name == 'first-setup.lock':
                Path(sys.argv[6]).write_text('arrived')
            return lock(path, **options)
        t.mock(f.manager, 'locked', side_effect=arriving)
    if sys.argv[3] == 'resume':
        code, result, error = t.reply('resume', sys.argv[4], '--open')
    else:
        code, result, error = t.command('setup', '--interactive-setup')
    print(json.dumps(dict(code=code, result=result, error=error, app=t.app.call_count, browser=t.browser.call_count,
                          confirmation=t.confirm.call_count, withdrawal=t.withdraw.call_count, failures=t.error_note.call_count,
                          notices=[call.args[0] for call in t.resume_note.call_args_list])))
finally:
    t.doCleanups()
"""
        return subprocess.Popen([sys.executable, "-B", "-c", child, str(Path(__file__).parent), str(self.home),
                                 action, nonce, boot, str(entered or "")], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True)

    def peer_result(self, process):
        try:
            stdout, stderr = process.communicate(timeout=15)
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
        self.assertEqual(process.returncode, 0, stderr)
        return json.loads(stdout)

    def existing_peer(self, *, gate=None, native_entry=None, boot="next-boot"):
        child = """
import contextlib, io, json, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import test_first_setup_handoff as h
t = h.ExistingWindowsSetup()
t.setUp()
try:
    t.home = Path(sys.argv[2])
    first = h.setup.first_setup
    t.mock(first, 'user_key', return_value='test-owner')
    t.mock(h.windows, 'boot_id', return_value=sys.argv[5])
    runtime = h.manager.runtime_record(t.home)
    t.health.return_value = {'runtime': {k: runtime[k] for k in ('installation_id', 'instance_id', 'version')}}
    if sys.argv[3]:
        gate = Path(sys.argv[3])
        observe = first.ongoing_resume
        def preempted(*args, **kwargs):
            gate.write_text('selected existing installation')
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and not gate.with_suffix('.go').exists():
                time.sleep(.01)
            assert gate.with_suffix('.go').exists()
            return observe(*args, **kwargs)
        t.mock(first, 'ongoing_resume', side_effect=preempted)
    argv = ['setup', '--home', str(t.home), '--interactive-setup']
    if sys.argv[4]:
        argv += ['--native-entry-ns', sys.argv[4]]
    output, errors = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
        code = h.setup.main(argv)
    print(json.dumps({'code': code, 'result': json.loads(output.getvalue().splitlines()[-1]), 'error': errors.getvalue(),
                      'manager': [c.args[0][c.args[0].index('--home')+2] for c in t.run.call_args_list],
                      'browser': t.browser.call_count, 'notices': [c.args[0] for c in t.resume_notice.call_args_list]}))
finally:
    t.doCleanups()
"""
        return subprocess.Popen([sys.executable, "-B", "-c", child, str(Path(__file__).parent), str(self.home),
                                 str(gate or ""), str(native_entry or ""), boot],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def test_resumed_completion_distinguishes_overlapping_native_launch_from_later_reopen(self):
        nonce = self.approved_native_restart()
        self.boot.return_value = "next-boot"
        self.probe.return_value = desktop.Engine("stopped")
        gate = self.home.parent / "observing"
        paused = []
        def installing(*args, **kwargs):
            result = self.finish_app(*args, **kwargs)
            paused.append(self.existing_peer(gate=gate))
            until = time.monotonic() + 8
            while time.monotonic() < until and not gate.exists() and paused[0].poll() is None:
                time.sleep(.01)
            self.assertTrue(gate.exists())
            self.browser.assert_not_called()
            return result
        self.app.side_effect = installing
        native_entry = time.monotonic_ns()
        try:
            code, opened, error = self.reply("resume", nonce, "--open")
        finally:
            gate.with_suffix(".go").touch()
        self.assertEqual((code, opened.get("state")), (0, "opened_in_browser"), error)
        stamp = self.journal()["resume_finished_ns"]
        self.assertTrue(native_entry <= stamp <= time.monotonic_ns())
        # One observer entered the existing route before the original browser
        # open. The other arrived in Python later, after its bootstrap/picker.
        for process in (paused[0], self.existing_peer(native_entry=native_entry)):
            peer = self.peer_result(process)
            self.assertEqual((peer["code"], peer["result"].get("state"), peer["result"].get("request_id")),
                             (0, "complete", nonce), peer)
            self.assertEqual((peer["manager"], peer["browser"], peer["notices"]), ([], 0, ["complete"]))
        self.browser.assert_called_once()
        root = first.toolchain.tools_home(self.home)
        def independent(process):
            peer = self.peer_result(process)
            self.assertEqual((peer["code"], peer["result"].get("state"), peer["manager"], peer["browser"]),
                             (0, "opened_in_browser", ["start"], 1), peer)
        independent(self.existing_peer())  # A genuinely later user invocation.
        independent(self.existing_peer(native_entry=native_entry, boot="different-boot"))
        legacy = self.journal()
        del legacy["resume_finished_ns"]
        manager.write_json(root / "first-setup.json", legacy)
        independent(self.existing_peer(native_entry=native_entry))

    def test_same_approval_expiring_during_inspection_or_withdrawal_is_cleaned_as_expired(self):
        base = self.home.parent
        for action in ("inspection", "withdrawal"):
            with self.subTest(action=action):
                self.home = base / action
                nonce = self.approved_native_restart()
                root = first.toolchain.tools_home(self.home)
                deadline = int(time.time()) + 2
                current = {**self.journal(), "expires_at": deadline}
                manager.write_json(root / "first-setup.json", current)
                def cross_deadline():
                    time.sleep(max(0, deadline - time.time()) + .02)
                def inspect(_):
                    if action == "inspection":
                        cross_deadline()
                        return False
                    return True
                def withdraw(_):
                    cross_deadline()
                    return True
                self.withdraw.side_effect = withdraw
                with patch.object(windows, "resume_available", side_effect=inspect):
                    code, _, error = self.command("setup", "--interactive-setup")
                self.assertEqual(code, 1)
                self.assertIn("expired", error)
                self.assertEqual((self.journal()["id"], self.journal()["phase"], self.journal()["resume_registered"]),
                                 (nonce, "expired", False))
        self.assertEqual(self.unregister.call_count, 2)
        self.vendor.assert_not_called()
        self.browser.assert_not_called()

    def test_explorer_inspection_does_not_hold_up_the_scheduled_process(self):
        nonce = self.approved_native_restart()
        self.boot.return_value = "next-boot"
        def inspect(_):
            peer = self.peer_result(self.peer("resume", nonce))
            self.assertEqual((peer["code"], peer["result"].get("state"), peer["app"], peer["browser"]),
                             (0, "opened_in_browser", 1, 1), peer)
            return False  # The owner finished and removed its task during inspection.
        self.mock(windows, "resume_available", side_effect=inspect)
        code, result, error = self.command("setup", "--interactive-setup")
        self.assertEqual((code, result.get("state"), result.get("request_id")), (0, "complete", nonce), error)
        self.resume_note.assert_called_once_with("complete")
        for call in (self.withdraw, self.app, self.browser, self.error_note):
            call.assert_not_called()

    def test_explorer_observes_resumed_process_before_and_after_installation_marker(self):
        nonce = self.approved_native_restart()
        self.boot.return_value = "next-boot"
        states = []
        def observer():
            self.assertEqual((self.home / "installation.json").exists(), bool(states))
            peer = self.peer_result(self.peer("explorer", nonce))
            self.assertEqual((peer["code"], peer["result"].get("state"), peer["result"].get("request_id")),
                             (0, "setup_in_progress", nonce), peer)
            self.assertEqual([peer[k] for k in ("app", "browser", "confirmation", "withdrawal", "failures")], [0]*5)
            self.assertEqual(peer["notices"], ["setup_in_progress"])
            states.append(peer["result"]["state"])
        def probe(_):
            observer()
            return desktop.Engine("stopped")
        def activate(*args, **kwargs):
            result = self.finish_app(*args, **kwargs)
            observer()
            return result
        self.probe.side_effect = probe
        self.app.side_effect = activate
        code, result, error = self.reply("resume", nonce, "--open")
        self.assertEqual((code, result.get("state"), len(states)), (0, "opened_in_browser", 2), error)
        self.app.assert_called_once()
        self.browser.assert_called_once()

    def test_new_boot_before_worker_starts_and_during_withdrawal_are_visible(self):
        nonce = self.approved_native_restart()
        self.mock(windows, "resume_available", return_value=True)
        def boot_changed(_):
            self.boot.return_value = "next-boot"
            return True
        self.withdraw.side_effect = boot_changed
        for launch in range(2):
            code, result, error = self.command("setup", "--interactive-setup")
            self.assertEqual((code, result.get("state"), result.get("request_id")), (0, "setup_in_progress", nonce), error)
            self.resume_note.assert_called_with("setup_in_progress")
            self.assertEqual(self.resume_note.call_count, launch + 1)
        self.withdraw.assert_called_once()  # Only the dialog opened before the boot changed.
        self.unregister.assert_not_called()
        self.assertTrue(self.journal()["resume_registered"])
        self.probe.return_value = desktop.Engine("stopped")
        self.assertEqual(self.reply("resume", nonce, "--open")[1]["state"], "opened_in_browser")
        self.browser.assert_called_once()

    def test_scheduled_owner_waits_and_rechecks_request_expiry_id_and_boot(self):
        base = self.home.parent
        for mode, wanted in (("normal", "opened_in_browser"), ("expired", None), ("held-expired", None), ("changed", None),
                             ("same-boot", "restart_pending")):
            with self.subTest(mode=mode):
                self.home = base / mode
                nonce = self.approved_native_restart()
                root = first.toolchain.tools_home(self.home)
                entered = base / (mode + ".entered")
                peer = None
                with manager.locked(root / "first-setup.lock"):
                    process = self.peer("resume", nonce, boot="boot-one" if mode == "same-boot" else "next-boot",
                                        entered=entered)
                    until = time.monotonic() + 8
                    while not entered.exists() and process.poll() is None and time.monotonic() < until:
                        time.sleep(.01)
                    self.assertTrue(entered.exists())
                    self.assertIsNone(process.poll())
                    current = self.journal()
                    self.assertEqual(current["id"], nonce)
                    if mode == "changed":
                        manager.write_json(root / "first-setup.json", {**current, "id": "f"*32})
                    if mode in {"expired", "held-expired"}:
                        manager.write_json(root / "first-setup.json", {**current, "expires_at": current["created_at"]})
                    if mode == "held-expired":
                        peer = self.peer_result(process)
                        self.assertIn("expired while waiting", peer["error"])
                if peer is None:
                    peer = self.peer_result(process)
                self.assertEqual((peer["code"], peer["result"].get("state")), (int(wanted is None), wanted), peer)
                self.assertEqual((peer["app"], peer["browser"]), (int(mode == "normal"),)*2)
                if mode == "changed":
                    self.assertEqual(self.journal()["id"], "f"*32)
                    self.assertTrue(self.journal()["resume_registered"])
                if mode in {"expired", "held-expired"}:
                    self.assertFalse(first.fresh_consent(self.journal()))

    def test_genuinely_unavailable_continuation_fails_without_changing_it_into_new_consent(self):
        self.approved_native_restart()
        self.boot.return_value = "next-boot"
        self.mock(windows, "resume_available", return_value=False)
        code, _, error = self.command("setup", "--interactive-setup")
        self.assertEqual(code, 1)
        self.assertIn("continuation is unavailable", error)
        self.assertEqual(self.journal()["phase"], "failed")
        self.error_note.assert_called_once()
        self.confirm.assert_called_once()
        self.withdraw.assert_not_called()
        self.browser.assert_not_called()

    def test_reopen_can_cancel_before_first_restart_notice_is_closed(self):
        self.env_platform.return_value = "win32-x64"
        self.probe.return_value = desktop.Engine("uninstall_restart")
        self.confirm.return_value = self.withdraw.return_value = True
        self.mock(windows, "resume_available", return_value=True)
        def reopening(_):
            code, result, error = self.command("setup", "--interactive-setup")
            self.assertEqual((code, result.get("state")), (0, "cancelled"), error)
            self.assertEqual(result["request_id"], self.journal()["id"])
        self.restart_note.side_effect = reopening
        code, final, error = self.command("setup", "--interactive-setup")
        self.assertEqual((code, final.get("state")), (0, "cancelled"), error)
        for call in (self.confirm, self.withdraw, self.register, self.unregister):
            call.assert_called_once()
        self.vendor.assert_not_called()

    def test_sign_in_without_a_standard_token_stops_before_docker_consent_or_registration(self):
        self.env_platform.return_value = "win32-x64"
        message = "This Windows account runs with administrator privileges at sign-in."
        self.logon.side_effect = manager.ManageError(message)
        for state in ("missing", "uninstall_restart"):
            self.probe.return_value = desktop.Engine(state)
            for args in ((), ("--interactive-setup",)):
                code, _, error = self.command("setup", *args)
                self.assertEqual(code, 1)
                self.assertIn(message, error)
                self.assertIsNone(self.journal())
        for call in (self.confirm, self.vendor, self.wsl_action, self.register, self.app):
            call.assert_not_called()
        self.confirm.return_value = True
        self.logon.side_effect = [None, manager.ManageError(message)]
        self.assertEqual(self.command("setup", "--interactive-setup")[0], 1)
        self.assertEqual(self.journal()["phase"], "failed")
        self.register.assert_not_called()

    def test_approval_starts_install_and_returns_one_verified_in_app_target(self):
        nonce = self.pending()
        code, result, error = self.reply("install", nonce)
        self.assertEqual((code, result.get("state"), result.get("url")), (0, "open_in_codex", self.status["url"]), error)
        for call in (self.vendor, self.launch, self.wait, self.app):
            call.assert_called_once()
        self.browser.assert_not_called()
        # A dropped first response can be recovered without rerunning the installer
        # or asking the researcher to type another setup request.
        self.assertEqual(self.reply("install", nonce)[1]["url"], self.status["url"])
        self.assertEqual(self.command("setup")[1]["request_id"], nonce)
        self.assertEqual(self.reply("opened", nonce)[1]["state"], "already_completed")
        self.assertEqual(self.reply("install", nonce)[1]["state"], "already_completed")
        self.app.assert_called_once()

    def test_existing_engine_and_stopped_desktop(self):
        self.probe.return_value = desktop.Engine("ready")
        code, result, error = self.command("setup")
        self.assertEqual((code, result.get("state")), (0, "open_in_codex"), error)
        self.vendor.assert_not_called()
        self.launch.assert_not_called()
        self.register.assert_not_called()

    def test_stopped_desktop_starts_once_without_install_consent(self):
        self.probe.return_value = desktop.Engine("stopped")
        code, result, error = self.command("setup")
        self.assertEqual((code, result.get("state")), (0, "open_in_codex"), error)
        self.launch.assert_called_once()
        self.wait.assert_called_once()
        self.vendor.assert_not_called()

    def test_existing_unusable_engine_has_no_setup_side_effect(self):
        self.probe.return_value = desktop.Engine("unavailable", "foreign context")
        self.assertEqual(self.command("setup")[0], 1)
        for call in (self.vendor, self.launch, self.app, self.register):
            call.assert_not_called()

    def test_consent_bound_to_request_user_candidate_home_ports_and_browser_choice(self):
        nonce = self.pending()
        self.assertEqual(self.reply("install", "0" * 32)[0], 1)
        self.assertEqual(self.reply("install", nonce, "--port", "9213")[0], 1)
        self.assertEqual(self.reply("install", nonce, "--open")[0], 1)
        original_home = self.home
        self.home = self.home.with_name("other")
        self.assertEqual(self.reply("install", nonce)[0], 1)
        self.home = original_home
        self.user.return_value = "other-user"
        self.assertEqual(self.reply("install", nonce)[0], 1)
        self.user.return_value = "test-owner"
        self.release["payload_sha256"] = "c" * 64
        self.assertEqual(self.reply("install", nonce)[0], 1)
        self.assertNotEqual(nonce, self.pending())
        self.vendor.assert_not_called()

    def test_expiry_and_vendor_or_engine_failure_do_not_start_docpin(self):
        nonce = self.pending()
        with patch.object(first.time, "time", return_value=self.journal()["expires_at"]):
            self.assertEqual(self.reply("install", nonce)[0], 1)
        self.assertEqual(self.journal()["phase"], "expired")
        self.vendor.side_effect = manager.ManageError("vendor cancelled")
        nonce = self.pending()
        self.assertEqual(self.reply("install", nonce)[0], 1)
        self.app.assert_not_called()
        self.assertEqual(self.journal()["phase"], "failed")

    def test_approved_download_honours_cancellation_and_excludes_duplicate_operation(self):
        nonce = self.pending()
        def during_download(root, platform, check, note):
            self.assertEqual(self.reply("install", nonce)[0], 1)
            self.assertEqual(self.reply("cancel", nonce)[1]["state"], "cancellation_requested")
            check()
            self.fail("cancelled download continued")
        self.vendor.side_effect = during_download
        self.assertEqual(self.reply("install", nonce)[0], 1)
        self.assertEqual(self.journal()["phase"], "cancelled")
        self.app.assert_not_called()

    def test_open_only_after_health_identity_and_version_match(self):
        self.status["version"] = "0.1.43"
        nonce = self.pending("--open")
        self.assertEqual(self.reply("install", nonce, "--open")[0], 1)
        self.browser.assert_not_called()

    def test_stale_running_record_and_matching_old_health_cannot_open_new_candidate(self):
        def stale(*args, **kwargs):
            self.finish_app(*args, **kwargs)
            path = self.home / "run/runtime.json"
            record = manager.read_json(path)
            manager.write_json(path, {**record, "version": "0.1.43", "release_key": "0.1.43-" + "a"*16})
            self.status["version"] = "0.1.43"
            return 0
        self.app.side_effect = stale
        nonce = self.pending("--open")
        self.assertEqual(self.reply("install", nonce, "--open")[0], 1)
        self.browser.assert_not_called()

    def test_reply_cannot_convert_newly_existing_installation_into_update(self):
        nonce = self.pending()
        self.home.mkdir()
        (self.home / "installation.json").write_text("{}")
        self.assertEqual(self.reply("install", nonce)[0], 1)
        self.vendor.assert_not_called()
        self.app.assert_not_called()

    def test_shared_installer_is_unreachable_from_existing_or_nonsetup_actions(self):
        self.app.side_effect = None
        self.app.return_value = 0
        self.home.mkdir()
        (self.home / "installation.json").write_text("{}")
        for action in ("setup", "install", "prepare", "doctor", "status", "rollback"):
            self.assertEqual(self.command(action)[0], 0, action)
        self.assertEqual(self.app.call_count, 6)
        self.app.reset_mock()
        self.assertEqual(self.command("update")[0], 1)
        self.assertEqual(self.command("update", "--docker-decision", "install", "--request-id", "e"*32)[0], 1)
        self.app.assert_not_called()
        self.probe.assert_not_called()
        self.register.assert_not_called()
        self.vendor.assert_not_called()

    def test_wsl_reboot_and_optional_installer_reboot_share_one_consent_and_one_open(self):
        self.env_platform.return_value = "win32-x64"
        self.wsl_action.side_effect = ["install", None]
        nonce = self.pending()
        self.assertEqual(self.reply("install", nonce)[1]["state"], "restart_pending")
        self.assertEqual(self.reply("resume", nonce, "--open")[1]["state"], "restart_pending")
        self.vendor.assert_not_called()
        self.boot.return_value = "boot-two"
        def installer_restart(root, platform, check, note):
            note("docker_installer")
            return "restart"
        self.vendor.side_effect = installer_restart
        self.assertEqual(self.reply("resume", nonce, "--open")[1]["state"], "restart_pending")
        self.assertEqual(self.reply("resume", nonce, "--open")[1]["state"], "restart_pending")
        self.boot.return_value = "boot-three"
        self.probe.return_value = desktop.Engine("stopped")
        code, result, error = self.reply("resume", nonce, "--open")
        self.assertEqual((code, result.get("state")), (0, "opened_in_browser"), error)
        self.assertEqual(self.journal()["resume_count"], 2)
        for call in (self.vendor, self.launch, self.app, self.browser, self.register, self.unregister, self.wsl_install):
            call.assert_called_once()
        self.assertEqual(self.reply("resume", nonce, "--open")[1]["state"], "already_completed")
        self.browser.assert_called_once()

    def test_windows_cancel_during_reboot_disarms_continuation(self):
        self.env_platform.return_value = "win32-x64"
        self.wsl_action.return_value = "install"
        nonce = self.pending()
        self.assertEqual(self.reply("install", nonce)[1]["state"], "restart_pending")
        self.assertEqual(self.reply("cancel", nonce)[1]["state"], "cancelled")
        self.boot.return_value = "boot-two"
        self.assertEqual(self.reply("resume", nonce)[0], 1)
        self.unregister.assert_called_once()
        self.app.assert_not_called()

    def test_declining_a_pending_windows_uninstall_creates_no_resume_task(self):
        self.env_platform.return_value = "win32-x64"
        self.probe.return_value = desktop.Engine("uninstall_restart")
        code, asked, error = self.command("setup")
        self.assertEqual((code, asked.get("state"), asked.get("restart_reason")),
                         (0, "docker_consent_required", "previous_docker_uninstall"), error)
        self.assertEqual(self.reply("later", asked["request_id"])[1]["state"], "cancelled")
        for call in (self.register, self.vendor, self.wsl_install, self.app, self.browser):
            call.assert_not_called()

    def test_retired_docker_root_is_rechecked_at_logon_under_the_original_approval(self):
        self.env_platform.return_value = "win32-x64"
        self.probe.return_value = desktop.Engine("uninstall_restart")
        nonce = self.pending()
        for decision in ("install", "resume"):
            code, pending, error = self.reply(decision, nonce)
            self.assertEqual((code, pending.get("state"), pending.get("request_id"), pending.get("restart_reason")),
                             (0, "restart_pending", nonce, "previous_docker_uninstall"), error)
        self.register.assert_called_once()
        for call in (self.vendor, self.wsl_install, self.launch, self.app, self.browser):
            call.assert_not_called()
        self.boot.return_value = "boot-two"
        self.probe.return_value = desktop.Engine("missing")
        code, opened, error = self.reply("resume", nonce, "--open")
        self.assertEqual((code, opened.get("state"), opened.get("request_id")),
                         (0, "opened_in_browser", nonce), error)
        for call in (self.register, self.unregister, self.vendor, self.launch, self.app, self.browser):
            call.assert_called_once()
        self.assertEqual(self.journal()["resume_count"], 1)

    def test_wsl_and_previous_uninstall_share_the_first_restart(self):
        self.env_platform.return_value = "win32-x64"
        self.probe.return_value = desktop.Engine("uninstall_restart")
        self.wsl_action.side_effect = ["install", None]
        def prepare(action, check):
            self.assertEqual(action, "install")
            check()
            return True
        self.wsl_install.side_effect = prepare
        nonce = self.pending()
        self.assertEqual(self.reply("install", nonce)[1]["restart_reason"], "previous_docker_uninstall")
        self.wsl_install.assert_called_once()
        self.vendor.assert_not_called()
        self.boot.return_value = "boot-two"
        self.probe.return_value = desktop.Engine("missing")
        self.vendor.side_effect = lambda root, platform, check, note: "restart"
        self.assertEqual(self.reply("resume", nonce, "--open")[1]["state"], "restart_pending")
        self.boot.return_value = "boot-three"
        self.probe.return_value = desktop.Engine("stopped")
        code, opened, error = self.reply("resume", nonce, "--open")
        self.assertEqual((code, opened.get("state")), (0, "opened_in_browser"), error)
        self.assertEqual(self.journal()["resume_count"], 2)
        for call in (self.register, self.unregister, self.wsl_install, self.vendor, self.app, self.browser):
            call.assert_called_once()

    def test_persistent_windows_uninstall_does_not_loop_on_next_logon(self):
        self.env_platform.return_value = "win32-x64"
        self.probe.return_value = desktop.Engine("uninstall_restart")
        nonce = self.pending()
        self.assertEqual(self.reply("install", nonce)[1]["state"], "restart_pending")
        self.boot.return_value = "boot-two"
        code, _, error = self.reply("resume", nonce, "--open")
        self.assertEqual(code, 1)
        self.assertIn("previous Docker Desktop uninstall", error)
        self.assertEqual(self.journal()["phase"], "failed")
        self.unregister.assert_called_once()
        self.vendor.assert_not_called()
        self.browser.assert_not_called()

    def test_uninstall_reappearing_during_logon_is_not_a_new_restart_handoff(self):
        self.env_platform.return_value = "win32-x64"
        self.probe.return_value = desktop.Engine("uninstall_restart")
        nonce = self.pending()
        self.assertEqual(self.reply("install", nonce)[1]["state"], "restart_pending")
        self.boot.return_value = "boot-two"
        self.probe.return_value = desktop.Engine("missing")
        def during_wsl_check():
            self.probe.return_value = desktop.Engine("uninstall_restart")
        self.wsl_action.side_effect = during_wsl_check
        code, _, error = self.reply("resume", nonce, "--open")
        self.assertEqual(code, 1)
        self.assertIn("previous Docker Desktop uninstall", error)
        self.assertEqual(self.journal()["resume_count"], 1)
        self.assertEqual(self.journal()["phase"], "failed")
        self.unregister.assert_called_once()
        self.vendor.assert_not_called()
        self.app.assert_not_called()

    def test_lost_windows_resume_does_not_leave_a_permanent_restart_prompt(self):
        self.env_platform.return_value = "win32-x64"
        self.wsl_action.return_value = "install"
        one = self.pending()
        self.assertEqual(self.reply("install", one)[1]["state"], "restart_pending")
        with patch.object(windows, "resume_available", return_value=False):
            code, result, error = self.command("setup")
        self.assertEqual((code, result.get("state")), (0, "docker_consent_required"), error)
        self.assertNotEqual(result["request_id"], one)
        self.unregister.assert_called_once()
        self.assertEqual(self.reply("install", one)[0], 1)
        self.vendor.assert_not_called()

    def test_declared_installation_ready_during_wsl_preparation_prevents_new_os_changes(self):
        self.env_platform.return_value = "win32-x64"
        self.wsl_action.return_value = "install"
        def appeared(action, before_change):
            self.probe.return_value = desktop.Engine("ready")
            before_change()
            self.fail("An unnecessary system change was authorized")
        self.wsl_install.side_effect = appeared
        nonce = self.pending()
        code, result, error = self.reply("install", nonce)
        self.assertEqual((code, result.get("state")), (0, "open_in_codex"), error)
        self.vendor.assert_not_called()
        self.unregister.assert_called_once()

    def test_windows_failed_registration_or_wsl_never_runs_docker_installer(self):
        self.env_platform.return_value = "win32-x64"
        self.register.side_effect = manager.ManageError("registration denied")
        nonce = self.pending()
        self.assertEqual(self.reply("install", nonce)[0], 1)
        self.unregister.assert_called_once()
        self.vendor.assert_not_called()
        self.wsl_install.assert_not_called()


class ApprovedActivation(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.bundle = self.root / "cached-plugin"
        files = {}
        for name in ("AGENTS.md", "index.html", "server.py", "package.json", ".pi/settings.json",
                     "scripts/run_local.py", "scripts/docpin_manage.py", "scripts/file_lock.py",
                     "scripts/windows_process.py", "scripts/owned_process.py"):
            path = self.bundle / "app" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name)
            files[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.skill = self.bundle / "skills/setup/SKILL.md"
        self.skill.parent.mkdir(parents=True)
        self.skill.write_text("approved")
        self.manifest = self.bundle / "docpin-release.json"
        manager.write_json(self.manifest, {"schema": 1, "product": "docpin", "data_schema": 1,
                                           "version": "0.1.44", "pi_version": "0.87.1", "files": files})
        self.approval = first.verified_package(self.bundle)

    def test_outer_only_replacement_invalidates_consent(self):
        self.skill.write_text("different bootstrap instructions")
        changed = first.verified_package(self.bundle)
        self.assertEqual(changed["payload_sha256"], self.approval["payload_sha256"])
        self.assertNotEqual(changed["package_sha256"], self.approval["package_sha256"])
        with self.assertRaises(manager.ManageError), first.activation_bundle(self.root, self.bundle, self.approval):
            self.fail("changed plugin reached activation")

    def test_changed_app_is_rejected_before_execution(self):
        (self.bundle / "app/server.py").write_text("not the approved code")
        with self.assertRaises(manager.ManageError), first.activation_bundle(self.root, self.bundle, self.approval):
            self.fail("changed application reached activation")
        self.assertEqual(list(self.root.glob(".first-setup-*")), [])

    def test_activation_uses_verified_copy_after_cache_disappears(self):
        with first.activation_bundle(self.root, self.bundle, self.approval) as staged:
            self.bundle.rename(self.root / "replaced")
            self.assertEqual(first.verified_package(staged), self.approval)
            self.assertEqual((staged / "skills/setup/SKILL.md").read_text(), "approved")
        self.assertFalse(staged.exists())


if __name__ == "__main__":
    unittest.main()
