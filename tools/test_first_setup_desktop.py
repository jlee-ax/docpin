"""Offline first-setup prerequisite checks. No host engine or OS installer is used."""
from contextlib import ExitStack, nullcontext, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path, PureWindowsPath
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins/docpin/app/scripts"
sys.path.insert(0, str(SCRIPTS))
import docpin_docker_desktop as desktop
import docpin_first_setup as first
import docpin_setup as setup
import docpin_setup_windows as windows
from docpin_manage import ManageError


def command_result(code=0, stdout="", stderr=""):
    return subprocess.CompletedProcess([], code, stdout, stderr)


class DesktopProbeChecks(unittest.TestCase):
    def probe(self, *, endpoint="unix:///var/run/docker.sock", context="default", env=None,
              info=None, compose="2.20.0", installed=True, cli=True, markers=False):
        reads = []
        replies = {
            ("context", "inspect"): command_result(stdout=endpoint),
            ("context", "show"): command_result(stdout=context),
            ("info",): info or command_result(stdout=json.dumps({"OSType": "linux", "ServerVersion": "29.5.2"})),
            ("compose", "version"): command_result(stdout=compose),
        }

        def query(argv, env, timeout=12):
            args = argv[1:]
            while args and args[0] in {"--host", "--context", "-H"}:
                args = args[2:]
            for prefix, result in replies.items():
                if tuple(args[:len(prefix)]) == prefix:
                    reads.append(prefix)
                    return result
            self.fail(f"Unexpected Docker operation: {args}")

        with ExitStack() as stack:
            stack.enter_context(patch.object(desktop.toolchain, "docker_environment",
                                            side_effect=lambda passed: {"PATH": "/unit-test", **passed}))
            stack.enter_context(patch.object(desktop, "query", side_effect=query))
            stack.enter_context(patch.object(desktop, "desktop_app",
                                            return_value=Path("/test/Docker.app") if installed else None))
            stack.enter_context(patch.object(desktop, "windows_installer_running", return_value=False))
            stack.enter_context(patch.object(desktop.shutil, "which", return_value="/test/docker" if cli else None))
            stack.enter_context(patch.object(desktop, "other_docker_settings", return_value=markers))
            result = desktop.probe(env or {})
        return result, reads

    def test_missing_requires_no_cli_no_installed_desktop_no_docker_state(self):
        for installed, markers, state in ((False, False, "missing"), (False, True, "unavailable"),
                                          (True, False, "stopped"), (True, True, "unavailable")):
            with self.subTest(installed=installed, markers=markers):
                result, reads = self.probe(cli=False, installed=installed, markers=markers)
                self.assertEqual((result.state, reads), (state, []))

    def test_uninstalled_desktop_preferences_and_active_remote_context(self):
        # Model the file left by a Docker uninstall. Never inspect the account's CLI settings.
        with tempfile.TemporaryDirectory() as stage:
            config = Path(stage)
            settings = config / "config.json"
            original_exists = Path.exists
            original_stat = Path.stat
            def exists(path):
                return original_exists(path) if path == settings else False
            def stat_fixture(path):
                if path == settings:
                    return original_stat(path)
                raise FileNotFoundError(path)
            with patch.object(Path, "exists", autospec=True, side_effect=exists), patch.object(Path, "stat", stat_fixture):
                for contents, expected in (("{}", False), ('{"currentContext":"desktop-linux"}', False),
                                           ('{"currentContext":"outside"}', True), ("broken", True)):
                    with self.subTest(contents=contents):
                        settings.write_text(contents)
                        self.assertEqual(desktop.other_docker_settings({"DOCKER_CONFIG": str(config)}), expected)
                self.assertTrue(desktop.other_docker_settings({"DOCKER_CONTEXT": "outside"}))

    def test_remote_host_never_queries_engine(self):
        for uri in ("tcp://127.0.0.1:2375", "ssh://builder", "npipe:////elsewhere/pipe/docker_engine"):
            with self.subTest(uri=uri):
                state, reads = self.probe(env={"DOCKER_HOST": uri})
                self.assertEqual((state.state, reads), ("unavailable", []))

    def test_selected_context_wins_over_host_and_remote_ends_at_inspection(self):
        result, reads = self.probe(endpoint="ssh://elsewhere", env={"DOCKER_CONTEXT": "research",
                                                                    "DOCKER_HOST": "unix:///var/run/docker.sock"})
        self.assertEqual(result.state, "unavailable")
        self.assertNotIn(("info",), reads)
        result, reads = self.probe(endpoint="unix:///private/test.sock", installed=False,
                                   env={"DOCKER_CONTEXT": "lab", "DOCKER_HOST": "ssh://ignored"})
        self.assertEqual(result.state, "ready")
        self.assertIn(("info",), reads)

    def test_healthy_alternative_local_engine_is_reused_without_desktop(self):
        for endpoint in ("unix:///tmp/my-engine.sock", "npipe:////./pipe/my-engine"):
            with self.subTest(endpoint=endpoint):
                result, reads = self.probe(installed=False, endpoint=endpoint, context="lab", compose="v5.3.0")
                self.assertEqual((result.state, result.compose, result.version), ("ready", "v5.3.0", "29.5.2"))
                self.assertIn(("compose", "version"), reads)

    def test_context_switched_after_inspection_stays_local_through_start(self):
        # The simulated Docker context file changes as soon as its original
        # endpoint is read. Every subsequent native command resolves its target
        # just like the CLI (named context takes precedence over DOCKER_HOST).
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            stage = Path(tmp).resolve()
            local = "unix:///test/local.sock"
            contexts = stage / "contexts.json"
            contexts.write_text(json.dumps({"lab": local}))
            env = {"PATH": str(stage), "DOCKER_CONTEXT": "lab", "DOCKER_HOST": "ssh://ignored",
                   "DOCPIN_MANAGED_PYTHON": str(stage / "python")}
            original = dict(env)
            binary = str(stage / "docker")
            invocations = []
            services = {s: {"image": "example/" + s + "@sha256:" + "a" * 64} for s in ("docling", "search")}

            def dispatch(argv, *, env, **unused):
                selected = (json.loads(contexts.read_text())[env["DOCKER_CONTEXT"]]
                            if env.get("DOCKER_CONTEXT") else env.get("DOCKER_HOST"))
                if argv[0] == binary and argv[1:3] == ["context", "inspect"]:
                    self.assertEqual(selected, local)
                    contexts.write_text(json.dumps({"lab": "ssh://remote-after-inspection"}))
                    return command_result(stdout=selected)
                self.assertEqual(selected, local, "This command would address the newly selected remote engine")
                self.assertNotIn("DOCKER_CONTEXT", env)
                if argv[0] != binary:
                    self.assertEqual(argv[0], original["DOCPIN_MANAGED_PYTHON"])
                    action = argv[argv.index("--home") + 2]
                    self.assertIn(action, ("install", "start"))
                    invocations.append(action)
                    return command_result()
                invocations.append(argv[1])
                if argv[1] == "info":
                    return command_result(stdout='{"OSType":"linux","ServerVersion":"29.5.2"}')
                if argv[1:3] == ["compose", "version"]:
                    return command_result(stdout="2.20.0")
                if argv[1] == "compose" and "config" in argv:
                    return command_result(stdout=json.dumps({"services": services}))
                if argv[1:3] == ["image", "inspect"]:
                    return command_result(1)
                if argv[1] == "pull":
                    return command_result()
                self.fail(f"Unexpected command {argv[1:]}")

            release = {"version": "0.1.44", "payload_sha256": "c" * 64, "pi_version": "0.87.1"}
            stack.enter_context(patch.object(setup.manager, "verify_bundle", return_value=release))
            stack.enter_context(patch.object(setup.manager, "host_environment", return_value=env))
            stack.enter_context(patch.object(setup.manager, "check_ports"))
            stack.enter_context(patch.object(setup.toolchain, "docker_environment", side_effect=dict))
            stack.enter_context(patch.object(setup.toolchain, "prepare"))
            stack.enter_context(patch.object(setup.toolchain, "environment", return_value=env))
            stack.enter_context(patch.object(setup.toolchain, "load_spec"))
            stack.enter_context(patch.object(setup, "prepare_pi", return_value={"version": "0.87.1"}))
            stack.enter_context(patch.object(setup, "remember_home"))
            stack.enter_context(patch.object(setup, "event"))
            stack.enter_context(patch.object(desktop.shutil, "which", return_value=binary))
            stack.enter_context(patch.object(subprocess, "run", side_effect=dispatch))
            args = SimpleNamespace(action="setup", port=8401, docling_port=8402, search_port=8403,
                                   open=False, bootstrap_archive=None)
            self.assertEqual(setup.run_managed_action(args, stage / "home", stage / "bundle", fresh=True), 0)
            self.assertEqual(invocations,
                             ["info", "compose", "compose", "image", "pull", "image", "pull", "install", "start"])
            self.assertEqual(env, original)

    def test_compose_minimum_and_linux_type(self):
        for version, expected in (("2.19.99", "unavailable"), ("2.20.0", "ready"), ("2.20.0+ds", "ready"),
                                  ("1.29.2", "unavailable"), ("", "unavailable"), ("unknown", "unavailable")):
            with self.subTest(version=version):
                self.assertEqual(self.probe(compose=version)[0].state, expected)
        result, reads = self.probe(info=command_result(stdout='{"OSType":"windows"}'))
        self.assertEqual(result.state, "unavailable")
        self.assertNotIn(("compose", "version"), reads)

    def test_only_an_inactive_desktop_endpoint_allows_start(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=home))
        sock = ("npipe:////./pipe/dockerDesktopLinuxEngine" if desktop.os.name == "nt"
                else "unix://" + str(home / ".docker/run/docker.sock"))
        refused = command_result(1, stderr="Cannot connect to the Docker daemon: connection refused")
        denied = command_result(1, stderr="Cannot connect to the Docker daemon: permission denied")
        for ctx, endpoint, error, installed, expected in (
                ("desktop-linux", sock, refused, True, "stopped"),
                ("desktop-linux", sock, denied, True, "unavailable"),
                ("other", sock, refused, True, "unavailable"),
                ("desktop-linux", sock, refused, False, "unavailable"),
                ("desktop-linux", "unix:///custom/alternative.sock", refused, True, "unavailable"),
                ("default", "unix:///custom/alternative.sock", refused, True, "unavailable")):
            with self.subTest(context=ctx, endpoint=endpoint, error=error.stderr, installed=installed):
                result, _ = self.probe(endpoint=endpoint, context=ctx, info=error, installed=installed)
                self.assertEqual(result.state, expected)

    @unittest.skipIf(sys.platform == "win32", "Tests POSIX socket aliases")
    def test_default_socket_symlink_to_an_alternate_engine(self):
        system = Path("/var/run/docker.sock")
        target = Path("/alternate-engine/docker.sock")
        with patch.object(Path, "is_symlink", autospec=True, side_effect=lambda path: path == system), \
                patch.object(Path, "resolve", autospec=True, side_effect=lambda path: target if path == system else path):
            self.assertFalse(desktop.desktop_endpoint("unix:///var/run/docker.sock"))


