"""Exercise the submit guard and real queue commit without a PDF or model worker."""
import os
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/docpin/app"))
import server


class SuggestionSubmit(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        with patch.dict(os.environ, {"DATA_DIR": tmp}, clear=True):
            self.config = server.load_config(load_history=False)
        self.config.requests_dir.mkdir()
        self.binding = {"request_id": "20261201T010101Z-123456abcdef", "answer_sha256": "a" * 64,
                        "context_sha256": "b" * 64, "policy_version": 2}
        self.payload = dict(version=1, created_at=server.utc_now(), task="Which assumption changes the result?",
                            source_id="qa-pdf", source_name="fixture.pdf", source_type="pdf", chat_mode="evidence",
                            selected_text="", selection_kind="text", selected_pages=[], selected_rects=[], page_context=[],
                            document_text="", document_text_truncated=False, source_url=None, source_url_redacted=False,
                            include_image=False, selected_images=[], image_unavailable_reason=None)
        self.offer = {**self.binding, "status": "ready", "source_id": self.payload["source_id"],
                      "items": [{"question": self.payload["task"]}]}

        def offer(config, request_id):
            if server.chat_head_record(config) is None and request_id == self.binding["request_id"]:
                return self.offer
            return {"status": "unavailable", "items": []}

        self.enterContext(patch.object(server, "suggestion_state", side_effect=offer))

    def post(self, payload):
        handler = object.__new__(server.ViewerHandler)
        handler.config = self.config
        handler.server = SimpleNamespace(agent_settings=SimpleNamespace(snapshot=lambda: None))
        handler.read_json_body = lambda: dict(payload)
        receipt = []
        handler.send_json = lambda result, status, **kw: receipt.append((int(status), result["request_id"]))
        try:
            handler.receive_request()
        except server.AppError as error:
            return int(error.status), None
        return receipt[0]

    def test_concurrent_and_replayed_click(self):
        payload = {**self.payload, "research_suggestion": self.binding}
        start = threading.Barrier(6)

        def click(_):
            start.wait(timeout=5)
            return self.post(payload)

        with ThreadPoolExecutor(max_workers=6) as clients:
            responses = list(clients.map(click, range(6)))
        self.assertEqual(sorted(status for status, _ in responses), [201] + [409] * 5)
        self.assertEqual(self.post(payload), (409, None))
        head = server.chat_head_record(self.config)
        self.assertIn((201, head["request_id"]), responses)
        self.assertEqual(head["payload"]["task"], payload["task"])
        self.assertNotIn("research_suggestion", head["payload"])
        self.assertEqual([p.stem for p in self.config.requests_dir.glob("*.json") if server.REQUEST_ID_RE.fullmatch(p.stem)],
                         [head["request_id"]])

    def test_binding_and_free_text(self):
        base = {**self.payload, "research_suggestion": self.binding}
        for changes, status in (({"source_id": "other"}, 409), ({"task": "other"}, 409), ({"chat_mode": "quick"}, 400),
                                ({"research_suggestion": None}, 400), ({"research_suggestion": {}}, 400),
                                *[({"research_suggestion": {**self.binding, key: val}}, 409)
                                  for key, val in (("request_id", "20261201T020202Z-123456abcdef"),
                                                   ("answer_sha256", "c"*64), ("context_sha256", "c"*64), ("policy_version", 3))]):
            with self.subTest(changes=changes):
                self.assertEqual(self.post({**base, **changes}), (status, None))
                self.assertIsNone(server.chat_head_record(self.config))
        self.assertEqual(self.post({**self.payload, "task": "A separately typed question"})[0], 201)

    def test_older_offer_cannot_strip_current_policy(self):
        legacy = {key: self.binding[key] for key in ("request_id", "answer_sha256")}
        payload = {**self.payload, "research_suggestion": legacy}
        self.assertEqual(self.post(payload), (409, None))
        for key in ("context_sha256", "policy_version"):
            del self.offer[key]
        self.assertEqual(self.post(payload)[0], 201)


if __name__ == "__main__":
    unittest.main()
