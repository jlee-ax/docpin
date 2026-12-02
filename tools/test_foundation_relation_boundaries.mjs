import assert from "node:assert/strict";
import test from "node:test";
import { setImmediate as nextTurn } from "node:timers/promises";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import {
  createHistoryEnrichmentProviderRunner, createHistoryRelationCheckpointRunner, HistoryRelationDispatchYield,
} from "../plugins/docpin/app/extensions/history-relation-checkpoints.js";
import { createAgentOrchestrator, runStructuredChild } from "../plugins/docpin/app/extensions/pi-agent-orchestrator.js";
import { findPiPackageDir, loadPiSdk } from "../plugins/docpin/app/extensions/source-anchored/pi-sdk-loader.js";
import { registerPaperResearchCompanion } from "../plugins/docpin/app/extensions/paper-research-companion.js";

const source = "paper-current", peer = "paper-peer";
const anchor = "txt-0001-aaaaaaaa", peerAnchor = "txt-0002-bbbbbbbb";
const localHash = "a".repeat(64), peerHash = "b".repeat(64);
const ctx = {model: {id: "test", provider: "fixture", input: ["text"]}, modelRegistry: {}};
function context(claimId) {
  return {claimId, jobId: "job", phase: "frontier", peerIdentity: "peer", cursorIdentity: "",
    relationInputEpoch: 1, relationUniverseDigest: localHash, authorityDigest: peerHash};
}

function node(index, sourceId) {
  return {id: "kg-" + index.toString(16).padStart(16, "0"), label: "Node " + index,
    kind: "method", summary: "Bounded method " + index, aliases: [], support_count: 1,
    source_refs: [{source_id: sourceId, generation: "gen", evidence_ids: [sourceId === source ? anchor : peerAnchor]}]};
}
function input() {
  return {sourceId: source, sourceFingerprint: localHash, sourceFingerprints: new Map([[source, localHash], [peer, peerHash]]),
    artifactGeneration: "gen", peerSourceId: peer,
    graph: {revision: 1, nodes: [...Array.from({length: 12}, (_, i) => node(i + 1, source)), node(16, peer)], edges: []},
    fetchEvidence: async refs => Object.fromEntries(refs.map(ref => [ref.source_id,
      Object.fromEntries(ref.evidence_ids.map(id => [id, {kind: "text", text: "Observed passage."}]))])),
    fetchRecoveryCandidates: async ids => Object.fromEntries(ids.map(id => [id, [{id: "txt-0003-cccccccc"}]]))};
}
function submit(spec) {
  const props = spec.parameters.properties;
  switch (spec.role) {
    case "knowledge_reconciliation_scout": {
      const {left, right} = props.pairs.items.properties;
      return {pairs: left.enum.map(id => ({left: id, right: right.enum[0]}))};
    }
    case "knowledge_relation_certifier":
      return {decisions: props.decisions.items.properties.pair_index.enum.map(i => ({pair_index: i,
        disposition: "insufficient", direction: "none", relation: "none", status: "supported",
        left_evidence_ids: [anchor], right_evidence_ids: [peerAnchor]}))};
    case "knowledge_relation_reviewer":
      return {audits: props.audits.items.properties.pair_index.enum.map(i => ({pair_index: i,
        accepted: true, issue: "none"})), accepted: true, issues: []};
    case "knowledge_relation_evidence_scout": return {left_evidence_ids: [], right_evidence_ids: []};
    default: assert.fail(spec.role);
  }
}

