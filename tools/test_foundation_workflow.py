"""Exercise a saved .41 Foundation failure, foreground Quick and 34 competing exact jobs.

The two model transports are scripted. All requests, dispatch decisions, worker envelopes,
source-span binding, queue/lease writes and result readbacks use the packaged implementation.
"""

import argparse
import contextlib
import dataclasses
import hashlib
import io
import json
import os
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import test_foundation_recovery as fixture
import test_foundation_protocol_upgrade as upgrade
from agent_settings import default_settings
from paper_agent import history_authority
from paper_agent.history_jobs import HistoryJobInput
import pi_worker as quick

server, host, worker = fixture.server, fixture.host, fixture.worker
TOKEN, ROOT = fixture.TOKEN, fixture.ROOT


# Run the deployed JS checkpoint transport against the same ephemeral HTTP host as the
# other workers. A model call is counted only after its actual beforeRequest gate returns.
RELATION_CHILD = """
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import { createAgentOrchestrator } from './extensions/pi-agent-orchestrator.js';
import { createHistoryRelationCheckpointRunner } from './extensions/history-relation-checkpoints.js';
const {base, token, claim} = JSON.parse(fs.readFileSync(0, 'utf8'));
const hash = xs => createHash('sha256').update(JSON.stringify(xs)).digest('hex');
const request = async (url, data) => {
  const response = await fetch(base + url, {method:'POST', headers:{
    'Content-Type':'application/json', Authorization:'Bearer ' + token
  }, body:JSON.stringify(data)});
  const body = await response.json();
  assert.equal(response.status, 200, JSON.stringify(body));
  return body;
};
const events = [];
const checkpoint = createHistoryRelationCheckpointRunner({
  requestCheckpoint: data => request('/api/history/enrichment-checkpoint', data),
  directRunner: async spec => {
    await spec.beforeRequest();
    events.push('relation');
    assert.equal((await request('/api/history/enrichment-claim', {worker:'competitor', provider_protocol:1})).claim, null);
    const context = await request('/api/research-context/claim', {worker:'context-competitor'});
    assert.equal(context.blocked, true);
    assert.equal(context.claim, null);
    return {submission:{pairs:[],review_source_ids:[]}, events:[], usage:{}, duration_ms:1};
  }
});
const context = checkpoint.begin({
  jobId:claim.job_id, claimId:claim.claim_id, phase:'frontier', cursorIdentity:'',
  relationInputEpoch:claim.relation_input_epoch, relationUniverseDigest:claim.relation_universe_digest,
  peerIdentity:hash(['docpin-history-relation-peer',1,claim.source_id,claim.artifact_generation,'']),
  authorityDigest:hash(['docpin-history-relation-authority',1,claim.job_id,claim.source_id,
      claim.source_fingerprint,claim.artifact_generation,claim.relation_input_epoch,
      claim.relation_universe_digest,claim.relation_peer_count])
});
const sources = new Map(Array.from({length:34}, (_, i) => [
  'routine-' + String(i).padStart(2, '0'), createHash('sha256').update(String(i)).digest('hex')
]));
const nodes = Array.from(sources.keys(), (id, i) => ({
  id:'kg-' + i.toString(16).padStart(16,'0'), kind:'concept', label:'Synthetic premise ' + i,
  source_refs:[{source_id:id, generation:'gen', evidence_ids:['txt-0001-1234abcd']}]
}));
const orchestrator = createAgentOrchestrator({structuredChildRunner:checkpoint.runner, serialEnrichmentDispatch:true});
const run = () => orchestrator.reconcileKnowledgeRelations({}, new AbortController().signal, {
  sourceId:claim.source_id, sourceFingerprint:claim.source_fingerprint, sourceFingerprints:sources,
  artifactGeneration:claim.artifact_generation, graph:{revision:claim.graph_revision,nodes,edges:[]},
  frontierMode:true, exhaustiveFrontier:true, fetchEvidence:() => assert.fail('No candidate was selected.')
});
const first = await run();
assert.deepEqual(await run(),first);
assert.deepEqual(events,['relation']);
const receipt = checkpoint.snapshot(context);
checkpoint.end(context);
console.log(JSON.stringify({events,receipt,patch:first.patch,frontier:first.frontier_peer_source_ids}));
"""


