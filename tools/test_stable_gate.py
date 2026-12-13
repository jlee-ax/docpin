"""Publisher fail-closed tests. No GitHub writes or platform receipts are created."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import promote_stable as release
import stable_gate as gate


class Gate(unittest.TestCase):
    def test_receipts_preserve_native_newlines_and_escaped_text(self):
        data = {"os": "a\nb"}
        native = b'{\r\n  "os": "a\\nb"\r\n}'
        self.assertEqual(gate.native_report_bytes(data, "Windows"), native)
        self.assertEqual(gate.native_report_bytes(data, "Darwin"), native.replace(b"\r\n", b"\n"))

    def test_requires_both_native_reports_and_independent_reviewed_digests(self):
        with self.assertRaisesRegex(RuntimeError, "Both native"):
            gate.verify_record({"Darwin": {}}, "a" * 64)
        with self.assertRaisesRegex(RuntimeError, "bytes changed"):
            gate.verify_record({k: {"report": {}, "sha256": "0" * 64} for k in gate.SYSTEMS}, "a" * 64)

    def test_wrong_platform_and_missing_interruption_are_rejected(self):
        example = {"os": "Darwin", "arch": "arm64", "schema": 1, "version": gate.VERSION,
                   "zip_sha256": "a" * 64, "script_sha256": gate.test_sources(), "release_ref": "local mirror",
                   "data": "synthetic Quick over HTTP", "model_calls": False, "git": "test", "docker": "test",
                   "codex": "test", "os_release": "test",
                   "observations": [{"phase": p} for p in gate.EVENTS if p != "interrupted"]}
        for system, digest, expected in (("Windows", "a", "platform"), ("Darwin", "b", "changed"),
                                         ("Darwin", "a", "interruption")):
            with self.assertRaisesRegex(RuntimeError, expected):
                gate.check_report(example, system, digest * 64)

    def test_no_publish_without_explicit_binding(self):
        with patch.object(release, "invoke") as command:
            self.assertEqual(release.advance(None, "b" * 40, "a" * 64, None), "dry_run")
            with self.assertRaisesRegex(RuntimeError, "approval"):
                release.advance(None, "b" * 40, "a" * 64, "c" * 64)
            command.assert_not_called()

    def test_protection_and_race_checks(self):
        rules = [{"type": kind} for kind in release.RULES]
        with patch.object(release, "get", return_value=rules[:-1]), self.assertRaisesRegex(RuntimeError, "restrictions"):
            release.check_channel(None)
        with patch.object(release, "get", return_value=rules), patch.object(release, "refs", side_effect=[None, "a" * 40]):
            with self.assertRaisesRegex(RuntimeError, "concurrent"):
                release.check_channel(None)
        with patch.object(release, "get", return_value=rules), patch.object(release, "refs", return_value="a" * 40):
            with self.assertRaisesRegex(RuntimeError, "Ambiguous"):
                release.check_channel(None)

    def test_no_rewind_republication_or_capability_change(self):
        with patch.object(release, "get", return_value={"status": "diverged"}), self.assertRaisesRegex(RuntimeError, "forward"):
            release.check_advance("a" * 40, "b" * 40)
        current = release.read(release.PLUGIN / "plugin.json")
        for old in (current, {**current, "version": "99.0.0"}, {**current, "version": "0.0.1", "hooks": {}}):
            with patch.object(release, "get", return_value={"status": "ahead"}), \
                    patch.object(release, "remote_json", return_value=old), self.assertRaisesRegex(RuntimeError, "review"):
                release.check_advance("a" * 40, "b" * 40)

    def test_release_asset_and_tag_must_match(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fixture.zip"
            path.write_bytes(b"test")
            digest = "d" * 64
            obj = {"tag_name": release.TAG, "draft": False, "prerelease": False, "published_at": "test",
                   "immutable": True, "assets": [{"name": path.name, "size": 4, "state": "uploaded",
                                                  "digest": "sha256:" + digest}]}
            for change in ({"draft": True}, {"prerelease": True}, {"immutable": False}, {"assets": []},
                           {"assets": obj["assets"] * 2}, {"tag_name": "v0.0.0"}):
                data = copy.deepcopy(obj)
                data.update(change)
                with patch.object(release, "get", return_value=data), self.assertRaises(RuntimeError):
                    release.check_release(path, digest, "a" * 40)
            with patch.object(release, "get", side_effect=[obj, {"object": {"type": "commit", "sha": "c" * 40}}]), \
                    self.assertRaisesRegex(RuntimeError, "checkout"):
                release.check_release(path, digest, "a" * 40)

    def test_publish_never_forces_and_checks_result(self):
        for current in (None, "b" * 40):
            with patch.object(release, "check_channel"), patch.object(release, "invoke") as command, \
                    patch.object(release, "refs", return_value="a" * 40):
                self.assertEqual(release.advance(current, "a" * 40, "c" * 64, "c" * 64), "promoted")
                args = command.call_args.args
                self.assertIn("PATCH" if current else "POST", args)
                self.assertIn("force=false" if current else "ref=refs/heads/stable", args)
                self.assertNotIn("force=true", args)
        with patch.object(release, "check_channel"), patch.object(release, "invoke"), \
                patch.object(release, "refs", return_value=None), self.assertRaisesRegex(RuntimeError, "published ref"):
            release.advance(None, "a" * 40, "c" * 64, "c" * 64)


if __name__ == "__main__":
    unittest.main()
