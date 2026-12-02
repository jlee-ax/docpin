"""Claim-bound scheduling checks on the persistent History enrichment queue."""
import json
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/docpin/app"))
from paper_agent.history_jobs import (
    HISTORY_JOB_LEASE_SECONDS, HISTORY_RETRY_BACKOFF_SECONDS,
    HistoryEnrichmentQueue, HistoryJobError, HistoryJobInput,
)


def ready(_job):
    return True


class EnrichmentDispatch(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(self.folder) / "history.jobs.json"
        self.queue = HistoryEnrichmentQueue(self.path)
        self.now = datetime.now(UTC).replace(microsecond=0)

    def enqueue(self, source, kind="relation_reconcile", *, exact=True):
        scope = dict(relation_input_epoch=4, relation_universe_digest="a" * 64,
                     relation_peer_count=1) if kind == "relation_reconcile" and exact else {}
        return self.queue.enqueue(HistoryJobInput(
            source, "b" * 64, "gen1", "docling_v1", kind, 0, **scope))

    def test_due_lanes_pause_and_terminal_entries(self):
        urgent = self.enqueue("source", "source_baseline")
        self.enqueue("relation")
        status = self.queue.dispatch_status(ready, now=self.now)
        self.assertEqual(status, dict(active=False, urgent=True, routine=True,
                                      provider_active=False, cooperative_routine=False, last_owner_turn=""))
        job = self.queue.claim("worker", ready, now=self.now, owner_turn="first")
        self.assertEqual(job["job_id"], urgent)
        self.queue.finish(urgent, job["claim_id"], "complete", now=self.now)
        self.queue.set_background_paused(True)
        self.assertFalse(self.queue.dispatch_status(
            lambda _item: self.fail("terminal or paused called eligibility"), now=self.now)["routine"])
        self.queue.set_background_paused(False)
        job = self.queue.claim("worker", ready, now=self.now, owner_turn="first")
        self.queue.finish(job["job_id"], job["claim_id"], "failed", now=self.now)
        self.assertFalse(self.queue.dispatch_status(
            lambda _item: self.fail("backoff called eligibility"), now=self.now)["routine"])
        later = self.now + timedelta(seconds=HISTORY_RETRY_BACKOFF_SECONDS[0])
        status = HistoryEnrichmentQueue(self.path).dispatch_status(ready, now=later)
        self.assertTrue(status["routine"])
        self.assertEqual(status["last_owner_turn"], "first")

    def test_contended_grants_and_acknowledgments_across_queue_instances(self):
        self.enqueue("relation")
        job = self.queue.claim("worker", ready, now=self.now, provider_protocol=True)
        ids, first, next_child = (job["job_id"], job["claim_id"]), "0" * 64, "2" * 64

        def try_begin(_):
            store = HistoryEnrichmentQueue(self.path)
            return store.admit_provider_stream(*ids, first, 1, allow_first=True, allow_next=True, now=self.now)

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(try_begin, range(8)))
        self.assertCountEqual(results, ["granted"] + ["invalid"] * 7)
        reopened = HistoryEnrichmentQueue(self.path)
        self.assertTrue(reopened.provider_active(now=self.now))
        self.assertTrue(reopened.relation_provider_matches(*ids, first, now=self.now))
        self.assertFalse(reopened.end_relation_provider(*ids, next_child, now=self.now))
        self.assertTrue(reopened.end_relation_provider(*ids, first, now=self.now))
        self.assertFalse(reopened.provider_active(now=self.now))
        self.assertEqual(reopened.admit_provider_stream(*ids, next_child, 1, allow_first=True,
                                                       allow_next=False, now=self.now), "wait")
        self.assertEqual(reopened.admit_provider_stream(*ids, next_child, 1, allow_first=False,
                                                       allow_next=True, now=self.now), "granted")
        self.assertTrue(self.queue.end_relation_provider(*ids, first, now=self.now))
        self.assertTrue(self.queue.provider_active(now=self.now))
        self.queue.finish(*ids, "deferred", now=self.now)
        journal = json.loads(self.path.read_text())
        self.assertNotIn("relation_provider", journal)
        self.assertNotIn("provider_protocol", journal)

    def test_expiry_backoff_and_old_lease_cannot_release_new_turn(self):
        self.enqueue("relation")
        job = self.queue.claim("w1", ready, now=self.now, provider_protocol=True)
        ids = job["job_id"], job["claim_id"]
        self.assertEqual(self.queue.admit_provider_stream(*ids, "3" * 64, 1, allow_first=True,
                                                         allow_next=True, now=self.now), "granted")
        expiry = self.now + timedelta(seconds=HISTORY_JOB_LEASE_SECONDS)
        self.assertFalse(self.queue.provider_active(now=expiry))
        self.assertFalse(self.queue.dispatch_status(ready, now=expiry)["routine"])
        self.assertIsNone(self.queue.claim("w2", ready, now=expiry))
        later = expiry + timedelta(seconds=HISTORY_RETRY_BACKOFF_SECONDS[0])
        other = self.queue.claim("w2", ready, now=later, provider_protocol=True)
        self.assertNotEqual(other["claim_id"], job["claim_id"])
        self.assertEqual(self.queue.admit_provider_stream(other["job_id"], other["claim_id"], "4" * 64, 1,
                                                         allow_first=True, allow_next=True, now=later), "granted")
        with self.assertRaises(HistoryJobError):
            self.queue.end_relation_provider(*ids, "3" * 64, now=later)
        self.assertTrue(self.queue.provider_active(now=later))

    def test_guarded_coverage_yields_between_paid_streams_and_preserves_identity(self):
        self.queue.enqueue(HistoryJobInput("coverage-source", "b" * 64, "gen", "docling_v1",
                           "source_coverage", 0, evidence_ids=("txt-0001-abcdabcd",),
                           coverage_plan_digest="c" * 64, coverage_total_units=1))
        status = self.queue.dispatch_status(ready, now=self.now)
        self.assertFalse(status["urgent"])
        self.assertTrue(status["routine"])
        job = self.queue.claim("new", ready, owner_turn="first", provider_protocol=True, now=self.now)
        ids = job["job_id"], job["claim_id"]
        self.assertTrue(self.queue.provider_guarded(*ids, now=self.now))
        self.assertTrue(self.queue.cooperative_routine_active(now=self.now))
        self.assertFalse(self.queue.provider_active(now=self.now))
        self.assertEqual(self.queue.dispatch_status(ready, now=self.now)["last_owner_turn"], "")
        first, other = "a" * 64, "b" * 64
        self.assertEqual(self.queue.admit_provider_stream(*ids, first, 1, allow_first=True, allow_next=False,
                                                         owner_turn="first", now=self.now), "granted")
        self.assertEqual(self.queue.dispatch_status(ready, now=self.now)["last_owner_turn"], "first")
        self.assertEqual(self.queue.admit_provider_stream(*ids, first, 2, allow_first=True, allow_next=False,
                                                         now=self.now), "wait")
        reopened = HistoryEnrichmentQueue(self.path)
        self.assertFalse(reopened.provider_active(now=self.now))
        self.assertTrue(reopened.cooperative_routine_active(now=self.now))
        for call, ordinal, expected in ((other, 1, "invalid"), (first, 3, "invalid"),
                                        (first, 1, "invalid"), (first, 2, "wait")):
            self.assertEqual(reopened.admit_provider_stream(*ids, call, ordinal, allow_first=True, allow_next=False,
                                                           owner_turn="bad", now=self.now), expected)
        self.assertEqual(reopened.admit_provider_stream(*ids, first, 2, allow_first=False, allow_next=True,
                                                       owner_turn="second", now=self.now), "granted")
        self.assertEqual(self.queue.admit_provider_stream(*ids, first, 2, allow_first=True, allow_next=False,
                                                         now=self.now), "invalid")
        self.assertTrue(self.queue.provider_active(now=self.now))
        self.assertEqual(reopened.dispatch_status(ready, now=self.now)["last_owner_turn"], "second")

    def test_exact_older_worker_and_parked_current_worker(self):
        self.enqueue("relation")
        old = self.queue.claim("old", ready, now=self.now)
        self.assertTrue(self.queue.provider_active(now=self.now))
        self.assertFalse(self.queue.cooperative_routine_active(now=self.now))
        self.queue.finish(old["job_id"], old["claim_id"], "deferred", now=self.now)
        new = self.queue.claim("new", ready, provider_protocol=True, now=self.now)
        ids, call = (new["job_id"], new["claim_id"]), "d" * 64
        for ordinal, permit, status in ((1, True, "granted"), (2, False, "wait"), (2, True, "granted")):
            self.assertEqual(self.queue.admit_provider_stream(*ids, call, ordinal, allow_first=permit,
                                                             allow_next=permit, now=self.now), status)
            self.assertEqual(self.queue.cooperative_routine_active(now=self.now), status == "wait")
        self.assertTrue(self.queue.end_relation_provider(*ids, call, now=self.now))
        for child in ("e", "f"):
            self.assertEqual(self.queue.admit_provider_stream(*ids, child * 64, 1, allow_first=True,
                                                             allow_next=True, now=self.now), "granted")
            self.queue.end_relation_provider(*ids, child * 64, now=self.now)
        self.assertEqual(self.queue.admit_provider_stream(*ids, call, 1, allow_first=True,
                                                         allow_next=True, now=self.now), "invalid")

    def test_snapshot_callback_can_complete_an_independent_queue_mutation(self):
        self.enqueue("relation")
        with ThreadPoolExecutor(max_workers=1) as executor:
            def read_source(_):
                executor.submit(self.queue.set_background_paused, True).result(timeout=1)
                return True

            self.assertTrue(self.queue.dispatch_status(read_source, now=self.now)["routine"])
        self.assertEqual(self.queue.ready_items(now=self.now), [])
        self.assertIsNone(self.queue.claim("worker", ready, now=self.now))

    def test_old_coverage_and_new_user_relation_have_distinct_boundaries(self):
        self.queue.enqueue(HistoryJobInput("coverage-source", "b" * 64, "gen", "docling_v1",
                           "source_coverage", 0, evidence_ids=("txt-0001-abcdabcd",),
                           coverage_plan_digest="c" * 64, coverage_total_units=1))
        coverage = self.queue.claim("old", ready, now=self.now)
        self.assertTrue(self.queue.provider_active(now=self.now))
        self.queue.finish(coverage["job_id"], coverage["claim_id"], "deferred", now=self.now)
        self.queue.set_background_paused(True)
        self.queue.enqueue(HistoryJobInput("source", "b" * 64, "gen", "docling_v1", "relation_reconcile", 0,
                           request_id="hr-" + "1" * 24, discovery_context="Compare the named concepts.",
                           node_ids=("kg-0000000000000001", "kg-0000000000000002")))
        job = self.queue.claim("new", ready, provider_protocol=True, now=self.now)
        ids = job["job_id"], job["claim_id"]
        self.assertFalse(self.queue.cooperative_routine_active(now=self.now))
        self.assertFalse(self.queue.provider_active(now=self.now))
        self.assertEqual(self.queue.admit_provider_stream(*ids, "a" * 64, 1, allow_first=True,
                                                         allow_next=True, now=self.now), "granted")
        self.assertTrue(self.queue.provider_active(now=self.now))

    def test_opaque_legacy_claim_holds_one_unit(self):
        self.enqueue("relation", exact=False)
        job = self.queue.claim("w", ready, now=self.now, owner_turn="owner-author")
        self.assertTrue(self.queue.provider_active(now=self.now))
        self.assertEqual(self.queue.admit_provider_stream(
            job["job_id"], job["claim_id"], "a" * 64, 1, allow_first=True, allow_next=True, now=self.now), "invalid")
        self.queue.finish(job["job_id"], job["claim_id"], "deferred", now=self.now)
        self.assertFalse(self.queue.provider_active(now=self.now))


if __name__ == "__main__":
    unittest.main()