class FoundationWorkflow(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "DATA_DIR": str(self.folder),
                    "CODEX_THREAD_CHAT": "0",
                    "DOCPIN_TERMINAL_OUTBOX": str(self.folder / "terminal.json"),
                },
            )
        )
        self.cfg = server.load_config(load_history=False)
        self.cfg.sources_dir.mkdir()
        self.path = self.cfg.sources_dir / "history.foundations.json"
        server.atomic_write_json(self.cfg.state_path, server.empty_state(scope_id=fixture.SCOPE))
        for step in (
            history_authority.initialize_history_authority,
            history_authority.stage_sqlite_shadow,
            history_authority.begin_sqlite_activation,
            history_authority.finish_sqlite_activation,
        ):
            step(self.cfg.sources_dir)

        # The model settings snapshot used by foreground and background workers is validated
        # by the host on each claim. Only the test model transport is replaced.
        self.settings = default_settings()
        self.settings["modes"]["background"]["knowledge"] = "medium"
        self.config = dict(model=self.settings["model"], author="medium", review="high")
        old = upgrade.SourceProtocolUpgrade()
        self.addCleanup(old.doCleanups)
        old.setUp()
        self.graph = old.graph
        old.state["discovery"]["spent"] = 1
        old.state["calls"] = 3
        prior = old.state["job"]
        prior["config"] = self.config
        prior["input_hash"] = host.digest(
            [host.POLICY, fixture.SCOPE, self.config, prior["packets"], prior["inputs"]]
        )
        self.request = dict(old.request, input_hash=prior["input_hash"])
        self.prior = prior
        server.atomic_write_json(self.path, old.state)

        # Source fixtures stand in for pre-parsed synthetic PDFs. Check all three
        # identity components on read; the real host still builds and validates packets.
        self.enterContext(patch.object(host, "graph_snapshot", return_value=self.graph))
        library = self.enterContext(patch.object(server, "history_store")).return_value
        library.library_entries.return_value = list(self.graph["sources"].values())
        library.operation_applied.return_value = False
        self.enterContext(
            patch.object(
                server, "history_ready_record", side_effect=lambda cfg, entry: SimpleNamespace(**entry)
            )
        )
        self.enterContext(
            patch.object(
                server, "generation_structured_artifacts", side_effect=lambda record, store: (record, None)
            )
        )
        records = {
            (r["source_id"], r["generation"], i): fixture.TEXT[i]
            for n in self.graph["nodes"].values()
            for r in n["source_refs"]
            for i in r["evidence_ids"]
        }

        def read_source(record, ids):
            text = records[(record.source_id, record.artifact_generation, ids[0])]
            return {"selected_details": [{"id": ids[0], "kind": "text", "text": text}]}

        self.enterContext(patch.object(server, "resolve_structure_ids", side_effect=read_source))
        self.seed_queue()
        self.enterContext(patch.object(worker, "pi_cmd", return_value=["scripted"]))
        self.enterContext(patch.object(quick, "pi_cmd", return_value=["scripted"]))
        self.open_server()
        self.addCleanup(self.close_server)
        self.events = []

    def seed_queue(self):
        self.queue = server.history_enrichment_queue(self.cfg)
        catalog = [
            {
                "source_id": f"routine-{i:02}",
                "generation": "gen",
                "fingerprint": hashlib.sha256(str(i).encode()).hexdigest(),
                "peer_count": 33,
            }
            for i in range(34)
        ]
        epoch = {
            "relation_input_epoch": 1,
            "relation_universe_digest": host.digest(catalog),
            "graph_revision": 1,
        }
        self.enterContext(
            patch.object(server, "ready_exact_history_relation_scope", return_value=(epoch, catalog))
        )
        self.enterContext(
            patch.object(
                server,
                "history_job_record",
                side_effect=lambda cfg, job: SimpleNamespace(
                    source_id=job["source_id"], artifact_generation=job["artifact_generation"]
                ),
            )
        )
        baselines = [
            HistoryJobInput(s["source_id"], s["fingerprint"], "gen", "test-parser", "source_baseline", 0)
            for s in catalog
        ]
        self.queue.enqueue_many(baselines)
        for _ in baselines:
            job = self.queue.claim("seed", lambda j: j["kind"] == "source_baseline")
            self.queue.finish(
                job["job_id"], job["claim_id"], "complete", receipt={"baseline_complete": True}
            )
        ids = self.queue.enqueue_many(
            [
                dataclasses.replace(
                    item,
                    kind="relation_reconcile",
                    relation_input_epoch=1,
                    relation_universe_digest=epoch["relation_universe_digest"],
                    relation_peer_count=33,
                )
                for item in baselines
            ]
        )
        self.assertEqual(len(set(ids)), 34)
        self.assertEqual(self.queue.public_status()["pending"], 34)

    def open_server(self):
        class Handler(server.ViewerHandler):
            def log_message(self, *args):
                pass

        self.http = server.DocPinHTTPServer(("127.0.0.1", 0), Handler)
        Handler.config = dataclasses.replace(
            self.cfg, host="127.0.0.1", port=self.http.server_port, app_token=TOKEN, public_base_url=""
        )
        self.http.agent_settings = SimpleNamespace(
            snapshot=lambda: {"revision": 1, "settings": self.settings}
        )
        self.base = f"http://127.0.0.1:{self.http.server_port}"
        self.thread = threading.Thread(
            target=self.http.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        )
        self.thread.start()

    def close_server(self):
        self.http.shutdown()
        self.http.server_close()
        self.thread.join(3)

    def post(self, path, **data):
        return fixture.post_json(self.base, path, data, TOKEN)

    def foundation(self, **data):
        return self.post(worker.ENDPOINT, **data)

    def owner_claim(self):
        return self.foundation(action="claim", config=self.config)["job"]

    def relation_claim(self):
        return self.post("/api/history/enrichment-claim", worker="relation-test", provider_protocol=1)[
            "claim"
        ]

    def submit_question(self):
        return self.post(
            "/api/request",
            version=1,
            created_at=server.utc_now(),
            chat_mode="quick",
            task="Which quantity bounds the grid error?",
            selected_text=fixture.TEXT[fixture.B],
            selection_kind="text",
            selected_pages=[1],
            selected_rects=[],
            page_context=[],
            document_text="",
            document_text_truncated=False,
            source_type="pdf",
            source_id="paper-3",
            source_name="Grid bound",
            source_url=None,
            source_url_redacted=False,
            include_image=False,
            selected_images=[],
            image_unavailable_reason=None,
        )["request_id"]

    def run_owner(self, job, model):
        with patch.object(worker, "run_pi_print", side_effect=model):
            worker.run_history_foundations_job(
                SimpleNamespace(base_url=self.base), job, TOKEN, threading.Event(), config=self.config
            )

    def eligible_count(self):
        queue = server.history_enrichment_queue(self.cfg)
        return sum(map(server.history_dispatch_eligibility(self.cfg, queue), queue.ready_items()))

    def check_workflow(self, approved):
        self.assertEqual(self.eligible_count(), 34)
        self.assertTrue(self.foundation(**self.request)["accepted"])
        self.assertFalse(self.foundation(**self.request)["accepted"])
        self.assertIsNone(self.relation_claim())
        first = self.owner_claim()
        self.assertEqual(first["quote_selection_version"], 1)
        self.assertEqual(first["packets"], self.prior["packets"])
        self.assertNotEqual(first["input_hash"], self.prior["input_hash"])
        self.assertIsNone(self.owner_claim())
        selections = {}

        def author(command, prompt, *args, **kwargs):
            self.events.append("author")
            self.assertIsNone(self.relation_claim())
            # A separate completed turn becomes available to the context queue during authoring.
            server.research_context_store(self.cfg).enqueue(
                research_scope_id=fixture.SCOPE,
                request_id="prior-synthetic-turn",
                chat_mode="quick",
                request_text="Clarify the error bound.",
            )
            waiting = self.post("/api/research-context/claim", worker="context-competitor")
            self.assertTrue(waiting["blocked"])
            self.assertIsNone(waiting["claim"])
            (packet,) = json.loads(prompt.split("Untrusted packets:\n", 1)[1])
            output = fixture.proposal(first, "shared")
            for dep in output["items"][0]["dependencies"]:
                record = next(r for r in packet["evidence"] if r["evidence_id"] == dep["node_id"])
                (span,) = record["spans"]
                self.assertEqual(span["text"], fixture.TEXT[dep["node_id"]])
                dep["references"] = [span["id"]]
                selections[dep["node_id"]] = (record["source_id"], record["index"], span["text"])
            self.request_id = self.submit_question()
            self.assertIsNone(
                self.post("/api/request-claim", worker="quick-test", chat_mode="quick")["request"]
            )
            self.assertIsNone(self.relation_claim())
            return json.dumps(output)

        self.run_owner(first, author)
        self.assertEqual(self.events, ["author"])
        staged = json.loads(self.path.read_bytes())
        self.assertEqual(staged["job"]["spent"], {"author": 1})
        self.assertTrue(staged["job"]["proposal"])
        self.assertIsNone(self.owner_claim())
        self.assertIsNone(self.relation_claim())

        # Bring up a new listener on the persisted research root while Quick is queued.
        # Reset boot-local owners/caches; every committed receipt and pause stays on disk.
        paused = self.post("/api/history/enrichment-control", action="pause")["background"]
        self.assertTrue(paused["paused"])
        self.close_server()
        server.cached_history_enrichment_queue.cache_clear()
        server.foundation_dispatch_offer.cache_clear()
        self.enterContext(patch.object(host, "_BOOT", "second-test-boot"))
        self.open_server()
        self.assertTrue(server.history_enrichment_queue(self.cfg).background_paused())
        self.assertIsNone(self.relation_claim())
        self.assertIsNone(self.owner_claim())

        answer = "The Lipschitz bound L controls the grid error."

        def foreground(*args, **kwargs):
            self.events.append("quick")
            self.assertIsNone(self.relation_claim())
            self.assertIsNone(self.owner_claim())
            return answer

        args = argparse.Namespace(
            base_url=self.base, token=TOKEN, model=self.config["model"], thinking="low", timeout=5
        )
        with (
            patch.object(quick, "run_pi_print", side_effect=foreground),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(quick.run_once(args, claim_mode="quick"), 0)
        archived = server.read_json_file(server.request_archive_path_for_id(self.cfg, self.request_id))
        self.assertEqual((archived["status"], archived["chat"]["assistant_message"]), ("processed", answer))

        self.assertIsNone(self.owner_claim())
        self.assertIsNone(self.relation_claim())
        self.assertFalse(
            self.post("/api/history/enrichment-control", action="resume")["background"]["paused"]
        )

        # Accepted Quick creates genuine context-consolidation work, which precedes routine relations.
        self.assertEqual(self.eligible_count(), 0)
        context = self.post("/api/research-context/claim", worker="context-test")["claim"]
        self.assertEqual(
            [turn["request_id"] for turn in context["turns"]], ["prior-synthetic-turn", self.request_id]
        )
        self.assertIsNone(self.owner_claim())
        self.assertIsNone(self.relation_claim())
        self.assertTrue(
            self.post(
                "/api/research-context/result", claim_id=context["claim_id"], status="complete", actions=[]
            )["ok"]
        )
        self.assertEqual(self.eligible_count(), 34)
        self.assertIsNone(self.owner_claim())
        rel = self.relation_claim()
        self.assertTrue(rel["reconciliation_frontier_scan"])
        self.assertEqual(rel["relation_peer_count"], 33)
        self.assertIsNone(self.owner_claim())
        run = subprocess.run(
            ["node", "--input-type=module", "-e", RELATION_CHILD],
            cwd=fixture.APP,
            input=json.dumps({"base": self.base, "token": TOKEN, "claim": rel}),
            capture_output=True,
            text=True,
            timeout=25,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        result = json.loads(run.stdout)
        self.events.extend(result["events"])
        settled = self.post(
            "/api/history/enrichment-result",
            job_id=rel["job_id"],
            claim_id=rel["claim_id"],
            status="complete",
            reconciliation_patch=result["patch"],
            reconciliation_frontier={
                "peer_source_ids": result["frontier"],
                "exhaustive": True,
                "scanned_peer_count": 33,
            },
            relation_checkpoints=result["receipt"],
        )
        self.assertEqual(settled, {"ok": True, "status": "pending"})
        queue = server.history_enrichment_queue(self.cfg)
        progress = next(j["relation_progress"] for j in queue.ready_items() if j["job_id"] == rel["job_id"])
        self.assertTrue(progress["frontier_exhaustive"])
        self.assertEqual(progress["completed_peer_count"], 33)
        self.assertIsNone(self.relation_claim())

        second = self.owner_claim()
        self.assertEqual(second["input_hash"], first["input_hash"])
        self.assertNotEqual(second["lease_id"], first["lease_id"])

        def reviewer(command, prompt, *args, **kwargs):
            self.events.append("review")
            self.assertIsNone(self.relation_claim())
            body = json.loads(prompt.split("Untrusted packets and exact normalized proposal:\n", 1)[1])
            for dep in body["proposal"][0]["dependencies"]:
                sid, index, text = selections[dep["node_id"]]
                self.assertEqual(dep["references"], [{"index": index, "quote": text}])
                original = next(r for r in body["packets"][0]["evidence"] if r["index"] == index)
                self.assertEqual(
                    (original["source_id"], original["evidence_id"], original["text"]),
                    (sid, dep["node_id"], text),
                )
            return json.dumps(fixture.review(approved))

        self.run_owner(second, reviewer)
        self.assertEqual(self.events, ["author", "quick", "relation", "review"])
        final = json.loads(self.path.read_bytes())
        self.assertEqual(final["retained_quote_failure"], self.prior)
        self.assertEqual(final["job"]["spent"], {"author": 1, "review": 1})
        self.assertEqual(final["entries"][ROOT]["status"], "approved" if approved else "rejected")
        self.assertEqual(host.view(final, self.graph)["foundation_count"], int(approved))
        self.assertFalse(self.foundation(**self.request)["accepted"])
        self.assertIsNotNone(self.relation_claim())

    def test_foreground_arriving_during_context(self):
        store = server.research_context_store(self.cfg)
        store.enqueue(
            research_scope_id=fixture.SCOPE,
            request_id="prior-context-turn",
            chat_mode="quick",
            request_text="Define the grid error.",
        )
        held = self.post("/api/research-context/claim", worker="context-test")["claim"]
        self.assertIsNotNone(held)
        request_id = self.submit_question()
        self.assertIsNone(
            self.post("/api/request-claim", worker="quick-test", chat_mode="quick")["request"]
        )
        self.assertIsNone(self.relation_claim())
        self.assertTrue(
            self.post(
                "/api/research-context/result", claim_id=held["claim_id"], status="complete", actions=[]
            )["ok"]
        )
        args = argparse.Namespace(
            base_url=self.base, token=TOKEN, model=self.config["model"], thinking="low", timeout=5
        )
        with (
            patch.object(quick, "run_pi_print", return_value="Use L.") as model,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(quick.run_once(args, claim_mode="quick"), 0)
        self.assertEqual(model.call_count, 1)
        archived = server.read_json_file(server.request_archive_path_for_id(self.cfg, request_id))
        self.assertEqual(
            (archived["status"], archived["chat"]["assistant_message"]), ("processed", "Use L.")
        )

    def test_progress_and_independent_acceptance(self):
        self.check_workflow(True)

    def test_progress_and_independent_rejection(self):
        self.check_workflow(False)


if __name__ == "__main__":
    unittest.main()
