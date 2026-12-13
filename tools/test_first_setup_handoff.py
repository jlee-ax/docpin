"""Check the Windows installer's fixed entry points and native settings reader."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


PLUGIN = Path(__file__).resolve().parents[1] / "plugins" / "docpin"
sys.path.insert(0, str(PLUGIN / "app/scripts"))
import docpin_manage as manager
import docpin_setup as setup
import docpin_setup_windows as windows


class WindowsEntry(unittest.TestCase):
    def test_file_explorer_launch_uses_only_packaged_setup(self):
        for filename, switch in (("DocPin Setup.cmd", "-InteractiveSetup"),
                                 ("DocPin Setup with Settings.cmd", "-SelectSetupSettings")):
            with self.subTest(filename=filename):
                data = (PLUGIN / filename).read_bytes()
                self.assertNotIn(b"\n", data.replace(b"\r\n", b""))
                lines = data.decode("ascii").splitlines()
                native = [line for line in lines if "powershell.exe" in line.lower()]
                self.assertEqual(native, [
                    '"%SystemRoot%\\System32\\WindowsPowerShell\\v1.0\\powershell.exe" '
                    '-NoLogo -NoProfile -STA -ExecutionPolicy RemoteSigned '
                    '-File "%~dp0docpin.ps1" -Action setup ' + switch])
                self.assertIn("setlocal DisableDelayedExpansion", lines)
                self.assertFalse(any("%*" in item or "%1" in item for item in lines))
                self.assertEqual(lines[-1], "exit /b %DocPinResult%")


class ExistingWindowsSetup(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.root / "existing"
        self.saved_ports = {"app": 62172, "docling": 62173, "search": 62174}
        self.requested_ports = {"app": 61172, "docling": 61173, "search": 61174}
        release = {"version": "0.1.44", "payload_sha256": "b" * 64}
        key = "0.1.44-" + "b" * 16
        self.owner = "a" * 32
        manager.write_json(self.home / "installation.json", {
            "schema": 1, "product": "docpin", "installation_id": self.owner, "ports": self.saved_ports,
            "current": {**release, "key": key}})
        self.instance = "c" * 32
        manager.write_json(self.home / "run/runtime.json", {"instance_id": self.instance, "installation_id": self.owner,
                          "version": "0.1.44", "release_key": key})
        self.enterContext(manager.locked(self.home / "run/supervisor.lock"))
        self.journal = self.home / "run/window.json"
        manager.write_json(self.journal, {"phase": "prepared"})
        self.mock(windows, "is_app_container", return_value=False)
        self.choose = self.mock(windows, "confirm_existing_ports", return_value=True)
        self.failure = self.mock(windows, "notify_failure")
        self.resume_notice = self.mock(windows, "notify_resume_result")
        self.mock(setup.toolchain, "platform_key", return_value="win32-x64")
        self.mock(setup.toolchain, "docker_environment", return_value={})
        self.mock(setup, "remember_home")
        self.health = self.mock(manager, "request_json", return_value={
            "runtime": {"installation_id": self.owner, "instance_id": self.instance, "version": "0.1.44"}})
        self.prep = self.mock(setup, "prepare_install", return_value={"release": release, "journal": self.journal,
                              "env": {"DOCPIN_MANAGED_PYTHON": sys.executable}})
        self.run = self.mock(setup.subprocess, "run", return_value=subprocess.CompletedProcess([], 0))
        self.browser = self.mock(setup.webbrowser, "open", return_value=True)

    def mock(self, target, name, **values):
        return self.enterContext(patch.object(target, name, **values))

    def start(self, ports):
        output, error = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(error):
            code = setup.main(["--home", str(self.home), "setup", "--interactive-setup",
                               "--port", str(ports["app"]), "--docling-port", str(ports["docling"]),
                               "--search-port", str(ports["search"])])
        return code, [json.loads(line) for line in output.getvalue().splitlines() if line], error.getvalue()

    def test_custom_port_disagreement_is_decided_before_update(self):
        before = (self.home / "installation.json").read_bytes()
        self.choose.return_value = False
        code, output, _ = self.start(self.requested_ports)
        self.assertEqual((code, output[-1]["state"]), (0, "cancelled"))
        self.choose.assert_called_once_with(self.home, self.requested_ports, self.saved_ports)
        for operation in (self.prep, self.run, self.browser, self.health, self.failure):
            operation.assert_not_called()
        self.assertEqual((self.home / "installation.json").read_bytes(), before)

        self.choose.return_value = True
        code, output, error = self.start(self.requested_ports)
        self.assertEqual((code, output[-1]["state"]), (0, "opened_in_browser"), error)
        self.assertEqual(output[-1]["url"], "http://127.0.0.1:62172/")
        self.prep.assert_not_called()
        self.assertEqual(self.run.call_count, 1)
        self.assertEqual(self.run.call_args.args[0][-1], "start")
        self.assertIn(str(self.home / "control/docpin_manage.py"), self.run.call_args.args[0])
        self.assertNotIn("--open", self.run.call_args_list[-1].args[0])
        self.browser.assert_called_once_with(output[-1]["url"])
        self.assertEqual(manager.read_json(self.journal)["phase"], "complete")
        self.assertEqual((self.home / "installation.json").read_bytes(), before)

    def test_browser_failure_keeps_running_app_and_shows_verified_address(self):
        self.browser.return_value = False
        code, _, error = self.start(self.saved_ports)
        self.assertEqual(code, 1)
        self.assertIn("http://127.0.0.1:62172/", error)
        self.choose.assert_not_called()
        self.failure.assert_called_once()
        self.assertIn("http://127.0.0.1:62172/", str(self.failure.call_args.args[0]))
        self.assertEqual(manager.read_json(self.journal)["phase"], "window_failed")
        self.assertFalse(any("rollback" in call.args[0] for call in self.run.call_args_list))

    def test_second_window_during_activation_does_not_update_or_prompt(self):
        with setup.first_setup.native_setup_window(self.home) as owns_window:
            self.assertTrue(owns_window)
            code, output, error = self.start(self.requested_ports)
        self.assertEqual((code, output[-1]["state"]), (0, "setup_window_active"), error)
        for operation in (self.choose, self.prep, self.run, self.browser):
            operation.assert_not_called()

    def test_other_instance_cannot_receive_a_browser_handoff(self):
        self.health.return_value["runtime"]["instance_id"] = "d" * 32
        code, _, _ = self.start(self.saved_ports)
        self.assertEqual(code, 1)
        self.browser.assert_not_called()
        self.failure.assert_called_once()
        self.assertEqual(manager.read_json(self.journal)["phase"], "window_failed")


@unittest.skipUnless(os.name == "nt", "requires Windows PowerShell and Windows file paths")
class NativeSettings(unittest.TestCase):
    def test_settings_preserve_explicit_choices_and_cannot_authorize_installation(self):
        import ctypes
        from ctypes import wintypes

        manifest = hashlib.sha256((PLUGIN / "docpin-release.json").read_bytes()).hexdigest()
        script = (PLUGIN / "docpin.ps1").read_text(encoding="utf-8")
        parser = re.search(r"^function Read-DocPinSetupSettings\([^\n]*\n.*?^\}", script, re.M | re.S).group()
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            good = {"schema": 1, "release_manifest_sha256": manifest, "home": str(root / "연구 [A] & notes"),
                    "port": 61172, "docling_port": 61173, "search_port": 61174}
            accepted = [good, {**good, "home": None}]
            rejected = [{**good, "schema": True}, {**good, "schema": "1"}, {**good, "port": True},
                        {**good, "port": 1023}, {**good, "docling_port": 65536},
                        {**good, "search_port": good["port"]}, {**good, "home": "..\\elsewhere"},
                        {**good, "home": r"\\server\share"}, {**good, "home": str(root) + "\nmisleading text"},
                        {**good, "release_manifest_sha256": "f" * 64}, {**good, "docker_decision": "install"},
                        {k: v for k, v in good.items() if k != "home"}]
            long_dir = root.resolve() / "Directory with a Windows short name"
            long_dir.mkdir()
            short_path = ctypes.WinDLL("kernel32", use_last_error=True).GetShortPathNameW
            short_path.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
            short_path.restype = wintypes.DWORD
            buffer = ctypes.create_unicode_buffer(32768)
            length = short_path(str(long_dir), buffer, len(buffer))
            if not length:
                raise ctypes.WinError(ctypes.get_last_error())
            self.assertLess(length, len(buffer))
            short_dir = Path(buffer.value)
            self.assertTrue(short_dir.samefile(long_dir))
            leaf = "연구 [A] & notes"
            accepted.extend({**good, "home": str(path)} for path in (long_dir / leaf, short_dir / leaf, short_dir))
            for tail in (r"\.\leaf", r"\..\leaf", r"\\leaf", "/leaf", r"\ending. \leaf", r"\ending."):
                rejected.append({**good, "home": str(short_dir) + tail})
            if short_dir != long_dir:  # Volumes with 8.3 names disabled can return the original path.
                target = root / "junction target"
                target.mkdir()
                junction = long_dir / "link"
                made = windows.run_ps("$null=New-Item -ItemType Junction -Path $env:DP_LINK -Target $env:DP_TARGET",
                                      {"DP_LINK": str(junction), "DP_TARGET": str(target)})
                self.assertEqual(made.returncode, 0, made.stderr)
                (long_dir / "regular-file").write_bytes(b"keep")
                for relative in (Path("link") / leaf, Path("regular-file"), Path("GHOST~1") / leaf):
                    rejected.append({**good, "home": str(short_dir / relative)})
            cases = accepted + rejected
            for i, options in enumerate(cases):
                (root / f"{i:02}.json").write_text(json.dumps(options, ensure_ascii=False), encoding="utf-8")
            body = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$items=foreach ($file in @(Get-ChildItem -LiteralPath $env:DOCPIN_QA_SETTINGS -Filter '*.json' | Sort-Object Name)) {
    try {
        $result=Read-DocPinSetupSettings $file.FullName $env:DOCPIN_QA_MANIFEST
        [pscustomobject]@{accepted=$true;settings=$result}
    } catch { [pscustomobject]@{accepted=$false;error=$_.Exception.Message} }
}
ConvertTo-Json -InputObject @($items) -Depth 4 -Compress
"""
            ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            proc = subprocess.run([str(ps), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", parser + body],
                                  env={**os.environ, "DOCPIN_QA_SETTINGS": str(root), "DOCPIN_QA_MANIFEST": manifest},
                                  capture_output=True, timeout=25, encoding="utf-8", errors="replace")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            rows = json.loads(proc.stdout)
            self.assertEqual([r["accepted"] for r in rows], [True] * len(accepted) + [False] * len(rejected), rows)
            self.assertEqual([r["settings"] for r in rows[:len(accepted)]], accepted)
            self.assertFalse((long_dir / leaf).exists())
            if short_dir != long_dir:
                self.assertTrue(junction.is_junction())
                self.assertEqual(list(target.iterdir()), [])
                self.assertEqual((long_dir / "regular-file").read_bytes(), b"keep")


if __name__ == "__main__":
    unittest.main()
