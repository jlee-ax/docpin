"""A transport acknowledgment is not an answer. No provider or user data required."""
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / "plugins/docpin/app"
sys.path[:0] = [str(APP), str(APP / "scripts")]
import server
import pi_worker


RID = "20261214T000000Z-123456abcdef"
CLAIM = "qa-claim"
TEXT = "  The conditional rate is \\(2/5\\).\n"
BLANKS = (None, "", " \t\n", "\u00a0\u200b\ufeff")


class AnswerDelivery(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"DATA_DIR": tmp}, clear=True))
        self.config = server.load_config(load_history=False)
        self.config.requests_dir.mkdir()
        self.path = server.request_archive_path_for_id(self.config, RID)
        self.handler = object.__new__(server.ViewerHandler)
        self.handler.config = self.config
        self.handler.send_json = lambda body, **_: setattr(self, "response", body)
        self.enterContext(patch.object(server, "dispatch_research_context_outbox"))

    def seed(self, mode="quick", **fields):
        record = dict(request_id=RID, claim_id=CLAIM, status="claimed",
                      payload={"chat_mode": mode, "task": "Compute the rate.", "source_id": "qa"},
                      chat={"status": "pending", "delivery_mode": "queue"})
        record.update(fields)
        server.atomic_write_json(self.path, record)
        server.atomic_write_json(self.config.latest_request_path, record)
        return record

    def post(self, message, **fields):
        data = dict(request_id=RID, claim_id=CLAIM, status="processed", message=message)
        self.handler.read_json_body = lambda: {**data, **fields}
        self.handler.receive_request_result()
        return self.response

    def test_blank_transport_leaves_claim_intact_for_exact_redelivery(self):
        for mode in ("quick", "evidence", "history"):
            original = self.seed(mode)
            for value in BLANKS:
                with self.subTest(mode=mode, value=value):
                    with self.assertRaises(server.AppError) as exc:
                        self.post(value, evidence_trace={"mode": mode, "sufficiency": "insufficient"})
                    self.assertEqual(exc.exception.status, 400)
                    for path in (self.path, self.config.latest_request_path):
                        self.assertEqual(server.read_json_file(path), original)
            if mode != "history":
                fields = {} if mode == "quick" else {"evidence_trace": {"mode": mode, "sufficiency": "insufficient"}}
                first = self.post(TEXT, **fields)
                self.assertEqual(first["chat"]["assistant_message"], TEXT)
                self.assertEqual(first["chat"]["status"], "complete")
                self.assertEqual(self.post(TEXT, **fields), first)
                with self.assertRaises(server.AppError) as exc:
                    self.post("", **fields)
                self.assertEqual(exc.exception.status, 409)
                self.assertEqual(server.read_json_file(self.path)["result_message"], TEXT)

    def test_ownership_precedes_body_recovery(self):
        record = self.seed()
        with self.assertRaises(server.AppError) as exc:
            self.post(None, claim_id="other")
        self.assertEqual(exc.exception.status, 409)
        self.assertEqual(server.read_json_file(self.path), record)
        self.seed(status="superseded")
        self.assertTrue(self.post(None)["ignored"])

    def test_read_only_restoration_from_same_terminal_record(self):
        for value in BLANKS:
            record = self.seed("evidence", status="processed", result_message=TEXT,
                               chat={"assistant_message": value, "status": "complete", "evidence_trace":
                                     {"mode": "evidence", "sufficiency": "insufficient"}})
            state = server.chat_state_response(record)
            self.assertEqual(state["assistant_message"], TEXT)
            self.assertEqual(state["status"], "complete")
            self.assertEqual(state["evidence_trace"]["sufficiency"], "insufficient")
            self.assertEqual(server.read_json_file(self.path), record)
            failed = server.chat_state_response({**record, "status": "failed"})
            self.assertEqual(failed["assistant_message"], "")

    def test_legacy_blank_has_no_approval_actions_or_accepted_version(self):
        for mode in ("quick", "evidence", "history"):
            record = self.seed(mode, status="processed", result_message="", result_at="then",
                chat={"status": "complete", "assistant_message": " ", "evidence_trace":
                      {"mode": mode, "sufficiency": "sufficient"}, "activity_events":
                      [{"kind": "completed", "title": "Response complete", "status": "complete"}]})
            state = server.chat_state_response(record)
            self.assertEqual(state["status"], "failed")
            self.assertEqual(state["assistant_message"], "")
            self.assertTrue(state["failure_text"])
            self.assertFalse(state["completed_at"])
            self.assertFalse(state["viewer_actions_allowed"])
            self.assertIsNone(state["evidence_trace"])
            self.assertFalse(any(e["kind"] == "completed" for e in state["activity_events"]))
            self.assertEqual(server.chat_answer_count(self.config, record), 0)
            self.assertEqual(server.read_json_file(self.path), record)
            if mode == "quick":
                with self.assertRaises(server.AppError):
                    self.handler.viewer_action_record(RID)

    def test_suggestions_cannot_use_an_empty_answer_as_reviewed_context(self):
        trace = dict(source_id="qa", artifact_generation="exact", finalization_observed=True,
                     citation_ids=["txt-1"], sufficiency="sufficient",
                     semantic_review=dict(performed=True, evidence_supported=True, explanation_complete=True))
        with (patch.object(server, "foreground_request_pending", return_value=False),
              patch.object(server, "read_state", return_value={"source_id": "qa"}),
              patch.object(server, "native_foreground_source_record", return_value=SimpleNamespace(artifact_generation="exact"))):
            for version in (1, 2):
                for text in (*BLANKS, TEXT):
                    # A separate stored copy can restore the display; it must not lend
                    # its review status to an empty suggestion input.
                    record = self.seed("evidence", status="processed", result_message=TEXT,
                                       research_suggestions_version=version,
                                       chat=dict(status="complete", assistant_message=text, evidence_trace=trace))
                    with self.subTest(version=version, text=text), patch.object(server, "chat_head_record", return_value=record):
                        current = server.current_suggestion_record(self.config, RID)
                        if text == TEXT:
                            self.assertEqual(current[1]["answer"], TEXT)
                        else:
                            self.assertIsNone(current)

    def test_no_content_heuristics_or_legacy_protocol_change(self):
        for text in ("0", "No.", "Completed", "\u2205", " \uac00\n", "I can establish only the lower bound."):
            self.seed()
            self.assertEqual(self.post(text)["chat"]["assistant_message"], text)
        self.seed("")
        self.assertEqual(self.post(None)["status"], "processed")
        self.assertEqual(self.post(None)["status"], "processed")
        self.seed()
        self.assertEqual(self.post(None, status="failed")["chat"]["status"], "failed")

    def test_invalid_outbox_retired_only_after_failure_receipt(self):
        def deliver(_url, rid, claim, status, message, trace, _token, **options):
            self.assertEqual((rid, claim, status, trace), (RID, CLAIM, "failed", None))
            self.assertTrue(message.strip())
            self.assertFalse(any(options.values()))
            return self.post(message, status=status)

        for value in BLANKS:
            with self.subTest(value=value):
                self.seed()
                payload = dict(request_id=RID, claim_id=CLAIM, status="processed", message=value,
                               evidence_trace={"mode": "evidence"}, viewer_intent={"actions": []})
                pi_worker.write_terminal_outbox(payload)
                pending = pi_worker.terminal_outbox_path()
                raw = pending.read_bytes()
                with patch.object(pi_worker, "post_request_result", side_effect=deliver) as sent:
                    self.assertTrue(pi_worker.retry_terminal_outbox("unused", None))
                    self.assertTrue(pi_worker.retry_terminal_outbox("unused", None))
                    self.assertEqual(sent.call_count, 1)
                self.assertFalse(pending.exists())
                self.assertIn(raw, [p.read_bytes() for p in pending.parent.glob("terminal_result_outbox.*.json")])
                self.assertEqual(server.read_json_file(self.path)["status"], "failed")

    def test_blank_success_receipt_is_not_an_acknowledged_answer(self):
        for blank in ("", " ", "\u200b"):
            payload = dict(status="processed", message=blank, request_id=RID, claim_id=CLAIM)
            chat = dict(ok=True, request_id=RID, status="complete", assistant_message=blank, failure_text=None)
            with self.assertRaises(pi_worker.TerminalResultDeliveryError):
                pi_worker.terminal_receipt_outcome(payload, dict(ok=True, status="processed", request_id=RID, chat=chat))


if __name__ == "__main__":
    unittest.main()
