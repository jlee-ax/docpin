import assert from "node:assert/strict";
import test from "node:test";
import {answerHash} from "../plugins/docpin/app/extensions/answer-delivery.js";
import {mergeQualityReviews, qualityInputs, reviewNaturalAnswer, validateMathematicalQuality}
  from "../plugins/docpin/app/extensions/answer-quality.js";
import {literalSourceBindings, reviewMathObservations} from "../plugins/docpin/app/extensions/answer-review-wire.js";
import {fallbackExclusions, mathematicalReviewSource, requestIdentityBinding, retainedPublicAnswer, terminalSupportedDelivery}
  from "../plugins/docpin/app/scripts/pi_evidence_answer.mjs";

const id = "txt-0001-aaaaaaaa";
const rejectedText = "The offset is zero.";
const original = "The unit is m.\n\nThe offset is zero.\n\nThe adjusted sum is two.";
const digest = value => answerHash(JSON.stringify(value));
const binding = job => ({...requestIdentityBinding(job), source_literal_contract: 1});
const body = (text, phase) => ({text, phase, origin: "author", sha256: answerHash(text), source_uses: []});

function fixture() {
  const source = {source_id: "paper", generation: "g1"};
  const read = {...source, tool: "docpin_evidence", tool_call_id: "offline-read"};
  return {
    ...source, request_id: "qa", claim_id: "local", model: "offline", package: "test",
    input_receipt: answerHash("input"), code_sha256: answerHash("revision"),
    bounded_answer_contract: 1, grounded_authoring_contract: 1, source_review_contract: 2,
    source_literal_contract: 1, answer_presentation_version: 2, review_attempt_count: 2,
    question: "What is the offset?", planning_unavailable: true,
    ledger: {[id]: {...source, id, kind: "text", text: "Offset 1; unit m.", provenance: [{origin: "docling_native"}]}},
    native_tools: [{...read, event: "tool_execution_start"},
      {...read, event: "tool_execution_end", status: "complete", result_ids: [id]}],
    bodies: [body(original, "initial"), body(rejectedText, "fresh_recovery")],
    audits: [], quality_components: [],
  };
}

function events(role, tool, generation = 2) {
  return [
    {role, tool, generation, sequence: 1, event: "tool_execution_start"},
    {role, tool, generation, sequence: 2, event: "tool_execution_end", status: "complete"},
  ];
}

async function semanticCheckpoint(job, generation, rejectedIds) {
  const negative = rejectedIds.length > 0;
  const args = {
    coverage: {[id]: {source_material: job.ledger[id].text, issue: negative ? "Offset misreported." : "",
      assignment: negative ? "missing||0" : "covered|0|0"}},
    obligations: {"uncompiled-current-request": {evidence_ids: [id], issue: negative ? "Incorrect offset." : "",
      availability: "available", explanation: negative ? "absent" : "complete", segment_ids: negative ? [] : [0]}},
    claims: [{segment_id: 0, verdict: negative ? "contradicted" : "supported", evidence_ids: [id],
      reason: negative ? "Offset is one." : "Source aligned.", support_type: "content", rejected_statement_ids: rejectedIds}],
    quality: negative ? "useful_limited" : "useful_complete", revision_required: negative, request_fulfilled: !negative,
    requested_evidence_available: true, evidence_supported: !negative, scope_proportionate: true,
    explanation_complete: !negative, remaining: negative ? ["Fix offset."] : [],
    language_observations: {0: {requested_prose_languages: ["en"], actual_prose_languages: ["en"],
      mismatched_statement_ids: []}},
    retention_context: [{segment_id: 0, needed_segment_ids: []}],
  };
  // Stop at the real semantic checkpoint, before managed math loads the Pi SDK.
  const stop = new Error("semantic checkpoint captured");
  await assert.rejects(reviewNaturalAnswer({
    ...mathematicalReviewSource(job, job.bodies.at(-1).text), generation, requiredGeneration: generation,
    requestBinding: binding(job), preferLiteralClosedReview: true,
    runner: async spec => {
      assert.equal(spec.role, "semantic_reviewer");
      const submission_sha256 = digest(args);
      spec.onSubmissionArguments(args);
      const submission = spec.samplingWire.decode(structuredClone(args));
      assert.equal(spec.validateSubmission(submission, {submission_sha256}), true);
      return {submission, submission_sha256, events: events(spec.role, spec.submitName, generation), duration_ms: 1};
    },
    onComponent: row => {
      job.quality_components.push(row);
      if (row.role === "semantic_reviewer" && !row.rejected) throw stop;
    },
  }), error => error === stop);
  const record = job.quality_components.at(-1);
  assert.equal(record.admitted_submission_sha256, digest(args));
  assert.deepEqual(record.request_binding, binding(job));
  return record;
}

