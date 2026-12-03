"""Exercise private scope continuity and the explicit owner route through local HTTP."""
import copy
import hashlib
import unittest
from unittest.mock import patch

import test_foundation_recovery as fixture
import test_foundation_protocol_upgrade as upgrade
from scripts.foundation_scope_import import stage

host, server = fixture.host, fixture.server
ROOT, A, B = fixture.ROOT, fixture.A, fixture.B


class ScopeHistory(unittest.TestCase):
    def setUp(self):
        self.api = fixture.FoundationRecovery()
        self.addCleanup(self.api.doCleanups)
        self.api.setUp()

    def reviewed_legacy(self, *, numbered, approved):
        self.api.fresh()
        state = self.api.state()
        job = state["job"]
        for field in ("scope_review_version", "prior_uses", "prior_receipts"):
            del job[field]
        if numbered:
            host.bind_source_assessment(job)
        else:
            del job["quote_selection_version"]
            job["input_hash"] = fixture.previous_input_hash(job)
        server.atomic_write_json(self.api.path, state)
        self.api.run_job(job, fixture.proposal(job), fixture.review(approved))
        terminal = self.api.state()
        self.assertEqual(terminal["job"]["status"], "complete")
        self.assertNotIn("packets", terminal["job"])
        return terminal, job["packets"]

    def owner_request(self, state):
        return {"scope_id": fixture.SCOPE, "candidate_id": ROOT, "input_hash": state["job"]["input_hash"]}

    def test_explicit_owner_reuses_current_native_packet_and_preserves_both_prior_receipts(self):
        archived, _ = self.reviewed_legacy(numbered=False, approved=True)
        accepted = host.archived_accepted_entry(archived, scope=fixture.SCOPE, candidate_id=ROOT)
        self.assertEqual(accepted, archived["entries"][ROOT])
        previous, packets = self.reviewed_legacy(numbered=True, approved=False)
        request = {**self.owner_request(previous), "compare_node_ids": [A, B]}
        self.assertIsNone(self.api.claim())
        self.assertFalse(host.view(previous, self.api.graph)["foundations"])
        self.assertEqual(previous, self.api.state())

        def queue():
            return self.api.post("reevaluate_scope", **request)

        self.assertFalse(self.api.post("reevaluate_scope", **dict(request, scope_id="other"))["accepted"])
        self.assertFalse(self.api.post("reevaluate_scope", **dict(request, input_hash="0" * 64))["accepted"])
        self.assertFalse(self.api.post("reevaluate_scope", **dict(request, compare_node_ids=[A, A]))["accepted"])
        self.assertFalse(self.api.post("reevaluate_scope", **dict(request, compare_node_ids=[A, ROOT]))["accepted"])
        self.assertRaises(fixture.DocPinTransportError, self.api.post, "reevaluate_scope", **request, entry=accepted)
        self.assertEqual(previous, self.api.state())
        prior_path = self.api.cfg.data_dir / "historical-fixture.json"
        server.atomic_write_json(prior_path, archived)
        with self.assertRaises(ValueError):
            stage(self.api.cfg.data_dir, prior_path, "0" * 64, ROOT, request["input_hash"])
        stage(self.api.cfg.data_dir, prior_path, hashlib.sha256(prior_path.read_bytes()).hexdigest(),
              ROOT, request["input_hash"])
        self.assertTrue(queue()["accepted"])
        self.assertFalse(queue()["accepted"])
        self.assertEqual(previous["calls"], self.api.state()["calls"])
        with patch.object(host, "_BOOT", "scope-review-restarted"):
            job = self.api.claim()
            self.assertEqual(job["scope_review_version"], 1)
            self.assertEqual(job["scope_comparison"], {ROOT: [A, B]})
            self.assertEqual(job["packets"], packets)
            self.assertEqual(job["prior_uses"][ROOT][0]["references"], accepted["item"]["dependencies"][0]["references"])
            self.assertEqual(job["prior_uses"][ROOT][0]["status"], "current")
            persisted = self.api.state()["job"]
            self.assertEqual(persisted["prior_receipts"], {ROOT: accepted["receipt"]})
            self.assertEqual(persisted["prior_review_receipt"], previous["entries"][ROOT]["receipt"])
            self.assertEqual(persisted["input_hash"], host._scope_input_hash(persisted))
            self.assertNotEqual(persisted["input_hash"],
                host._scope_input_hash({**persisted, "scope_comparison": {ROOT: [B, A]}}))
            prompts, _ = self.api.run_job(job, fixture.proposal(job, "shared"),
                                          fixture.scope_review(job, True, (A, B)))
            self.assertIsNone(self.api.claim())
        for prompt in prompts:
            self.assertIn("prior_uses", prompt)
            self.assertIn("scope_comparison", prompt)
            self.assertIn(fixture.TEXT[A], prompt)
        final = self.api.state()
        self.assertEqual(final["calls"], previous["calls"] + 2)
        self.assertEqual(final["job"]["spent"], {"author": 1, "review": 1})
        self.assertEqual(final["scope_reassessments"][persisted["scope_reassessment_key"]]["review"], previous["entries"][ROOT])
        entry = final["entries"][ROOT]
        self.assertEqual(entry["status"], "approved")
        self.assertEqual(entry["item"]["scope"], "shared")
        self.assertEqual(entry["review_basis"]["comparisons"][0]["outcome"], "different")
        self.assertFalse(queue()["accepted"])
        self.assertFalse(self.api.post("reevaluate_scope", **dict(request, compare_node_ids=[B, A]))["accepted"])
        self.assertEqual(final, self.api.state())
        self.assertEqual(host.view(final, self.api.graph)["foundations"][0]["scope_review_reason"],
                         entry["review_basis"]["comparisons"][0]["reason"])

    def test_displaced_42_owner_result_revalidates_originals_at_claim_and_before_author(self):
        stock = upgrade.SourceProtocolUpgrade()
        self.addCleanup(stock.doCleanups)
        stock.setUp()
        stock.state["discovery"]["spent"] = 1
        server.atomic_write_json(self.api.path, stock.state)
        self.assertTrue(self.api.post("retry_failed_author", **{k: v for k, v in stock.request.items() if k != "action"})["accepted"])
        job42 = self.api.claim()
        self.api.run_job(job42, fixture.proposal(job42), fixture.review(False))
        terminal42 = self.api.state()
        request = self.owner_request(terminal42)
        displaced = {**terminal42, "job": None}
        server.atomic_write_json(self.api.path, displaced)
        self.assertIsNone(self.api.claim())
        self.assertTrue(self.api.post("reevaluate_scope", **request)["accepted"])
        self.api.texts[A] += " Unplanned passage change."
        self.assertIsNone(self.api.claim())
        self.assertEqual(self.api.state()["entries"], displaced["entries"])
        self.assertFalse(self.api.state().get("scope_reassessments"))
        self.api.texts[A] = fixture.TEXT[A]
        self.assertTrue(self.api.post("reevaluate_scope", **request)["accepted"])
        fresh = self.api.claim()
        self.assertEqual(fresh["packets"], job42["packets"])
        self.api.settings["modes"]["background"]["review"] = "medium"
        self.assertFalse(self.api.post("dispatch", **fixture.identity(fresh), phase="author")["continue"])
        self.assertFalse(self.api.state().get("scope_reassessments"))
        self.api.settings["modes"]["background"]["review"] = fixture.CONFIG["review"]
        self.assertTrue(self.api.post("reevaluate_scope", **request)["accepted"])
        fresh = self.api.claim()
        self.api.run_job(fresh, fixture.proposal(fresh), fixture.scope_review(fresh, False))
        terminal43 = self.api.state()
        self.assertEqual(terminal43["entries"][ROOT]["status"], "rejected")
        self.assertEqual(terminal43["entries"][ROOT]["scope_review_version"], 1)
        self.assertEqual(terminal43["retained_quote_failure"], terminal42["retained_quote_failure"])
        self.assertEqual(terminal43["source_reassessments"], terminal42["source_reassessments"])
        self.assertFalse(self.api.post("reevaluate_scope", **request)["accepted"])
        self.assertIsNone(self.api.claim())
        self.assertEqual(terminal43, self.api.state())

    def test_later_rejection_keeps_latest_approved_route_and_projects_only_exact_live_refs(self):
        previous, _ = self.reviewed_legacy(numbered=True, approved=True)
        original = previous["entries"][ROOT]
        request = self.owner_request(previous)
        self.assertTrue(self.api.post("reevaluate_scope", **request)["accepted"])
        job = self.api.claim()
        self.api.run_job(job, fixture.proposal(job), fixture.scope_review(job, False, (A, B), assessment="scope_conflict"))
        final = self.api.state()
        self.assertEqual(final["entries"][ROOT]["status"], "rejected")
        self.assertEqual(final["accepted_prior_uses"][ROOT], original)
        self.assertFalse(host.view(final, self.api.graph)["foundations"])
        prior = job["prior_uses"][ROOT][0]
        self.assertEqual(prior["status"], "current")
        self.assertEqual(prior["references"], original["item"]["dependencies"][0]["references"])
        for change, status in (("generation", "stale"), ("quote", "stale"), ("endpoint", "stale"),
                               ("truncated", "unavailable")):
            with self.subTest(change=change):
                graph, packets = copy.deepcopy(self.api.graph), copy.deepcopy(job["packets"])
                ref = prior["references"][0]
                record = next(r for r in packets[0]["evidence"] if r["evidence_id"] == ref["evidence_id"])
                if change == "generation":
                    graph["sources"][ref["source_id"]]["artifact_generation"] = "replacement"
                elif change == "quote":
                    record["text"] += " A new fact."
                    record["text"] = record["text"].replace("extension", "different")
                elif change == "endpoint":
                    record["node_ids"].remove(ROOT)
                else:
                    packets[0]["evidence"].remove(record)
                routes, receipts = host.project_prior_uses(final, graph, packets)
                self.assertEqual(routes[ROOT][0]["status"], status)
                self.assertEqual(routes[ROOT][0]["references"], [])
                self.assertEqual(receipts, {ROOT: original["receipt"]})
        self.assertEqual(final, self.api.state())

    def test_ordinary_fresh_candidate_reuses_accepted_route_after_source_fingerprint_changes(self):
        previous, _ = self.reviewed_legacy(numbered=True, approved=True)
        graph = copy.deepcopy(self.api.graph)
        graph["candidates"][ROOT]["input"] = host.digest(["new graph dependency version", ROOT])
        graph["cohort"] = host.digest([graph["cohort"], graph["candidates"][ROOT]["input"]])
        self.api.graph_reader.return_value = graph
        scout = self.api.claim()
        self.api.run_job(scout, {"candidate_ids": []})
        fresh = self.api.claim()
        self.assertEqual(fresh["scope_review_version"], 1)
        self.assertEqual(fresh["prior_uses"][ROOT][0]["status"], "current")
        self.assertEqual(self.api.state()["job"]["prior_receipts"][ROOT], previous["entries"][ROOT]["receipt"])
        changed = self.api.state()
        changed["job"]["prior_uses"][ROOT][0]["explanation"] = "Altered interpretation."
        server.atomic_write_json(self.api.path, changed)
        self.assertFalse(self.api.post("dispatch", **fixture.identity(fresh), phase="author")["continue"])
        self.assertEqual(self.api.state()["job"]["spent"], {})

    def test_owner_reservation_does_not_revoke_a_live_scout(self):
        previous, _ = self.reviewed_legacy(numbered=True, approved=False)
        request = self.owner_request(previous)
        self.api.change_other_paper()
        discovery = self.api.claim()
        identity = fixture.identity(discovery)
        self.assertTrue(self.api.post("dispatch", **identity, phase="scout")["continue"])
        self.assertTrue(self.api.post("reevaluate_scope", **request)["accepted"])
        self.assertEqual(self.api.state()["job"]["lease_id"], discovery["lease_id"])
        self.assertIsNone(self.api.claim())
        self.assertTrue(self.api.post("select", **identity, candidate_ids=[])["accepted"])
        fresh = self.api.claim()
        self.assertEqual(fresh["scope_review_version"], 1)
        self.assertEqual(fresh["packets"][0]["id"], ROOT)

    def test_owner_source_loss_after_author_does_not_spend_review_or_retry(self):
        previous, _ = self.reviewed_legacy(numbered=True, approved=False)
        request = self.owner_request(previous)
        self.assertTrue(self.api.post("reevaluate_scope", **request)["accepted"])
        job = self.api.claim()
        identity = fixture.identity(job)
        self.assertTrue(self.api.post("dispatch", **identity, phase="author")["continue"])
        authored = host.bind_author_selections(fixture.proposal(job)["items"], job["packets"])
        self.assertTrue(self.api.post("propose", **identity, items=authored)["continue"])
        del self.api.texts[A]
        self.assertFalse(self.api.post("dispatch", **identity, phase="review")["continue"])
        self.api.texts[A] = fixture.TEXT[A]
        final = self.api.state()
        self.assertEqual(final["job"]["status"], "obsolete")
        self.assertEqual(final["job"]["spent"], {"author": 1})
        self.assertEqual(final["entries"][ROOT], previous["entries"][ROOT])
        self.assertFalse(self.api.post("reevaluate_scope", **request)["accepted"])

    def test_refetches_a_recorded_passage_omitted_by_bounded_traversal(self):
        previous, _ = self.reviewed_legacy(numbered=True, approved=True)
        graph = copy.deepcopy(self.api.graph)
        candidate = graph["candidates"][ROOT]
        # Three new exact passages precede the historical witness in this relation.
        peers = {peer["id"]: peer for peer in candidate["peers"]}
        edge = next(item for item in candidate["edges"] if item["target"] == A)
        ids = ["exact-1", "exact-2", "exact-3", A]
        for item in (peers[A], edge):
            item["source_refs"][0]["evidence_ids"] = ids
        for evidence_id in ids[:-1]:
            self.api.texts[evidence_id] = f"Source paragraph {evidence_id}."
        candidate["input"] = host.digest(["expanded relation", ROOT])
        graph["cohort"] = host.digest([graph["cohort"], candidate["input"]])
        baseline = host.make_packet(candidate, lambda sid, gen, evidence_id: self.api.texts[evidence_id])
        self.assertNotIn(A, [record["evidence_id"] for record in baseline["evidence"]])
        self.api.graph_reader.return_value = self.api.graph = graph
        self.api.run_job(self.api.claim(), {"candidate_ids": []})
        fresh = self.api.claim()
        evidence = fresh["packets"][0]["evidence"]
        self.assertEqual(evidence[:-1], baseline["evidence"])
        self.assertEqual(evidence[-1]["evidence_id"], A)
        self.assertEqual(evidence[-1]["text"], fixture.TEXT[A])
        self.assertEqual(fresh["prior_uses"][ROOT][0]["status"], "current")
        self.assertEqual(self.api.state()["job"]["prior_receipts"][ROOT], previous["entries"][ROOT]["receipt"])


if __name__ == "__main__":
    unittest.main()
