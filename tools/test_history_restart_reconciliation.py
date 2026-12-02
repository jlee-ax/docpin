"""Check the startup publication and relation dispatcher with a persisted failed job."""
from __future__ import annotations

import contextlib
import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / "plugins/docpin/app"
sys.path.insert(0, str(APP))

import server
from paper_agent import history
from paper_agent.history_jobs import HistoryJobInput, MAX_HISTORY_JOB_ATTEMPTS
from paper_agent.history_sqlite import SQLiteHistoryStore
from paper_agent.history_sqlite_lens_build import build_history_lenses


INITIAL = "2026-06-01T00:00:00Z"
RESTART = "2026-06-05T00:00:00Z"
E1, E2, E3 = ("txt-0001-00000001", "txt-0002-00000002", "txt-0003-00000003")


def metadata(source, generation):
    return {"source_fingerprint": hashlib.sha256(source.encode()).hexdigest(),
            "artifact_generation": generation, "parser_version": "docling_v1"}


def contribution(source="paper-b", generation="initial"):
    nodes = [{"key": key, "label": label, "kind": "method", "summary": label,
              "aliases": [], "evidence_ids": [reference]} for key, label, reference in
             [("method", "Proxy selection", E1), ("bound", "Error bound", E2)]]
    return {"version": 1, "source_id": source, "artifact_generation": generation,
            "nodes": nodes, "edges": [{"source": "method", "target": "bound",
                                       "relation": "produces", "status": "supported",
                                       "evidence_ids": [E2]}]}


