import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import test from "node:test";
import {fallbackExclusions, requestIdentityBinding, segments, unreviewedDraftVeto}
  from "../plugins/docpin/app/scripts/pi_evidence_answer.mjs";
import {retentionClosure} from "../plugins/docpin/app/extensions/review-retention.js";
import "./test_review_observations.mjs";

function body(text) {
  return {text, sha256: createHash("sha256").update(text).digest("hex")};
}

function fixture(later = "The offset is zero.") {
  const job = {
    request_id: "qa", claim_id: "local", source_id: "paper", generation: "g1",
    input_receipt: "input", code_sha256: "revision", model: "offline", package: "test",
    bounded_answer_contract: 1, grounded_authoring_contract: 1, source_review_contract: 2,
    bodies: [
      body("Definition.\n\nThe offset is zero. More text.\n\nAdjusted total.\n\nConclusion.\n\nIndependent measurement."),
      body(later),
    ],
    audits: [], quality_components: [],
  };
  job.quality_components.push({
    role: "semantic_reviewer", request_binding: requestIdentityBinding(job),
    answer_sha256: job.bodies[1].sha256,
    value: {claims: [{segment_id: 0, verdict: "contradicted"}]},
  });
  return job;
}

function kept(job, semantic, math) {
  const ids = segments(job.bodies[0].text).map(p => p.id);
  const excluded = fallbackExclusions(job, 0);
  assert.ok(excluded);
  return retentionClosure(ids.filter(id => !excluded.has(id)), semantic, math, ids);
}

test("a later rejection subtracts a whole paragraph and its transitive dependents", () => {
  const job = fixture();
  const before = structuredClone(job);
  const semantic = {0: [], 1: [], 2: [1], 3: [], 4: []};
  const math = {0: [], 1: [], 2: [], 3: [2], 4: []};
  assert.deepEqual([...fallbackExclusions(job, 0)], [1]);
  assert.deepEqual(kept(job, semantic, math), [0, 4]);
  assert.deepEqual(kept(job, math, semantic), [0, 4]);
  assert.deepEqual(kept(job, {...semantic, 4: null}, math), [0]);
  assert.deepEqual(kept(job, {...semantic, 0: [1], 4: [3]}, math), []);
  assert.deepEqual(job, before);
});

test("statement indexes belong to the later draft; all copies of the rejected sentence are excluded", () => {
  const job = fixture("A new lead. The offset is zero.");
  job.bodies[0] = body(job.bodies[0].text + "\n\nThe offset is zero.");
  const review = job.quality_components[0];
  review.value.claims[0].rejected_statement_ids = ["0:1"];
  assert.deepEqual([...fallbackExclusions(job, 0)], [1, 5]);
  review.role = "math_fidelity_reviewer";
  review.value = {claims: {"0:1": {faithful: false}}};
  assert.deepEqual([...fallbackExclusions(job, 0)], [1, 5]);
  review.value.claims["0:1"].faithful = true;
  assert.equal(fallbackExclusions(job, 0).size, 0);
});

test("no separation from an unscoped veto, an unknown statement or a rewritten passage", () => {
  for (const value of [
    {quality: "unusable"}, {evidence_supported: false},
    {claims: [{segment_id: 0, verdict: "unverified", rejected_statement_ids: ["0:99"]}]},
    {claims: [{segment_id: 7, verdict: "contradicted"}]},
  ]) {
    const job = fixture();
    job.quality_components.push({...job.quality_components[0], value});
    assert.equal(fallbackExclusions(job, 0), null);
  }
  assert.equal(fallbackExclusions(fixture("The correction vanishes."), 0), null);
});

test("a stale source generation, a changed draft or a missing binding cannot authorize retention", () => {
  const job = fixture();
  const later = job.quality_components[0];
  later.request_binding.generation = "g2";
  assert.throws(() => fallbackExclusions(job, 0), /source_result_binding_invalid/);
  delete later.request_binding;
  assert.equal(fallbackExclusions(job, 0), null);
  job.bodies[1].text += " Changed.";
  assert.throws(() => fallbackExclusions(job, 0), /stored_body_binding_mismatch/);
  job.source_integrity_lost = true;
  assert.throws(() => fallbackExclusions(job, 0), /source_result_binding_invalid/);
});

test("match whole statements, not suffixes of a measurement or a different qualification", () => {
  const job = fixture("5 mg.");
  job.bodies[0] = body("15 mg.\n\n5 mg.\n\nAt most 5 mg.\n\n5 mg. Next.");
  assert.deepEqual([...fallbackExclusions(job, 0)], [1, 3]);
  job.bodies[0] = body("15 mg.\n\nAt most 5 mg.");
  assert.equal(fallbackExclusions(job, 0), null);
});

test("one veto may span consecutive complete statements but not separate paragraphs", () => {
  const job = fixture("First. Second.");
  job.bodies[0] = body("First.\n\nSecond.\n\nIntro. First. Second. End.");
  assert.deepEqual([...fallbackExclusions(job, 0)], [2]);
});

test("a later invalid derivation survives an identical rewrite before audit merge", () => {
  const job = fixture();
  job.bodies[1] = body(job.bodies[0].text);
  Object.assign(job.quality_components[0], {role: "math_fidelity_reviewer", generation: 2,
    answer_sha256: job.bodies[1].sha256,
    value: {claims: {"1:0": {faithful: true}}, derivations: {proof: {valid_as_written: false, segment_ids: [1]}}}});
  assert.deepEqual(fallbackExclusions(job, 0), new Set([1]));
  assert.equal(unreviewedDraftVeto(job, job.bodies[1].text), true);
});

test("a new draft cannot copy just a dependent conclusion; independent text can recur", () => {
  const job = fixture();
  const semantic = job.quality_components[0];
  semantic.answer_sha256 = job.bodies[0].sha256;
  semantic.value = {claims: [{segment_id: 1, verdict: "contradicted", rejected_statement_ids: ["1:0"]}],
    retention_context: {2: [1]}};
  job.quality_components.push({...semantic, role: "math_fidelity_reviewer",
    value: {claims: {}, retention_context: {3: [2]}}});
  for (const [text, blocked] of [
    ["Adjusted total.", true], ["Conclusion.", true], ["More text.", false], ["Independent measurement.", false],
  ]) {
    job.bodies[1] = body(text);
    assert.equal(unreviewedDraftVeto(job, text), blocked, text);
  }
});
