"""Exercise installer release preparation offline with a disposable package fixture."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

import prepare_setup_release as candidate
from verify_release import PLUGIN, VERSION, canonical, sha, tree, verify_archive


class InstallerRelease(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        authority = "app/paper_agent/history_authority.py"
        paths = {"plugin.json", "LICENSE", "app/package.json", "assets/docpin-brand.png",
                 "app/assets/docpin-brand.png", candidate.MARKER}
        paths.update("app/" + name for name in candidate.history_paths((PLUGIN / authority).read_bytes()))
        cls.files = {name: (PLUGIN / name).read_bytes() for name in paths}
        # This tiny installer input never reads or seals the implementation being developed.
        cls.files["app/scripts/fixture_setup.py"] = b"# disposable release fixture\n"
        parent_files = {name: sha(raw) for name, raw in cls.files.items()}
        for name in ("app/package.json", "plugin.json"):
            prior = {**json.loads(cls.files[name]), "version": "0.1.43"}
            parent_files[name] = sha(candidate.pretty(prior))
        application = {name[4:]: digest for name, digest in parent_files.items() if name.startswith("app/")}
        payload = sha(canonical(application))
        release = {"product": "docpin", "schema": 1, "version": "0.1.43", "data_schema": 1,
                   "pi_version": "0.87.1", "files": application, "payload_sha256": payload}
        cls.files[candidate.MANIFEST] = candidate.pretty(release)
        cls.parent = {"version": "0.1.43", "schema": 1, "product": "docpin", "payload_sha256": payload,
                      "files": {**parent_files, candidate.MANIFEST: sha(cls.files[candidate.MANIFEST])}}

    def test_current_history_marker_and_covered_bytes(self):
        candidate.check_history(self.files)
        for corrupt in (candidate.MARKER, "app/server.py"):
            with self.subTest(corrupt=corrupt), self.assertRaisesRegex(ValueError, "History"):
                candidate.check_history({**self.files, corrupt: self.files[corrupt] + b"\n"})

    def test_rejects_changed_manifest_contract_and_wrong_parent_inventory(self):
        changed = {**json.loads(self.files[candidate.MANIFEST]), "data_schema": 2}
        with self.assertRaisesRegex(ValueError, "metadata contract"):
            candidate.prepare({**self.files, candidate.MANIFEST: candidate.pretty(changed)}, self.parent)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "parent.json"
            path.write_bytes(candidate.pretty(self.parent))
            with self.assertRaisesRegex(ValueError, "exact v0.1.43"):
                candidate.read_parent(path)
        with self.assertRaisesRegex(ValueError, "Only the version"):
            plugin = {**json.loads(self.files["plugin.json"]), "unexpected": True}
            candidate.prepare({**self.files, "plugin.json": candidate.pretty(plugin)}, self.parent)

    def test_reviewed_inputs_bind_all_changes_including_new_files(self):
        plan, _, _ = candidate.prepare(self.files, self.parent)
        new = {**self.files, "app/scripts/new_fixture.py": b"# new reviewed input\n"}
        changed, packed, inventory = candidate.prepare(new, self.parent)
        self.assertEqual(changed["changes"]["app/scripts/new_fixture.py"],
                         {"after": sha(new["app/scripts/new_fixture.py"]), "before": None})
        self.assertNotEqual(plan["source_sha256"], changed["source_sha256"])
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "plan.json"
            candidate.write_new(lock, candidate.pretty(plan))
            reviewed = sha(lock.read_bytes())
            with self.assertRaises(FileExistsError):
                candidate.write_new(lock, candidate.pretty(changed))
            with self.assertRaisesRegex(ValueError, "plan checksum changed"):
                candidate.seal(lock, "0" * 64, Path(tmp) / "out", changed, packed, inventory)
            with self.assertRaisesRegex(ValueError, "differs from the reviewed plan"):
                candidate.seal(lock, reviewed, Path(tmp) / "out", changed, packed, inventory)
            self.assertFalse((Path(tmp) / "out").exists())

    def test_refuses_missing_parent_members_and_generated_files(self):
        missing = self.files.copy()
        del missing["app/scripts/fixture_setup.py"]
        with self.assertRaisesRegex(ValueError, "unexpectedly removes"):
            candidate.prepare(missing, self.parent)
        for name in ("app/__pycache__/example.pyc", "app/.DS_Store"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Generated local files"):
                candidate.prepare({**self.files, name: b"local"}, self.parent)

    def test_two_independent_builds_and_generated_records_match_exact_bytes(self):
        plan, packed, inventory = candidate.prepare(self.files, self.parent)
        self.assertEqual(set(plan["changes"]), {"app/package.json", "plugin.json"})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lock = root / "plan.json"
            candidate.write_new(lock, candidate.pretty(plan))
            reviewed = sha(lock.read_bytes())
            for name in ("first", "second"):
                dest = root / name
                candidate.seal(lock, reviewed, dest, plan, packed, inventory)
                verify_archive(dest / f"docpin-{VERSION}.zip", packed)
                self.assertEqual((dest / candidate.MANIFEST).read_bytes(), packed[candidate.MANIFEST])
                self.assertEqual((dest / f"docpin-{VERSION}.inventory.json").read_bytes(), inventory)
            self.assertEqual(tree(root / "first"), tree(root / "second"))
            with self.assertRaises(FileExistsError):
                candidate.seal(lock, reviewed, root / "first", plan, packed, inventory)


def historical_installer_regressions():
    # The installer-only preparer intentionally refuses any other release or History marker.
    commit = "35d088281a054d9bb3f4eb5dde6c9022c5986daf"
    root = PLUGIN.parents[1]
    with unittest.TestCase().assertRaisesRegex(ValueError, "installer release"):
        candidate.prepare({}, {"version": "0.1.43"})
    checkout = root / ".qa/installer-044"
    with tempfile.TemporaryDirectory() as tmp:
        if checkout.is_dir():
            head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, text=True).strip()
            if head != commit:
                raise AssertionError("Wrong historical installer checkout")
            subprocess.run(["git", "diff", "--quiet", "HEAD", "--", "tools", "plugins/docpin",
                            "LICENSE", ".github/workflows/release-check.yml"], cwd=checkout, check=True)
        else:
            archive = Path(tmp) / "inputs.zip"
            subprocess.run(["git", "archive", "--format=zip", "-o", str(archive), commit,
                            "LICENSE", "plugins/docpin", "tools", ".github/workflows/release-check.yml"], cwd=root, check=True)
            checkout = Path(tmp)
            with zipfile.ZipFile(archive) as z:
                z.extractall(checkout)
        # Preserve all five original tests, including the two independent sealed builds.
        original = checkout / "tools/prepare_setup_release.py"
        if original.read_bytes() != Path(candidate.__file__).read_bytes():
            raise AssertionError("The historical packer changed; requalify it separately")
        subprocess.run([sys.executable, "-B", "tools/test_first_setup_release.py", "-v"], cwd=checkout, check=True)


def load_tests(loader, tests, pattern):
    return tests if VERSION == "0.1.44" else unittest.TestSuite([
        unittest.FunctionTestCase(historical_installer_regressions)])


if __name__ == "__main__":
    unittest.main()
