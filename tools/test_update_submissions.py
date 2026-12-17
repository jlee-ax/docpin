"""An accepted submission survives a dropped HTTP response, not a second claim."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import http.client
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/docpin/app"))
import server


class DedicatedWatch(unittest.TestCase):
    def test_live_same_origin_socket_requires_no_http_retry_before_suspension(self):
        closed = threading.Event()

        class Handler(server.ViewerHandler):
            def log_message(self, *args):
                pass

            def watch_socket_draft(self, updates):
                super().watch_socket_draft(updates)
                closed.set()

        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        httpd = self.enterContext(server.DocPinHTTPServer(("127.0.0.1", 0), Handler))
        host, port = httpd.server_address
        with patch.dict(os.environ, {"DATA_DIR": str(home / "data")}, clear=True):
            Handler.config = replace(server.load_config(load_history=False), port=port)
        instance, client = "a" * 32, "b" * 32
        updates = httpd.app_updates = server.app_updates.LocalUpdates(home, "c" * 32, instance, "0.1.50")
        thread = threading.Thread(target=httpd.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(httpd.shutdown)
        protocol = f"docpin-draft.{instance}.{client}"

        def handshake(expected, **overrides):
            headers = {"Origin": f"http://{host}:{port}", "Connection": "Upgrade", "Upgrade": "websocket",
                       "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ==", "Sec-WebSocket-Version": "13",
                       "Sec-WebSocket-Protocol": protocol, **overrides}
            connection = http.client.HTTPConnection(host, port, timeout=5)
            try:
                connection.request("GET", "/api/app-updates", headers=headers)
                reply = connection.getresponse()
                with reply:
                    self.assertEqual(reply.status, expected)
                    if expected == 101:
                        self.assertEqual(reply.getheader("Sec-WebSocket-Accept"), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")
                        self.assertEqual(reply.getheader("Sec-WebSocket-Protocol"), protocol)
                        self.assertTrue(updates.busy(None))
            finally:
                connection.close()

        def watch(key):
            return updates.watch_draft(dict(instance=instance, client=key, action="watch-draft"))

        handshake(403, Origin="https://example.org")
        handshake(403, **{"Sec-Fetch-Site": "cross-site"})
        handshake(400, **{"Sec-WebSocket-Protocol": "other"})
        handshake(409, **{"Sec-WebSocket-Protocol": f"docpin-draft.{client}.{client}"})
        self.assertEqual(updates.stream_count, 0)
        with watch("d" * 32), watch("e" * 32):
            handshake(101)
            self.assertTrue(closed.wait(3))
            self.assertEqual(updates.stream_count, 2)
            self.assertEqual(updates.overflow, {})
        closed.clear()
        handshake(101)
        self.assertTrue(closed.wait(3))
        self.assertFalse(updates.busy(None))
        self.assertEqual(updates.stream_count, 0)
        updates.departed[client] = server.time.monotonic()
        handshake(409)


class SubmissionReceipts(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        with patch.dict(os.environ, {"DATA_DIR": tmp}, clear=True):
            self.config = server.load_config(load_history=False)
        self.config.requests_dir.mkdir()
        self.scope = "c" * 32
        server.write_state(self.config, server.empty_state(scope_id=self.scope))
        self.payload = dict(version=1, created_at=server.utc_now(), task="What was measured?",
                            source_id="study-a", source_type="pdf", source_name="Study.pdf",
                            source_url=None, source_url_redacted=False, selection_kind="text",
                            selected_text="", selected_pages=[], selected_rects=[], page_context=[],
                            document_text="", document_text_truncated=False, include_image=False,
                            selected_images=[], image_unavailable_reason=None, chat_mode="quick")
        self.op = dict(operation_id="a" * 32, scope=self.scope, parent="")

    def handler(self):
        handler = object.__new__(server.ViewerHandler)
        handler.config = self.config
        handler.server = SimpleNamespace(agent_settings=SimpleNamespace(snapshot=lambda: None))
        return handler

    def post(self, op, **changes):
        handler = self.handler()
        handler.read_json_body = lambda: {**self.payload, **changes, "submission": dict(op)}
        result = []
        handler.send_json = lambda body, status=200, **_: result.append((int(status), body["request_id"]))
        try:
            handler.receive_request()
        except server.AppError as err:
            return int(err.status), None
        return result[0]

    def lookup(self, op):
        handler = self.handler()
        handler.headers = {"X-DocPin-Submission": op["operation_id"]}
        result = []
        handler.send_json = lambda body, **_: result.append(body)
        handler.handle_get("/api/request-receipt")
        return result[0]

    def test_concurrent_same_post_has_one_claimable_archive(self):
        start = threading.Barrier(5)
        def submit(_):
            start.wait(timeout=5)
            return self.post(self.op)
        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(submit, range(5)))
        self.assertEqual(sorted(code for code, _ in results), [200] * 4 + [201])
        rid = results[0][1]
        self.assertEqual({r for _, r in results}, {rid})
        self.assertEqual(self.lookup(self.op), dict(request_id=rid, head=rid, scope=self.scope))
        requests = [p.stem for p in self.config.requests_dir.glob("*.json") if server.REQUEST_ID_RE.fullmatch(p.stem)]
        self.assertEqual(requests, [rid])
        self.assertNotIn("submission", server.chat_head_record(self.config)["payload"])
        self.assertEqual(self.post(self.op, task="Different question"), (409, None))

    def test_delayed_response_does_not_replace_another_tab(self):
        _, first = self.post(self.op)
        other = dict(self.op, operation_id="b" * 32)
        self.assertEqual(self.post(other), (409, None))
        other["parent"] = first
        self.assertEqual(self.post(other, task="Another question"), (409, None))
        head = server.chat_head_record(self.config)
        self.assertEqual((head["request_id"], head["status"]), (first, "queued"))
        done = {**head, "status": "processed"}
        server.atomic_write_json(server.request_archive_path_for_id(self.config, first), done)
        server.atomic_write_json(self.config.latest_request_path, done)
        code, second = self.post(other, task="Another question")
        self.assertEqual(code, 201)
        self.assertNotEqual(first, second)
        self.assertEqual(self.post(self.op), (409, None))
        self.assertEqual(self.post(self.op, task="Changed after loss"), (409, None))
        self.assertEqual(self.lookup(self.op), dict(request_id=first, head=second, scope=self.scope))
        self.assertEqual(server.chat_head_record(self.config)["request_id"], second)

    def test_wrong_scope_and_malformed_submission_cannot_commit(self):
        self.assertEqual(self.post(dict(self.op, scope="f" * 32)), (409, None))
        for extra in (dict(operation_id=""), dict(parent="../x"), dict(scope=None), dict(sha256="untrusted")):
            self.assertEqual(self.post(dict(self.op, **extra)), (400, None))
        self.assertIsNone(server.chat_head_record(self.config))

    def test_managed_reader_binds_the_original_scope_before_the_first_question(self):
        handler = self.handler()
        handler.headers = {"Sec-Fetch-Site": "same-origin"}
        handler.path = "/api/history"
        bodies = []
        handler.send_json = lambda data, **opts: bodies.append((data, opts.get("private")))
        handler.handle_get("/api/state")
        self.assertNotIn("submission_scope", bodies[-1][0])
        handler.server.app_updates = SimpleNamespace(owner="f" * 32)
        handler.handle_get("/api/state")
        with patch.object(server, "history_cutover_modes", return_value=SimpleNamespace(ui_projection="sqlite_projection")), \
                patch.object(server, "projected_history_transport_payload", return_value={"ok": True}):
            handler.send_history()
        for data, private in bodies[1:]:
            self.assertTrue(private)
            self.assertEqual(data["submission_scope"], self.scope)
            self.assertEqual(data["submission_installation"], "f" * 32)
        self.assertEqual(len(bodies), 3)
        server.write_state(self.config, server.empty_state(scope_id="e" * 32))
        self.assertNotEqual(self.lookup(self.op)["scope"], self.scope)
        self.assertEqual(self.post(self.op), (409, None))

    def test_first_pdf_after_startup_failure_uses_persisted_scope_not_ingest_fields(self):
        handler = self.handler()
        handler.server.app_updates = SimpleNamespace(owner="d" * 32)
        handler.path = "/api/paper?filename=Study.pdf"
        body = b"%PDF-1.4\n%%EOF"
        handler.headers = {"Content-Length": str(len(body))}
        result = []
        handler.send_json = lambda data, status, **opts: result.append((data, int(status), opts["private"]))
        for existing in (False, True):
            handler.rfile = io.BytesIO(body)
            with patch.object(server, "ingest_pdf_source", return_value=({"source_id": "study-a"}, existing)):
                handler.handle_post("/api/paper")
            payload, status, private = result[-1]
            self.assertEqual((status, private), (201, True))
            self.assertEqual(payload.get("deduplicated", False), existing)
            self.assertEqual(payload["submission_scope"], self.scope)
            self.assertEqual(payload["submission_installation"], handler.server.app_updates.owner)

    def test_replacement_research_cannot_accept_pdf_or_request(self):
        handler = self.handler()
        handler.server.app_updates = SimpleNamespace(owner="a" * 32)
        handler.headers = {"X-DocPin-Installation": "a" * 32, "X-DocPin-Research": "d" * 32}
        for path in ("/api/paper", "/api/source-url", "/api/source-url-commit", "/api/history/open",
                     "/api/arxiv/promote", "/api/request", "/api/request-retry", "/api/request-revise",
                     "/api/source-url-stage", "/api/history/batch/file", "/api/history/batch/url",
                     "/api/history/batch/control"):
            with self.subTest(path=path), self.assertRaises(server.AppError) as error:
                handler.handle_post(path)
            self.assertEqual(error.exception.status, 409)

    def test_replacement_installation_between_lookup_and_commit_is_rejected(self):
        handler = self.handler()
        handler.headers = {"X-DocPin-Installation": "a" * 32}
        for replacement in (None, SimpleNamespace(owner="b" * 32, accepting_requests=lambda: True)):
            handler.server.app_updates = replacement
            for path in ("/api/request", "/api/request-retry", "/api/request-revise", "/api/paper",
                         "/api/source-url", "/api/source-url-commit", "/api/history/open", "/api/arxiv/promote",
                         "/api/source-url-stage", "/api/history/batch/file", "/api/history/batch/url",
                         "/api/history/batch/control"):
                with self.subTest(path=path), self.assertRaises(server.AppError) as error:
                    handler.handle_post(path)
                self.assertEqual(error.exception.status, 409)
        self.assertIsNone(server.chat_head_record(self.config))

    def test_lost_response_across_journal_recovery(self):
        write = server.atomic_write_json
        def interrupt(path, data):
            if path == self.config.latest_request_path:
                raise OSError("injected after archive commit")
            write(path, data)
        with patch.object(server, "atomic_write_json", side_effect=interrupt), self.assertRaises(OSError):
            self.post(self.op)
        journal = self.config.requests_dir / "chat_transition.json"
        rid = json.loads(journal.read_bytes())["record"]["request_id"]
        self.assertEqual(self.lookup(self.op), dict(request_id=rid, head=rid, scope=self.scope))
        self.assertFalse(journal.exists())
        self.assertEqual(self.post(self.op), (200, rid))
        self.assertEqual(server.chat_head_record(self.config)["status"], "queued")
