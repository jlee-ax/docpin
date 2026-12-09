"""Windows prerequisite, staging and task contract checks; never installs software."""
from __future__ import annotations

from contextlib import ExitStack, redirect_stdout
import hashlib
import io
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "plugins/docpin/app/scripts"))
import docpin_first_setup as first_setup
import docpin_manage as manager
import docpin_setup_windows as win


SID = "S-1-5-21-123-234-345-1001"
BOOT = "639001112223334440"
SCHEDULE_REQUEST_ID = "b" * 32


class NativeSetup(unittest.TestCase):
    def test_native_open_clock_is_captured_before_picker_and_bootstrap(self):
        script = (ROOT / "plugins/docpin/docpin.ps1").read_text(encoding="utf-8")
        entry = next(line.strip() for line in script.splitlines() if "$setupEntryNs = " in line)
        self.assertIn("Stopwatch]::GetTimestamp()", entry)
        self.assertIn("Stopwatch]::Frequency", entry)
        self.assertLess(script.index(entry), script.index("$picker.ShowDialog()"))
        self.assertLess(script.index(entry), script.index(r"System32\tar.exe"))
        self.assertIn("if ($InteractiveSetup) { $arguments += @('--interactive-setup', '--native-entry-ns', $setupEntryNs) }", script)
        if os.name == "nt":
            # Stopwatch and perf_counter_ns use QueryPerformanceCounter on Windows.
            # Python 3.12 uses GetTickCount64 for monotonic_ns.
            before = time.perf_counter_ns()
            result = win.run_ps(entry + "\n[Console]::WriteLine($setupEntryNs)")
            after = time.perf_counter_ns()
            self.assertEqual(result.returncode, 0, result.stderr)
            entry_ns = int(result.stdout.strip())
            self.assertLessEqual(before, entry_ns)
            self.assertLessEqual(entry_ns, after)

    def test_unlinked_elevated_logon_cannot_register_a_standard_continuation(self):
        # The Windows 11 RID-500 observer and its Explorer both reported Default + elevated.
        # Standard users and both sides of a split admin token can use a least-privilege logon task.
        for values, permitted in (((1, 1), False), ((1, 0), True), ((2, 1), True), ((3, 0), True),
                                  ((0, 0), False), ((2, 0), False), ((1, 2), False)):
            with self.subTest(values=values), patch.object(win, "_token_dwords", return_value=values) as query:
                if permitted:
                    win.require_standard_resume()
                else:
                    with self.assertRaises(manager.ManageError):
                        win.require_standard_resume()
                query.assert_called_once_with(18, 20)

    def test_existing_port_confirmation_names_all_choices_and_defaults_to_no(self):
        requested = {"app": 61172, "docling": 61173, "search": 61174}
        saved = {"app": 8765, "docling": 5001, "search": 8888}
        for answer in (6, 7):
            with patch.object(win, "_message_box", return_value=answer) as box:
                self.assertIs(win.confirm_existing_ports(r"D:\Research", requested, saved), answer == 6)
                text, flags = box.call_args.args
                self.assertEqual(flags, 0x124)
                for fragment in (r"D:\Research", "DocPin: requested 61172, saved 8765",
                                 "Document analysis: requested 61173, saved 5001", "Search: requested 61174, saved 8888"):
                    self.assertIn(fragment, text)

    def test_custom_handoff_reads_only_product_manifest_and_validates_typed_choices(self):
        default = {"app": 8765, "docling": 5001, "search": 8888}
        with patch.object(win.toolchain, "digest", return_value="c"*64) as digest:
            self.assertNotIn("settings", win.setup_handoff(None, default))
            self.assertIn("error", win.setup_handoff(r"..\relative", default))
            self.assertIn("error", win.setup_handoff(None, {**default, "app": True}))
            self.assertIn("error", win.setup_handoff(None, {**default, "search": 5001}))
            digest.assert_not_called()
            result = win.setup_handoff(None, {**default, "search": 61174})
            self.assertEqual(result["settings"]["search_port"], 61174)
            self.assertIsNone(result["settings"]["home"])
            digest.assert_called_once_with(Path(win.__file__).resolve().parents[2] / "docpin-release.json")
            digest.side_effect = OSError("fixture manifest unavailable")
            unavailable = win.setup_handoff(r"D:\Research", default)
            self.assertIn("Settings.cmd", unavailable["launcher"])
            self.assertIn("error", unavailable)
            self.assertNotIn("settings", unavailable)

    def test_only_yes_in_the_default_no_dialog_grants_consent(self):
        for response, expected in ((6, True), (7, False), (2, False), (1, None)):
            with self.subTest(response=response), patch.object(win, "_message_box", return_value=response) as box:
                if expected is None:
                    with self.assertRaises(manager.ManageError):
                        win.confirm_desktop_install(True)
                else:
                    self.assertIs(win.confirm_desktop_install(True), expected)
                message, flags = box.call_args.args
                self.assertEqual(flags, 0x124)
                for term in ("Docker Desktop", "analyze documents", "search", "WSL 2", "same Windows account",
                             "default browser", "Codex is closed", "previous Docker Desktop"):
                    self.assertIn(term, message)

    def test_process_token_uses_query_only_and_rejects_inconclusive_results(self):
        kernel, security = Mock(), Mock()
        kernel.GetCurrentProcess.return_value = 500
        def open_token(process, access, handle):
            self.assertEqual((process, access), (500, 8))
            handle._obj.value = 600
            return True
        security.OpenProcessToken.side_effect = open_token
        for flag, short, success in ((0, False, True), (1, False, True), (2, False, True),
                                     (0, True, True), (0, False, False)):
            def query(token, kind, data, size, length):
                self.assertEqual((token.value, kind), (600, 29))
                data._obj.value = flag
                length._obj.value = size - bool(short)
                return success
            security.GetTokenInformation.side_effect = query
            with self.subTest(flag=flag, short=short, success=success), ExitStack() as mocks:
                mocks.enter_context(patch.object(win.ctypes, "WinDLL", side_effect=[kernel, security], create=True))
                mocks.enter_context(patch.object(win.ctypes, "WinError", side_effect=OSError("query failed"), create=True))
                mocks.enter_context(patch.object(win.ctypes, "get_last_error", return_value=5, create=True))
                if success and not short and flag in (0, 1):
                    self.assertIs(win.is_app_container(), bool(flag))
                else:
                    with self.assertRaises((manager.ManageError, OSError)):
                        win.is_app_container()
            self.assertEqual(kernel.CloseHandle.call_args.args[0].value, 600)
            kernel.CloseHandle.assert_called_once()
            kernel.CloseHandle.reset_mock()


