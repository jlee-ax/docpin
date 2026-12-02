"""Exercise Foundation/History scheduling through the packaged code's HTTP routes in a temporary root."""
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

import test_foundation_recovery as fixture
import test_foundation_workflow as workflow
from paper_agent.history_jobs import HistoryJobInput

server = fixture.server


class FoundationScheduling(unittest.TestCase):
    def setUp(self):
        self.app = workflow.FoundationWorkflow()
        self.addCleanup(self.app.doCleanups)
        self.app.setUp()
        self.assertTrue(self.app.foundation(**self.app.request)["accepted"])

    def state(self):
        return server.read_json_file(self.app.path)

    def reserve(self, job, phase="author"):
        return self.app.foundation(action="dispatch", phase=phase, **fixture.identity(job))["continue"]

    def defer_relation(self, job):
        return self.app.post("/api/history/enrichment-result", status="deferred",
                             job_id=job["job_id"], claim_id=job["claim_id"])["status"]

    def race(self, *calls):
        barrier = threading.Barrier(len(calls), timeout=5)

        def synchronized(call):
            barrier.wait()
            return call()

        with ThreadPoolExecutor(max_workers=len(calls)) as pool:
            futures = [pool.submit(synchronized, call) for call in calls]
            return [future.result(timeout=10) for future in futures]

    def test_simultaneous_claims_and_dispatch_reserve_once_with_backlog(self):
        calls = self.state()["calls"]
        rel, a, b = self.race(self.app.relation_claim, self.app.owner_claim, self.app.owner_claim)
        self.assertIsNone(rel)
        self.assertEqual(sum(bool(job) for job in (a, b)), 1)
        job = a or b
        self.assertCountEqual(self.race(lambda: self.reserve(job), lambda: self.reserve(job)), [False, True])
        self.assertEqual(self.state()["calls"], calls + 1)
        self.assertEqual(self.state()["job"]["spent"], {"author": 1})
        self.assertIsNone(self.app.relation_claim())
        self.assertTrue(self.app.foundation(action="check", **fixture.identity(job))["continue"])
        self.assertEqual(self.app.queue.public_status()["pending"], 34)

    def test_urgent_source_registration_precedes_an_undispatched_owner(self):
        job = self.app.owner_claim()
        calls = self.state()["calls"]
        urgent = HistoryJobInput("new-paper", "a" * 64, "generation", "test-parser", "source_baseline", 0)
        self.app.queue.enqueue(urgent)
        with patch.object(server, "history_job_spine", return_value={"cards": [{"evidence_ids": []}]}):
            self.assertFalse(self.reserve(job))
            self.assertEqual(self.state()["calls"], calls)
            claimed = self.app.relation_claim()
            self.assertEqual((claimed["source_id"], claimed["kind"]), ("new-paper", "source_baseline"))
            self.assertIsNone(self.app.owner_claim())
            self.assertEqual(self.defer_relation(claimed), "deferred")
        # Removing this source leaves its queue entry pending but ineligible.
        # The 34 current relation sources are still dispatchable competitors.
        with patch.object(server, "history_job_spine", return_value=None):
            self.assertIsNone(self.app.relation_claim())
            replacement = self.app.owner_claim()
            self.assertNotEqual(replacement["lease_id"], job["lease_id"])
            self.assertFalse(self.reserve(job))
            self.assertTrue(self.reserve(replacement))
            self.assertEqual(self.state()["calls"], calls + 1)

    def test_pause_resume_and_stale_relation_epoch(self):
        def control(action):
            return self.app.post("/api/history/enrichment-control", action=action)["background"]["paused"]

        self.assertTrue(control("pause"))
        self.assertIsNone(self.app.owner_claim())
        self.assertIsNone(self.app.relation_claim())
        queued = self.state()
        self.assertFalse(control("resume"))
        self.assertEqual(self.state(), queued)
        job = self.app.owner_claim()
        self.assertTrue(self.reserve(job))
        # The source epoch changes before review. Every exact relation entry is
        # still visibly pending, but none can take a turn against stale input.
        with patch.object(server, "ready_exact_history_relation_scope", return_value=None):
            self.assertTrue(self.app.foundation(action="author_invalid", rule="quote",
                                               **fixture.identity(job))["accepted"])
            self.assertIsNone(self.app.relation_claim())
            resumed = self.app.owner_claim()
            self.assertEqual(resumed["input_hash"], job["input_hash"])
            self.assertEqual(self.app.queue.public_status()["pending"], 34)

    def test_absent_preferred_worker_cannot_strand_the_other_lane(self):
        # Replace only server.py's clock reference, preserving real thread/HTTP
        # timeout clocks and Foundation lease expiry during the simulated gap.
        clock = Mock(wraps=server.time)
        clock.monotonic.return_value = 100.0
        with patch.object(server, "time", clock):
            self.assertIsNone(self.app.relation_claim())
            clock.monotonic.return_value = 129.0
            self.assertIsNone(self.app.relation_claim())
            clock.monotonic.return_value = 131.0
            claimed = self.app.relation_claim()
            self.assertEqual(claimed["kind"], "relation_reconcile")
            self.assertIsNone(self.app.owner_claim())
            self.assertEqual(self.defer_relation(claimed), "deferred")
            job = self.app.owner_claim()
            self.assertTrue(self.reserve(job))
            self.assertTrue(self.app.foundation(action="author_invalid", rule="quote",
                                               **fixture.identity(job))["accepted"])
            # This time relation is preferred, but no relation worker polls.
            self.assertIsNone(self.app.owner_claim())
            clock.monotonic.return_value = 162.0
            resumed = self.app.owner_claim()
            self.assertEqual(resumed["input_hash"], job["input_hash"])
            self.assertNotEqual(resumed["lease_id"], job["lease_id"])
            self.assertFalse(self.reserve(job))
            self.assertTrue(self.reserve(resumed))

    def test_transport_backoff_survives_restart_and_leaves_the_slot_available(self):
        clock = Mock(wraps=fixture.host.time)
        clock.time.return_value = 2000
        with patch.object(fixture.host, "time", clock):
            job = self.app.owner_claim()
            calls = self.state()["calls"]
            self.app.foundation(action="transport_error", phase="author", **fixture.identity(job))
            self.assertEqual(self.state()["job"]["next_transport_at"], 2015)
            self.assertEqual(self.state()["calls"], calls)
            self.app.close_server()
            server.cached_history_enrichment_queue.cache_clear()
            server.foundation_dispatch_offer.cache_clear()
            self.enterContext(patch.object(fixture.host, "_BOOT", "scheduling-test-restart"))
            self.app.open_server()
            clock.time.return_value = 2014
            self.assertIsNone(self.app.owner_claim())
            active = self.app.relation_claim()
            self.assertEqual(active["kind"], "relation_reconcile")
            clock.time.return_value = 2015
            self.assertIsNone(self.app.owner_claim())
            self.assertEqual(self.defer_relation(active), "deferred")
            new = self.app.owner_claim()
            self.assertEqual(new["input_hash"], job["input_hash"])
            self.assertNotEqual(new["lease_id"], job["lease_id"])
            self.assertFalse(self.reserve(job))
            self.assertTrue(self.reserve(new))
            self.assertEqual(self.state()["calls"], calls + 1)


if __name__ == "__main__":
    unittest.main()