class WindowsUninstallChecks(unittest.TestCase):
    uninstall_key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Docker Desktop"
    session_manager = r"SYSTEM\CurrentControlSet\Control\Session Manager"
    stems = ("Docker Desktop Installer.exe", "Docker.Core.dll", "Newtonsoft.Json.dll", "NLog.dll")

    def setUp(self):
        self.enterContext(patch.object(windows, "require_standard_resume"))
        self.stage = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.user = self.stage / "LocalAppData/Programs/DockerDesktop"
        self.system = self.stage / "Program Files/Docker/Docker"
        self.env = {"LOCALAPPDATA": str(self.stage / "LocalAppData"), "PROGRAMFILES": str(self.stage / "Program Files"),
                    "PATH": str(self.stage), "DOCKER_CONFIG": str(self.stage / "cli-config")}
        self.win = SimpleNamespace(**{**vars(os), "name": "nt", "environ": self.env})
        self.enterContext(patch.object(desktop, "os", self.win))
        self.enterContext(patch.object(desktop.toolchain, "os", self.win))
        self.enterContext(patch.object(desktop.toolchain, "sys", SimpleNamespace(platform="win32")))
        self.pending = {}
        self.keys = {("machine", self.session_manager): self.pending}

        def open_key(hive, name):
            if (hive, name) not in self.keys:
                raise FileNotFoundError(name)
            value = self.keys[hive, name]
            if isinstance(value, OSError):
                raise value
            return nullcontext(value)

        def install_location(value, name):
            if isinstance(value, dict):
                if name not in value:
                    raise FileNotFoundError(name)
                return value[name]
            self.assertEqual(name, "InstallLocation")
            if value is None:
                raise FileNotFoundError(name)
            return str(value), 1

        registry = SimpleNamespace(HKEY_CURRENT_USER="user", HKEY_LOCAL_MACHINE="machine", REG_SZ=1, REG_MULTI_SZ=7,
                                   OpenKey=open_key, QueryValueEx=install_location)
        self.enterContext(patch.dict(sys.modules, {"winreg": registry}))
        def fixture_path(value):
            if str(value).startswith("\\\\.\\pipe\\"):
                return self.stage / str(value).rsplit("\\", 1)[1]
            return Path(value)
        self.enterContext(patch.object(desktop, "Path", side_effect=fixture_path))
        self.ps = self.enterContext(patch.object(desktop, "run_ps", return_value=command_result()))
        self.enterContext(patch.object(desktop.shutil, "which", return_value=None))
        self.enterContext(patch.object(desktop, "query", side_effect=AssertionError("unexpected Docker CLI query")))

    def retired_files(self, root):
        retired = root / "tmp-delete"
        retired.mkdir(parents=True)
        files = []
        for i, stem in enumerate(self.stems):
            suffix = "26e96b42297143149e08725a229f8e0b" if i == 0 else f"{i:032x}"
            file = retired / f"{stem}.{suffix}"
            file.write_bytes(stem.encode())
            files.append(file)
        return files

    def test_closed_official_uninstaller_reaches_real_consent_and_preserves_the_four_files(self):
        # Windows 11, 4.97.0 official all-users uninstall: no user install,
        # registration, service, pipe or pending rename. Its four retired files persist.
        files = self.retired_files(self.system)
        original = {p: p.read_bytes() for p in files}
        self.enterContext(patch.object(first.manager, "host_environment", return_value=self.env))
        self.enterContext(patch.object(first.manager, "check_ports"))
        self.enterContext(patch.object(first.toolchain, "platform_key", return_value="win32-x64"))
        self.enterContext(patch.object(first, "user_key", return_value="fixture owner"))
        install = self.enterContext(patch.object(desktop, "install_desktop"))
        app = Mock(side_effect=AssertionError("application install before consent"))
        home = self.stage / "DocPin"
        release = {"payload_sha256": "a" * 64, "package_sha256": "b" * 64}
        ports = {"app": 8765, "docling": 5001, "search": 8888}
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(first.run(home, self.stage, release, ports, None, None, None, False, app), 0)
        result = json.loads(output.getvalue().splitlines()[-1])
        self.assertEqual((result["state"], result["platform"]), ("docker_consent_required", "win32-x64"))
        self.assertEqual(first.read_request(first.toolchain.tools_home(home))["phase"], "awaiting_consent")
        self.assertEqual({p: p.read_bytes() for p in files[0].parent.iterdir()}, original)
        self.assertFalse(self.user.exists())
        # If the installer is now running, even the matching affirmative reply stops.
        self.ps.return_value = command_result(2)
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(ManageError, "close the running"):
            first.run(home, self.stage, release, ports, None, "install", result["request_id"], False, app)
        install.assert_not_called()
        app.assert_not_called()

    def test_empty_roots_registration_service_and_live_installer(self):
        self.user.mkdir(parents=True)
        self.system.mkdir(parents=True)
        self.assertEqual(desktop.probe(self.env).state, "missing")
        self.assertIn("GetProcessesByName('Docker Desktop Installer')", self.ps.call_args.args[0])
        for hive, key in (("user", self.uninstall_key), ("machine", self.uninstall_key),
                          ("machine", r"SYSTEM\CurrentControlSet\Services\com.docker.service"),
                          ("machine", r"SYSTEM\CurrentControlSet\Services\docker")):
            with self.subTest(hive=hive, key=key), patch.dict(self.keys, {(hive, key): None}):
                with self.assertRaises(ManageError):
                    desktop.probe(self.env)
        self.ps.return_value = command_result(2)
        self.assertEqual(desktop.probe(self.env).state, "unavailable")
        self.ps.return_value = command_result(1)
        with self.assertRaises(ManageError):
            desktop.probe(self.env)

    def test_residue_does_not_mask_foreign_pipe_or_remote_context(self):
        self.retired_files(self.system)
        for extra in ({"DOCKER_HOST": "ssh://remote"}, {"DOCKER_CONTEXT": "other"}):
            self.assertEqual(desktop.probe({**self.env, **extra}).state, "unavailable")
        real_stat = Path.stat
        for absent_in_fixture in ("cli-config/config.json", "docker_engine", "dockerDesktopLinuxEngine"):
            def denied(path, *args, **kwargs):
                if path == self.stage / absent_in_fixture:
                    raise PermissionError("fixture ACL")
                return real_stat(path, *args, **kwargs)
            with self.subTest(denied=absent_in_fixture), patch.object(Path, "stat", denied):
                self.assertEqual(desktop.probe(self.env).state, "unavailable")
        (self.stage / "docker_engine").touch()
        self.assertEqual(desktop.probe(self.env).state, "unavailable")
        self.ps.assert_not_called()

    def test_later_complete_registered_location_wins_over_earlier_partial_root(self):
        self.user.mkdir(parents=True)
        (self.user / "resources").mkdir()
        self.retired_files(self.system)
        other = self.stage / "custom"
        other.mkdir()
        app = other / "Docker Desktop.exe"
        app.touch()
        self.keys["machine", self.uninstall_key] = other
        self.keys["machine", r"SYSTEM\CurrentControlSet\Services\com.docker.service"] = None
        self.assertEqual(desktop.desktop_app(), app)
        self.assertEqual(desktop.probe(self.env).state, "stopped")
        launch = self.enterContext(patch.object(self.win, "startfile", create=True))
        verify = self.enterContext(patch.object(desktop, "verify_windows"))
        desktop.start_desktop()
        launch.assert_called_once_with(str(app))
        self.ps.return_value = command_result(2)
        self.assertEqual(desktop.probe(self.env).state, "unavailable")
        with patch.object(desktop.shutil, "which", return_value="docker.exe"), patch.object(desktop, "query", side_effect=[
                command_result(stdout="npipe:////./pipe/dockerDesktopLinuxEngine"),
                command_result(1, stderr="Cannot find the file"), command_result(stdout="desktop-linux")]):
            self.assertEqual(desktop.probe(self.env).state, "unavailable")
        # A separate installer can also arrive during signature validation.
        self.ps.return_value = command_result()
        self.assertEqual(desktop.probe(self.env).state, "stopped")
        verify.side_effect = lambda path: setattr(self.ps, "return_value", command_result(2))
        with self.assertRaisesRegex(ManageError, "close the running"):
            desktop.start_desktop()
        self.assertEqual(launch.call_count, 1)

    def pending_roots(self):
        user = PureWindowsPath(r"C:\Users\Owner\AppData\Local\Programs\DockerDesktop")
        system = PureWindowsPath(r"C:\Program Files\Docker\Docker")
        real_check = desktop.check_windows_pending_renames
        def fixture_roots(roots, retired):
            self.assertEqual(roots, [self.user, self.system])
            self.assertIn(retired, (None, self.system))
            return real_check([user, system], system if retired == self.system else None)
        self.enterContext(patch.object(desktop, "check_windows_pending_renames", side_effect=fixture_roots))
        self.enterContext(patch.object(desktop, "host_environment", return_value=self.env))
        return user, system

    def test_only_deletion_of_the_verified_retired_system_root_can_request_a_restart(self):
        files = self.retired_files(self.system)
        user, system = self.pending_roots()
        field = "PendingFileRenameOperations"
        second = "PendingFileRenameOperations2"
        native = "\\??\\"
        # Both actual prefixes occurred on this eight-delete Windows 11 queue.
        deleted = [system / "tmp-delete" / f.name for f in files] + [system / "tmp-delete", system,
                  PureWindowsPath(r"C:\Other\removed.tmp"), PureWindowsPath(r"C:\Other\earlier.exe")]
        entries = [part for i, path in enumerate(deleted) for part in
                   (("*2" if i == 7 else "*1") + native + str(path), "")]
        for name in (field, second):
            with patch.dict(self.pending, {name: (entries, 7)}):
                self.assertEqual(desktop.probe(self.env), desktop.Engine("uninstall_restart", desktop.UNINSTALL_RESTART))
                self.assertEqual(desktop.require_missing_engine(lambda: None, allow_uninstall_restart=True),
                                 "uninstall_restart")
                for options in ({}, {"allow_uninstall_restart": False}, {"allow_uninstall_restart": "yes"}):
                    with self.assertRaisesRegex(ManageError, "Restart Windows"):
                        desktop.require_missing_engine(lambda: None, **options)
                self.ps.return_value = command_result(2)
                self.assertEqual(desktop.probe(self.env).state, "unavailable")
                self.ps.return_value = command_result()
                for key in (self.uninstall_key, r"SYSTEM\CurrentControlSet\Services\com.docker.service"):
                    with patch.dict(self.keys, {("machine", key): None}), self.assertRaises(ManageError):
                        desktop.require_missing_engine(lambda: None, allow_uninstall_restart=True)
                with patch.object(desktop.shutil, "which", return_value="docker.exe"), patch.object(
                        desktop, "query", side_effect=[command_result(stdout="npipe:////./pipe/docker_engine"),
                        command_result(1, stderr="Cannot find the file"), command_result(stdout="default")]):
                    self.assertEqual(desktop.probe(self.env).state, "unavailable")
        root = str(system)
        app = str(user / "Docker Desktop.exe")
        stage = r"\??\C:\Other\staged.tmp"
        for marker in ("*1", "*2"):
            delete = [marker + native + root, ""]
            for conflict in ([stage, "!" + marker + native + app], [stage, marker + native + root],
                             [marker + native + root, stage], [marker + native + app, ""],
                             [marker + native + str(user), ""], [marker + native + root],
                             ["*3" + native + root, ""], ["*1bad" + native + root, ""]):
                for names in ((field, second), (second, field)):
                    with self.subTest(prefix=marker, conflict=conflict, queues=names), patch.dict(self.pending, {
                            names[0]: (delete, 7), names[1]: (conflict, 7)}), self.assertRaises(ManageError):
                        desktop.require_missing_engine(lambda: None, allow_uninstall_restart=True)
        for item in files:
            item.unlink()
        with patch.dict(self.pending, {field: (["*1" + native + root, ""], 7)}), self.assertRaises(ManageError):
            desktop.require_missing_engine(lambda: None, allow_uninstall_restart=True)
        self.assertEqual(desktop.require_missing_engine(lambda: None), "missing")

    def test_reboot_replacements_in_both_queues_block_before_vendor_changes(self):
        self.retired_files(self.system)
        user, system = self.pending_roots()
        stage = r"\??\C:\Windows\Temp\staged.tmp"
        app = "!\\??\\" + str(user / "Docker Desktop.exe").upper()
        for field in ("PendingFileRenameOperations", "PendingFileRenameOperations2"):
            for operations in ([stage, app], [stage, str(user)],
                               ["\\\\?\\" + str(system / "resources/bin/docker.exe")],
                               [stage, "", stage, app]):
                with self.subTest(field=field, operations=operations), patch.dict(self.pending, {field: (operations, 7)}):
                    with self.assertRaisesRegex(ManageError, "pending Windows restart") as caught:
                        desktop.require_missing_engine(lambda: None)
                    self.assertNotIn("staged.tmp", str(caught.exception))
        safe = [stage, r"\??\C:\Windows\Temp\elsewhere.exe", str(user.parent / "DockerDesktop-old/docker.exe"), "",
                str(system / "tmp-delete" / ("Docker Desktop Installer.exe." + "a" * 32))]
        for operations in (safe, safe + [""], safe + ["", ""], [""], []):
            with patch.dict(self.pending, {"PendingFileRenameOperations": (operations, 7)}):
                desktop.require_missing_engine(lambda: None)
        for bad in ((["private-relative-path", ""], 7), ([stage], 1), (["", app], 7)):
            with self.subTest(bad=bad), patch.dict(self.pending, {"PendingFileRenameOperations": bad}):
                with self.assertRaisesRegex(ManageError, "Could not verify") as caught:
                    desktop.require_missing_engine(lambda: None)
                self.assertNotIn("private-relative-path", str(caught.exception))
        with patch.dict(self.keys, {("machine", self.session_manager): PermissionError("private path")}):
            with self.assertRaisesRegex(ManageError, "Could not verify"):
                desktop.probe(self.env)
        # A queue entry arriving after signature validation but before launch
        # must also stop the already-approved installer.
        def download(folder, platform, check):
            installer = folder / "Docker Desktop Installer.exe"
            installer.touch()
            return installer
        def mark_phase(phase):
            if phase == "docker_installer":
                self.pending["PendingFileRenameOperations2"] = ([stage, app], 7)
        with patch.object(desktop, "download", side_effect=download), patch.object(desktop, "verify_windows"), \
                patch.object(desktop.subprocess, "run") as launch:
            with self.assertRaisesRegex(ManageError, "pending Windows restart"):
                desktop.install_desktop(self.stage, "win32-x64", lambda: None, mark_phase)
            launch.assert_not_called()

    def test_clean_missing_and_healthy_alternative_do_not_require_pending_rename_access(self):
        self.keys["machine", self.session_manager] = PermissionError()
        self.assertEqual(desktop.probe(self.env).state, "missing")
        self.retired_files(self.system)
        self.enterContext(patch.object(desktop.shutil, "which", return_value="fixture-docker.exe"))
        self.ps.reset_mock()
        self.enterContext(patch.object(desktop, "query", side_effect=[
            command_result(stdout="npipe:////./pipe/alternate-engine"),
            command_result(stdout='{"OSType":"linux","ServerVersion":"29.5.2"}'), command_result(stdout="2.20.0")]))
        self.assertEqual(desktop.probe(self.env).state, "ready")
        self.ps.assert_not_called()

    def test_approved_install_waits_for_vendor_exit_and_launches_in_the_same_request(self):
        self.retired_files(self.system)
        self.enterContext(patch.object(first.manager, "host_environment", return_value=self.env))
        self.enterContext(patch.object(desktop, "host_environment", return_value=self.env))
        self.enterContext(patch.object(first.manager, "check_ports"))
        self.enterContext(patch.object(first.toolchain, "platform_key", return_value="win32-x64"))
        self.enterContext(patch.object(first, "user_key", return_value="fixture owner"))
        self.enterContext(patch.object(windows, "boot_id", return_value="fixture boot"))
        for function in ("register_resume", "unregister_resume", "wsl_action"):
            self.enterContext(patch.object(windows, function, return_value=None))
        self.enterContext(patch.object(first, "window_status", return_value={
            "installation_id": "c" * 32, "url": "http://127.0.0.1:8765/"}))
        def download(folder, platform, check):
            installer = folder / "Docker Desktop Installer.exe"
            installer.write_bytes(b"fixture")
            return installer
        self.enterContext(patch.object(desktop, "download", side_effect=download))
        verify = self.enterContext(patch.object(desktop, "verify_windows"))
        finishing = []
        def native_install(args, **kwargs):
            self.assertEqual(args[1:], ["install", "--user", "--backend=wsl-2"])
            self.user.mkdir(parents=True)
            (self.user / "Docker Desktop.exe").touch()
            finishing.extend([2, 2, 0])
            return command_result()
        vendor = self.enterContext(patch.object(desktop.subprocess, "run", side_effect=native_install))
        self.ps.side_effect = lambda *args, **kwargs: command_result(finishing.pop(0) if finishing else 0)
        sleep = self.enterContext(patch.object(desktop.time, "sleep"))
        launch = self.enterContext(patch.object(self.win, "startfile", create=True,
                                                side_effect=lambda path: self.assertEqual(finishing, [])))
        self.enterContext(patch.object(desktop, "wait_ready"))
        app = Mock(return_value=0)
        home = self.stage / "DocPin"
        release = {"payload_sha256": "a" * 64, "package_sha256": "b" * 64}
        ports = {"app": 8765, "docling": 5001, "search": 8888}
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(first.run(home, self.stage, release, ports, None, None, None, False, app), 0)
            nonce = json.loads(output.getvalue().splitlines()[-1])["request_id"]
            self.assertEqual(first.run(home, self.stage, release, ports, None, "install", nonce, False, app), 0)
        final = json.loads(output.getvalue().splitlines()[-1])
        self.assertEqual((final["state"], final["request_id"]), ("open_in_codex", nonce))
        self.assertEqual([call.args[0].name for call in verify.call_args_list],
                         ["Docker Desktop Installer.exe", "Docker Desktop.exe"])
        vendor.assert_called_once()
        self.assertEqual(sleep.call_count, 2)
        launch.assert_called_once_with(str(self.user / "Docker Desktop.exe"))
        app.assert_called_once()

    def test_post_install_wait_honors_cancellation_and_timeout(self):
        self.ps.return_value = command_result(2)
        with self.assertRaises(InterruptedError):
            desktop.wait_windows_installer_exit(Mock(side_effect=InterruptedError()))
        self.ps.assert_not_called()
        with self.assertRaisesRegex(ManageError, "close the running"):
            desktop.wait_windows_installer_exit(lambda: None, timeout=0)
        self.ps.assert_called_once()

    def test_unrecognized_entries_are_never_an_uninstall_receipt(self):
        files = self.retired_files(self.system)
        retired = files[0].parent
        for extra in (self.system / "resources", retired / "unknown.txt", retired / "Docker Desktop Installer.exe",
                      retired / ("NLog.dll." + "f" * 32)):
            with self.subTest(extra=extra.name):
                extra.touch()
                with self.assertRaisesRegex(ManageError, "incomplete"):
                    desktop.probe(self.env)
                extra.unlink()
        files[0].unlink()
        with self.assertRaisesRegex(ManageError, "incomplete"):
            desktop.probe(self.env)
        files[0].mkdir()
        with self.assertRaisesRegex(ManageError, "incomplete"):
            desktop.probe(self.env)
        self.assertFalse(self.user.exists())
        self.retired_files(self.user)
        # Only the machine's official uninstall directory qualifies.
        files[0].rmdir()
        files[0].touch()
        with self.assertRaisesRegex(ManageError, "incomplete"):
            desktop.probe(self.env)
        self.ps.assert_not_called()

    def test_access_errors_and_reparse_points_cannot_establish_absence(self):
        files = self.retired_files(self.system)
        real_lstat = Path.lstat
        for target in (self.system, files[0].parent, files[0]):
            for inaccessible in (True, False):
                def lstat(path):
                    if path != target:
                        return real_lstat(path)
                    if inaccessible:
                        raise PermissionError("fixture ACL")
                    info = real_lstat(path)
                    return SimpleNamespace(st_mode=info.st_mode, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
                with self.subTest(path=target, inaccessible=inaccessible), patch.object(Path, "lstat", lstat):
                    with self.assertRaises(ManageError):
                        desktop.probe(self.env)
        self.ps.assert_not_called()


class OfficialInstallerChecks(unittest.TestCase):
    def test_mac_team_requirement_is_compiled_as_literal_source(self):
        with patch.object(desktop.subprocess, "run") as runner:
            desktop.verify_mac(Path("/usr/bin/true"))
        options = runner.call_args.args[0]
        requirement = options[options.index("-R") + 1]
        self.assertTrue(requirement.startswith("="), "codesign treats a bare argument as a filename")
        self.assertIn("anchor apple generic", requirement)
        self.assertIn('certificate leaf[subject.OU] = "9BNSXJN65R"', requirement)
        self.assertTrue(runner.call_args.kwargs["check"])
        if sys.platform == "darwin":
            # This genuine Apple binary provides a valid signature with the wrong publisher.
            self.assertEqual(subprocess.run(options, capture_output=True, timeout=20).returncode, 3)
            positive = options.copy()
            positive[positive.index("-R") + 1] = "=anchor apple"
            self.assertEqual(subprocess.run(positive, capture_output=True, timeout=20).returncode, 0)

    def test_changed_length_or_bytes_reject_the_payload(self):
        qualified = b"qualified"
        record = ("mac/main/arm64/1/Docker.dmg", len(qualified), hashlib.sha256(qualified).hexdigest())
        for delivered in (qualified, qualified[:-1], qualified + b"x", qualified.upper()):
            with self.subTest(delivered=delivered), tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
                folder = Path(tmp)
                stack.enter_context(patch.dict(desktop.INSTALLERS, {"darwin-arm64": record}))
                stack.enter_context(patch.object(desktop.shutil, "disk_usage",
                                                return_value=SimpleNamespace(free=4 * 1024 ** 3)))
                def transfer(args, **kwargs):
                    self.assertEqual(args[1], "-q")
                    self.assertEqual(args[args.index("--proto") + 1], "=https")
                    self.assertIn("--location", args)
                    self.assertEqual(args[args.index("--max-redirs") + 1], "0")
                    self.assertEqual(args[-1], "https://desktop.docker.com/" + record[0])
                    self.assertEqual(args[args.index("--max-filesize") + 1], str(len(qualified)))
                    Path(args[args.index("--output") + 1]).write_bytes(delivered)
                    process = MagicMock()
                    process.__enter__.return_value = process
                    process.poll.return_value = 0
                    process.returncode = 0
                    return process
                start = stack.enter_context(patch.object(desktop.subprocess, "Popen", side_effect=transfer))
                tick = Mock()
                if delivered == qualified:
                    path = desktop.download(folder, "darwin-arm64", tick)
                    self.assertEqual(path.read_bytes(), qualified)
                else:
                    with self.assertRaises(ManageError):
                        desktop.download(folder, "darwin-arm64", tick)
                start.assert_called_once()
                self.assertGreaterEqual(tick.call_count, 2)

    def test_refused_redirect_and_download_cancellation(self):
        with tempfile.TemporaryDirectory() as stage, ExitStack() as stack:
            folder = Path(stage)
            stack.enter_context(patch.object(desktop.shutil, "disk_usage",
                                            return_value=SimpleNamespace(free=4 * 1024 ** 3)))
            process = MagicMock()
            process.__enter__.return_value = process
            process.poll.return_value = 47
            process.returncode = 47  # curl received an HTTP redirect, with --max-redirs 0.
            stack.enter_context(patch.object(desktop.subprocess, "Popen", return_value=process))
            with self.assertRaises(ManageError):
                desktop.download(folder, "darwin-arm64", lambda: None)
            process.kill.assert_not_called()
            process.poll.return_value = None
            with self.assertRaises(InterruptedError):
                desktop.download(folder, "darwin-arm64", Mock(side_effect=[None, InterruptedError()]))
            process.kill.assert_called_once()

    def exercise_installer(self, platform, *, signed=True, gatekeeper=True, result=0, post=True, detected="missing"):
        operations, phases = [], []
        def program(args, **kwargs):
            name = str(args[0]).replace("\\", "/").rsplit("/", 1)[-1]
            operations.append((name, list(args[1:])))
            if name == "codesign" and not signed or name == "spctl" and not gatekeeper:
                raise subprocess.CalledProcessError(1, list(args))
            if name == "osascript" or name.endswith(".exe"):
                return command_result(result)
            return command_result()

        def get_file(folder, key, check):
            path = folder / ("Docker.dmg" if key == "darwin-arm64" else "Docker Desktop Installer.exe")
            path.write_bytes(b"fixture")
            return path

        with tempfile.TemporaryDirectory() as stage, ExitStack() as stack:
            root = Path(stage)
            stack.enter_context(patch.object(desktop, "download", side_effect=get_file))
            app = Path("/test/Docker.app")
            stack.enter_context(patch.object(desktop, "desktop_app", return_value=app if post else None))
            stack.enter_context(patch.object(desktop, "probe", return_value=desktop.Engine(detected)))
            stack.enter_context(patch.object(desktop.subprocess, "run", side_effect=program))
            authenticode = stack.enter_context(patch.object(desktop, "run_ps", return_value=command_result(0 if signed else 1)))
            try:
                status = desktop.install_desktop(root, platform, lambda: None, phases.append)
            except desktop.EngineBecameReady:
                status = "reused"
            except (ManageError, subprocess.CalledProcessError):
                status = "failed"
            self.assertEqual(list(root.iterdir()), [])
            signatures = sum("Get-AuthenticodeSignature" in call.args[0] for call in authenticode.call_args_list)
            return status, operations, phases, signatures

    def test_mac_install_checks_vendor_and_gatekeeper_and_detaches(self):
        status, commands, phases, _ = self.exercise_installer("darwin-arm64")
        names = [entry[0] for entry in commands]
        self.assertEqual(status, "installed")
        self.assertEqual(names.count("osascript"), 1)
        self.assertLess(names.index("codesign"), names.index("osascript"))
        self.assertLess(names.index("spctl"), names.index("osascript"))
        self.assertIn("-readonly", commands[0][1])
        self.assertIn("-nobrowse", commands[0][1])
        self.assertEqual(commands[-1][0], "hdiutil")
        self.assertIn("detach", commands[-1][1])
        self.assertIn("docker_installer", phases)
        self.assertNotIn("--accept-license", str(commands))

    def test_mac_signature_or_gatekeeper_failure_precedes_installer(self):
        for signed, gate in ((False, True), (True, False)):
            with self.subTest(signed=signed, gate=gate):
                status, commands, phases, _ = self.exercise_installer("darwin-arm64", signed=signed, gatekeeper=gate)
                self.assertEqual(status, "failed")
                self.assertNotIn("osascript", [entry[0] for entry in commands])
                self.assertNotIn("docker_installer", phases)
                self.assertIn("detach", commands[-1][1])

    def test_mac_installer_cancel_and_missing_application_fail(self):
        for result, post in ((1, False), (0, False)):
            with self.subTest(result=result, post=post):
                status, commands, _, _ = self.exercise_installer("darwin-arm64", result=result, post=post)
                self.assertEqual(status, "failed")
                self.assertIn("detach", commands[-1][1])

    def test_windows_validates_before_running_interactive_per_user_installer(self):
        for signed, result, post, expected in ((False, 0, True, "failed"), (True, 0, True, "installed"),
                                               (True, 1602, False, "failed"), (True, 0, False, "failed"),
                                               (True, 3010, False, "restart")):
            with self.subTest(signed=signed, result=result, post=post):
                status, commands, phases, verifications = self.exercise_installer(
                    "win32-x64", signed=signed, result=result, post=post)
                self.assertEqual(status, expected)
                self.assertEqual(verifications, 1)
                if signed:
                    self.assertEqual(commands, [("Docker Desktop Installer.exe", ["install", "--user", "--backend=wsl-2"])])
                else:
                    self.assertEqual(commands, [])
                    self.assertNotIn("docker_installer", phases)

    def test_newly_created_desktop_is_never_replaced(self):
        for platform in ("win32-x64", "darwin-arm64"):
            for state in ("ready", "stopped", "unavailable"):
                with self.subTest(platform=platform, state=state):
                    status, commands, phases, _ = self.exercise_installer(platform, detected=state)
                    self.assertEqual((status, commands, phases),
                                     ("reused" if state == "ready" else "failed", [], ["docker_download"]))

    def test_busy_detach_retries_only_the_owned_mount_before_cleaning(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            root = Path(tmp)
            detaches = []
            def detach(cmd, **kwargs):
                self.assertEqual(cmd, ["/usr/bin/hdiutil", "detach", str(mount)])
                detaches.append(cmd)
                return command_result(16 if len(detaches) < 3 else 0)
            stack.enter_context(patch.object(desktop.subprocess, "run", side_effect=detach))
            sleep = stack.enter_context(patch.object(desktop.time, "sleep"))
            with desktop.installer_workspace(root) as work:
                mount = work / "volume"
                mount.mkdir()
                (work / "Docker.dmg").write_bytes(b"private-image")
                stack.enter_context(patch.object(Path, "is_mount", autospec=True,
                                                 side_effect=lambda path: path == mount and len(detaches) < 3))
                desktop.detach_installer(mount)
            self.assertEqual(len(detaches), 3)
            self.assertEqual(sleep.call_count, 2)
            self.assertEqual(list(root.iterdir()), [])

    def test_busy_volume_is_not_traversed_or_removed(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            stack.enter_context(patch.object(desktop.time, "sleep"))
            run = stack.enter_context(patch.object(desktop.subprocess, "run", return_value=command_result(16)))
            with self.assertRaisesRegex(ManageError, "still in use"):
                with desktop.installer_workspace(Path(tmp)) as work:
                    mount = work / "volume"
                    mount.mkdir()
                    image = work / "Docker.dmg"
                    image.write_bytes(b"owned-image")
                    untouched = mount / "sentinel"
                    untouched.write_bytes(b"volume-content")
                    stack.enter_context(patch.object(Path, "is_mount", autospec=True,
                                                     side_effect=lambda path: path == mount))
                    desktop.detach_installer(mount)
            self.assertGreater(run.call_count, 1)
            for attempted in run.call_args_list:
                self.assertEqual(attempted.args[0], ["/usr/bin/hdiutil", "detach", str(mount)])
            self.assertEqual(untouched.read_bytes(), b"volume-content")
            self.assertEqual(image.read_bytes(), b"owned-image")

    def test_already_ejected_image_needs_no_retry(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            run = stack.enter_context(patch.object(desktop.subprocess, "run", return_value=command_result(1)))
            sleep = stack.enter_context(patch.object(desktop.time, "sleep"))
            with desktop.installer_workspace(Path(tmp)) as work:
                mount = work / "volume"
                mount.mkdir()
                desktop.detach_installer(mount)
            run.assert_called_once()
            sleep.assert_not_called()
            self.assertEqual(list(Path(tmp).iterdir()), [])


class EngineWaitingChecks(unittest.TestCase):
    def test_actual_readiness_with_bounded_backoff_and_cancellation(self):
        stamp, sleeps = [0], []
        def sleep(seconds):
            sleeps.append(seconds)
            stamp[0] += seconds

        with ExitStack() as stack:
            clock = SimpleNamespace(monotonic=lambda: stamp[0], sleep=sleep)
            stack.enter_context(patch.object(desktop, "time", clock))
            engine = stack.enter_context(patch.object(desktop, "probe", side_effect=[
                desktop.Engine("stopped"), subprocess.TimeoutExpired("docker", 12), desktop.Engine("ready")]))
            desktop.wait_ready({}, lambda: None, lambda phase: None, timeout=20)
            self.assertEqual(sleeps, [1, 2])
            self.assertEqual(engine.call_count, 3)
            engine.side_effect = None
            engine.return_value = desktop.Engine("stopped")
            with self.assertRaisesRegex(ManageError, "ready"):
                desktop.wait_ready({}, lambda: None, lambda phase: None, timeout=19)
            self.assertEqual(sum(sleeps[2:]), 19)
            self.assertLessEqual(max(sleeps), 10)
            engine.reset_mock()
            with self.assertRaises(InterruptedError):
                desktop.wait_ready({}, Mock(side_effect=InterruptedError), lambda phase: None)
            engine.assert_not_called()


if __name__ == "__main__":
    unittest.main()
