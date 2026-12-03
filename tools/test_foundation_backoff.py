"""Exercise transport recovery through the worker, local HTTP handler and on-disk lease."""
import contextlib
import io
import subprocess
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import test_foundation_recovery as fixture


class FoundationTransportBackoff(unittest.TestCase):
    def setUp(self):
        self.api = fixture.FoundationRecovery()
        self.addCleanup(self.api.doCleanups)
        self.api.setUp()
        self.clock = self.enterContext(patch.object(fixture.host.time, "time", return_value=1700000000))

    def fault(self, operation, *, after_commit):
        def send(base, endpoint, body, token, **kwargs):
            if body["action"] != operation:
                return fixture.post_json(base, endpoint, body, token, **kwargs)
            if after_commit:
                fixture.post_json(base, endpoint, body, token, **kwargs)
            raise fixture.DocPinTransportError("temporary", status_code=503)

        return patch.object(fixture.worker, "post_json", side_effect=send)

    def before_then_due(self, seconds):
        self.clock.return_value += seconds - 1
        self.assertIsNone(self.api.claim())
        self.clock.return_value += 1
        job = self.api.claim()
        self.assertIsNotNone(job)
        return job

    def test_pre_dispatch_outage_backs_off_durably_without_spending_provider_calls(self):
        job = self.api.fresh()
        calls = self.api.state()["calls"]
        for count in (1, 2, 3):
            with self.fault("dispatch", after_commit=False):
                self.api.run_job(job)
            state = self.api.state()
            self.assertEqual(state["job"]["transport_failures"], {"author": count})
            self.assertEqual(state["job"]["spent"], {})
            self.assertEqual(state["calls"], calls)
            self.assertFalse(fixture.host.active(self.api.path, fixture.SCOPE))
            self.api.post("transport_error", **fixture.identity(job), phase="author")
            self.assertEqual(self.api.state(), state)
            if count < 3:
                self.assertEqual(state["job"]["status"], "deferred")
                self.enterContext(patch.object(fixture.host, "_BOOT", f"restart-{count}"))
                job = self.before_then_due(15 * count)
                self.assertIsNone(self.api.claim())
        self.assertEqual(state["job"]["status"], "failed")
        self.clock.return_value += 1000
        self.assertIsNone(self.api.claim())

    def test_lost_dispatch_and_provider_timeout_share_existing_two_dispatch_limit(self):
        job = self.api.fresh()
        with self.fault("dispatch", after_commit=True):
            self.api.run_job(job)
        self.assertEqual(self.api.state()["job"]["spent"], {"author": 1})
        job = self.before_then_due(15)
        error = fixture.PiExecutionError("deadline")
        error.__cause__ = subprocess.TimeoutExpired(["pi"], 120)
        self.api.run_job(job, error)
        state = self.api.state()
        self.assertEqual(state["job"]["transport_failures"], {"author": 2})
        self.assertEqual(state["job"]["spent"], {"author": 2})
        self.assertEqual(state["entries"][fixture.ROOT]["status"], "failed")
        with patch.object(fixture.host, "_BOOT", "reboot"):
            self.assertIsNone(self.api.claim())

    def test_lost_author_reply_preserves_proposal_and_native_rejection_is_terminal(self):
        job = self.api.fresh()
        with self.fault("propose", after_commit=True):
            self.api.run_job(job, fixture.proposal(job))
        saved = self.api.state()["job"]
        self.assertEqual(saved["status"], "deferred")
        self.assertNotIn("transport_failures", saved)
        self.assertNotIn("next_transport_at", saved)
        with patch.object(fixture.host, "_BOOT", "reboot"):
            review_job = self.api.claim()
            self.assertEqual(review_job["proposal_hash"], saved["proposal_hash"])
            with self.fault("complete", after_commit=True):
                self.api.run_job(review_job, fixture.scope_review(review_job, False))
            state = self.api.state()
            self.assertEqual(state["job"]["status"], "complete")
            self.assertEqual(state["job"]["spent"], {"author": 1, "review": 1})
            self.assertEqual(state["entries"][fixture.ROOT]["status"], "rejected")
            self.assertNotIn("transport_failures", state["job"])
            self.assertIsNone(self.api.claim())

    def test_service_discovery_poll_backs_off_and_resumes_ordinary_interval(self):
        class Stop(threading.Event):
            def __init__(self):
                super().__init__()
                self.delays = []

            def wait(self, delay=None):
                self.delays.append(delay)
                if len(self.delays) == 8:
                    self.set()
                return self.is_set()

        stop = Stop()
        args = SimpleNamespace(base_url="local-fixture", token=fixture.TOKEN, interval=5)
        offline = fixture.DocPinTransportError("temporary")
        replies = [offline] * 6 + [{"ok": True, "job": None}, offline]
        with patch.object(fixture.worker, "_config", return_value=fixture.CONFIG), \
             patch.object(fixture.worker, "post_json", side_effect=replies), \
             contextlib.redirect_stderr(io.StringIO()):
            fixture.worker.run_history_foundations_watch(args, stop)
        self.assertEqual(stop.delays, [10, 20, 40, 80, 120, 120, 5, 10])


if __name__ == "__main__":
    unittest.main()
