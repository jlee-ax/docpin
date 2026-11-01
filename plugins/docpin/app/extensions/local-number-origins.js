import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {isDeepStrictEqual} from "node:util";
import {containsUnsafeJson, unsafeString} from "./docpin-client.js";
import {externalSpanTable, externalWitnessesValid} from "./external-review-witness.js";
import {fixedExternalPlan, fixedExternalBindingsValid} from "./fixed-external-review.js";

const hash = value => createHash("sha256").update(typeof value === "string" ? value : JSON.stringify(value)).digest("hex");
const record = value => value !== null && typeof value === "object" && !Array.isArray(value);
const keys = (value, names) => record(value) && Object.keys(value).length === names.length
  && names.every(name => Object.hasOwn(value, name));
const object = properties => ({type: "object", additionalProperties: false, properties, required: Object.keys(properties)});
const protocol = "quality_number_origin_invalid", receiptError = "quality_number_origin_observation_invalid";
const uses = ["reported", "derived", "context", "unclear"];
const limits = {slots: 512, perStatement: 64, sourceChars: 2 * 1024 * 1024, sourceNumbers: 8192,
  sourceTexts: 2048, slotBytes: 64 * 1024, schemaBytes: 128 * 1024};
const numeral = /(?<![\d.])[+\-\u2212]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+\-\u2212]?\d+)?(?:[ \t]*\\?%)?(?!\d|\.\d)/g;

function scalarChoices(values) {
  const groups = new Map();
  for (const value of values) {
    const group = groups.get(value.length) || [];
    group.push(value); groups.set(value.length, group);
  }
  // Equal-length patterns keep the installed strict SDK's scalar choices exact.
  return {anyOf: [...groups].map(([length, group]) => ({type: "string", minLength: length, maxLength: length,
    pattern: "^(?:" + group.join("|") + ")$"}))};
}

function decimal(text) {
  const match = /^([+\-\u2212]?)(?:(\d+)(?:\.(\d*))?|\.(\d+))(?:[eE]([+\-\u2212]?\d+))?([ \t]*\\?%)?$/.exec(text);
  if (!match) return null;
  let digits = (match[2] || "") + (match[3] || match[4] || "");
  if (digits.length > 128 || (match[5] || "").length > 6) return null;
  let exponent = BigInt((match[5] || "0").replace("\u2212", "-")) - BigInt((match[3] || match[4] || "").length);
  if (exponent < -4096n || exponent > 4096n) return null;
  digits = digits.replace(/^0+/, "");
  if (!digits) return {digits: "0", exponent: "0", percent: Boolean(match[6])};
  const zeros = /0*$/.exec(digits)[0].length;
  exponent += BigInt(zeros);
  return {digits: (match[1] === "-" || match[1] === "\u2212" ? "-" : "") + digits.slice(0, digits.length - zeros),
    exponent: String(exponent), percent: Boolean(match[6])};
}

function equivalent(left, right) {
  if (!left || !right || left.digits !== right.digits) return false;
  // Display equality is deliberately weaker than unit/statistic agreement.
  if (left.exponent === right.exponent) return true;
  return left.percent !== right.percent && (left.digits === "0"
    || BigInt(left.exponent) - (left.percent ? 2n : 0n) === BigInt(right.exponent) - (right.percent ? 2n : 0n));
}

function lexical(text, maximum) {
  const result = [];
  for (const match of text.matchAll(numeral)) {
    if (result.length === maximum) return null;
    result.push({start: match.index, end: match.index + match[0].length, text: match[0], offset_unit: "utf16"});
  }
  return result;
}

function ambiguousJoinedSign(text, slot) {
  if (!/^-\d+$/.test(slot.text)) return false;
  // An attached hyphen may be an identifier or subtraction, not a unary sign.
  const prefix = /[\p{L}\p{M}\p{N}_]+$/u.exec(text.slice(0, slot.start))?.[0] || "";
  return /\p{L}/u.test(prefix);
}