async function observedSemanticRejection() {
  const job = fixture();
  await semanticCheckpoint(job, 2, ["0:0"]);
  const rows = job.quality_components.filter(row => row.role === "semantic_reviewer"
    && row.value.claims?.[0]?.verdict === "contradicted");
  const raw = rows.find(row => row.rejected), canonical = rows.find(row => !row.rejected);
  assert.ok(raw && canonical);
  assert.equal(raw.submission_sha256, canonical.admitted_submission_sha256);
  assert.equal(raw.input_sha256, canonical.input_sha256);
  assert.deepEqual(canonical.request_binding, binding(job));
  return {job, raw, canonical};
}

test("one observed and admitted semantic veto excludes exactly the matching older paragraph", async () => {
  const {job} = await observedSemanticRejection();
  const saved = JSON.stringify(job);
  assert.deepEqual(fallbackExclusions(job, 0), new Set([1]));
  assert.deepEqual(fallbackExclusions(JSON.parse(saved), 0), new Set([1]));
  assert.equal(JSON.stringify(job), saved);
});

test("a raw contradiction without an admitted counterpart cannot narrow the veto", async () => {
  const {job, canonical} = await observedSemanticRejection();
  job.quality_components = job.quality_components.filter(row => row !== canonical);
  assert.equal(fallbackExclusions(job, 0), null);
});

test("a different submission, input, review context or generation cannot settle a raw contradiction", async () => {
  const {job, raw} = await observedSemanticRejection();
  for (const key of ["submission_sha256", "input_sha256", "review_context_sha256", "generation"]) {
    const changed = structuredClone(job);
    changed.quality_components[job.quality_components.indexOf(raw)][key] = key === "generation" ? 1 : answerHash("other");
    assert.equal(fallbackExclusions(changed, 0), null, key);
  }
});

test("a matching digest alone cannot turn a raw contradiction into an admitted approval", async () => {
  const {job, canonical} = await observedSemanticRejection();
  canonical.value.evidence_supported = true;
  Object.assign(canonical.value.claims[0], {verdict: "supported", rejected_statement_ids: []});
  assert.equal(fallbackExclusions(job, 0), null);
});

test("falling back to an unreviewed draft cannot restore a later contradiction", async () => {
  const clean = fixture();
  clean.bodies.pop();
  assert.equal(retainedPublicAnswer(clean).message, original);
  const {job} = await observedSemanticRejection();
  const result = retainedPublicAnswer(JSON.parse(JSON.stringify(job)));
  assert.ok(!result || !result.message.includes(rejectedText));
});

// A real semantic submission and a synthetic math submission disagree on the second statement.
async function mergedRejection(job, semanticRejects = []) {
  const index = job.bodies.length - 1, generation = index + 1, draft = job.bodies[index];
  job.frozen_sha256 = digest({ledger: job.ledger, visuals: []});
  const semantic = await semanticCheckpoint(job, generation, semanticRejects);
  const input = qualityInputs({...mathematicalReviewSource(job, draft.text), languageReview: true});
  const statement_ids = input.statements.map(row => row.id);
  assert.deepEqual(statement_ids, ["0:0", "0:1"]);
  assert.equal(semantic.answer_sha256, draft.sha256);
  assert.equal(semantic.input_sha256, input.input_sha256);
  const negative = {faithful: false, negative_basis: "contradicted"};
  const value = {
    claims: {"0:0": {faithful: true, negative_basis: "none", evidence_ids: [id], issue: ""},
      "0:1": {...negative, evidence_ids: [id], issue: "Incorrect result."}},
    derivations: {"uncompiled-current-request": {complete: false, premises_available: true,
      segment_ids: [0], issue: "Incorrect result."}},
    retention_context: {0: []},
  };
  const raw = structuredClone(value), choices = literalSourceBindings(input);
  for (const statement of input.statements) {
    const status = value.claims[statement.id].faithful ? "supported" : "contradicted";
    const selector = choices.indexOf(status + "|record.text|" + id);
    assert.notEqual(selector, -1);
    raw.claims[statement.id].source_comparison = {
      statement_id: statement.id, literal_assertion: statement.text, comparison: "Check the offset.",
      source_meaning: Object.fromEntries(["referent", "relation", "quantities", "conditions"]
        .map(facet => [facet, {binding: selector, answer: statement.text.trim()}])),
      applicability_check: {source_domain: "all", answer_conditions: "all", cases: []},
    };
  }
  raw.derivations["uncompiled-current-request"].derivation_check = [
    {required_step: "Check the result.", status: "asserted_only", statement_ids: ["0:1"]}];
  const submission_sha256 = digest(raw), observations = reviewMathObservations(raw, input);
  assert.equal(observations.claims["0:1"].faithful, false);
  assert.equal(validateMathematicalQuality(value, input), true);
  const common = {generation, answer_sha256: draft.sha256, input_sha256: input.input_sha256,
    review_context_sha256: semantic.review_context_sha256};
  const role = "math_fidelity_reviewer";
  const math = {...common, role, value, statement_ids, request_binding: binding(job), retention_metadata_contract: 2,
    literal_source_submission: raw, admitted_submission_sha256: submission_sha256,
    review_observations: {schema_version: 1, submission_sha256, observations_sha256: digest(observations), ...observations},
    events: events(role, "docpin_submit_math_fidelity", generation), duration_ms: 1};
  job.quality_components.push({...common, role, rejected: true, submission_sha256,
    value: {claims: {"0:1": negative}}, events: [], duration_ms: 0}, math);
  const merged = mergeQualityReviews(semantic.value, math.value, input, job.quality_components);
  assert.equal(merged.claims[0].verdict, "contradicted");
  const component_sessions = [semantic, math].map(({role, generation, events, duration_ms}) =>
    ({role, generation, events, duration_ms}));
  job.audits.push({...common, presentation_body_index: index, ledger_sha256: job.frozen_sha256,
    request_binding: binding(job), value: merged, component_sessions, events: semantic.events, duration_ms: 2});
  return JSON.parse(JSON.stringify(job));
}

