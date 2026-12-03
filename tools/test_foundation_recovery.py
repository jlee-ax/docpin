"""Exercise the Foundation worker, HTTP handler and persisted journal on synthetic papers."""
import contextlib
import copy
import dataclasses
import hashlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

APP = Path(__file__).resolve().parents[1] / "plugins/docpin/app"
sys.path[:0] = [str(APP), str(APP / "scripts")]
import server
import pi_history_foundations as worker
from paper_agent import history_foundations as host
from pi_docpin_client import post_json
from pi_errors import DocPinTransportError, PiExecutionError
from test_foundation_recovery_http import LegacyRetryHTTP


ROOT = "kg-0000000000000001"
A = "kg-0000000000000002"
B = "kg-0000000000000003"
SCOPE = "a" * 32
TOKEN = "synthetic-owner"
CONFIG = {"model": "test-only", "author": "low", "review": "high"}
TEXT = {
    ROOT: "Let L be a uniform Lipschitz bound.",
    A: "The extension estimate uses the Lipschitz bound L.",
    B: "The grid error bound follows from the same Lipschitz bound L.",
}
RELEASE_039_REVISION = "0a2e6231b4a646c04bec073724588535be3dc850884080006a0dd7879ff1879d"


REAL_SNAPSHOT = host.graph_snapshot


def make_graph(folder, *, separate_paper=False):
    """Calculate native fingerprints; a disconnected paper affects only its own candidates."""
    nodes, edges, sources = [], [], []
    for i, (node_id, passage) in enumerate(TEXT.items(), 1):
        sid = f"paper-{i}"
        ref = {"source_id": sid, "generation": "gen", "evidence_ids": [node_id]}
        sources.append({"source_id": sid, "artifact_generation": "gen"})
        nodes.append({"id": node_id, "label": passage, "kind": "concept", "source_refs": [ref]})
        if node_id != ROOT:
            edges.append({"id": f"edge-{i}", "source": ROOT, "target": node_id,
                          "relation": "supports", "status": "supported", "source_refs": [ref]})
    if separate_paper:
        sid = "disconnected-paper"
        ref = {"source_id": sid, "generation": "other-gen", "evidence_ids": ["separate"]}
        sources.append({"source_id": sid, "artifact_generation": "other-gen"})
        for i in ("kg-0000000000000004", "kg-0000000000000005"):
            nodes.append({"id": i, "label": "Unrelated graph result", "kind": "result", "source_refs": [ref]})
        edges.append({"id": "separate-edge", "source": nodes[-2]["id"], "target": nodes[-1]["id"],
                      "relation": "supports", "status": "supported", "source_refs": [ref]})
    lens = folder / "fixture.sqlite3"
    with contextlib.closing(sqlite3.connect(lens)) as db:
        for table, rows in (("lens_nodes", nodes), ("lens_edges", edges), ("lens_sources", sources)):
            db.execute(f"CREATE TABLE {table} (payload_json TEXT)")
            db.executemany(f"INSERT INTO {table} VALUES (?)", [(json.dumps(row),) for row in rows])
        db.commit()
    with patch.object(host.SQLiteHistoryLenses, "_open",
                      side_effect=lambda: (sqlite3.connect(":memory:"), sqlite3.connect(lens),
                                           {"canonical_digest": "synthetic"})), \
         patch.object(host.SQLiteHistoryLenses, "_fresh"):
        graph = REAL_SNAPSHOT(folder / "canonical", lens)
    return graph


def proposal(job, scope="local"):
    numbered = job.get("quote_selection_version") == 1
    packets = host.author_packets(job["packets"]) if numbered else job["packets"]
    p = packets[0]
    deps = []
    for peer in (A, B) if scope == "shared" else (A,):
        record = next(r for r in p["evidence"] if r["evidence_id"] == peer)
        if numbered:
            reference = record["spans"][0]["id"]
        else:
            reference = {"index": record["index"], "quote": record["text"]}
        deps.append({"node_id": peer, "explanation": "The estimate uses this bound.",
                     "references": [reference]})
    return {"items": [{"candidate_id": ROOT, "role": "formal_prerequisite", "scope": scope,
                       "principle": TEXT[ROOT], "reason": "The cited estimates require this bound.",
                       "dependencies": deps}]}