test("actual multi-batch reconciliation yields before a new stream, then replays and includes the recovery scout", async () => {
  const completed = new Map(), requests = [], calls = [];
  let foreground = false, active = 0, maximum = 0;
  async function requestCheckpoint({operation, identity, result}) {
    const key = identity.checkpoint_id;
    requests.push([operation, key]);
    if (operation === "read") return {ok: true, hit: completed.has(key), checkpoint_id: key, result: completed.get(key)};
    if (operation === "dispatch") return {ok: true, hit: false, ...(foreground ? {yield: true} : {})};
    assert.equal(operation, "acknowledge");
    assert(!completed.has(key));
    completed.set(key, result);
    return {ok: true, checkpoint_id: key};
  }
  const run = async claimId => {
    const wrapper = createHistoryRelationCheckpointRunner({requestCheckpoint, directRunner: async spec => {
      await spec.beforeRequest(spec.signal);
      calls.push(spec.role);
      maximum = Math.max(maximum, ++active);
      await nextTurn();
      if (calls.length === 1) foreground = true;
      --active;
      return {duration_ms: 1, events: [], usage: {}, submission: submit(spec), terminal_diagnostic: {local_only: true}};
    }});
    const claim = wrapper.begin(context(claimId));
    try {
      return await createAgentOrchestrator({serialEnrichmentDispatch: true, structuredChildRunner: wrapper.runner})
        .reconcileKnowledgeRelations(ctx, null, input());
    } finally { wrapper.end(claim); }
  };
  await assert.rejects(run("1".repeat(32)), HistoryRelationDispatchYield);
  await nextTurn();
  assert.deepEqual(calls, ["knowledge_reconciliation_scout"]);
  assert.deepEqual(requests.map(([op]) => op), ["read", "dispatch", "acknowledge", "read", "dispatch"]);
  assert.equal(completed.size, 1);
  foreground = false;
  const result = await run("2".repeat(32));
  assert.equal(result.candidate_count, 12);
  assert.equal(calls.filter(role => role === "knowledge_reconciliation_scout").length, 1);
  assert.equal(calls.filter(role => role === "knowledge_relation_certifier").length, 2);
  assert.equal(calls.filter(role => role === "knowledge_relation_evidence_scout").length, 12);
  assert.equal(maximum, 1);
  assert.equal(active, 0);
  const count = calls.length;
  foreground = true;
  const {duration_ms: replayElapsed, ...replayed} = await run("3".repeat(32));
  const {duration_ms: originalElapsed, ...original} = result;
  assert(replayElapsed >= 0 && originalElapsed >= 0);
  assert.deepEqual(replayed, original);
  assert.equal(calls.length, count);
  for (const record of completed.values()) {
    const wire = JSON.parse(Buffer.from(record.result_bytes, "base64"));
    assert.deepEqual(Object.keys(wire).sort(), ["duration_ms", "events", "submission", "usage"]);
  }
});

test("native correction gets a fresh admission; a denied, ambiguous or aborted stream cannot be retried in-process", async () => {
  for (const cause of ["pending", "bad_reply", "duplicate", "aborted"]) {
    const ops = [], controller = new AbortController();
    let existingChecks = 0, streams = 0;
    const wrapper = createHistoryRelationCheckpointRunner({
      requestCheckpoint: async ({operation, stream}) => {
        ops.push(operation);
        assert.equal(stream, operation === "read" ? undefined : operation === "dispatch" ? 1 : 2);
        if (operation === "continue_dispatch") return cause === "pending"
          ? {ok: true, hit: false, yield: true} : cause === "duplicate" ? {ok: true, hit: false, invalid: true} : {ok: false};
        assert(["dispatch", "read"].includes(operation));
        return {ok: true, hit: false};
      },
      directRunner: async spec => {
        await spec.beforeRequest(spec.signal);
        streams++;
        if (cause === "aborted") controller.abort(new Error("hard_revocation"));
        for (let retry = 0; retry < 2; retry++)
          await assert.rejects(spec.beforeRequest(spec.signal));
        return {duration_ms: 1, events: [], usage: {}, submission: {}};
      },
    });
    const claim = wrapper.begin(context("4".repeat(32)));
    await assert.rejects(wrapper.runner({ctx, signal: controller.signal, beforeRequest: () => { existingChecks++; },
      role: "knowledge_relation_reviewer", submitName: "submit", systemPrompt: "test",
      prompt: "test", parameters: {}, generation: 1}), cause === "pending" ? HistoryRelationDispatchYield
      : cause === "aborted" ? /hard_revocation/ : /checkpoint_dispatch_failed/);
    wrapper.end(claim);
    assert.equal(streams, 1);
    assert.equal(existingChecks, 2);
    assert.deepEqual(ops, ["read", "dispatch", ...(cause === "aborted" ? [] : ["continue_dispatch"])]);
  }
});