class RestartReconciliation(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.canonical = root / "history.sqlite3"
        self.lens = root / "history.lens.sqlite3"
        self.store = SQLiteHistoryStore(self.canonical)
        self.cfg = SimpleNamespace(sources_dir=root, history_jobs_path=root / "jobs.json",
                                   history_cutover=server.HistoryCutoverModes(
                                       canonical_authority="sqlite", relation_transport="sqlite_exact"),
                                   history_capacity_policy=self.store.capacity_policy)
        self.queue = server.history_enrichment_queue(self.cfg)
        self.clock = self.enterContext(patch.object(history, "_now", return_value=INITIAL))
        # No parser process is needed. All scientific graph, queue and receipt data
        # exercise the same persisted stores as the server.
        self.enterContext(patch.object(server, "history_ready_record",
            side_effect=lambda _, entry: SimpleNamespace(source_id=entry["source_id"],
                artifact_generation=entry["artifact_generation"], parser_version="docling_v1")))
        for source in ("paper-a", "paper-b"):
            self.store.note_source({"source_type": "pdf", "source_id": source, "name": source,
                                    "file_name": source + ".pdf", "updated_at": INITIAL})
            self.store.mark_studied(source, metadata(source, "initial"),
                                    knowledge_patch=contribution(source))
            self.baseline(source, "initial")
        self.assertEqual(self.dispatch(), 1)
        start = datetime(2030, 1, 1, tzinfo=timezone.utc)
        for attempt in range(MAX_HISTORY_JOB_ATTEMPTS):
            at = start + timedelta(days=attempt)
            job = self.queue.claim("test-worker", lambda j: j["kind"] == "relation_reconcile", now=at)
            self.assertIsNotNone(job)
            self.failed_id = job["job_id"]
            self.queue.finish(self.failed_id, job["claim_id"], "failed",
                              error_code="history_enrichment_failed", now=at)
        self.assertEqual(self.relation_jobs(), {self.failed_id: "failed"})
        self.clock.return_value = RESTART

    def baseline(self, source, generation):
        self.queue.enqueue(HistoryJobInput(source, metadata(source, generation)["source_fingerprint"],
                           generation, "docling_v1", "source_baseline", 0))
        job = self.queue.claim("test-worker", lambda j: j["kind"] == "source_baseline")
        self.assertIsNotNone(job)
        self.queue.finish(job["job_id"], job["claim_id"], "complete", receipt={"baseline_complete": True})

    def dispatch(self, **kw):
        build_history_lenses(self.canonical, self.lens)
        return server.enqueue_pending_sqlite_relation_epoch(self.cfg, **kw)

    def relation_jobs(self):
        jobs = json.loads(self.cfg.history_jobs_path.read_bytes())["jobs"]
        return {j["job_id"]: j["status"] for j in jobs if j["kind"] == "relation_reconcile"}

    def revision(self):
        with contextlib.closing(sqlite3.connect(self.canonical)) as db:
            return db.execute("SELECT graph_revision, relation_input_epoch, relation_universe_digest "
                              "FROM revisions WHERE revision_id=1").fetchone()

    def register_unit(self, proposed, *, complete=False):
        generation = proposed["artifact_generation"]
        self.store.apply_coverage_unit("paper-b", metadata("paper-b", generation), proposed,
            "ho-" + "a" * 24, plan_digest="e" * 64, total_units=1 if complete else 2, unit_index=0,
            represented=1, redundant=0, irrelevant=0, unresolved=0,
            dispositions=[{"evidence_id": E1, "state": "represented", "review_issue": "none"}])

    def staged_restart(self, proposed):
        # Reproduce the durable, already reviewed unit left for startup publication.
        with patch("paper_agent.history_sqlite_graph_mutations._promote_staged_generation"):
            self.register_unit(proposed)
        reopened = SQLiteHistoryStore(self.canonical)
        self.assertEqual(reopened.publish_finalized_active_coverages(), 1)
        self.assertEqual(reopened.publish_finalized_active_coverages(), 0)
        self.dispatch()

    def test_duplicate_restart_preserves_jobs_graph_and_failure(self):
        before = self.revision()
        knowledge = self.store.load()["knowledge"]
        queue_bytes = self.cfg.history_jobs_path.read_bytes()
        self.staged_restart(contribution())
        self.assertEqual(self.revision(), before)
        self.assertEqual(self.store.load()["knowledge"], knowledge)
        self.assertEqual(self.cfg.history_jobs_path.read_bytes(), queue_bytes)
        self.assertIsNone(self.queue.claim("test-worker", lambda _: True))

    def assert_replaced(self, before):
        revision, epoch, digest = self.revision()
        self.assertGreater(revision, before[0])
        self.assertGreater(epoch, before[1])
        self.assertNotEqual(digest, before[2])
        jobs = self.relation_jobs()
        self.assertEqual(jobs[self.failed_id], "superseded")
        self.assertIn("pending", jobs.values())

    def test_added_source_support_remains_runnable(self):
        before = self.revision()
        proposed = contribution()
        proposed["nodes"][0]["evidence_ids"].append(E3)
        self.staged_restart(proposed)
        self.assert_replaced(before)
        node = next(n for n in self.store.load()["knowledge"]["nodes"]
                    if n["label"] == "Proxy selection" and n["source_refs"][0]["source_id"] == "paper-b")
        self.assertEqual(node["updated_at"], RESTART)
        self.assertIn(E3, node["source_refs"][0]["evidence_ids"])

    def test_alias_change_with_same_support_remains_runnable(self):
        before = self.revision()
        proposed = contribution()
        proposed["nodes"][0]["aliases"] = ["Proxy choice"]
        self.staged_restart(proposed)
        self.assert_replaced(before)

    def test_named_existing_node_keeps_new_support_and_ignores_repeat(self):
        before = self.revision()
        proposed = contribution()
        target = next(n for n in self.store.load()["knowledge"]["nodes"]
                      if n["label"] == "Proxy selection" and n["source_refs"][0]["source_id"] == "paper-b")
        proposed["nodes"][0].update(node_id=target["id"], evidence_ids=[E3])
        self.store.apply_generation_patch("paper-b", metadata("paper-b", "initial"), proposed, "ho-" + "b" * 24)
        self.dispatch()
        self.assert_replaced(before)
        current = self.store.load()["knowledge"]
        updated = next(n for n in current["nodes"] if n["id"] == target["id"])
        self.assertEqual(updated["source_refs"][0]["evidence_ids"], [E1, E3])
        self.assertEqual(updated["updated_at"], RESTART)
        bound = self.revision()
        self.clock.return_value = "2026-06-09T00:00:00Z"
        # Distinct accepted request, identical support for the same named node.
        self.store.apply_generation_patch("paper-b", metadata("paper-b", "initial"), proposed, "ho-" + "c" * 24)
        self.assertEqual(self.revision(), bound)
        self.assertEqual(self.store.load()["knowledge"], current)

    def test_completed_new_generation_remains_runnable(self):
        before = self.revision()
        self.register_unit(contribution(generation="replacement"), complete=True)
        self.baseline("paper-b", "replacement")
        self.dispatch()
        self.assert_replaced(before)
        entry = next(e for e in self.store.library_entries() if e["source_id"] == "paper-b")
        self.assertEqual(entry["artifact_generation"], "replacement")
        for node in self.store.load()["knowledge"]["nodes"]:
            for ref in node["source_refs"]:
                if ref["source_id"] == "paper-b":
                    self.assertEqual(ref["generation"], "replacement")

    def test_reviewed_change_to_edge_status_is_visible(self):
        before = self.revision()
        proposed = contribution()
        proposed["edges"][0]["status"] = "contested"
        self.staged_restart(proposed)
        revision, epoch, digest = self.revision()
        self.assertGreater(revision, before[0])
        # A reviewed edge publishes immediately. Scouting only compares nodes;
        # an edge-only publication must not repeat already exhausted node scans.
        self.assertEqual((epoch, digest), before[1:])
        self.assertEqual(self.relation_jobs(), {self.failed_id: "failed"})
        contested = [e for e in self.store.load()["knowledge"]["edges"] if e["status"] == "contested"]
        self.assertEqual(len(contested), 1)
        self.assertEqual(contested[0]["updated_at"], RESTART)

    def test_explicit_retry_reopens_the_same_job(self):
        before = self.revision()
        self.staged_restart(contribution())
        self.assertEqual(self.dispatch(reactivate_failed=True), 1)
        self.assertEqual(self.revision(), before)
        self.assertEqual(self.relation_jobs(), {self.failed_id: "pending"})
        self.assertEqual(self.queue.claim("test-worker", lambda _: True)["job_id"], self.failed_id)


if __name__ == "__main__":
    unittest.main()
