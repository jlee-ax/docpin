"""Exercise first-setup architecture checks without preparing any runtime."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


PLUGIN = Path(__file__).resolve().parents[1] / "plugins/docpin"
sys.path.insert(0, str(PLUGIN / "app/scripts"))
import docpin_toolchain as toolchain


MAC_HOSTS = (
    ("Darwin", "arm64", 1, "", True, False),
    ("Darwin", "x86_64", 0, "1", True, True),
    ("Darwin", "x86_64", 0, "0", False, True),
    ("Darwin", "x86_64", 1, "", False, True),
    ("Darwin", "x86_64", 1, "1", False, True),
    ("Darwin", "armv7", 0, "1", False, False),
    ("Linux", "arm64", 0, "1", False, False),
)


class SetupArchitecture(unittest.TestCase):
    @unittest.skipUnless(Path("/bin/sh").is_file(), "POSIX bootstrap")
    def test_bootstrap_architecture_gate(self):
        gate, stop, _ = (PLUGIN / "docpin.sh").read_text().partition("\nroot=")
        self.assertTrue(stop)
        # Stop immediately after the real gate and substitute only its OS probes.
        gate = gate.replace("/usr/bin/uname", "uname").replace("/usr/sbin/sysctl", "sysctl")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            uname, sysctl, called = (root / name for name in ("uname", "sysctl", "called"))
            uname.write_text('#!/bin/sh\ncase "$1" in\n  -s) printf "%s\\n" "$TEST_OS" ;;\n  -m) printf "%s\\n" "$TEST_MACHINE" ;;\n  *) exit 2 ;;\nesac\n')
            sysctl.write_text('#!/bin/sh\nprintf "%s\\n" "$*" > "$TEST_CALLED"\nprintf "%s\\n" "$TEST_OUTPUT"\nexit "$TEST_EXIT"\n')
            uname.chmod(0o755)
            sysctl.chmod(0o755)
            for system, machine, status, output, accepted, probe in MAC_HOSTS:
                with self.subTest(system=system, machine=machine, status=status, output=output):
                    called.unlink(missing_ok=True)
                    env = {"PATH": tmp, "TEST_OS": system, "TEST_MACHINE": machine,
                           "TEST_CALLED": str(called), "TEST_OUTPUT": output, "TEST_EXIT": str(status)}
                    result = subprocess.run(["/bin/sh", "-c", gate + "\nprintf 'gate passed\\n'\n"],
                                            env=env, capture_output=True, text=True, timeout=5)
                    self.assertEqual(result.returncode, 0 if accepted else 1, result.stderr)
                    self.assertEqual(result.stdout, "gate passed\n" if accepted else "")
                    if not accepted:
                        self.assertIn("supports Apple Silicon macOS", result.stderr)
                    self.assertEqual(called.exists(), probe)
                    if probe:
                        self.assertEqual(called.read_text(), "-n hw.optional.arm64\n")

    def test_python_macos_and_unsupported_hosts(self):
        for system, machine, status, output, accepted, probe in MAC_HOSTS:
            with self.subTest(system=system, machine=machine, status=status, output=output):
                result = subprocess.CompletedProcess([], status, stdout=output + "\n")
                with (patch.object(toolchain.sys, "platform", system.lower()),
                      patch.object(toolchain.platform, "machine", return_value=machine),
                      patch.object(toolchain.subprocess, "run", return_value=result) as run):
                    if accepted:
                        self.assertEqual(toolchain.platform_key(), "darwin-arm64")
                    else:
                        with self.assertRaises(toolchain.ManageError):
                            toolchain.platform_key()
                    if probe:
                        run.assert_called_once_with(["/usr/sbin/sysctl", "-n", "hw.optional.arm64"],
                                                    capture_output=True, text=True, timeout=5)
                    else:
                        run.assert_not_called()

    def test_python_windows_remains_x64_only(self):
        with (patch.object(toolchain.sys, "platform", "win32"),
              patch.object(toolchain.platform, "machine", return_value="AMD64"),
              patch.dict(os.environ, {"PROCESSOR_ARCHITECTURE": "AMD64"}, clear=True),
              patch.object(toolchain.subprocess, "run") as run):
            self.assertEqual(toolchain.platform_key(), "win32-x64")
            with patch.dict(os.environ, {"PROCESSOR_ARCHITEW6432": "ARM64"}):
                with self.assertRaises(toolchain.ManageError):
                    toolchain.platform_key()
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