class Wsl(unittest.TestCase):
    def test_version_output_is_translated_and_utf16_or_utf8(self):
        for title, encoding in (("WSL 버전", "utf-16"), ("WSL version", "utf-8"), ("Version WSL", "utf-16-le")):
            output = (title + ": 2.1.5.0\r\nKernel: 6.1.2").encode(encoding)
            reply = subprocess.CompletedProcess([], 0, output, b"")
            with patch.dict(os.environ, SYSTEMROOT="system"), patch.object(win, "_ps_value", return_value="present"), \
                 patch.object(subprocess, "run", return_value=reply):
                self.assertEqual(win._wsl_version(), (2, 1, 5))
        with patch.dict(os.environ, SYSTEMROOT="system"), patch.object(win, "_ps_value", return_value="present"), \
             patch.object(subprocess, "run", return_value=
                subprocess.CompletedProcess([], 0, b"Windows 10.0.22631", b"")):
            with self.assertRaises(manager.ManageError):
                win._wsl_version()

    def test_absent_wsl_does_not_invoke_interactive_microsoft_stub(self):
        with patch.object(win, "_ps_value", return_value="absent"), patch.object(subprocess, "run") as child:
            self.assertIsNone(win._wsl_version())
            child.assert_not_called()

    def test_feature_probe_fails_closed(self):
        for value in ("", "4", "1\n2"):
            with patch.object(win, "_ps_value", return_value=value), self.assertRaises(manager.ManageError):
                win._vmp_enabled()

    def test_actions_and_restart_do_not_install_a_distro(self):
        tests = [
            (False, None, "install", [("wsl.exe", ("--install", "--no-distribution"))], True),
            (True, None, "install", [("wsl.exe", ("--install", "--no-distribution"))], False),
            (True, (2, 1, 4), "update", [("wsl.exe", ("--update",))], False),
            (False, (2, 2, 1), "install",
             [("dism.exe", ("/Online", "/Enable-Feature", "/FeatureName:VirtualMachinePlatform", "/All", "/NoRestart"))], True),
            (True, (2, 1, 5), None, [], False),
        ]
        for enabled, version, expected, commands, reboot in tests:
            with self.subTest(enabled=enabled, version=version), patch.object(win, "_vmp_enabled", return_value=enabled), \
                 patch.object(win, "_wsl_version", return_value=version), patch.object(win, "_native_elevated", return_value=False) as native:
                self.assertEqual(win.wsl_action(), expected)
                if expected:
                    self.assertEqual(win.prepare_wsl(expected), reboot)
                self.assertEqual([call.args for call in native.call_args_list], commands)

    def test_native_wsl_result_requires_os_success(self):
        for result, wants_restart in ((3010, True), (0, False), (1, None)):
            with patch.object(win, "run_ps", return_value=subprocess.CompletedProcess([], result, "", "")) as invoke:
                if wants_restart is None:
                    with self.assertRaises(manager.ManageError):
                        win._native_elevated("wsl.exe", ("--install", "--no-distribution"))
                else:
                    self.assertEqual(win._native_elevated("wsl.exe", ("--install", "--no-distribution")), wants_restart)
                script = invoke.call_args.args[0]
                self.assertIn("System32/wsl.exe", script)
                self.assertIn("-Verb RunAs", script)
                self.assertNotIn("--accept-license", script)

    def test_cancellation_during_dism_prevents_second_elevation(self):
        events = []
        def check():
            events.append("check")
            if "dism.exe" in events:
                raise manager.ManageError("cancelled")
        def completed(filename, args):
            events.append(filename)
            return False
        with patch.object(win, "_vmp_enabled", return_value=False), patch.object(win, "_wsl_version", return_value=(2, 1, 4)), \
             patch.object(win, "_native_elevated", side_effect=completed):
            with self.assertRaisesRegex(manager.ManageError, "cancelled"):
                win.prepare_wsl("install", check)
        self.assertEqual(events, ["check", "dism.exe", "check"])

    def test_cancelled_before_any_native_mutation(self):
        def cancelled():
            raise manager.ManageError("cancelled")
        for enabled, version, action in ((False, None, "install"), (False, (2, 1, 5), "install"),
                                         (True, (2, 1, 4), "update")):
            with self.subTest(enabled=enabled, version=version), patch.object(win, "_vmp_enabled", return_value=enabled), \
                 patch.object(win, "_wsl_version", return_value=version), patch.object(win, "_native_elevated") as native:
                with self.assertRaisesRegex(manager.ManageError, "cancelled"):
                    win.prepare_wsl(action, cancelled)
                native.assert_not_called()

    def test_security_context_and_boot_are_not_guessed(self):
        for fn, bad in ((win.user_sid, "a name"), (win.boot_id, "unavailable")):
            with patch.object(win, "_ps_value", return_value=bad), self.assertRaises(manager.ManageError):
                fn()

    def test_task_availability_uses_read_only_scheduler_calls(self):
        b = {"id": "a" * 32, "user": SID, "release": "c" * 64, "package_sha256": "d" * 64, "home": "approved",
             "ports": {"app": 8765, "docling": 5001, "search": 8888}, "expires_at": 123}
        for code, output, wanted in ((0, "", None), (0, '{"eligible":false}', {"eligible": False})):
            with patch.object(win, "run_ps", return_value=subprocess.CompletedProcess([], code, output, "")) as call:
                self.assertEqual(win._task(b, inspect=True), wanted)
                script = call.call_args.args[0]
                self.assertIn("GetTask(", script)
                self.assertNotIn("RegisterTask(", script)
                self.assertNotIn("DeleteTask(", script)
        with patch.object(win, "run_ps", return_value=subprocess.CompletedProcess([], 2, "", "")):
            with self.assertRaisesRegex(manager.ManageError, "different Windows task"):
                win._task(b, inspect=True)