def review(approved):
    return {"reviews": [{"candidate_id": ROOT, "approved": approved,
                         "reason": "The dependence is supported." if approved else "The proposed use does not follow."}]}


def scope_review(job, approved, nodes=(A,), outcome="different", assessment=None):
    (packet,) = host.author_packets(job["packets"])
    assessment = assessment or ("verified" if approved else "unsupported")
    uses = []
    for node in nodes:
        record = next(r for r in packet["evidence"] if r["evidence_id"] == node)
        uses.append({"node_id": node, "support": "supported", "explanation": TEXT[node],
                     "references": [record["spans"][0]["id"]]})
    if assessment == "unsupported":
        uses[0].update(support="insufficient", explanation="The observed passage does not establish the claimed dependence.")
        outcome = "insufficient"
    result = review(approved)
    result["reviews"][0]["review_basis"] = {"assessment": assessment, "uses": uses, "comparisons": [
        {"left": nodes[0], "right": nodes[1], "outcome": outcome,
         "reason": "Compare the extension estimate with the grid error bound."}
    ] if len(nodes) > 1 else []}
    return result


def identity(job):
    return {k: job[k] for k in ("scope_id", "input_hash", "lease_id")}


def previous_input_hash(job):
    return host.digest([host.POLICY, job["scope_id"], job["config"], job["packets"], job["inputs"]])


class FastStop(threading.Event):
    def wait(self, timeout=None):
        return super().wait(.001)