test("the registered enrichment command defers scheduling yield and still reports a genuine processing failure", async t => {
  const results = [], commands = new Map();
  const claim = {job_id: "job", claim_id: "5".repeat(32), kind: "relation_reconcile", source_id: source,
    source_fingerprint: localHash, artifact_generation: "gen", evidence_ids: [], cards: [], graph_revision: 1,
    reconciliation_frontier_scan: true, relation_input_epoch: 1, relation_universe_digest: localHash,
    relation_peer_count: 1, relation_peer_source_ids: [peer]};
  t.mock.method(globalThis, "fetch", async (url, options) => {
    switch (new URL(url).pathname) {
      case "/api/research-context/claim": return Response.json({ok: true, claim: null});
      case "/api/history/enrichment-claim":
        assert.equal(JSON.parse(options.body).provider_protocol, 1);
        return Response.json({ok: true, claim});
      case "/api/history": return Response.json({ok: true, graph: input().graph,
        library: [{source_id: source, source_fingerprint: localHash}, {source_id: peer, source_fingerprint: peerHash}]});
      case "/api/history/enrichment-result":
        results.push(JSON.parse(options.body));
        return Response.json({ok: true});
      default: assert.fail(url);
    }
  });
  let error = new HistoryRelationDispatchYield();
  registerPaperResearchCompanion({on() {}, registerTool() {}, registerCommand(name, spec) { commands.set(name, spec); }},
    {orchestrator: {async reconcileKnowledgeRelations() { throw error; }}});
  await commands.get("docpin-enrichment").handler("", ctx);
  error = new Error("checkpoint_dispatch_failed");
  await commands.get("docpin-enrichment").handler("", ctx);
  assert.deepEqual(results.map(({status, error_code}) => [status, error_code]),
    [["deferred", undefined], ["failed", "checkpoint_dispatch_failed"]]);
});

test("opaque background work releases the exact stream on failure and abandons a revoked wait", async () => {
  for (const outcome of ["failed", "revoked", "duplicate"]) {
    const ops = [], ids = new Set();
    const controller = new AbortController();
    const runner = createHistoryEnrichmentProviderRunner({directRunner: async spec => {
      await spec.beforeRequest(spec.signal);
      throw new Error("actual_provider_failed");
    }, requestSlot: async (op, id, _signal, stream) => {
      ops.push(op); ids.add(id);
      assert.equal(stream, op === "dispatch" ? 1 : undefined);
      if (op === "dispatch") return {ok: true, continue: true, provider_granted: outcome === "failed", invalid: outcome === "duplicate"};
      assert.equal(op, "release");
      return {ok: true, provider_granted: true};
    }, onWaiting: waiting => { if (waiting) controller.abort(); }});
    await assert.rejects(runner({signal: controller.signal}), outcome === "failed" ? /actual_provider_failed/
      : outcome === "duplicate" ? /history_provider_dispatch_invalid/ : {name: "AbortError"});
    assert.deepEqual(ops, outcome === "failed" ? ["dispatch", "release"] : ["dispatch"]);
    assert.equal(ids.size, 1);
    assert.match([...ids][0], /^[a-f0-9]{64}$/);
  }
});