const hostContext = input => ({sourceIdentity: input.sourceIdentity ?? null,
  observedEvidenceIds: input.observedEvidenceIds ?? null, observedVisualIds: input.observedVisualIds ?? null,
  citableIds: input.citableIds ?? []});
const inputValid = input => record(input?.base) && input.input_sha256 === hash(input.base)
  && input.answer_sha256 === hash(input.base.exact_body)
  && isDeepStrictEqual(input.statements, input.base.exact_statements);

export function numberOriginContract(input) {
  assert.ok(inputValid(input), protocol);
  const slotsByStatement = {};
  let unavailable = false, count = 0;
  for (const statement of input.statements) {
    assert.ok(input.base.exact_body.slice(statement.start, statement.end) === statement.text, protocol);
    const slots = lexical(statement.text, limits.perStatement);
    slotsByStatement[statement.id] = slots === null ? null
      : Object.fromEntries(slots.map((slot, index) => ["n" + index, slot]));
    count += slots?.length || 0;
    if (slots === null || count > limits.slots || slots.some(slot => !decimal(slot.text))) unavailable = true;
  }
  const schemas = () => Object.fromEntries(Object.entries(slotsByStatement)
    .filter(([, slots]) => slots && Object.keys(slots).length).map(([id, slots]) =>
      [id, object(Object.fromEntries(Object.keys(slots).map(slot => [slot, object({use: scalarChoices(uses)})])))]));
  if (Buffer.byteLength(JSON.stringify(slotsByStatement)) > limits.slotBytes
    || Buffer.byteLength(JSON.stringify(schemas())) > limits.schemaBytes) unavailable = true;
  if (unavailable) for (const [id, slots] of Object.entries(slotsByStatement))
    if (slots === null || Object.keys(slots).length) slotsByStatement[id] = null;
  const schemasByStatement = unavailable ? {} : schemas();
  const identity = {version: 2, status: unavailable ? "unavailable" : "bounded",
    input_sha256: input.input_sha256, answer_sha256: input.answer_sha256,
    context_sha256: hash(hostContext(input)), slots_sha256: hash(slotsByStatement)};
  const inspect = rawClaims => {
    assert.ok(inputValid(input) && input.input_sha256 === identity.input_sha256
      && input.answer_sha256 === identity.answer_sha256 && hash(hostContext(input)) === identity.context_sha256, protocol);
    const statements = {};
    for (const [id, row] of Object.entries(rawClaims || {})) {
      assert.ok(Object.hasOwn(slotsByStatement, id), protocol);
      const comparison = row?.source_comparison;
      if (!record(comparison)) continue; // Canonical validation has no native classification.
      const slots = slotsByStatement[id];
      if (slots === null || !Object.keys(slots).length) {
        assert.ok(!Object.hasOwn(comparison, "number_origins"), protocol);
        if (slots === null) statements[id] = {slots: {}};
        continue;
      }
      assert.ok(keys(comparison.number_origins, Object.keys(slots)), protocol);
      assert.ok(Object.values(comparison.number_origins).every(origin =>
        keys(origin, ["use"]) && uses.includes(origin.use)), protocol);
      statements[id] = {slots: structuredClone(comparison.number_origins)};
    }
    return {...identity, statements};
  };
  return {slotsByStatement: structuredClone(slotsByStatement),
    schemasByStatement: structuredClone(schemasByStatement), inspect};
}