def fixture_bundle(bundle, bootstrap: bytes):
    scripts = bundle / "app/scripts"
    scripts.mkdir(parents=True)
    for name in (".codex-plugin/plugin.json", "bootstrap/setup.ps1", "skills/setup/SKILL.md"):
        path = bundle / name
        path.parent.mkdir(parents=True)
        path.write_bytes(name.encode())
    files = ("server.py", "index.html", "package.json", ".pi/settings.json", "AGENTS.md", "scripts/run_local.py",
             "scripts/docpin_setup.py", "scripts/docpin_manage.py", "scripts/file_lock.py", "scripts/windows_process.py",
             "scripts/owned_process.py")
    for name in files:
        path = bundle / "app" / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(name.encode())
    item = {"sha256": hashlib.sha256(bootstrap).hexdigest(), "size": len(bootstrap),
            "format": "tar.gz", "executable": "python/python.exe"}
    (scripts / "docpin_toolchain.json").write_text(json.dumps({"platforms": {"win32-x64": {"python": item}}}))
    inventory = {p.relative_to(bundle / "app").as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in (bundle / "app").rglob("*") if p.is_file()}
    manifest = {"schema": 1, "data_schema": 1, "version": "0.1.44", "pi_version": "0.87.1", "product": "docpin",
                "files": inventory, "payload_sha256": manager.payload_digest(inventory)}
    manager.write_json(bundle / "docpin-release.json", manifest)
    return first_setup.verified_package(bundle)


