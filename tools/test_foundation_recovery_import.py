"""Exercise offline legacy-journal staging with synthetic, owner-controlled snapshots."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins/docpin/app/scripts"
sys.path.insert(0, str(SCRIPTS))
import foundation_recovery_import as recovery


class FoundationRecoveryImport(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data = self.folder / "data"
        self.sources = self.data / "sources"
        self.sources.mkdir(parents=True)
        self.node, self.other = ("kg-" + n * 16 for n in ("1", "2"))
        self.scope, self.fingerprint = "a" * 32, "f" * 64
        config = {"model": "openai-codex/test", "author": "high", "review": "high"}
        inputs = {self.node: self.fingerprint}
        packets = [{"id": self.node, "label": "Bound", "kind": "concept", "summary": "",
                    "dependencies": [{"id": self.other, "label": "Estimate", "relation": "supports"}],
                    "evidence": [{"index": 0, "source_id": "paper", "generation": "synthetic-gen",
                                  "evidence_id": "text-1", "node_ids": [self.node, self.other],
                                  "text": "The estimate assumes a positive constant."}], "truncated": False}]
        self.hash = recovery.digest([recovery.POLICY, self.scope, config, packets, inputs])
        old = {"scope_id": self.scope, "input_hash": self.hash, "config": config, "inputs": inputs,
               "packets": packets, "spent": {"author": 1}, "status": "failed", "dispatched": "author",
               "lease_id": "e" * 32, "boot": "6" * 32, "expires": 1500, "started": {"author": 1150}}
        self.prior = {"policy": recovery.POLICY, "scope": self.scope, "version": 147, "calls": 49,
                      "cohort": "1" * 64, "known": inputs,
                      "entries": {self.node: {"input": self.fingerprint, "status": "failed"}},
                      "discovery": {"cohort": "1" * 64, "spent": 1, "status": "complete"}, "job": old}
        self.later = copy.deepcopy(self.prior)
        self.later.update(version=157, calls=53, cohort="2" * 64,
                          discovery={"cohort": "2" * 64, "spent": 1, "status": "complete"},
                          job={"status": "active", "spent": {"author": 2, "review": 1}, "scope_id": self.scope,
                               "input_hash": "9" * 64, "inputs": {self.other: "4" * 64}, "config": dict(config)})
        self.prior_path, self.later_path = self.folder / "prior.json", self.folder / "later.json"
        self.live_path = self.sources / "history.foundations.json"
        self.write(self.data / "state.json", {"research_scope_id": self.scope})

    def write(self, path, obj):
        raw = json.dumps(obj).encode()
        path.write_bytes(raw)
        return hashlib.sha256(raw).hexdigest()

    def prepare(self, old=None, later=None, current=None):
        old = self.prior if old is None else old
        later = self.later if later is None else later
        prior_sha = self.write(self.prior_path, old)
        later_sha = self.write(self.later_path, later)
        self.write(self.live_path, later if current is None else current)
        return (self.data, self.prior_path, prior_sha, self.later_path, later_sha, self.node, self.hash)

    def test_native_call_accounting_and_exact_private_readback(self):
        args = self.prepare()
        live_bytes = self.live_path.read_bytes()
        result = recovery.stage(*args)
        original_bytes = result.read_bytes()
        self.assertEqual(result, recovery.stage(*args))
        self.assertEqual(result.read_bytes(), original_bytes)
        self.assertEqual(self.live_path.read_bytes(), live_bytes)
        self.assertEqual(result.parent, self.data / ".foundation-recovery")
        self.assertEqual(list(self.sources.iterdir()), [self.live_path])
        if os.name != "nt":
            self.assertEqual(result.stat().st_mode & 0o777, 0o600)
            self.assertEqual(result.parent.stat().st_mode & 0o777, 0o700)
        expected = {"scope": self.scope, "job": self.prior["job"], "entries": self.prior["entries"]}
        self.assertEqual(recovery.read_staged_recovery(self.sources, self.scope, self.hash, self.node), expected)
        for scope, input_hash, node in [(self.scope, "../prior.json", self.node), ("b" * 32, self.hash, self.node),
                                        (self.scope, self.hash, self.other)]:
            self.assertIsNone(recovery.read_staged_recovery(self.sources, scope, input_hash, node))
        original = json.loads(result.read_bytes())
        original["job"]["packets"][0]["evidence"][0]["text"] = "Changed after staging."
        self.write(result, original)
        self.assertIsNone(recovery.read_staged_recovery(self.sources, self.scope, self.hash, self.node))
        with self.assertRaises(ValueError):
            recovery.stage(*args)

    def test_same_cohort_zero_dispatch_and_count_scout_once(self):
        same_cohort = copy.deepcopy(self.later)
        same_cohort.update(cohort=self.prior["cohort"], discovery=copy.deepcopy(self.prior["discovery"]), calls=49)
        same_cohort["job"]["spent"] = {}
        path = recovery.stage(*self.prepare(later=same_cohort))
        self.assertTrue(path.is_file())
        path.unlink()  # The next control models a different timeline.
        # A scout catalog can legitimately include the original candidate. It is not an assessment of it.
        scout = copy.deepcopy(self.later)
        scout["calls"] = 50
        scout["job"].update(kind="discovery", spent={"scout": 1}, cohort=scout["cohort"],
                            inputs={self.node: self.fingerprint})
        self.assertTrue(recovery.stage(*self.prepare(later=scout)).is_file())
        scout["calls"] += 1
        with self.assertRaises(ValueError):
            recovery.stage(*self.prepare(later=scout))

    def test_displacement_to_current_and_staging_to_request_each_conserve_calls(self):
        current = copy.deepcopy(self.later)
        current.update(version=165, calls=56)
        current["job"]["input_hash"] = "8" * 64
        current["job"]["inputs"] = {"kg-" + "3" * 16: "5" * 64}
        current["job"]["spent"] = {"author": 2, "review": 1}
        # Prior 49 -> new scout + foreign 2 authors/1 review -> 53.
        # Witness 53 -> a distinct foreign 2 authors/1 review in the same cohort -> 56.
        args = self.prepare(current=current)
        self.assertTrue(recovery.stage(*args).is_file())
        self.assertIsNotNone(recovery.read_staged_recovery(self.sources, self.scope, self.hash, self.node))
        current["version"] += 1
        current["calls"] += 1  # The observed distinct job cannot explain this dispatch.
        self.write(self.live_path, current)
        self.assertIsNone(recovery.read_staged_recovery(self.sources, self.scope, self.hash, self.node))
        with self.assertRaises(ValueError):
            recovery.stage(*args)
        current["calls"] -= 1
        current["job"]["legacy_author_retry"] = True  # Imported one author reservation predates this interval.
        self.write(self.live_path, current)
        self.assertIsNone(recovery.read_staged_recovery(self.sources, self.scope, self.hash, self.node))

    def test_continuing_job_cannot_recount_earlier_dispatches(self):
        witness = copy.deepcopy(self.later)
        witness.update(calls=51)
        witness["job"]["spent"] = {"author": 1}
        current = copy.deepcopy(witness)
        current.update(version=160, calls=52)
        current["job"]["spent"]["review"] = 1
        args = self.prepare(later=witness, current=current)
        self.assertTrue(recovery.stage(*args).is_file())
        current["calls"] += 1  # The first author call was already counted in the witness.
        self.write(self.live_path, current)
        self.assertIsNone(recovery.read_staged_recovery(self.sources, self.scope, self.hash, self.node))
        with self.assertRaises(ValueError):
            recovery.stage(*args)

    def test_ambiguous_displacement_denied(self):
        for case in ("unexplained_call", "decreased_calls", "same_version", "overlap", "profile",
                     "review_without_author", "excess_spent", "true_counter", "discovery_regressed",
                     "changed_originals", "changed_scope", "candidate_voted", "prior_reviewed",
                     "prior_modern", "current_older", "current_changed", "current_spent", "current_active"):
            with self.subTest(case=case):
                p, w, live = map(copy.deepcopy, (self.prior, self.later, self.later))
                if case == "unexplained_call": w["calls"] += 1
                if case == "decreased_calls": w["calls"] = p["calls"] - 1
                if case == "same_version": w["version"] = p["version"]
                if case == "overlap": w["job"]["inputs"][self.node] = self.fingerprint
                if case == "profile": w["job"]["config"]["review"] = "low"
                if case == "review_without_author": w["job"]["spent"]["author"] = 0
                if case == "excess_spent": w["job"]["spent"]["author"] = 3
                if case == "true_counter": w["job"]["spent"]["review"] = True
                if case == "discovery_regressed": w["discovery"]["cohort"] = p["cohort"]
                if case == "changed_originals": p["job"]["packets"][0]["evidence"][0]["text"] += " changed"
                if case == "changed_scope": w["scope"] = "b" * 32
                if case == "candidate_voted": w["entries"][self.node]["status"] = "approved"
                if case == "prior_reviewed": p["job"]["spent"]["review"] = 1
                if case == "prior_modern": p["job"]["author_recovery_version"] = 1
                if case == "current_older": live["calls"] -= 1
                if case == "current_changed": live["known"][self.node] = "0" * 64
                if case == "current_spent":
                    live["legacy_author_spent"] = {recovery.digest([self.node, self.fingerprint]): self.hash}
                if case == "current_active": live["job"]["inputs"][self.node] = self.fingerprint
                with self.assertRaises(ValueError):
                    recovery.stage(*self.prepare(p, w, live))
                self.assertFalse(recovery.stage_path(self.sources, self.hash).exists())

    def test_operator_cli_requires_both_pinned_files(self):
        args = self.prepare()
        command = [sys.executable, "-B", str(SCRIPTS / "foundation_recovery_import.py")]
        for name, value in zip(("data-dir", "prior", "prior-sha256", "displaced", "displaced-sha256",
                               "candidate-id", "input-hash"), args):
            command.extend(("--" + name, str(value)))
        for option in ("--prior-sha256", "--displaced-sha256"):
            failing = command.copy()
            failing[failing.index(option) + 1] = "0" * 64
            result = subprocess.run(failing, capture_output=True, text=True, timeout=15)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(recovery.stage_path(self.sources, self.hash).exists())
        result = subprocess.run(command, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(recovery.stage_path(self.sources, self.hash).is_file())

    def test_staging_never_overwrites_a_link(self):
        args = self.prepare()
        path = recovery.stage_path(self.sources, self.hash)
        path.parent.mkdir(mode=0o700)
        victim = self.folder / "untouched.txt"
        victim.write_text("unchanged")
        try:
            path.symlink_to(victim)
        except (OSError, NotImplementedError):
            self.skipTest("Local account cannot create symbolic links.")
        with self.assertRaises(ValueError):
            recovery.stage(*args)
        self.assertTrue(path.is_symlink())
        self.assertEqual(victim.read_text(), "unchanged")
        self.assertIsNone(recovery.read_staged_recovery(self.sources, self.scope, self.hash, self.node))

    def test_staging_directory_cannot_point_to_a_capsule(self):
        args = self.prepare()
        destination = recovery.stage_path(self.sources, self.hash).parent
        self.assertIsNone(recovery.read_staged_recovery(self.sources, self.scope, self.hash, self.node))
        self.assertFalse(destination.exists())
        try:
            destination.symlink_to(self.sources, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Local account cannot create symbolic links.")
        with self.assertRaises(ValueError):
            recovery.stage(*args)
        self.assertEqual(list(self.sources.iterdir()), [self.live_path])


if __name__ == "__main__":
    unittest.main()
