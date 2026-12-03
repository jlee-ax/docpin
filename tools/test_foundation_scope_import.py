"""A legacy approval can supply navigation pointers only for its local assessment."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1] / "plugins/docpin/app"
sys.path.insert(0, str(APP))
from scripts import foundation_scope_import as archive


class ScopeImport(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data = self.root / "data"
        self.sources = self.data / "sources"
        self.sources.mkdir(parents=True)
        self.scope, self.target, self.key = "e" * 32, "kg-" + "c" * 16, "b" * 64
        self.old = self.root / "prior.json"
        ref = {"source_id": "paper-a", "generation": "g1", "evidence_id": "text-a", "quote": "Positive slope."}
        item = {"candidate_id": self.target, "scope": "local", "role": "formal_prerequisite",
                "principle": "A positive slope.", "reason": "The source applies this condition.",
                "dependencies": [{"node_id": "kg-" + "d" * 16, "label": "Ordering",
                                  "explanation": "It preserves order.", "references": [ref]}]}
        self.entry = {"status": "approved", "input": "a" * 64, "receipt": "d" * 64,
                      "review": "The cited condition supports order preservation.", "model": {
                          "model": "test", "author": "medium", "review": "high"},
                      "seconds": {"author": 2, "review": 3}, "item": item}
        self.history = {"scope": self.scope, "policy": archive.POLICY, "version": 9, "calls": 3,
                        "job": None, "entries": {self.target: self.entry, "unrelated": {"private": "OTHER_PAPER"}}}
        (self.data / "state.json").write_text(json.dumps({"research_scope_id": self.scope}))
        self.journal = self.sources / "history.foundations.json"
        self.journal.write_text(json.dumps(dict(self.history, entries={self.target: {"status": "rejected"}})))
        self.save()

    def save(self):
        raw = json.dumps(self.history).encode()
        self.old.write_bytes(raw)
        self.sha = hashlib.sha256(raw).hexdigest()

    def stage(self):
        return archive.stage(self.data, self.old, self.sha, self.target, self.key)

    def read(self):
        return archive.read_staged_scope_continuity(self.sources, self.scope, self.target, self.key)

    def test_cli_stages_only_one_historical_entry_without_changing_the_live_journal(self):
        before = self.journal.read_bytes()
        subprocess.run([sys.executable, "-B", str(APP / "scripts/foundation_scope_import.py"),
                        "--data-dir", str(self.data), "--prior", str(self.old), "--prior-sha256", self.sha,
                        "--candidate-id", self.target, "--input-hash", self.key], capture_output=True, check=True)
        self.assertEqual(self.read(), self.entry)
        self.assertEqual(self.journal.read_bytes(), before)
        self.assertNotIn(b"OTHER_PAPER", self.stage().read_bytes())
        self.assertIsNone(archive.read_staged_scope_continuity(self.sources, self.scope, self.target, "a" * 64))

    def test_stale_scope_or_forged_matching_terminal_job_cannot_supply_a_prior(self):
        self.history["scope"] = "f" * 32
        self.save()
        with self.assertRaises(ValueError):
            self.stage()
        self.history["scope"] = self.scope
        self.history["job"] = {"status": "complete", "inputs": {self.target: "a" * 64}}
        self.save()
        with self.assertRaises(ValueError):
            self.stage()
        self.assertIsNone(self.read())

    def test_rejects_damaged_changed_or_unapproved_records(self):
        path = self.stage()
        stage = json.loads(path.read_bytes())
        stage["record"]["prior"]["entries"][self.target]["item"]["scope"] = "shared"
        path.write_text(json.dumps(stage))
        self.assertIsNone(self.read())
        self.sha = "1" * 64
        with self.assertRaises(ValueError):
            self.stage()
        self.entry["status"] = "rejected"
        self.save()
        with self.assertRaises(ValueError):
            self.stage()

    def test_staging_owner_protection(self):
        path = self.stage()
        self.assertEqual(self.read(), self.entry)
        alias = path.with_name("alias.json")
        os.link(path, alias)
        self.assertIsNone(self.read())
        alias.unlink()
        self.assertEqual(self.read(), self.entry)
        if os.name != "nt":
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            path.chmod(0o644)
            self.assertIsNone(self.read())


if __name__ == "__main__":
    unittest.main()