class Resume(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.bundle = self.root / "plugin cache"
        self.home = self.root / "연구 '집' $5 & 20%"
        self.archive = self.root / "bootstrap.tar.gz"
        self.archive.write_bytes(b"test fixture for staging only")
        self.release = fixture_bundle(self.bundle, self.archive.read_bytes())
        self.request = {"id": "a" * 32, "user": SID, "release": self.release["payload_sha256"],
                        "package_sha256": self.release["package_sha256"],
                        "ports": {"app": 8765, "docling": 5001, "search": 8888}, "home": str(self.home),
                        "expires_at": int(time.time()) + 1800}
        self.stage = self.root / "user-data" / "DocPin First Setup" / self.request["id"]
        self.stack.enter_context(patch.object(win, "user_sid", return_value=SID))
        self.stack.enter_context(patch.object(win, "boot_id", return_value=BOOT))
        self.stack.enter_context(patch.object(win, "_stage_path", return_value=self.stage))
        self.stack.enter_context(patch.object(win.tempfile, "gettempdir", return_value=str(self.root / "volatile")))
        self.stack.enter_context(patch.object(win, "ps_command", return_value=r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"))
        self.task = self.stack.enter_context(patch.object(win, "_task"))

    def register(self):
        win.register_resume(self.home, self.bundle, self.release, self.request, self.archive)

    def observe_task(self):
        self.register()
        xml = ET.fromstring(self.task.call_args.args[1])
        self.task.return_value = {"eligible": True, "state": 3, "command": xml.findtext(".//{*}Command"),
                                  "arguments": xml.findtext(".//{*}Arguments")}
        return self.task.return_value

    def inspect_claim(self, transition):
        next_boot = str(int(BOOT) + 1)
        self.request.update(schema=1, phase="uninstall_restart", resume_registered=True, resume_count=0,
                            native_ui=True, boot=BOOT, open_browser=True, created_at=int(time.time()) - 1)
        live = self.observe_task()
        root = first_setup.toolchain.initialize(self.home)
        manager.write_json(root / "first-setup.json", self.request)
        win.boot_id.return_value = next_boot
        def claim():
            subprocess.run([sys.executable, "-B", "-c",
                            "import sys; from pathlib import Path\nwith Path(sys.argv[1]).open('xb') as f: f.write(sys.argv[2].encode('ascii'))",
                            str(self.stage / "claimed.1"), next_boot], check=True, timeout=8)
        if not transition:
            claim()
        samples, removals, changed = [], [], []
        def task(binding, xml=None, *, inspect=False):
            state = 4 if changed else 3
            if not inspect:
                removals.append(state)
                return None
            samples.append(state)
            if transition and not changed:
                # The genuine logon creates its file in a separate process
                # immediately after the scheduler sampled the old ready state.
                changed.append(True)
                claim()
            return {**live, "state": state}
        self.task.side_effect = task
        self.stack.enter_context(patch.object(first_setup, "user_key", return_value=SID))
        self.stack.enter_context(patch.object(first_setup.toolchain, "platform_key", return_value="win32-x64"))
        notice = self.stack.enter_context(patch.object(win, "notify_resume_result"))
        app = Mock(side_effect=AssertionError("an observer started the installer"))
        output = io.StringIO()
        def observe():
            with redirect_stdout(output):
                return first_setup.run(self.home, self.bundle, self.release, self.request["ports"], None,
                                       None, None, True, app, interactive=True)
        if transition:
            self.assertEqual(observe(), 0)
            result = json.loads(output.getvalue().splitlines()[-1])
            self.assertEqual((result["state"], result["request_id"]), ("setup_in_progress", self.request["id"]))
            self.assertEqual((samples, removals), ([3, 4], []))
            self.assertEqual((self.stage / "claimed.1").read_bytes(), next_boot.encode("ascii"))
            self.assertTrue((self.stage / "candidate.zip").exists())
            self.assertTrue(first_setup.read_request(root)["resume_registered"])
            notice.assert_called_once_with("setup_in_progress")
        else:
            with self.assertRaisesRegex(manager.ManageError, "continuation is unavailable"):
                observe()
            self.assertEqual((samples, removals), ([3], [3]))
            self.assertEqual(first_setup.read_request(root)["phase"], "failed")
            self.assertFalse(self.stage.exists())
            notice.assert_not_called()
        app.assert_not_called()

    def test_ready_observation_cannot_remove_a_new_running_claim(self):
        self.inspect_claim(True)

    def test_abandoned_claim_with_still_ready_task_is_unavailable(self):
        self.inspect_claim(False)

    def test_expiry_during_real_stage_inspection_removes_only_same_nonce(self):
        deadline = int(time.time()) + 2
        self.request.update(schema=1, phase="uninstall_restart", resume_registered=True, resume_count=0,
                            native_ui=True, boot=BOOT, open_browser=True, created_at=deadline-60, expires_at=deadline)
        self.observe_task()
        neighbour = self.stage.with_name("b" * 32)
        neighbour.mkdir()
        sentinel = neighbour / "keep"
        sentinel.write_bytes(b"different request")
        root = first_setup.toolchain.initialize(self.home)
        manager.write_json(root / "first-setup.json", self.request)
        inspect = win.resume_available
        def cross_deadline(request):
            time.sleep(max(0, deadline - time.time()) + .02)
            return inspect(request)
        self.stack.enter_context(patch.object(win, "resume_available", side_effect=cross_deadline))
        self.stack.enter_context(patch.object(first_setup, "user_key", return_value=SID))
        with redirect_stdout(io.StringIO()):
            result = first_setup.inspect_resume(self.home, self.release, self.request["ports"], self.request["id"])
        self.assertEqual((result["state"], result["request_id"]), ("expired", self.request["id"]))
        self.assertEqual(first_setup.read_request(root)["phase"], "expired")
        self.assertFalse(self.stage.exists())
        self.assertEqual(sentinel.read_bytes(), b"different request")

    def test_check_requires_live_bound_task_and_intact_archives(self):
        live = self.observe_task()
        self.assertTrue(win.resume_available(self.request))
        self.assertEqual(self.task.call_args.kwargs, {"inspect": True})
        for field, changed in (("eligible", False), ("command", "elsewhere"), ("arguments", "different")):
            with patch.dict(live, {field: changed}):
                self.assertFalse(win.resume_available(self.request))
        self.task.return_value = None
        self.assertFalse(win.resume_available(self.request))
        self.task.return_value = live
        for name in ("candidate.zip", "python.tar.gz", "request.json"):
            with self.subTest(file=name):
                p = self.stage / name
                saved = p.read_bytes()
                p.write_bytes(b"broken")
                self.assertFalse(win.resume_available(self.request))
                p.unlink()
                self.assertFalse(win.resume_available(self.request))
                p.write_bytes(saved)
        self.assertTrue(win.resume_available(self.request))

    def test_modified_hashes_inside_stage_cannot_authorize_replacement(self):
        self.observe_task()
        replaced = self.stage / "candidate.zip"
        replaced.write_bytes(b"different")
        cfg = self.stage / "request.json"
        manager.write_json(cfg, {**manager.read_json(cfg), "candidate_sha256": win.toolchain.digest(replaced)})
        self.assertFalse(win.resume_available(self.request))
        self.assertEqual(replaced.read_bytes(), b"different")

    def test_foreign_resource_is_kept_and_diagnosed(self):
        self.observe_task()
        unexpected = self.stage / "other-document"
        unexpected.write_bytes(b"untouched")
        for check in (win.resume_available, win.unregister_resume):
            with self.assertRaisesRegex(manager.ManageError, "unowned"):
                check(self.request)
            self.assertEqual(unexpected.read_bytes(), b"untouched")
            self.assertTrue((self.stage / "candidate.zip").is_file())
        unexpected.unlink()
        with self.assertRaisesRegex(manager.ManageError, "different setup"):
            win.resume_available({**self.request, "home": str(self.root / "different")})

    def test_abrupt_exit_or_expiry_cannot_report_an_unrecoverable_wait(self):
        live = self.observe_task()
        with patch.object(win.time, "time", return_value=self.request["expires_at"]):
            self.assertFalse(win.resume_available(self.request))
        (self.stage / "claimed.1").write_text(BOOT)
        self.assertFalse(win.resume_available(self.request))
        with patch.dict(live, {"state": 4}):
            self.assertTrue(win.resume_available(self.request))
        self.request.update(boot=BOOT, resume_count=1, phase="docker_installer")
        self.assertFalse(win.resume_available(self.request))
        self.request["phase"] = "docker_restart"
        with patch.dict(self.request, boot="잘못된 값"):
            self.assertFalse(win.resume_available(self.request))
        self.assertTrue(win.resume_available(self.request))
        (self.stage / "claimed.2").write_text("639001112223334449")
        self.assertFalse(win.resume_available(self.request))

    def test_exact_app_independent_of_cache_bootstrap_and_expiring_task(self):
        self.register()
        binding, xml = self.task.call_args.args
        task = ET.fromstring(xml)
        ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
        get = lambda key: task.findtext(".//t:" + key, namespaces=ns)
        self.assertEqual(get("UserId"), SID)
        self.assertEqual(get("LogonType"), "InteractiveToken")
        self.assertEqual(get("RunLevel"), "LeastPrivilege")
        self.assertEqual(get("MultipleInstancesPolicy"), "IgnoreNew")
        self.assertEqual(get("AllowStartOnDemand"), "false")
        self.assertEqual(get("DeleteExpiredTaskAfter"), "PT1M")
        self.assertTrue(get("EndBoundary").endswith("Z"))
        self.assertEqual(get("Source"), win._source(binding))
        text = get("Arguments")
        self.assertNotIn(str(self.home), text)
        self.assertNotIn(str(self.bundle), text)
        self.assertNotIn("ExecutionPolicy", text)
        self.assertNotIn("-Verb RunAs", text)
        self.assertNotIn("@ID@", text)
        self.assertIn("WindowsBuiltInRole]::Administrator", text)
        self.assertIn(win.toolchain.digest(self.stage / "request.json"), text)
        self.assertLess(text.index("Get-FileHash -LiteralPath $archive"), text.index("System32/tar.exe"))
        self.assertLess(text.index("Get-FileHash -LiteralPath $bundle"), text.index("ZipFile]::ExtractToDirectory"))
        self.assertLess(text.index("CreateNew"), text.index("Continuing your approved"))
        self.assertIn("'restart_pending'", text)
        config = json.loads((self.stage / "request.json").read_bytes())
        self.assertEqual(config["home"], str(self.home))
        self.assertEqual(config["package_sha256"], self.request["package_sha256"])
        self.assertEqual(config["candidate_sha256"], win.toolchain.digest(self.stage / "candidate.zip"))
        self.assertEqual(config["python_sha256"], win.toolchain.digest(self.stage / "python.tar.gz"))
        self.archive.unlink()
        self.assertEqual((self.stage / "python.tar.gz").read_bytes(), b"test fixture for staging only")
        with zipfile.ZipFile(self.stage / "candidate.zip") as saved:
            inventory = first_setup.plugin_files(self.bundle, self.release)
            self.assertEqual(set(saved.namelist()), set(inventory))
            self.assertEqual({name: hashlib.sha256(saved.read(name)).hexdigest() for name in saved.namelist()}, inventory)
            restored = self.root / "after-restart"
            saved.extractall(restored)
            self.assertEqual(first_setup.verified_package(restored), self.release)
            target = self.bundle / "app/scripts/docpin_setup.py"
            original = target.read_bytes()
            target.write_bytes(b"replaced cache")
            self.assertEqual(saved.read("app/scripts/docpin_setup.py"), original)

    def test_only_original_native_approval_adds_logon_notices_after_claim_checks(self):
        legacy = win._binding(self.request)
        self.assertNotIn("native_ui", legacy)
        xml = win._task_xml(legacy, "c" * 64, BOOT)
        self.assertNotIn("System.Windows.Forms", xml)
        self.request["native_ui"] = True
        live = self.observe_task()
        self.assertTrue(win.resume_available(self.request))
        self.assertTrue(json.loads((self.stage / "request.json").read_bytes())["native_ui"])
        body = live["arguments"].split('-Command "', 1)[1][:-1]
        self.assertNotIn('"', body)
        self.assertNotIn("@NATIVE", body)
        self.assertNotIn("YesNo", body)
        self.assertIn("Save your work and restart Windows again", body)
        self.assertIn("could not finish after the restart", body)
        self.assertLess(body.index("if (-not $claimed)"), body.index("System.Windows.Forms"))
        self.assertLess(body.index("Remove-DocPinTemporaryDirectory $work"), body.index("System.Windows.Forms"))
        self.assertNotEqual(win._source(legacy), win._source(win._binding(self.request)))

    def test_mismatch_and_cancellation_do_not_register(self):
        original_request = dict(self.request)
        for key, value in (("user", "S-1-5-18"), ("expires_at", 0), ("expires_at", int(time.time()) + 90000),
                           ("release", "0" * 64), ("package_sha256", None), ("package_sha256", "0" * 64),
                           ("home", str(self.root / "other")), ("id", "bad"),
                           ("ports", {"app": 8765, "docling": 8765, "search": 8888})):
            self.request = {**original_request, key: value}
            with self.subTest(key=key), self.assertRaises(manager.ManageError):
                self.register()
            self.task.assert_not_called()
        self.request = original_request
        self.archive.write_bytes(b"replaced private Python")
        with self.assertRaises(manager.ManageError):
            self.register()
        self.task.assert_not_called()
        self.assertFalse(self.stage.exists())

    def test_replaced_candidate_is_rejected_before_registering(self):
        (self.bundle / "app/server.py").write_bytes(b"changed")
        with self.assertRaises(manager.ManageError):
            self.register()
        self.task.assert_not_called()
        self.assertFalse(self.stage.exists())

    def test_outer_file_changes_do_not_inherit_app_only_consent(self):
        for name, replacement in (("skills/setup/SKILL.md", b"updated"), ("bootstrap/setup.ps1", None),
                                  ("extra.txt", b"added")):
            with self.subTest(name=name):
                path = self.bundle / name
                original = path.read_bytes() if path.exists() else None
                if replacement is None:
                    path.unlink()
                else:
                    path.write_bytes(replacement)
                self.assertEqual(manager.verify_bundle(self.bundle)["payload_sha256"], self.request["release"])
                with self.assertRaisesRegex(manager.ManageError, "package changed"):
                    self.register()
                self.task.assert_not_called()
                self.assertFalse(self.stage.exists())
                if original is None:
                    path.unlink()
                else:
                    path.write_bytes(original)

    def test_unique_staging_and_limited_idempotent_cleanup(self):
        self.register()
        xml = self.task.call_args.args[1]
        with self.assertRaises(FileExistsError):
            self.register()
        self.assertEqual(self.task.call_count, 1)
        self.assertEqual(self.task.call_args.args[1], xml)
        neighbour = self.stage.parent / "someone-else"
        neighbour.mkdir()
        win.unregister_resume(self.request)
        win.unregister_resume(self.request)
        self.assertTrue(neighbour.is_dir())
        self.assertFalse(self.stage.exists())
        self.assertEqual(self.task.call_count, 3)

    def test_changed_home_cannot_remove_another_request(self):
        self.register()
        with self.assertRaises(manager.ManageError):
            win.unregister_resume({**self.request, "home": str(self.root / "elsewhere")})
        self.assertTrue((self.stage / "request.json").exists())
        self.assertEqual(self.task.call_count, 1)

    def test_task_service_failure_cleans_prepared_files(self):
        self.task.side_effect = manager.ManageError("task registration refused")
        with self.assertRaises(manager.ManageError):
            self.register()
        self.assertFalse(self.stage.exists())

    def test_boot_and_target_are_bound_without_shared_task_names(self):
        self.assertNotEqual(win._source(self.request), win._source({**self.request, "home": str(self.root / "other")}))
        self.register()
        body = ET.fromstring(self.task.call_args.args[1]).findtext(".//{*}Arguments")
        self.assertIn("if ($boot -eq " + BOOT + ")", body)
        self.assertIn("$slot in 1,2", body)
        self.assertLess(body.index("if ($boot -eq"), body.index("CreateNew"))
        self.assertLess(body.index(SID), body.index("CreateNew"))


def scheduled_script(*, native_ui=False):
    binding = {"id": SCHEDULE_REQUEST_ID, "release": "a" * 64, "package_sha256": "d" * 64, "home": r"C:\DocPin",
               "ports": {"app": 8765, "docling": 5001, "search": 8888}, "user": SID,
               "expires_at": int(time.time()) + 1800, "native_ui": native_ui}
    with patch.dict(os.environ, SYSTEMROOT=r"C:\Windows"):
        xml = win._task_xml(binding, "c" * 64, BOOT)
    return ET.fromstring(xml).findtext(".//{*}Arguments").split('-Command "', 1)[1][:-1]


def temp_cleanup_wrappers():
    bootstrap = (ROOT / "plugins/docpin/docpin.ps1").read_text(encoding="utf-8")
    return ((bootstrap, "temporary", "exitCode"), (scheduled_script(), "work", "code"))


def cleanup_function(script):
    return re.search(r"^function Remove-DocPinTemporaryDirectory\([^\n]*\n.*?^\}", script, re.M | re.S).group()


class CleanupContract(unittest.TestCase):
    def test_both_owned_workspaces_use_the_same_literal_cleanup(self):
        outer, resumed = temp_cleanup_wrappers()
        self.assertEqual(cleanup_function(outer[0]), cleanup_function(resumed[0]))
        for script, variable, code in (outer, resumed):
            self.assertIn("Remove-DocPinTemporaryDirectory $" + variable, script.rsplit("} finally {", 1)[1])
            self.assertNotIn("Remove-Item -LiteralPath $" + variable, script)
            self.assertEqual(script.strip().splitlines()[-1], "exit $" + code)
        self.assertLess(outer[0].index("New-Item -ItemType Directory -Path $temporary"), outer[0].index("$exitCode = 1"))
        self.assertLess(resumed[0].index("$workCreated=$false"), resumed[0].index("-Path $work -ErrorAction Stop"))
        self.assertLess(resumed[0].index("-Path $work -ErrorAction Stop"), resumed[0].index("$workCreated=$true"))
        self.assertIn("if ($workCreated) { Remove-DocPinTemporaryDirectory $work }", resumed[0])


@unittest.skipUnless(os.name == "nt", "Windows PowerShell and NTFS are required")
class NativeTemporaryCleanup(unittest.TestCase):
    def setUp(self):
        self.stage = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(lambda: shutil.rmtree(self.extended(self.stage)))
        self.peer = self.stage / "outside"
        self.peer.mkdir()
        self.sentinel = self.peer / "keep.txt"
        self.sentinel.write_bytes(b"outside the owned temporary tree")

    @staticmethod
    def extended(path):
        value = str(path)
        if value.startswith("\\\\?\\"):
            return value
        return "\\\\?\\UNC\\" + value[2:] if value.startswith("\\\\") else "\\\\?\\" + value

    def junction(self, destination):
        # Windows junction creation under this account needs no symlink privilege.
        short = self.stage / "junction"
        result = win.run_ps("$null=New-Item -ItemType Junction -Path $env:DP_LINK -Target $env:DP_TARGET",
                            {"DP_LINK": str(short), "DP_TARGET": str(self.peer)})
        self.assertEqual(result.returncode, 0, result.stderr)
        os.replace(self.extended(short), self.extended(destination))

    def run_cleanup(self, wrapper, root, code=0, created=True):
        original, variable, status = wrapper
        final = original.rsplit("} finally {", 1)[1]
        cleanup = next(line.strip() for line in final.splitlines() if "Remove-DocPinTemporaryDirectory $" in line)
        script = (cleanup_function(original) + "\n$" + variable + "=$env:DP_WORK\n$" + status + "=[int]$env:DP_CODE\n"
                  "$workCreated=$env:DP_CREATED -eq '1'\n"
                  "try { ConvertTo-Json -Compress -InputObject @{ok=($" + status + " -eq 0);state='fixture'} }\n"
                  "finally { " + cleanup + " }\n" + final.strip().splitlines()[-1])
        return win.run_ps(script, {"DP_WORK": str(root), "DP_CODE": str(code), "DP_CREATED": "1" if created else "0"})

    def test_long_pycache_and_nested_junction_preserve_stdout_exit_and_other_files(self):
        for index, wrapper in enumerate(temp_cleanup_wrappers()):
            with self.subTest(variable=wrapper[1]):
                parent = self.stage / "AC/#!sandbox/Temp"
                folder = "연구 [A] & 'item' !percent%"
                name = "docpin-" + ("bootstrap-" if index == 0 else "resume-") + "1" * 32
                # The observed Codex bootstrap had a 175-character root and a
                # 262-character leaf. Keep a still longer scheduled-action case.
                base_length = len(str(parent / folder / name))
                wanted = 175 if index == 0 else 225
                root = parent / (folder + "x" * max(0, wanted - base_length)) / name
                leaf = root / "python/Lib/site-packages/pip/_internal/build_env/__pycache__/installer.cpython-314.pyc"
                self.assertEqual(len(str(leaf)), max(wanted, base_length) + 87)
                os.makedirs(self.extended(leaf.parent), exist_ok=True)
                Path(self.extended(leaf)).write_bytes(b"owned bytecode")
                self.junction(root / "linked")
                original_exit = 0 if index == 0 else 7
                result = self.run_cleanup(wrapper, root, original_exit)
                self.assertEqual(result.returncode, original_exit, result.stderr)
                self.assertEqual(json.loads(result.stdout.strip().splitlines()[-1])["ok"], original_exit == 0)
                self.assertFalse(os.path.lexists(self.extended(root)))
                self.assertEqual(self.sentinel.read_bytes(), b"outside the owned temporary tree")

    def test_junction_root_and_genuine_cleanup_failure(self):
        # The scheduled action's finally also runs when creation of its random
        # workspace fails. The exact cleanup call must leave a preexisting root alone.
        resume = temp_cleanup_wrappers()[1]
        self.assertEqual(self.run_cleanup(resume, self.peer, created=False).returncode, 0)
        self.assertTrue(self.sentinel.is_file())
        for wrapper in temp_cleanup_wrappers():
            with self.subTest(variable=wrapper[1]):
                root = self.stage / "owned"
                self.junction(root)
                self.assertEqual(self.run_cleanup(wrapper, root).returncode, 0)
                self.assertFalse(os.path.lexists(self.extended(root)))
                self.assertTrue(self.sentinel.is_file())
                root.mkdir()
                locked = root / "locked"
                locked.write_bytes(b"still in use")
                with locked.open("rb"):
                    result = self.run_cleanup(wrapper, root)
                self.assertNotEqual(result.returncode, 0)
                self.assertIs(json.loads(result.stdout.strip().splitlines()[-1])["ok"], False)
                self.assertTrue(locked.is_file())
                self.assertEqual(self.run_cleanup(wrapper, root).returncode, 0)
                self.assertFalse(root.exists())


@unittest.skipUnless(os.name == "nt" or shutil.which("pwsh"), "PowerShell is required")
class WindowsParser(unittest.TestCase):
    def test_shell_syntax_and_exact_child_receipts(self):
        # Parse only; never register a task, start WSL or run setup in packaging CI.
        body = scheduled_script()
        native_body = scheduled_script(native_ui=True)
        script = ("$tokens=$null; $errors=$null; "
                  "$null=[Management.Automation.Language.Parser]::ParseInput($env:DOCPIN_QA_SCRIPT,[ref]$tokens,[ref]$errors); "
                  "if ($errors.Count) { $errors | ForEach-Object { Write-Output $_.Message }; exit 1 }")
        def run(script, env):
            if os.name == "nt":
                return win.run_ps(script, env)
            return subprocess.run([shutil.which("pwsh"), "-NoProfile", "-NonInteractive", "-Command", script],
                                  capture_output=True, text=True, env={**os.environ, **env}, timeout=30)
        for task_body in (body, native_body):
            result = run(script, {"DOCPIN_QA_SCRIPT": task_body})
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        outcome = body.split("    $code=$LASTEXITCODE\n", 1)[1].split("\n} finally {", 1)[0]
        host = {"ok": True, "state": "restart_pending", "request_id": SCHEDULE_REQUEST_ID}
        cases = [
            (host, 0, 1, [0, True]),
            (host, 1, 1, [1, False]), (host, 0, 2, [1, False]),
            ({**host, "ok": "true"}, 0, 1, [1, False]), ({**host, "state": ["restart_pending"]}, 0, 1, [1, False]),
            ([host], 0, 1, [1, False]), ({**host, "request_id": "wrong"}, 0, 1, [1, False]),
            ({**host, "state": "opened_in_browser"}, 0, 2, [0, False]), ("incomplete", 0, 1, [1, False]),
        ]
        rows = [{"line": json.dumps(response), "code": code, "slot": slot} for response, code, slot, _ in cases]
        script = ("$values=foreach ($row in (ConvertFrom-Json $env:DOCPIN_QA_ROWS)) { "
                  "$pending=$false; $code=$row.code; $slot=$row.slot; $lastLine=$row.line; try {\n" + outcome +
                  "\n} catch { $pending=$false; $code=1 }; [pscustomobject]@{code=$code;pending=$pending} }; "
                  "ConvertTo-Json -InputObject @($values) -Compress")
        result = run(script, {"DOCPIN_QA_ROWS": json.dumps(rows)})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([[r["code"], r["pending"]] for r in json.loads(result.stdout)], [c[3] for c in cases])


if __name__ == "__main__":
    unittest.main()