function commonWebSpans(input, semantic, mathematical, statementId, evidenceId, source) {
  const value = source.record, certificate = input.base.accepted_external_authority?.find(row => row.source_id === evidenceId);
  if (!certificate || certificate.acceptable !== true || certificate.support_scope !== "direct"
    || value.source_id !== evidenceId || value.support_scope !== "direct"
    || !/^[a-f0-9]{64}$/.test(value.source_content_sha256 || "")
    || value.source_content_sha256 !== certificate.source_content_sha256
    || !isDeepStrictEqual(value.support_spans, certificate.support_spans)
    || !isDeepStrictEqual(value.support_bindings, certificate.support_bindings)
    || !isDeepStrictEqual(value.supported_obligation_ids, certificate.supported_obligation_ids)
    || !isDeepStrictEqual(input.base.external_span_table,
      externalSpanTable(input.base.exact_sources, input.base.accepted_external_authority))) return null;
  const semanticWitnesses = semantic.external_statement_support?.statements?.[statementId]?.external_witnesses;
  const mathWitnesses = mathematical.claims?.[statementId]?.external_witnesses;
  if (!externalWitnessesValid(semanticWitnesses, input) || !externalWitnessesValid(mathWitnesses, input)) return null;
  try {if (!fixedExternalBindingsValid(mathematical, input, fixedExternalPlan(semantic, input))) return null;}
  catch {return null;}
  const refs = [...new Set(mathWitnesses.filter(witness => ["direct_fact", "derivation_premise"].includes(witness.use)
    && semanticWitnesses.some(other => other.span_ref === witness.span_ref && other.use === witness.use))
    .map(witness => witness.span_ref))];
  const spans = refs.flatMap(ref => {
    const row = input.base.external_span_table[ref];
    if (row?.evidence_id !== evidenceId || row.support_scope !== "direct") return [];
    const span = value.support_spans?.[row.span_index];
    const binding = value.support_bindings?.find(binding => binding.span_index === row.span_index
      && binding.obligation_ids.includes(row.obligation_id));
    return typeof span === "string" && binding?.provenance?.excerpt_sha256 === value.source_content_sha256
      && binding.provenance.offset_unit === "utf16"
      && binding.provenance.end - binding.provenance.start === span.length ? [span] : [];
  });
  return spans.length ? spans : null;
}

function localContents(input, id, source) {
  const value = source.record, available = source.available_content || [], expected = input.sourceIdentity;
  // citableIds is built by qualityInputs from the host's observed allowlist.
  // Explicit host metadata, when supplied, can only further restrict that set.
  if (Array.isArray(input.observedEvidenceIds) && !input.observedEvidenceIds.includes(id)
    || expected && (value.source_id !== undefined && value.source_id !== expected.source_id
      || [value.generation, value.artifact_generation].some(generation => generation !== undefined && generation !== expected.generation))) return null;
  if (["truncated", "text_truncated", "rows_truncated", "content_truncated", "partial"].some(key => value[key] === true)) return null;
  const texts = [];
  if (available.includes("record.text") && value.text_available !== false && typeof value.text === "string") texts.push(value.text);
  if (available.includes("record.rows")) {
    if (value.text_available === false || value.kind !== "table" || !/^tbl-\d{4,8}-[a-f0-9]{8}$/.test(id)
      || !Array.isArray(value.rows) || !value.rows.every(row => Array.isArray(row) && row.every(cell => typeof cell === "string"))) return null;
    for (const row of value.rows) for (const cell of row) {
      if (texts.length === limits.sourceTexts) return null;
      texts.push(cell);
    }
  }
  if (available.includes("visual_certificate.observations")) {
    const visual = source.visual_certificate;
    if (!expected || !Array.isArray(input.observedVisualIds) || !input.observedVisualIds.includes(id)
      || visual?.source_id !== expected.source_id || visual.generation !== expected.generation || visual.evidence_id !== id
      || visual.status !== "resolved" || !visual.supported_obligation_ids?.length
      || visual.unresolved_obligation_ids?.length || visual.missing_evidence?.length || visual.source_audit_rejections?.length
      || !Array.isArray(visual.observations) || !visual.observations.every(row => typeof row.text === "string"
        && row.obligation_ids?.length && row.obligation_ids.every(id => visual.supported_obligation_ids.includes(id)))) return null;
    texts.push(...visual.observations.map(row => row.text));
  }
  return texts.length ? texts : null;
}

function supportedNotation(text) {
  if (containsUnsafeJson(text) || unsafeString(text)) return false;
  // These forms can encode another value than their separate decimal tokens.
  if (/\d[,_]\d|\b0[xob][a-f\d]|\d\s*\/\s*\d|\\(?:[dt]?frac|times|cdot)\b|\d\s*\^|[×÷⁰¹²³⁴⁵⁶⁷⁸⁹]/iu.test(text)
    || [...text].some(char => /\p{Number}/u.test(char) && !/[0-9]/.test(char))) return false;
  return true;
}

