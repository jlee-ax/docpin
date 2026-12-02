"""Negative and reproducibility checks for the distribution boundary only."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from verify_release import ROOT, PLUGIN, VERSION, canonical, safe_name, sha, tree, validate, verify_archive


class ReleaseChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = tree(PLUGIN)
        cls.inventory = json.loads((ROOT / "release-inventory.json").read_bytes())

    def assert_rejected(self, files, inventory=None):
        with self.assertRaises((ValueError, KeyError)):
            validate(files, self.inventory if inventory is None else inventory)

    def test_current_package(self):
        validate(self.files, self.inventory)

    def test_fresh_history_activation_and_restart(self):
        # An existing active SQLite store skips release-marker admission.
        # Exercise the cold path with app code, not just ZIP inventories.
        probe = """from pathlib import Path
import sys
from paper_agent import history_authority as history
root = Path(sys.argv[1])
modes, policy = history.load_history_runtime(root, {})
assert modes == history.PRODUCTION_HISTORY_CUTOVER
assert (policy.node_limit, policy.edge_limit) == (20000, 60000)
assert (root / 'history.sqlite3').is_file()
"""
        with tempfile.TemporaryDirectory() as tmp:
            for _ in range(2):
                subprocess.run([sys.executable, "-B", "-c", probe, tmp], cwd=PLUGIN / "app", check=True)

    def test_unsafe_paths(self):
        for name in ("../x", "/x", "a//b", "a/./b", "C:/x", "a\\b", "a\x00b"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                safe_name(name)

    def test_missing_file(self):
        files = dict(self.files)
        del files["app/server.py"]
        self.assert_rejected(files)

    def test_modified_payload(self):
        files = dict(self.files)
        files["app/server.py"] += b"\n"
        self.assert_rejected(files)

    def test_extra_file(self):
        self.assert_rejected({**self.files, "unapproved.txt": b"unexpected"})

    def test_version_disagreement_even_with_matching_inventory(self):
        files = dict(self.files)
        manifest = json.loads(files["plugin.json"])
        manifest["version"] = "0.0.0"
        files["plugin.json"] = canonical(manifest)
        inventory = copy.deepcopy(self.inventory)
        inventory["files"]["plugin.json"] = sha(files["plugin.json"])
        self.assert_rejected(files, inventory)

    def test_hook_even_with_matching_inventory(self):
        files = {**self.files, "hooks/session.json": b"{}"}
        inventory = copy.deepcopy(self.inventory)
        inventory["files"]["hooks/session.json"] = sha(b"{}")
        self.assert_rejected(files, inventory)

    def test_credential_pattern(self):
        sample = b"sk-" + b"x" * 40
        files = {**self.files, "secret.txt": sample}
        inventory = copy.deepcopy(self.inventory)
        inventory["files"]["secret.txt"] = sha(sample)
        self.assert_rejected(files, inventory)

    def test_reproducible_and_refuse_overwrite(self):
        with tempfile.TemporaryDirectory(prefix="docpin-release-check-") as temporary:
            base = Path(temporary)
            command = [sys.executable, "-B", str(ROOT / "tools/build_release.py"), "--output"]
            for name in ("first", "second"):
                subprocess.run(command + [str(base / name)], check=True, capture_output=True)
                verify_archive(base / name / f"docpin-{VERSION}.zip", self.files)
            self.assertEqual((base / "first" / f"docpin-{VERSION}.zip").read_bytes(),
                             (base / "second" / f"docpin-{VERSION}.zip").read_bytes())
            refused = subprocess.run(command + [str(base / "first")], capture_output=True)
            self.assertNotEqual(refused.returncode, 0)


if __name__ == "__main__":
    unittest.main()
