"""First-setup decisions through the real setup dispatcher and on-disk journal.

The OS installer, browser and application launcher are test doubles here;
native first-install qualification runs separately against the sealed ZIP.
"""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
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
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = setup.main(["--home", str(self.home), *args])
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
        for action in ("setup", "install", "update", "prepare", "doctor", "status", "rollback"):
            self.assertEqual(self.command(action)[0], 0, action)
        self.assertEqual(self.command("update", "--docker-decision", "install", "--request-id", "e"*32)[0], 1)
        self.assertEqual(self.app.call_count, 7)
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