function scannedValues(input, semantic, mathematical, statementId, claim) {
  if (!Array.isArray(claim?.evidence_ids) || !claim.evidence_ids.length) return null;
  const texts = [];
  for (const id of claim.evidence_ids) {
    const source = input.base.exact_sources[id];
    if (!input.citableIds?.includes(id) || !record(source?.record) || containsUnsafeJson(source.record)) return null;
    const next = id.startsWith("web-")
      ? source.available_content?.includes("record.support_spans")
        ? commonWebSpans(input, semantic, mathematical, statementId, id, source) : null
      : localContents(input, id, source);
    if (!next || texts.length + next.length > limits.sourceTexts) return null;
    texts.push(...next);
  }
  const values = [];
  let chars = 0;
  for (const text of texts) {
    chars += text.length;
    if (chars > limits.sourceChars || !supportedNotation(text)) return null;
    // A token scan cannot prove that natural language contains no equivalent value.
    const value = decimal(text.trim());
    if (!value || values.length === limits.sourceNumbers) return null;
    values.push(value);
  }
  return values;
}

function nonSubstantive(semanticClaim, mathClaim, observation) {
  return ["supported", "conditional"].includes(semanticClaim?.verdict)
    && semanticClaim.support_type === "non_substantive"
    && ["evidence_ids", "obligation_ids", "derivation_ids", "supplementary_bindings", "rejected_statement_ids"]
      .every(key => semanticClaim[key] === undefined || Array.isArray(semanticClaim[key]) && !semanticClaim[key].length)
    && mathClaim?.faithful === true && Array.isArray(mathClaim.evidence_ids) && !mathClaim.evidence_ids.length
    && !observation?.cases?.some(row => row.within_domain && !row.claim_holds)
    && !Object.values(observation?.numeric_checks || {}).some(row => row.use !== "quoted_or_rejected");
}

export function numberOriginIssues({input, semantic, mathematical, observations}) {
  const contract = numberOriginContract(input), annotation = observations?.number_origins;
  if (annotation === undefined || annotation === null) return [];
  assert.ok(keys(annotation, ["version", "status", "input_sha256", "answer_sha256",
    "context_sha256", "slots_sha256", "statements"]) && annotation.version === 2 && record(annotation.statements), receiptError);
  const numericIds = Object.entries(contract.slotsByStatement).filter(([, slots]) =>
    slots === null || Object.keys(slots).length).map(([id]) => id);
  const raw = Object.fromEntries(Object.entries(annotation.statements).map(([id, row]) => {
    assert.ok(keys(row, ["slots"]) && numericIds.includes(id), receiptError);
    return [id, {source_comparison: contract.schemasByStatement[id] ? {number_origins: row.slots} : {}}];
  }));
  let recomputed;
  try {recomputed = contract.inspect(raw);} catch {throw new Error(receiptError);}
  assert.ok(isDeepStrictEqual(annotation, recomputed), receiptError);
  const issues = [];
  for (const id of numericIds) {
    const slots = contract.slotsByStatement[id], row = annotation.statements[id];
    if (!slots || !row || !Object.values(row.slots).every(origin => origin.use !== "unclear")) continue;
    const statement = input.statements.find(statement => statement.id === id);
    const claim = semantic.claims?.find(claim => claim.segment_id === statement.segment_id);
    if (nonSubstantive(claim, mathematical.claims?.[id], observations?.claims?.[id])) continue;
    const reported = Object.entries(row.slots).filter(([, origin]) => origin.use === "reported");
    if (!reported.length || !supportedNotation(statement.text)) continue;
    const values = scannedValues(input, semantic, mathematical, id, claim);
    if (values && reported.some(([slot]) => !ambiguousJoinedSign(statement.text, slots[slot])
      && !values.some(value => equivalent(decimal(slots[slot].text), value))))
      issues.push({statement_id: id, conflict: "number_origin_reported_value_absent",
        origin_evidence_ids: [...claim.evidence_ids]});
  }
  return issues;
}
