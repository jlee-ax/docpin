"""Run the release worker against a loopback-only server and disposable research."""
import dataclasses
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / "plugins/docpin/app"
sys.path[:0] = [str(APP), str(APP / "scripts")]
import server
import pi_research_suggestions as worker
from pi_docpin_client import post_json
from pi_errors import DocPinTransportError
from research_continuation import context_digest

ID = "20261202T010000Z-aabbccddeeff"
PATH = "/api/research-suggestions"
ANSWER = "The estimate depends on the measurement interval."
ITEM = dict(basis_id="answer:0", focus="the measurement interval", kind="deepen",
            question="How could the measurement interval affect sampling?", reason="Examine sampling effects.")


class Signal(threading.Event):
    def wait(self, timeout=None):
        return super().wait(0.001)  # Transport fault injection needs no wall-clock backoff.


class Handoff(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"DATA_DIR": self.tmp, "DOCPIN_TERMINAL_OUTBOX": ""}))
        self.cfg = server.load_config(load_history=False)
        self.cfg.requests_dir.mkdir()
        self.archive = self.cfg.requests_dir / (ID + ".json")
        self.base = dict(request_id=ID, status="processed", result_message=ANSWER, research_suggestions_version=2,
            payload=dict(chat_mode="evidence", source_id="qa", task="Explain the measurement."),
            chat=dict(status="complete", assistant_message=ANSWER, evidence_trace=dict(source_id="qa",
                artifact_generation="qa-g1", sufficiency="sufficient", finalization_observed=True,
                citation_ids=["txt-0001-aaaaaaaa"], semantic_review=dict(performed=True, evidence_supported=True,
                explanation_complete=True), delivery_receipt={"test": "retained"})))
        self.reset()
        self.enterContext(patch.object(server, "native_foreground_source_record",
            return_value=SimpleNamespace(artifact_generation="qa-g1")))
        class Handler(server.ViewerHandler):
            def log_message(self, *args):
                pass
        self.http = server.DocPinHTTPServer(("127.0.0.1", 0), Handler)
        port = self.http.server_port
        Handler.config = self.cfg = dataclasses.replace(self.cfg, host="127.0.0.1", port=port,
                                                       public_base_url="", app_token="")
        threading.Thread(target=self.http.serve_forever, kwargs={"poll_interval": .01}, daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        self.args = SimpleNamespace(base_url=f"http://127.0.0.1:{port}")
        self.enterContext(patch.object(worker, "request_arguments", return_value=SimpleNamespace(model="stub", thinking="low")))
        self.enterContext(patch.object(worker, "pi_cmd", return_value=["never-executed"]))
        self.model = self.enterContext(patch.object(worker, "run_pi_print", return_value=json.dumps({"items":[ITEM]})))

    def reset(self):
        server.atomic_write_json(self.cfg.state_path, dict(source_type="pdf", source_id="qa", research_scope_id="a"*32))
        self.write(self.base)
        server.atomic_write_json(self.cfg.requests_dir / "chat_head.json", {"request_id": ID})

    def write(self, record):
        for f in (self.archive, self.cfg.latest_request_path):
            server.atomic_write_json(f, record)

    def saved(self):
        return json.loads(self.archive.read_bytes()).get("research_suggestions")

    def post(self, action, **fields):
        return post_json(self.args.base_url, PATH, {"action": action, **fields}, None)

    def poll(self):
        worker.poll_suggestion(self.args, None, Signal())

    def restart_worker(self):
        subprocess.run([sys.executable, "-B", __file__, "--recover-only", self.args.base_url],
                       check=True, timeout=20)

    def issue(self):
        offer = self.post("offer")["job"]
        return {k:offer[k] for k in ("request_id","ticket")} | {"lease_id":"b"*32}

    def assert_preserved(self):
        record = json.loads(self.archive.read_bytes())
        self.assertEqual(record, json.loads(self.cfg.latest_request_path.read_bytes()))
        self.assertEqual({k:v for k,v in record.items() if k!="research_suggestions"}, self.base)

    def test_loss_of_offer_or_begin_ack(self):
        for lost in ("offer", "begin"):
            with self.subTest(lost=lost):
                self.reset()
                self.model.reset_mock()
                actions = []
                def transport(url,path,body,*a,**kw):
                    reply = post_json(url,path,body,*a,**kw)
                    actions.append((body["action"], body.get("lease_id")))
                    if body["action"] == lost and sum(k==lost for k,_ in actions)==1:
                        raise DocPinTransportError("Injected lost response")
                    return reply
                with patch.object(worker, "post_json", side_effect=transport):
                    if lost == "offer":
                        with self.assertRaises(DocPinTransportError):
                            self.poll()
                        self.assertIsNone(self.saved())
                    self.poll()
                self.assertEqual(len({nonce for k,nonce in actions if k=="begin"}), 1)
                self.model.assert_called_once()
                self.assertEqual(self.saved()["status"], "ready")
                self.assert_preserved()

    def test_racing_workers(self):
        barrier = threading.Barrier(6)
        def transport(url,path,body,*a,**kw):
            reply = post_json(url,path,body,*a,**kw)
            if body["action"]=="offer":
                barrier.wait(10)
            return reply
        with patch.object(worker, "post_json", side_effect=transport), ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(lambda _:self.poll(), range(6)))
        self.model.assert_called_once()
        self.assertEqual(self.saved()["status"], "ready")
        self.assert_preserved()

    def test_prepared_restart_and_ack_loss(self):
        for committed in (False, True):
            with self.subTest(committed=committed):
                self.reset()
                self.model.reset_mock()
                def transport(url,path,body,*a,**kw):
                    if body["action"]=="settle":
                        if committed:
                            post_json(url,path,body,*a,**kw)
                        raise DocPinTransportError("Injected lost delivery")
                    return post_json(url,path,body,*a,**kw)
                with patch.object(worker, "post_json", side_effect=transport), self.assertRaises(DocPinTransportError):
                    self.poll()
                self.model.assert_called_once()
                file, = self.cfg.requests_dir.glob(".suggestion-*/prepared.json")
                payload = json.loads(file.read_bytes())
                if not committed:  # Expiry stops generation, not exact result delivery.
                    self.write({**self.base,"research_suggestions":{**self.saved(),"expires_at":0}})
                self.restart_worker()
                self.assertFalse(file.exists())
                self.assertEqual(self.saved()["receipt"],context_digest(payload))
                self.assertEqual(self.saved()["items"], [ITEM])
                self.assertNotIn("receipt",self.post("settle", **{k:v for k,v in payload.items() if k not in ("action","outcome")},
                                                    outcome={"items":[]}))
                self.assert_preserved()

    def test_dispatch_uncertainty_is_not_permission(self):
        identity = self.issue()
        self.assertTrue(self.post("begin", **identity)["authorized"])
        self.write({**self.base,"research_suggestions":{**self.saved(),"expires_at":0}})
        self.restart_worker()
        self.assertIsNone(self.post("offer")["job"])
        self.assertFalse(self.post("begin", **identity)["authorized"])
        self.assertFalse(self.post("begin", **{**identity,"lease_id":"c"*32})["authorized"])
        self.assertEqual(server.suggestion_state(self.cfg,ID)["status"], "unconfirmed")
        self.assert_preserved()

    def test_torn_latest_mirror_repaired_by_identical_receipt(self):
        identity = self.issue()
        self.assertTrue(self.post("begin", **identity)["authorized"])
        payload = {"action":"settle", **identity, "outcome":{"items":[ITEM]}}
        commit = server.commit_suggestion_bytes
        def interrupt(path, raw):
            if path == self.cfg.latest_request_path:
                raise OSError("injected mirror interruption")
            commit(path,raw)
        with patch.object(server,"commit_suggestion_bytes",side_effect=interrupt), self.assertRaises(OSError):
            with server.REQUEST_QUEUE_LOCK:
                server.update_research_suggestions(self.cfg,payload)
        self.assertEqual(self.saved()["status"], "ready")
        self.assertEqual(json.loads(self.cfg.latest_request_path.read_bytes())["research_suggestions"]["status"], "dispatched")
        recovered = subprocess.run([sys.executable,"-B",__file__,"--server-replay"], input=json.dumps(payload),
                                   text=True,capture_output=True,check=True,timeout=20)
        self.assertEqual(json.loads(recovered.stdout)["receipt"], context_digest(payload))
        self.assert_preserved()

    def test_owner_and_outcome_integrity(self):
        identity = self.issue()
        self.assertTrue(self.post("begin", **identity)["authorized"])
        before = self.archive.read_bytes()
        self.assertNotIn("receipt",self.post("settle",**{**identity,"lease_id":"c"*32},outcome={"items":[]}))
        for fields in ({**identity,"lease_id":int("1"*32)},identity):
            with self.assertRaises(DocPinTransportError) as err:
                self.post("settle",**fields,outcome={"items":[dict(ITEM, focus="invented source text")]})
            self.assertEqual(err.exception.status_code,400)
        self.assertEqual(before,self.archive.read_bytes())
        self.assert_preserved()

    def test_empty_invalid_and_legacy(self):
        for raw,status in (('{"items":[]}',"empty"),("invalid","failed")):
            self.reset()
            self.model.return_value = raw
            self.poll()
            self.assertEqual(self.saved()["status"], status)
            self.assert_preserved()
        for status in ("pending","ready","empty","failed"):
            self.write({**self.base,"research_suggestions":{"status":status,"attempts":1,"items":[]}})
            before = self.archive.read_bytes()
            self.assertIsNone(self.post("offer")["job"])
            self.assertIsNone(self.post("claim")["job"])
            self.assertEqual(self.archive.read_bytes(), before)

    def test_stale_scope_generation_body_and_head(self):
        for changed in ("scope","generation","body","head"):
            with self.subTest(changed=changed):
                self.reset()
                identity = self.issue()
                self.assertTrue(self.post("begin",**identity)["authorized"])
                if changed=="scope":
                    server.atomic_write_json(self.cfg.state_path, dict(source_type="pdf", source_id="qa", research_scope_id="d"*32))
                elif changed=="head":
                    server.atomic_write_json(self.cfg.requests_dir/"chat_head.json",{"request_id":"20261202T010001Z-aaaabbbbcccc"})
                else:
                    record=json.loads(self.archive.read_bytes())
                    if changed=="generation":
                        record["chat"]["evidence_trace"]["artifact_generation"]="g2"
                    else:
                        record["chat"]["assistant_message"] += " Revised."
                    self.write(record)
                before=self.archive.read_bytes()
                self.assertFalse(self.post("observe",**identity).get("continue",False))
                self.assertNotIn("receipt",self.post("settle",**identity,outcome={"items":[ITEM]}))
                self.assertEqual(before,self.archive.read_bytes())


if __name__ == "__main__":
    if sys.argv[1:2] == ["--recover-only"]:
        def forbidden(*a, **kw):
            raise AssertionError("A new worker must not start a generator here.")
        with patch.object(worker,"run_pi_print",side_effect=forbidden), patch.object(worker,"pi_cmd",side_effect=forbidden):
            worker.poll_suggestion(SimpleNamespace(base_url=sys.argv[2]), None, threading.Event())
    elif sys.argv[1:2] == ["--server-replay"]:
        cfg = server.load_config(load_history=False)
        with patch.object(server,"native_foreground_source_record",return_value=SimpleNamespace(artifact_generation="qa-g1")):
            with server.REQUEST_QUEUE_LOCK:
                print(json.dumps(server.update_research_suggestions(cfg,json.load(sys.stdin))))
    else:
        unittest.main()
