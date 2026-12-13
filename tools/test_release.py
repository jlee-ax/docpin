"""Negative and reproducibility checks for the distribution boundary only."""
import copy
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from release_docs import LOCALES, check_release_docs
from verify_release import (ROOT, PLUGIN, VERSION, canonical, safe_name, sha, tree,
                            validate, verify_archive, verify_distribution, write_archive)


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

    def test_license_disagreement_even_with_matching_inventory(self):
        manifest = json.loads(self.files["plugin.json"])
        manifest["license"] = "LicenseRef-DocPin-Source-Available-0.0"
        files = {**self.files, "plugin.json": canonical(manifest)}
        inventory = copy.deepcopy(self.inventory)
        inventory["files"]["plugin.json"] = sha(files["plugin.json"])
        with self.assertRaisesRegex(ValueError, "plugin.json license"):
            validate(files, inventory)

    def test_checksum_binds_file_name_and_exact_zip_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / f"docpin-{VERSION}.zip"
            write_archive(archive, self.files)
            checksum = archive.with_suffix(".zip.sha256")
            digest = sha(archive.read_bytes())
            with self.assertRaisesRegex(ValueError, "zip.sha256"):
                verify_distribution(self.files, archive)
            for bad in (f"{digest}  other.zip\n", f"{'0' * 64}  {archive.name}\n"):
                checksum.write_bytes(bad.encode())
                with self.assertRaisesRegex(ValueError, "zip.sha256"):
                    verify_distribution(self.files, archive)
            checksum.write_bytes(f"{digest}  {archive.name}\n".encode())
            self.assertEqual(verify_distribution(self.files, archive), digest)
            # A ZIP comment or trailer can leave the hashes of every member unchanged.
            with archive.open("ab") as stream:
                stream.write(b"extra")
            checksum.write_bytes(f"{sha(archive.read_bytes())}  {archive.name}\n".encode())
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                verify_distribution(self.files, archive)

    def test_release_guides_reject_stale_and_missing_values(self):
        with tempfile.TemporaryDirectory() as tmp, BytesIO() as buf:
            write_archive(buf, self.files)
            digest = sha(buf.getvalue())
            root = Path(tmp)
            for pattern in ("README*.md", "CHANGELOG*.md", "PRIVACY*.md", "docs/INSTALL*.md",
                            "docs/MANAGEMENT*.md", "docs/license*.md", ".github/pull_request_template.md"):
                for src in ROOT.glob(pattern):
                    dest = root / src.relative_to(ROOT)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src, dest)

            def verify():
                check_release_docs(root, self.files, VERSION, digest)

            verify()
            tag = f"v{VERSION}"
            title = self.files["LICENSE"].decode().splitlines()[0]
            for locale in LOCALES:
                for stem, old, new in (
                    ("README", f"--ref {tag}", "--ref main"),
                    ("README", f"releases/tag/{tag}", "releases/tag/v0.0.0"),
                    ("README", f"blob/{tag}/LICENSE", "blob/main/LICENSE"),
                    ("README", title, title + " (license 0.0)"),
                    ("docs/MANAGEMENT", "check-update", "--ref v0.0.0"),
                    ("docs/MANAGEMENT", "update --approve <approval>", "update"),
                    ("docs/MANAGEMENT", "-Action update -Approve <approval>", "-Action update"),
                    ("docs/INSTALL", digest, "0" * 64),
                    ("docs/INSTALL", digest, ""),
                    ("docs/INSTALL", ".zip.sha256)", ".zip)"),
                    ("docs/INSTALL", f"blob/{tag}/release-inventory", "blob/main/release-inventory"),
                    ("docs/INSTALL", "shasum -a 256", "shasum -a 1"),
                    ("docs/INSTALL", "-Algorithm SHA256", "-Algorithm SHA1"),
                    ("docs/license", title, "DocPin Source-Available License 0.0"),
                    ("PRIVACY", "plugins/docpin/PRIVACY.md", "PRIVACY.md"),
                    ("CHANGELOG", f"## {VERSION} ", "## 0.0.0 "),
                ):
                    path = root / f"{stem}{locale}.md"
                    original = path.read_bytes()
                    with self.subTest(document=path.name, field=old):
                        self.assertIn(old.encode(), original)
                        path.write_bytes(original.replace(old.encode(), new.encode(), 1))
                        with self.assertRaises(ValueError) as caught:
                            verify()
                        self.assertIn(path.name, str(caught.exception))
                    path.write_bytes(original)
            (root / "docs/INSTALL.ko.md").unlink()
            with self.assertRaisesRegex(ValueError, "INSTALL.ko.md: missing"):
                verify()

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