test("installed Pi SDK uses the admission hook before the initial and correction provider streams", {
  skip: process.env.DOCPIN_PI_PACKAGE_DIR ? false : "requires a local Pi SDK with the in-memory test provider",
}, async t => {
  const root = findPiPackageDir(), {pi} = await loadPiSdk();
  const {AuthStorage} = await import(pathToFileURL(join(root, "dist/core/auth-storage.js")));
  const {createFauxCore, fauxAssistantMessage, fauxToolCall} = await import(pathToFileURL(
    join(root, "node_modules/@earendil-works/pi-ai/dist/providers/faux.js")));
  const provider = "docpin-local-test", faux = createFauxCore({api: provider, provider});
  const modelRegistry = new pi.ModelRegistry(await pi.ModelRuntime.create({credentials: AuthStorage.inMemory(),
    modelsPath: null, refreshOnCreate: false, allowModelNetwork: false}));
  const submitName = "docpin_submit_knowledge_reconciliation_candidates", operations = [];
  let invalid = false, streams = 0, saved = null, waitForForeground = false;
  modelRegistry.registerProvider(provider, {api: provider, baseUrl: "https://example.invalid",
    apiKey: "local-fixture", models: [faux.getModel()],
    streamSimple: (...args) => {
      streams++;
      faux.appendResponses([invalid ? fauxAssistantMessage("No submission.") :
        fauxAssistantMessage(fauxToolCall(submitName, {pairs: []}), {stopReason: "toolUse"})]);
      return faux.streamSimple(...args);
    }});
  const wrapper = createHistoryRelationCheckpointRunner({directRunner: runStructuredChild,
    requestCheckpoint: async ({operation, identity, result, stream}) => {
      operations.push(operation);
      assert.equal(stream, operation === "dispatch" ? 1 : operation === "continue_dispatch" ? 2 : undefined);
      if (operation === "read") return {ok: true, hit: false};
      if (operation === "dispatch") return {ok: true, hit: false};
      if (operation === "continue_dispatch") {
        if (!waitForForeground) return {ok: true, hit: false, yield: true};
        if (invalid) {
          invalid = false;
          return {ok: true, hit: false, wait: true};
        }
        return {ok: true, hit: false};
      }
      assert.equal(operation, "acknowledge");
      saved = JSON.parse(Buffer.from(result.result_bytes, "base64"));
      return {ok: true, checkpoint_id: identity.checkpoint_id};
    }});
  const spec = {ctx: {modelRegistry, model: modelRegistry.find(provider, faux.getModel().id)},
    role: "knowledge_reconciliation_scout", generation: 1, submitName,
    parameters: {type: "object", properties: {pairs: {type: "array", items: {type: "string"}}}, required: ["pairs"]},
    validateSubmission: value => Array.isArray(value?.pairs), systemPrompt: "Submit the bounded result.", prompt: "Select pairs."};
  const claim = wrapper.begin(context("6".repeat(32)));
  try {
    await wrapper.runner({...spec, signal: AbortSignal.timeout(20_000)});
    assert.deepEqual(saved.submission, {pairs: []});
    assert.deepEqual(operations, ["read", "dispatch", "acknowledge"]);
    assert.equal(streams, 1);
    operations.length = 0;
    invalid = true;
    await assert.rejects(wrapper.runner({...spec, prompt: "Select fresh pairs.", signal: AbortSignal.timeout(20_000)}),
      HistoryRelationDispatchYield);
    assert.deepEqual(operations, ["read", "dispatch", "continue_dispatch"]);
    assert.equal(streams, 2);
    waitForForeground = true;
    invalid = true;
    operations.length = 0;
    await wrapper.runner({...spec, prompt: "Resolve the open pair.", signal: AbortSignal.timeout(20_000)});
    assert.deepEqual(operations, ["read", "dispatch", "continue_dispatch", "continue_dispatch", "acknowledge"]);
    assert.equal(streams, 4, "the same native child resumed its correction without repeating its first stream");
    for (const manual of [false, true]) {
      await t.test(manual ? "manual review pauses and resumes the child" : "legacy automatic review pauses and resumes the child", async sub => {
        const claim = {job_id: "opaque", claim_id: "7".repeat(32), kind: "relation_reconcile", source_id: source,
          source_fingerprint: localHash, artifact_generation: "gen", evidence_ids: [], cards: [], graph_revision: 1,
          ...(manual ? {request_id: "hr-" + "a".repeat(24), node_ids: [node(1, source).id, node(16, peer).id],
            discovery_context: "Review the relation between the two methods."} : {reconciliation_frontier_scan: true})};
        const calls = [], ids = new Set(), results = [];
        let waiting = false;
        const startStreams = streams;
        sub.mock.method(globalThis, "fetch", async (url, options) => {
          const payload = options?.body ? JSON.parse(options.body) : {};
          switch (new URL(url).pathname) {
            case "/api/research-context/claim": return Response.json({ok: true, claim: null});
            case "/api/history/enrichment-claim":
              assert.equal(payload.provider_protocol, 1);
              return Response.json({ok: true, claim});
            case "/api/history": return Response.json({ok: true, graph: input().graph,
              library: [{source_id: source, source_fingerprint: localHash}, {source_id: peer, source_fingerprint: peerHash}]});
            case "/api/history/enrichment-heartbeat": {
              const op = payload.provider;
              if (!op) return Response.json({ok: true, continue: true, next_pending: waiting});
              ids.add(payload.call_id); calls.push(op);
              assert.equal(payload.stream, op === "dispatch" ? 1 : op === "continue_dispatch" ? 2 : undefined);
              assert.equal(payload.claim_id, claim.claim_id);
              if (op === "dispatch") invalid = true;
              if (op === "continue_dispatch") {
                assert.equal(streams, startStreams + 1, "the correction crossed a pending foreground request");
                waiting = !waiting;
                invalid = false;
              }
              return Response.json({ok: true, continue: true, provider_granted: !waiting});
            }
            case "/api/history/enrichment-result":
              results.push(payload);
              return Response.json({ok: true, status: !manual && results.length === 1 ? "wait_for_foreground" : "complete"});
            default: assert.fail(url);
          }
        });
        const commands = new Map();
        registerPaperResearchCompanion({on() {}, registerTool() {}, registerCommand(n, s) {commands.set(n, s);}});
        await commands.get("docpin-enrichment").handler("", spec.ctx);
        assert.deepEqual(results.map(r => r.status), manual ? ["complete"] : ["complete", "complete"]);
        if (!manual) assert.deepEqual(results[1], results[0], "publication waited with the intact compiled patch and receipt");
        assert.deepEqual(calls, ["dispatch", "continue_dispatch", "continue_dispatch", "release"]);
        assert.equal(ids.size, 1);
        assert.equal(streams, startStreams + 2);
      });
    }
  } finally {
    wrapper.end(claim);
    modelRegistry.unregisterProvider(provider);
  }
});
