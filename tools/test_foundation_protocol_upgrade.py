"""An owner can explicitly reassess one .41 quote-copy failure using source spans."""
import copy
from pathlib import Path
import tempfile
import unittest

from test_foundation_recovery import CONFIG, ROOT, SCOPE, TEXT, host, make_graph


class SourceProtocolUpgrade(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.graph = make_graph(folder)
        self.text = dict(TEXT)
        self.source = lambda source_id, generation, evidence_id: self.text.get(evidence_id)
        fingerprint = self.graph["candidates"][ROOT]["input"]
        inputs = {ROOT: fingerprint}
        packets = [host.make_packet(self.graph["candidates"][ROOT], self.source)]
        original_hash = host.digest([host.POLICY, SCOPE, CONFIG, packets, inputs])
        self.old = {"status": "failed", "boot": "old", "expires": 0, "scope_id": SCOPE,
                    "lease_id": "old-lease", "spent": {"author": 2}, "dispatched": "author",
                    "inputs": inputs, "config": dict(CONFIG), "packets": packets, "input_hash": original_hash,
                    "author_recovery_version": 1, "author_recovery_rule": "quote"}
        self.state = {"scope": SCOPE, "policy": host.POLICY, "job": copy.deepcopy(self.old),
                      "entries": {ROOT: {"input": fingerprint, "status": "failed",
                                         "author_recovery_version": 1, "author_invalid_rule": "quote"}},
                      "cohort": self.graph["cohort"], "scheduled": [ROOT], "version": 4, "calls": 2,
                      "discovery": {"status": "complete", "cohort": self.graph["cohort"], "selected": [ROOT]}}
        self.request = {"action": "retry_failed_author", "scope_id": SCOPE,
                        "input_hash": original_hash, "candidate_id": ROOT}

    def post(self, data, *, eligible=True, recovery_config=CONFIG):
        return host.operation(self.state, self.graph, data, fetch=self.source, eligible=eligible,
                              recovery_config=recovery_config, now=1000)

    def claim(self, eligible=True):
        return self.post({"action": "claim", "config": dict(CONFIG)}, eligible=eligible)["job"]

    def test_new_contract_once_with_same_native_passages_and_a_separate_prior_receipt(self):
        self.assertIsNone(self.claim())
        self.assertTrue(self.post(self.request)["accepted"])
        self.assertFalse(self.post(self.request)["accepted"])
        reserved = host.ready_recovery(self.state, now=1000)
        self.assertEqual(reserved, self.state["pending_legacy_author"]["input_hash"])
        self.assertIsNone(self.claim(eligible=False))
        self.assertEqual(self.state["job"], self.old)
        view = host.view(self.state, self.graph)
        self.assertEqual(view["assessment"]["pending"], 1)
        fresh = self.claim()
        self.assertEqual(fresh["packets"], self.old["packets"])
        self.assertEqual(fresh["config"], self.old["config"])
        self.assertNotEqual(fresh["input_hash"], self.old["input_hash"])
        self.assertEqual(fresh["input_hash"], reserved)
        self.assertEqual(self.state["calls"], 2)
        self.assertEqual(self.state["job"]["spent"], {})
        self.assertEqual(self.state["retained_quote_failure"], self.old)
        self.assertFalse(self.post(self.request)["accepted"])
        self.assertIsNone(self.claim())
        identity = {k: fresh[k] for k in ("scope_id", "input_hash", "lease_id")}
        for attempt in range(2):
            self.assertTrue(self.post(dict(action="dispatch", phase="author", **identity))["continue"])
            self.assertTrue(self.post(dict(action="author_invalid", rule="quote", **identity))["accepted"])
            if attempt == 0:
                renewed = self.claim()
                self.assertEqual(renewed["input_hash"], fresh["input_hash"])
                identity["lease_id"] = renewed["lease_id"]
        self.assertEqual(self.state["calls"], 4)
        self.assertEqual(self.state["job"]["status"], "failed")
        self.assertFalse(self.post(self.request)["accepted"])
        self.assertFalse(self.post(dict(self.request, input_hash=fresh["input_hash"]))["accepted"])
        self.assertIsNone(self.claim())
        self.assertEqual(self.state["retained_quote_failure"], self.old)

    def test_never_reopens_reviewed_rejected_transient_or_wrongly_bound_work(self):
        original = copy.deepcopy(self.state)
        for edits in ({"spent": {"author": 1}}, {"author_recovery_rule": "json"},
                      {"scope_id": "elsewhere"}, {"proposal_hash": "previous-review"},
                      {"completion_hash": "terminal"}, {"status": "complete"}, {"input_hash": "stale"}):
            with self.subTest(edits=edits):
                self.state = copy.deepcopy(original)
                self.state["job"].update(edits)
                self.assertFalse(self.post(self.request)["accepted"])
        for status in ("approved", "rejected"):
            self.state = copy.deepcopy(original)
            self.state["entries"][ROOT]["status"] = status
            self.assertFalse(self.post(self.request)["accepted"])
        self.state = copy.deepcopy(original)
        self.assertFalse(self.post(dict(self.request, scope_id="wrong"))["accepted"])
        self.assertFalse(self.post(self.request, recovery_config=dict(CONFIG, review="other"))["accepted"])
        self.text[ROOT] += " A different source passage."
        self.assertFalse(self.post(self.request)["accepted"])

    def test_pending_owner_request_rechecks_the_sources_before_spending(self):
        self.assertTrue(self.post(self.request)["accepted"])
        self.text[ROOT] += " Changed while queued."
        self.assertIsNone(self.claim())
        self.assertEqual(self.state["job"], self.old)
        self.assertEqual(self.state["calls"], 2)
        self.assertFalse(self.state.get("source_reassessments"))
        self.text[ROOT] = TEXT[ROOT]
        self.assertTrue(self.post(self.request)["accepted"])
        self.assertIsNotNone(self.claim())

    def test_profile_change_before_first_call_releases_unspent_assessment(self):
        self.assertTrue(self.post(self.request)["accepted"])
        self.assertIsNotNone(self.claim())
        self.assertIsNone(self.post({"action": "claim", "config": dict(CONFIG, author="high")})["job"])
        self.assertEqual(self.state["job"], self.old)
        self.assertFalse(self.state.get("source_reassessments"))
        self.assertTrue(self.post(self.request)["accepted"])
        self.assertIsNotNone(self.claim())
        self.assertEqual(self.state["calls"], 2)

    def test_other_active_discovery_survives_owner_request(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.graph = make_graph(folder, separate_paper=True)
        discovery = self.claim()
        self.assertEqual(discovery["kind"], "discovery")
        self.assertTrue(self.post(self.request)["accepted"])
        self.assertIsNone(self.claim())
        self.assertEqual(self.state["job"]["input_hash"], discovery["input_hash"])
        identity = {k: discovery[k] for k in ("lease_id", "scope_id", "input_hash")}
        self.assertTrue(self.post(dict(action="dispatch", phase="scout", **identity))["continue"])
        self.assertTrue(self.post(dict(action="select", candidate_ids=[], **identity))["accepted"])
        owner = self.claim()
        self.assertEqual(owner["packets"], self.old["packets"])
        self.assertEqual(self.state["retained_quote_failure"], self.old)


if __name__ == "__main__":
    unittest.main()