const wrongSum = "The calculation is 2 + 1 = 2.";
const correctSum = "The calculation is 2 + 1 = 3.";
async function nextDraft(text) {
  const job = fixture();
  job.bodies = [body(rejectedText + " " + wrongSum, "initial")];
  const reviewed = await mergedRejection(job, ["0:0"]);
  reviewed.bodies.push(body("The unit is m.\n\n" + text, "fresh_recovery"));
  return reviewed;
}

for (const [name, text] of [
  ["the rejected sentence and calculation", rejectedText + " " + wrongSum],
  ["only the semantic contradiction", rejectedText + " " + correctSum],
  ["only the arithmetic contradiction", "The offset is one. " + wrongSum],
]) test("an unreviewed rewrite cannot restore " + name, async () => {
  const result = retainedPublicAnswer(await nextDraft(text));
  for (const rejected of [rejectedText, wrongSum]) assert.ok(!result || !result.message.includes(rejected));
});

test("a corrected rewrite remains an intact uncited, unreviewed draft", async () => {
  const job = await nextDraft("The offset is one. " + correctSum);
  const result = retainedPublicAnswer(job);
  assert.equal(result.message, job.bodies[1].text);
  assert.equal(job.quality, "answer_unreviewed");
  assert.equal(result.evidence_trace.semantic_review.performed, false);
  assert.deepEqual(result.evidence_trace.citation_ids, []);
});

async function withIntroduction(semanticRejects = []) {
  const job = fixture();
  job.bodies[1] = body("New introduction. " + rejectedText, "fresh_recovery");
  return mergedRejection(job, semanticRejects);
}

test("a merged math veto excludes only the exact earlier paragraph despite the new introduction", async () => {
  const job = await withIntroduction();
  assert.equal(job.audits[0].value.claims[0].rejected_statement_ids, undefined);
  assert.deepEqual(fallbackExclusions({...job, audits: []}, 0), new Set([1]));
  // The latest paragraph itself is rejected. Its pair must still survive the real re-merge.
  assert.equal(terminalSupportedDelivery(job, job.ledger), null);
  const altered = structuredClone(job);
  altered.audits[0].value.claims[0].reason = "Different review.";
  assert.throws(() => terminalSupportedDelivery(altered, altered.ledger), /terminal_projection_audit_binding_invalid/);
  assert.equal(fallbackExclusions(altered, 0), null);
  assert.deepEqual(fallbackExclusions(job, 0), new Set([1]));
});

test("a missing or substituted math component cannot narrow the merged paragraph veto", async () => {
  const job = await withIntroduction();
  const isMath = row => row.role === "math_fidelity_reviewer";
  assert.equal(fallbackExclusions({...job, quality_components: job.quality_components.filter(row => !isMath(row))}, 0), null);
  const unbound = structuredClone(job);
  delete unbound.quality_components.find(row => isMath(row) && !row.rejected).request_binding;
  assert.equal(fallbackExclusions(unbound, 0), null);
  const wrongSession = structuredClone(job);
  wrongSession.audits[0].component_sessions.find(isMath).generation = 1;
  assert.equal(fallbackExclusions(wrongSession, 0), null);
  for (const row of job.quality_components.filter(isMath)) row.review_context_sha256 = answerHash("different session");
  assert.equal(fallbackExclusions(job, 0), null);
});