class FoundationRecovery(LegacyRetryHTTP, unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"DATA_DIR": folder}))
        self.cfg = server.load_config(load_history=False)
        self.cfg.sources_dir.mkdir()
        self.path = self.cfg.sources_dir / "history.foundations.json"
        server.atomic_write_json(self.cfg.state_path, server.empty_state(scope_id=SCOPE))
        self.graph = make_graph(Path(folder))
        self.graph_reader = self.enterContext(patch.object(host, "graph_snapshot", return_value=self.graph))
        # Retain the worker and host's native scoped lookup, packet construction,
        # and quote validation. Only the synthetic document store is substituted.
        self.texts = dict(TEXT)
        library = self.enterContext(patch.object(server, "history_store")).return_value
        library.library_entries.side_effect = lambda: list(self.graph["sources"].values())
        self.enterContext(patch.object(server, "history_ready_record", side_effect=lambda cfg, entry:
            SimpleNamespace(artifact_generation=entry["artifact_generation"], source_id=entry["source_id"])))
        self.enterContext(patch.object(server, "generation_structured_artifacts",
                                      side_effect=lambda record, store: (record, None)))

        def resolve(record, ids):
            for candidate in self.graph["nodes"].values():
                for ref in candidate["source_refs"]:
                    if (record.source_id == ref["source_id"] and record.artifact_generation == ref["generation"]
                            and ids[0] in ref["evidence_ids"] and ids[0] in self.texts):
                        return {"selected_details": [{"id": ids[0], "kind": "text", "text": self.texts[ids[0]]}]}
            return {"errors": ["missing supplied passage"]}

        self.passage_reads = self.enterContext(patch.object(server, "resolve_structure_ids", side_effect=resolve))
        self.packets = self.enterContext(patch.object(host, "make_packet", wraps=host.make_packet))
        self.eligible = self.enterContext(patch.object(server, "foundation_work_eligible", return_value=True))
        self.settings = {"model": CONFIG["model"], "modes": {"background": {
            "knowledge": CONFIG["author"], "review": CONFIG["review"]}}}

        class Handler(server.ViewerHandler):
            def log_message(self, *args):
                pass

        http = server.DocPinHTTPServer(("127.0.0.1", 0), Handler)
        Handler.config = dataclasses.replace(self.cfg, port=http.server_port, host="127.0.0.1",
                                             app_token=TOKEN, public_base_url="")
        http.agent_settings = Mock()
        http.agent_settings.snapshot.side_effect = lambda: {"settings": self.settings}
        self.base = f"http://127.0.0.1:{http.server_port}"
        threading.Thread(target=http.serve_forever, kwargs={"poll_interval": .005}, daemon=True).start()
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)
        self.enterContext(patch.object(worker, "pi_cmd", return_value=["test-only"]))

    def post(self, action, **data):
        return post_json(self.base, worker.ENDPOINT, {"action": action, **data}, TOKEN)

    def claim(self):
        return self.post("claim", config=dict(CONFIG))["job"]

    def state(self):
        return json.loads(self.path.read_bytes())

    def run_job(self, job, *answers):
        outputs = [r if isinstance(r, (str, Exception)) else json.dumps(r) for r in answers]
        with patch.object(worker, "run_pi_print", side_effect=outputs) as model, \
             contextlib.redirect_stderr(io.StringIO()) as log:
            worker.run_history_foundations_job(SimpleNamespace(base_url=self.base), job,
                TOKEN, FastStop(), config=dict(CONFIG))
        self.assertEqual(len(answers), model.call_count, log.getvalue())
        return [call.args[1] for call in model.call_args_list], log.getvalue()

    def fresh(self):
        self.path.unlink(missing_ok=True)
        discovery = self.claim()
        self.run_job(discovery, {"candidate_ids": [ROOT]})
        return self.claim()

    def change_other_paper(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        updated = make_graph(folder, separate_paper=True)
        self.assertNotEqual(self.graph["cohort"], updated["cohort"])
        self.assertEqual(self.graph["candidates"][ROOT]["input"], updated["candidates"][ROOT]["input"])
        self.graph_reader.return_value = self.graph = updated

    def legacy(self):
        """Reconstruct only the fields written by the released v0.1.39 author failure."""
        job = self.fresh()
        self.assertTrue(self.post("dispatch", **identity(job), phase="author")["continue"])
        state = self.state()
        old = state["job"]
        fields = ("lease_id", "scope_id", "boot", "status", "expires", "config", "packets",
                  "inputs", "spent", "dispatched", "started")
        failed = {k: old[k] for k in fields}
        failed["status"] = "failed"
        failed["input_hash"] = previous_input_hash(old)
        state["job"] = failed
        state["entries"][ROOT] = {"input": old["inputs"][ROOT], "status": "failed"}
        state["version"] += 1
        server.atomic_write_json(self.path, state)
        return {"scope_id": SCOPE, "input_hash": failed["input_hash"], "candidate_id": ROOT}

    def test_fingerprint_matches_preupdate_graph(self):
        candidate = self.graph["candidates"][ROOT]
        expected = host.digest([host.POLICY, RELEASE_039_REVISION, host.digest(candidate["node"]),
            [(n["id"], host.digest(n)) for n in candidate["peers"]],
            [(e["id"], host.digest(e)) for e in candidate["edges"]]])
        self.assertEqual(expected, candidate["input"])

    def test_previous_prepared_proposal_reopens_for_review_only(self):
        self.fresh()
        state = self.state()
        job = state["job"]
        for field in ("quote_selection_version", "scope_review_version", "prior_uses", "prior_receipts"):
            del job[field]
        job["input_hash"] = previous_input_hash(job)
        server.atomic_write_json(self.path, state)
        self.assertTrue(self.post("dispatch", **identity(job), phase="author")["continue"])
        # The selected substring is legal in the .41 wire and is not an entire numbered sentence.
        items = proposal(job)["items"]
        quote = "extension estimate uses the Lipschitz bound"
        items[0]["dependencies"][0]["references"][0]["quote"] = quote
        prepared = self.post("propose", **identity(job), items=items)
        self.assertEqual(prepared["proposal"], items)
        self.assertEqual(prepared["proposal_hash"], host.digest(items))
        with patch.object(host, "_BOOT", "restart-with-41-prepared-review"):
            resumed = self.claim()
            self.assertNotIn("quote_selection_version", resumed)
            self.assertEqual(resumed["proposal"], prepared["proposal"])
            self.assertEqual(resumed["proposal_hash"], prepared["proposal_hash"])
            prompts, _ = self.run_job(resumed, review(True))
        self.assertEqual(len(prompts), 1)
        self.assertIn(worker.REVIEW_INSTRUCTIONS, prompts[0])
        self.assertIn(json.dumps(quote), prompts[0])
        terminal = self.state()
        self.assertEqual(terminal["job"]["spent"], {"author": 1, "review": 1})
        entry = terminal["entries"][ROOT]
        self.assertEqual(entry["item"]["dependencies"][0]["references"][0]["quote"], quote)
        self.assertEqual(entry["receipt"], host.digest([resumed["input_hash"], prepared["proposal_hash"],
                                                       review(True)["reviews"][0]]))
        self.assertIsNone(self.claim())
        self.assertEqual(self.state()["entries"][ROOT], entry)

    def test_invalid_then_independent_verdict(self):
        for scope, approved in (("local", True), ("shared", True), ("shared", False)):
            with self.subTest(scope=scope, approved=approved):
                job = self.fresh()
                self.assertEqual(job["quote_selection_version"], 1)
                bad = proposal(job, scope)
                bad["items"][0]["dependencies"][0]["references"][0] = "MADE-UP-PASSAGE"
                prompts, log = self.run_job(job, bad)
                self.assertNotIn("MADE-UP-PASSAGE", log + self.path.read_text())
                self.assertEqual(self.state()["job"]["spent"], {"author": 1})
                self.assertEqual(host.view(self.state(), self.graph)["foundation_count"], 0)
                materializations = self.packets.call_count
                # A new process/lease must use the first dispatch's exact originals.
                with patch.object(host, "_BOOT", "restarted"):
                    retry = self.claim()
                    self.assertEqual(retry["input_hash"], job["input_hash"])
                    self.assertEqual(retry["packets"], job["packets"])
                    self.assertNotEqual(retry["lease_id"], job["lease_id"])
                    self.assertEqual(retry["author_recovery_rule"], "unknown_span")
                    self.assertFalse(self.post("dispatch", **identity(job), phase="author")["continue"])
                    nodes = (A, B) if scope == "shared" else (A,)
                    new_prompts, _ = self.run_job(retry, proposal(retry, scope), scope_review(retry, approved, nodes))
                    self.assertIsNone(self.claim())
                self.assertNotEqual(new_prompts[0], prompts[0])
                self.assertNotIn("MADE-UP-PASSAGE", "".join(new_prompts))
                self.assertIn(worker.SCOPE_REVIEW_INSTRUCTIONS, new_prompts[1])
                self.assertEqual(self.packets.call_count, materializations)
                state = self.state()
                self.assertEqual(state["job"]["spent"], {"author": 2, "review": 1})
                entry = state["entries"][ROOT]
                self.assertEqual(entry["status"], "approved" if approved else "rejected")
                self.assertTrue(entry["receipt"])
                visible = host.view(state, self.graph)["foundations"]
                self.assertEqual([item["scope"] for item in visible], [scope] if approved else [])
                if approved:
                    self.assertEqual(entry["item"]["dependencies"][0]["references"][0]["quote"], TEXT[A])

    def test_invalid_twice_exhausts_and_new_invalid_never_becomes_legacy(self):
        job = self.fresh()
        self.run_job(job, "{broken")
        retry = self.claim()
        self.run_job(retry, "{also broken")
        self.assertIsNone(self.claim())
        state = self.state()
        self.assertEqual(state["job"]["spent"], {"author": 2})
        self.assertEqual(state["entries"][ROOT]["status"], "failed")
        self.assertEqual(state["entries"][ROOT]["author_invalid_rule"], "json")
        self.assertFalse(self.post("retry_failed_author", scope_id=SCOPE,
                                   input_hash=job["input_hash"], candidate_id=ROOT)["accepted"])
        self.assertEqual(self.state(), state)

    def test_failed_review_scout_and_provider_never_trigger_author_repair(self):
        for phase in ("scout", "review", "provider"):
            with self.subTest(phase=phase):
                self.path.unlink(missing_ok=True)
                if phase == "scout":
                    self.run_job(self.claim(), "{broken")
                else:
                    job = self.fresh()
                    if phase == "review":
                        self.run_job(job, proposal(job), "{broken")
                    else:
                        self.run_job(job, PiExecutionError("synthetic failure"))
                    self.assertFalse(self.post("retry_failed_author", scope_id=SCOPE,
                        input_hash=job["input_hash"], candidate_id=ROOT)["accepted"])
                self.assertEqual(self.state()["job"]["status"], "failed")
                self.assertIsNone(self.claim())

    def test_transport_refusal_and_missing_ack_are_not_classified_as_invalid_output(self):
        for refused in ("propose", "dispatch"):
            with self.subTest(refused=refused):
                job = self.fresh()
                operations = []

                def fault(base, endpoint, body, token, **kwargs):
                    op = body["action"]
                    operations.append(op)
                    if op == "propose" and op == refused:
                        raise DocPinTransportError("synthetic rejection", status_code=400)
                    response = post_json(base, endpoint, body, token, **kwargs)
                    if op == "dispatch" and op == refused:
                        raise DocPinTransportError("synthetic lost dispatch acknowledgement")
                    return response

                with patch.object(worker, "post_json", side_effect=fault):
                    if refused == "dispatch":
                        self.run_job(job)
                    else:
                        self.run_job(job, proposal(job))
                self.assertNotIn("author_invalid", operations)
                self.assertEqual(operations.count("dispatch"), 1)
                self.assertEqual(self.state()["job"]["spent"], {"author": 1})
                self.assertNotIn("author_recovery_rule", self.state()["job"])
                self.assertEqual(self.state()["job"]["status"],
                                 "deferred" if refused == "dispatch" else "failed")

    def test_change_after_invalid_draft_cannot_commit_or_reuse_stale_sources(self):
        first = self.fresh()
        self.run_job(first, "not JSON")
        retry = self.claim()
        self.assertTrue(self.post("dispatch", **identity(retry), phase="author")["continue"])
        self.graph["candidates"][ROOT]["input"] = host.digest("new source generation")
        result = self.post("propose", **identity(retry), items=proposal(retry)["items"])
        self.assertFalse(result["continue"])
        self.assertEqual(self.state()["job"]["status"], "obsolete")
        self.assertNotIn("proposal", self.state()["job"])
        self.assertEqual(host.view(self.state(), self.graph)["foundations"], [])
        self.assertFalse(self.post("author_invalid", **identity(retry), rule="quote")["continue"])

    def test_author_report_must_follow_dispatch_and_use_a_known_rule(self):
        job = self.fresh()
        with self.assertRaises(DocPinTransportError) as error:
            self.post("author_invalid", **identity(job), rule="json")
        self.assertEqual(error.exception.status_code, 400)
        self.assertTrue(self.post("dispatch", **identity(job), phase="author")["continue"])
        state = self.state()
        with self.assertRaises(DocPinTransportError) as error:
            self.post("author_invalid", **identity(job), rule="untrusted model body")
        self.assertEqual(error.exception.status_code, 400)
        self.assertEqual(self.state(), state)

    def test_lost_invalid_ack_and_duplicate_claims_cannot_double_spend(self):
        job = self.fresh()
        reports = []
        def lose_first_ack(base, endpoint, body, token, **kwargs):
            response = post_json(base, endpoint, body, token, **kwargs)
            if body["action"] == "author_invalid":
                reports.append(dict(body))
                if len(reports) == 1:
                    raise DocPinTransportError("lost acknowledgement")
            return response
        with patch.object(worker, "post_json", side_effect=lose_first_ack):
            self.run_job(job, "{broken")
        self.assertTrue(reports)
        self.assertTrue(all(report == reports[0] for report in reports))
        recorded = self.state()
        post_json(self.base, worker.ENDPOINT, reports[0], TOKEN)
        self.assertEqual(self.state(), recorded)
        with ThreadPoolExecutor(max_workers=2) as pool:
            leases = list(pool.map(lambda _: self.claim(), range(2)))
        self.assertEqual(sum(lease is not None for lease in leases), 1)
        retry = next(lease for lease in leases if lease is not None)
        before = self.state()
        post_json(self.base, worker.ENDPOINT, reports[0], TOKEN)
        self.assertEqual(self.state(), before)
        self.run_job(retry, proposal(retry), review(True))
        self.assertEqual(self.state()["job"]["spent"], {"author": 2, "review": 1})

    def test_legacy_explicit_recovery_requires_exact_failed_snapshot(self):
        request = self.legacy()
        saved = self.state()
        self.assertIsNone(self.claim())
        for field in request:
            with self.subTest(field=field):
                self.assertFalse(self.post("retry_failed_author",
                    **{**request, field: "0" * len(request[field])})["accepted"])
        with self.assertRaises(DocPinTransportError) as error:
            post_json(self.base, worker.ENDPOINT, {"action": "retry_failed_author", **request}, None)
        self.assertEqual(error.exception.status_code, 401)
        self.assertEqual(saved, self.state())
        for case in ("tampered_passage", "changed_generation", "prior_proposal", "previously_reviewed",
                     "spent_twice", "prior_vote"):
            with self.subTest(case=case):
                modified = copy.deepcopy(saved)
                old = modified["job"]
                if case == "tampered_passage":
                    old["packets"][0]["evidence"][0]["text"] += "!"
                elif case == "changed_generation":
                    old["inputs"][ROOT] = "0" * 64
                elif case == "prior_proposal":
                    old["proposal"] = proposal(old)["items"]
                elif case == "previously_reviewed":
                    old["spent"]["review"] = 1
                elif case == "spent_twice":
                    old["spent"]["author"] = 2
                else:
                    modified["entries"][ROOT]["status"] = "rejected"
                server.atomic_write_json(self.path, modified)
                self.assertFalse(self.post("retry_failed_author", **request)["accepted"])
                self.assertEqual(modified, self.state())
        server.atomic_write_json(self.path, saved)
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(lambda _: self.post("retry_failed_author", **request), range(2)))
        self.assertEqual([r["accepted"] for r in replies].count(True), 1)
        self.eligible.return_value = False
        self.assertIsNone(self.claim())
        self.eligible.return_value = True
        retry = self.claim()
        self.assertNotIn("quote_selection_version", retry)
        self.assertEqual(retry["packets"], saved["job"]["packets"])
        self.assertEqual(retry["input_hash"], request["input_hash"])
        self.run_job(retry, proposal(retry, "shared"), review(False))
        self.assertEqual(self.state()["entries"][ROOT]["status"], "rejected")
        self.assertEqual(self.state()["job"]["spent"], {"author": 2, "review": 1})
        self.assertFalse(self.post("retry_failed_author", **request)["accepted"])

    def test_scheduler_retains_legacy_job_before_or_after_owner_request(self):
        for owner_first in (False, True):
            with self.subTest(owner_first=owner_first):
                self.eligible.return_value = True
                folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
                self.graph_reader.return_value = self.graph = make_graph(folder)
                request = self.legacy()
                frozen = self.state()["job"]
                materializations = self.packets.call_count
                self.change_other_paper()
                if owner_first:
                    self.eligible.return_value = False
                    self.assertTrue(self.post("retry_failed_author", **request)["accepted"])
                    self.assertIsNone(self.claim())
                else:
                    # This exact ordering discarded the only .39 job in .40.
                    discovery = self.claim()
                    self.assertEqual(discovery["kind"], "discovery")
                    active = self.state()["job"]
                    self.eligible.return_value = False
                    self.assertTrue(self.post("retry_failed_author", **request)["accepted"])
                    self.assertEqual(self.state()["job"], active)
                    self.assertIsNone(self.claim())
                summary = host.view(self.state(), self.graph)
                self.assertEqual(summary["foundations"], [])
                self.assertGreater(summary["assessment"]["pending"], 0)
                self.assertLessEqual(summary["assessment"]["pending"], len(self.graph["candidates"]))
                current = self.path.read_bytes()
                self.assertFalse(self.post("retry_failed_author", **request)["accepted"])
                self.assertEqual(self.path.read_bytes(), current)
                with patch.object(host, "_BOOT", "restart-while-work-was-queued"):
                    self.assertIsNone(self.claim())
                    self.eligible.return_value = True
                    retry = self.claim()
                    if not owner_first:
                        # The interrupted discovery must itself be resumable and allowed to finish.
                        self.assertEqual(retry["input_hash"], discovery["input_hash"])
                        self.run_job(retry, {"candidate_ids": []})
                        retry = self.claim()
                    self.assertEqual(retry["input_hash"], frozen["input_hash"])
                    self.assertEqual(retry["packets"], frozen["packets"])
                    self.assertEqual(retry["config"], frozen["config"])
                    self.assertNotEqual(retry["lease_id"], frozen["lease_id"])
                    self.assertEqual(self.state()["job"]["spent"], {"author": 1})
                    self.run_job(retry, proposal(retry, "shared"), review(False))
                    terminal = self.state()
                    self.assertEqual(terminal["entries"][ROOT]["status"], "rejected")
                    self.assertEqual(terminal["job"]["spent"], {"author": 2, "review": 1})
                    self.assertFalse(self.post("retry_failed_author", **request)["accepted"])
                self.assertEqual(materializations, self.packets.call_count)

    def test_spent_recovery_cannot_be_reopened_after_another_discovery(self):
        request = self.legacy()
        initial_graph = self.graph
        initial_entry = self.state()["entries"][ROOT]
        self.change_other_paper()
        self.run_job(self.claim(), {"candidate_ids": []})
        self.assertTrue(self.post("retry_failed_author", **request)["accepted"])
        retry = self.claim()
        self.run_job(retry, PiExecutionError("temporary provider error"))
        self.assertEqual(self.state()["job"]["spent"], {"author": 2})
        terminal = self.state()
        self.assertEqual(terminal["entries"][ROOT]["status"], "failed")
        self.assertEqual(terminal["entries"][ROOT]["input"], initial_entry["input"])
        spend_key = host.digest([ROOT, initial_entry["input"]])
        self.assertIn(spend_key, terminal["legacy_author_spent"])
        self.graph_reader.return_value = self.graph = initial_graph
        scout = self.claim()
        self.run_job(scout, {"candidate_ids": []})
        before = self.state()
        with patch.object(host, "_BOOT", "restart-after-second-discovery"):
            self.assertFalse(self.post("retry_failed_author", **request)["accepted"])
            self.assertIsNone(self.claim())
        self.assertEqual(self.state(), before)
        # Even with the bare pre-upgrade failure entry restored, the candidate's
        # native spend receipt must independently prevent another dispatch.
        before["entries"][ROOT] = initial_entry
        server.atomic_write_json(self.path, before)
        self.assertFalse(self.post("retry_failed_author", **request)["accepted"])
        self.assertEqual(self.state(), before)

    def test_already_displaced_backup_requires_matching_originals_and_one_owner_request(self):
        from scripts.foundation_recovery_import import stage

        request = self.legacy()
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        before_path = folder / "before.json"
        before_path.write_bytes(self.path.read_bytes())
        before = self.state()
        self.change_other_paper()
        scout = self.claim()
        self.run_job(scout, {"candidate_ids": []})
        after = self.state()
        # A .40 journal has no retained slot when a later discovery completed.
        after.pop("retained_legacy_author", None)
        server.atomic_write_json(self.path, after)
        after_path = folder / "after.json"
        after_path.write_bytes(self.path.read_bytes())
        self.assertFalse(self.post("retry_failed_author", **request)["accepted"])
        with self.assertRaises(DocPinTransportError) as error:
            self.post("retry_failed_author", **request, legacy_snapshot=before)
        self.assertEqual(error.exception.status_code, 400)
        self.assertEqual(after, self.state())

        staged = stage(self.cfg.data_dir, before_path, hashlib.sha256(before_path.read_bytes()).hexdigest(),
                       after_path, hashlib.sha256(after_path.read_bytes()).hexdigest(),
                       ROOT, request["input_hash"])
        self.assertTrue(staged.is_file())
        self.assertEqual(after, self.state())
        self.assertIsNone(self.claim())
        read_count = self.passage_reads.call_count
        self.texts[A] = "This passage no longer supports the estimate."
        self.assertFalse(self.post("retry_failed_author", **request)["accepted"])
        self.assertGreater(self.passage_reads.call_count, read_count)
        self.assertEqual(after, self.state())
        self.texts[A] = TEXT[A]
        self.eligible.return_value = False
        self.assertTrue(self.post("retry_failed_author", **request)["accepted"])
        self.assertIsNone(self.claim())
        self.eligible.return_value = True
        with patch.object(host, "_BOOT", "restart-after-owner-approved-import"):
            retry = self.claim()
            self.assertEqual(retry["packets"], before["job"]["packets"])
            self.assertEqual(retry["input_hash"], request["input_hash"])
            self.assertEqual(self.state()["job"]["spent"], {"author": 1})
            self.run_job(retry, proposal(retry, "shared"), review(False))
        final = self.state()
        self.assertEqual(final["job"]["spent"], {"author": 2, "review": 1})
        self.assertEqual(final["entries"][ROOT]["status"], "rejected")
        self.assertFalse(self.post("retry_failed_author", **request)["accepted"])
        self.assertEqual(self.state(), final)

    def test_displaced_job_cannot_overwrite_a_newer_independent_verdict(self):
        request = self.legacy()
        self.change_other_paper()
        scout = self.claim()
        self.assertTrue(self.post("retry_failed_author", **request)["accepted"])
        self.run_job(scout, {"candidate_ids": []})
        queued_state = self.state()
        # Obtain a real, separately reviewed receipt on this same synthetic input.
        another_job = self.fresh()
        self.run_job(another_job, proposal(another_job), scope_review(another_job, True))
        later = self.state()["entries"][ROOT]
        self.assertEqual(later["status"], "approved")
        queued_state["entries"][ROOT] = later
        server.atomic_write_json(self.path, queued_state)
        self.assertIsNone(self.claim())
        self.assertEqual(self.state()["entries"][ROOT], later)
        visible = host.view(self.state(), self.graph)["foundations"]
        self.assertEqual([r["scope"] for r in visible], ["local"])
        self.assertFalse(self.post("retry_failed_author", **request)["accepted"])

    def test_profile_change_cannot_run_legacy_job_under_other_model(self):
        request = self.legacy()
        self.assertTrue(self.post("retry_failed_author", **request)["accepted"])
        self.settings["model"] = "different-model"
        self.assertIsNone(self.claim())
        changed_profile = {**CONFIG, "model": "different-model"}
        self.assertIsNone(self.post("claim", config=changed_profile)["job"])
        self.assertEqual(self.state()["job"]["spent"], {"author": 1})
        self.settings["model"] = CONFIG["model"]
        self.assertTrue(self.post("retry_failed_author", **request)["accepted"])
        self.assertEqual(self.claim()["input_hash"], request["input_hash"])


if __name__ == "__main__":
    unittest.main()
