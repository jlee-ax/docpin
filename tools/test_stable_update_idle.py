"""The updater must recheck work that starts after the initial idle probe."""
import contextlib
from datetime import UTC, datetime, timedelta
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/docpin/app"))
import server
from paper_agent.history_batch import HistoryBatchInput
from paper_agent.history_jobs import HistoryJobInput


class UpdateIdle(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, dict(DATA_DIR=str(home / "data"), DOCPIN_CONTROL_TOKEN="local",
                                                    DOCPIN_INSTALL_ID="lab", DOCPIN_INSTANCE_ID="one"), clear=True))
        cfg = self.config = server.load_config(load_history=False)
        cfg.requests_dir.mkdir(parents=True)
        server.atomic_write_json(cfg.data_dir / ".pi-agent-runtime.json", {"version": "0.87.1"})
        cfg.sources_dir.mkdir()
        self.real_background = server.research_export_background_active
        self.background = self.enterContext(patch.object(server, "research_export_background_active", return_value=False))
        self.enterContext(patch.dict(server.RESEARCH_EXPORTS, {}, clear=True))
        self.enterContext(patch.dict(server.SOURCE_URL_STAGES, {}, clear=True))
        self.handler = h = object.__new__(server.ViewerHandler)
        h.config = cfg
        h.headers = {"X-DocPin-Control": "local"}
        h.server = object.__new__(server.DocPinHTTPServer)
        h.server.app_updates = SimpleNamespace(lock=threading.Lock(), busy=lambda _: False, request_drain=Mock(),
                                              home=home, begin=Mock(), accepting_requests=lambda: False)
        h.server.agent_settings = SimpleNamespace(lock=threading.Lock(), operation=None)
        h.server.shutdown = Mock()
        h.send_json = Mock()

    def stop(self, *, probe=False, rollback=False):
        h = self.handler
        h.read_json_body = lambda: {"instance_id": "one", **({} if rollback else {"update_ticket": "a"*32}),
                                    **({} if probe or rollback else {"prepared_pi": "0.87.1"})}
        h.stop_local_runtime(probe=probe)
        return h.send_json.call_args.args[0]

    def assert_deferred(self, *, rollback=False):
        with self.assertRaises(server.AppError) as refused:
            self.stop(rollback=rollback)
        self.assertEqual(refused.exception.status, 409)
        self.handler.server.app_updates.begin.assert_not_called()
        self.handler.server.shutdown.assert_not_called()

    def test_pi_selection_change_between_probe_and_stop(self):
        self.assertTrue(self.stop(probe=True)["ready"])
        pin = self.config.data_dir / ".pi-agent-runtime.json"
        server.atomic_write_json(pin, {"version": "0.87.2"})
        self.assert_deferred()
        server.atomic_write_json(pin, {"version": "0.87.1"})
        self.assertTrue(self.stop()["stopping"])

    def test_unwritable_activation_or_missing_pi_releases_background_work(self):
        updates = self.handler.server.app_updates
        for missing in (False, True):
            with self.subTest(missing=missing):
                self.assertTrue(self.stop(probe=True)["ready"])
                updates.request_drain.assert_called_with("a" * 32, available=True)
                if missing:
                    (self.config.data_dir / ".pi-agent-runtime.json").unlink()
                with patch.object(updates, "begin", side_effect=PermissionError("read-only journal")) as begin:
                    with self.assertRaises(server.AppError) as error:
                        self.stop()
                    self.assertEqual(begin.call_count, 0 if missing else 1)
                self.assertEqual(error.exception.status, 503)
                updates.request_drain.assert_called_with("a" * 32, available=False)
                self.handler.server.shutdown.assert_not_called()

    def test_concurrent_loss_of_update_consent_is_a_conflict(self):
        updates = self.handler.server.app_updates
        self.assertTrue(self.stop(probe=True)["ready"])
        with patch.object(updates, "begin", side_effect=server.app_updates.Changed("cancelled")):
            with self.assertRaises(server.AppError) as error:
                self.stop()
        self.assertEqual(error.exception.status, 409)
        self.handler.server.shutdown.assert_not_called()

    def test_token_to_stream_and_expiry(self):
        folder = server.research_export_root(self.config)
        link = server.PreparedResearchExport(folder / "research.docpin", "study.docpin", "id", 201)
        with patch.object(server.time, "monotonic", return_value=200):
            server.RESEARCH_EXPORTS["one"] = link
            self.assertFalse(self.stop(probe=True)["ready"])
            self.assert_deferred()
            self.assert_deferred(rollback=True)
            with self.handler.vault_operation():
                del server.RESEARCH_EXPORTS["one"]
                self.assertFalse(self.stop(probe=True)["ready"])
                self.assert_deferred(rollback=True)
            self.assertTrue(self.stop(probe=True)["ready"])
        server.RESEARCH_EXPORTS["one"] = link
        with patch.object(server.time, "monotonic", return_value=201):
            self.assertTrue(self.stop(probe=True)["ready"])

    def test_transfer_starts_after_initial_check_and_disconnects(self):
        original = server.restart_checkpoint

        @contextlib.contextmanager
        def late(config):
            with self.handler.vault_operation(), original(config):
                yield

        with patch.object(server, "restart_checkpoint", late):
            self.assert_deferred()
            self.assert_deferred(rollback=True)
        with self.assertRaises(ConnectionResetError), self.handler.vault_operation():
            raise ConnectionResetError
        self.assertTrue(self.stop()["stopping"])
        with self.assertRaises(server.AppError), self.handler.vault_operation():
            self.fail("A transfer started after the restart boundary")

    def test_handoff_started_after_probe_blocks_until_settled(self):
        def record(status):
            server.atomic_write_json(self.config.latest_request_path, {
                "status": "processed", "research_suggestions": {
                    "handoff": 1, "status": status, "expires_at": server.time.time() + 120}})

        original = server.restart_checkpoint

        @contextlib.contextmanager
        def late(config):
            record("dispatched")
            with original(config):
                yield

        with patch.object(server, "restart_checkpoint", late):
            self.assert_deferred()
        self.assertFalse(self.stop(probe=True)["ready"])
        self.assert_deferred(rollback=True)
        record("ready")
        self.assertTrue(self.stop(probe=True)["ready"])

    def test_pdf_stage_blocks_only_while_live_or_committing(self):
        with patch.object(server.time, "monotonic", return_value=100):
            stage = SimpleNamespace(expires_at=101, state="available")
            server.SOURCE_URL_STAGES["first"] = stage
            self.assert_deferred()
            stage.expires_at = 99
            self.assertTrue(self.stop(probe=True)["ready"])
            stage.state = "committing"
            self.assert_deferred()

    def test_only_automatic_graph_jobs_may_drain_at_a_probe(self):
        update = self.handler.server.app_updates
        self.background.return_value = True
        self.assertEqual(self.stop(probe=True), {"ready": False, "reason": "research"})
        update.request_drain.assert_called_with("a"*32, available=True)
        self.assert_deferred()
        with patch.object(server, "user_request_pending", return_value=True):
            self.assertFalse(self.stop(probe=True)["ready"])
            update.request_drain.assert_called_with("a"*32, available=False)
        with patch.object(update, "busy", return_value=True):
            self.assertFalse(self.stop(probe=True)["ready"])
            update.request_drain.assert_called_with("a"*32, available=False)
        self.background.return_value = False
        queue = server.history_batch_queue(self.config)
        first = queue.enqueue(HistoryBatchInput("paper-a", "a"*64, "A", False))
        self.assertFalse(self.stop(probe=True)["ready"])
        update.request_drain.assert_called_with("a"*32, available=False)
        queue.pause(first)
        self.assertTrue(self.stop(probe=True)["ready"])
        update.request_drain.assert_called_with("a"*32, available=True)

    def test_probe_accounts_for_an_api_write_before_any_durable_job(self):
        with server.runtime_api_access(self.config):
            self.assertEqual(self.stop(probe=True), {"ready": False, "reason": "research"})
            self.handler.server.app_updates.request_drain.assert_called_once_with("a"*32, available=False)
        self.assertTrue(self.stop(probe=True)["ready"])

    def test_expired_history_owner_without_a_worker_does_not_consume_an_attempt_at_probe(self):
        queue = server.history_enrichment_queue(self.config)
        job = queue.enqueue(HistoryJobInput("paper-a", "a"*64, "generation-a", "test", "source_baseline", 0))
        earlier = datetime.now(UTC) - timedelta(hours=1)
        claim = queue.claim("test-worker", lambda _: True, now=earlier, provider_protocol=True)
        self.assertTrue(queue.has_live_claim(now=earlier))
        before = queue.path.read_bytes()
        self.background.side_effect = self.real_background
        self.assertFalse(server.research_reset_busy(self.config, pending_batch_blocks=False))
        with server.research_export_checkpoint(self.config):
            self.assertTrue(server.foreground_request_pending(self.config))
        self.assertTrue(self.stop(probe=True)["ready"])
        self.assertEqual(queue.path.read_bytes(), before)
        self.assertEqual(queue.recover_claims(), 1)
        after = queue.claim("new-worker", lambda _: True)
        self.assertEqual(after["job_id"], job)
        self.assertNotEqual(after["claim_id"], claim["claim_id"])
        self.assertTrue(server.research_reset_busy(self.config, pending_batch_blocks=False))
        self.assertTrue(self.real_background(self.config))
        self.assertFalse(self.stop(probe=True)["ready"])

    def test_activation_reschedules_only_newly_active_research_interactions(self):
        old, new = ("20261217T112011Z-" + suffix * 12 for suffix in "ab")
        self.addCleanup(server.clear_reset_runtime_state, self.config)
        server.schedule_history_outbox(old)
        server.atomic_write_json(self.config.requests_dir / f"{new}.json",
                                 dict(history_outbox=server.history_outbox_marker("paper-a", "a"*32)))
        server.activate_research_runtime(self.config)
        self.assertEqual(server.HISTORY_OUTBOX_SCHEDULED, {new})
        self.assertEqual(server.HISTORY_OUTBOX_READY.get_nowait(), new)
        self.assertTrue(server.HISTORY_OUTBOX_READY.empty())

    def test_restart_probe_never_signals_foreground_preemption(self):
        with server.restart_checkpoint(self.config):
            self.assertFalse(server.foreground_request_pending(self.config))
        with server.research_export_checkpoint(self.config):
            self.assertTrue(server.foreground_request_pending(self.config))

    def test_restore_can_carry_pending_work_but_not_a_live_batch_claim(self):
        queue = server.history_batch_queue(self.config)
        job = queue.enqueue(HistoryBatchInput("paper-a", "a"*64, "A", False))
        self.assertEqual(queue.claim()["job_id"], job)
        self.assert_deferred(rollback=True)
        queue.await_history(job, "generation-a")
        queue.pause(job)
        queue.resume_job(job)
        self.assert_deferred()
        self.assertTrue(self.stop(rollback=True)["stopping"])
        self.assertEqual(queue.runtime_status()["jobs"][0]["status"], "history_pending")

    def test_paused_jobs_are_durable_but_do_not_weaken_reset(self):
        queue = server.history_batch_queue(self.config)
        first = queue.enqueue(HistoryBatchInput("paper-a", "a"*64, "A", False))
        self.assert_deferred()
        queue.pause(first)
        self.assertTrue(self.stop(probe=True)["ready"])
        self.assertTrue(server.research_reset_busy(self.config))
        queue.enqueue(HistoryBatchInput("paper-b", "b"*64, "B", False))
        self.assert_deferred()
        queue.stop_after_current()
        self.assertTrue(self.stop(probe=True)["ready"])


if __name__ == "__main__":
    unittest.main()