test("math precision cannot override an independent rejection of both statements", async () => {
  const job = await withIntroduction(["0:0", "0:1"]);
  assert.equal(fallbackExclusions(job, 0), null);
});

test("no paraphrase of the rejected statement can supply a match", async () => {
  const job = await withIntroduction();
  job.bodies[0] = body(original.replace(rejectedText, "The offset equals zero."), "initial");
  assert.equal(fallbackExclusions(job, 0), null);
});

// Exercise the math wire's observation and canonical validator, not a simulated SDK install.
function derivationReview(segmentIds) {
  const job = fixture();
  const unit = {derivations: [{id: "d1", depends_on: ["a"]}]};
  job.plan = {units: [unit]};
  job.planning_unavailable = false;
  const input = {
    statements: [{id: "0:0", segment_id: 0, text: rejectedText}], segmentIds: [0], derivationIds: ["d1"],
    obligationIds: ["a", "b"], citableIds: [id],
    base: {managed_source_review: {version: 2, literal_sources: 1}, grounded_authoring_contract: 1,
      external_span_table: [{obligation_id: "b", evidence_id: "web-000000000000"}], immutable_request_scope: [unit]},
  };
  const value = {
    claims: {"0:0": {faithful: true, negative_basis: "none", evidence_ids: [id], external_witnesses: [], issue: ""}},
    derivations: {d1: {valid_as_written: false, complete: false, premises_available: true,
      segment_ids: segmentIds, issue: "The conclusion does not follow."}},
    external_requirements: {b: {external_witnesses: [], available: false, issue: "No support."}},
  };
  const args = structuredClone(value);
  args.derivations.d1.derivation_check = [{required_step: "Justify the offset.", status: "asserted_only",
    statement_ids: ["0:0"]}];
  const observations = reviewMathObservations(args, input);
  assert.equal(observations.derivation_validity.d1, false);
  assert.deepEqual(observations.derivations.d1, args.derivations.d1.derivation_check);
  assert.equal(validateMathematicalQuality(value, input), true);
  const common = {role: "math_fidelity_reviewer", generation: 2, answer_sha256: job.bodies[1].sha256,
    input_sha256: digest(input), review_context_sha256: answerHash("context")};
  const submission_sha256 = digest(args);
  job.quality_components.push(
    {...common, rejected: true, submission_sha256, events: [], duration_ms: 0,
      value: {derivations: {d1: {valid_as_written: observations.derivation_validity.d1}}}},
    {...common, request_binding: binding(job), admitted_submission_sha256: submission_sha256,
      literal_source_submission: args, statement_ids: ["0:0"], value,
      review_observations: {schema_version: 1, submission_sha256, observations_sha256: digest(observations), ...observations},
      events: events(common.role, "docpin_submit_math_fidelity"), duration_ms: 1},
  );
  return job;
}

test("an invalid derivation vetoes its conclusion before audit merge even with faithful statements", () => {
  const job = derivationReview([0]);
  assert.deepEqual(fallbackExclusions(job, 0), new Set([1]));
  assert.equal(retainedPublicAnswer(job), null);
});

test("a provisional math claim needs the same bound finding, not merely a matching receipt", () => {
  const job = derivationReview([0]);
  const [raw, canonical] = job.quality_components;
  const bad = {faithful: false, negative_basis: "contradicted"};
  raw.value = {claims: {"0:0": bad}};
  canonical.value = structuredClone(raw.value);
  delete canonical.literal_source_submission;
  delete canonical.review_observations;
  raw.submission_sha256 = canonical.admitted_submission_sha256 = digest(raw.value);
  assert.deepEqual(fallbackExclusions(job, 0), new Set([1]));
  canonical.value.claims["0:0"].negative_basis = "unverified";
  assert.equal(fallbackExclusions(job, 0), null);
  canonical.value = structuredClone(raw.value);
  canonical.math_partition = {accepted: [{native_submission_sha256: raw.submission_sha256}]};
  assert.equal(fallbackExclusions(job, 0), null);
});

test("an invalid derivation without an identified conclusion cannot permit fallback", () => {
  assert.equal(fallbackExclusions(derivationReview([]), 0), null);
});

test("a pending invalid derivation cannot permit fallback before admission", () => {
  const job = derivationReview([0]);
  job.quality_components.pop();
  assert.equal(fallbackExclusions(job, 0), null);
});

test("an invalid derivation from another submission cannot borrow the admitted scope", () => {
  const job = derivationReview([0]);
  job.quality_components[0].submission_sha256 = answerHash("other derivation");
  assert.equal(fallbackExclusions(job, 0), null);
});
