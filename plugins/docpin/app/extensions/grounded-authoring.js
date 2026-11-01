import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {stripVTControlCharacters} from "node:util";
import {statementTargets} from "./answer-statements.js";

const digest = value => createHash("sha256").update(value).digest("hex");
const uses = ["direct_fact", "derivation_premise"];
const object = properties => ({type: "object", properties, required: Object.keys(properties), additionalProperties: false});
export const GROUNDED_SOURCE_USE_BYTES = 128 * 1024;
export const GROUNDED_AUTHORING_INSTRUCTION = "Submit the complete explanation through docpin_submit_grounded_answer. Each block contains substantive prose and sources selected from grounded_source_catalog. Select direct_fact only when that exact passage states the fact; select derivation_premise when you use it as a premise for your own explained deduction. Source selection is a proposal for independent review, not authority. Keep definitions, conditions and intermediate reasoning in the prose. In a derived calculation, substitute the stated definitions into each operand before simplifying a difference, ratio or comparison: a function argument is not its function value. Show that defining substitution when it is necessary to check the requested derivation, and preserve its signs and assumptions through later steps. A plausible final theorem does not justify a different intermediate calculation. Use [] for headings or genuinely uncited framing. Do not place citation markers in text. Do not return a second prose answer after submission.";

export function groundedSourceCatalog(context) {
  const rows = [];
  const add = (evidence_id, field, quote, span_index) => {
    if (typeof quote !== "string" || !quote.trim()) return;
    rows.push({source_ref: rows.length, evidence_id, field,
      ...(span_index === undefined ? {} : {span_index}), quote});
  };
  for (const [id, source] of Object.entries(context.exact_sources || {})) {
    for (const field of source.available_content || []) {
      if (field === "record.support_spans")
        (source.record.support_spans || []).forEach((text, index) => add(id, field, text, index));
      else if (field === "record.text") add(id, field, source.record.text);
      else if (field === "record.rows") add(id, field, JSON.stringify(source.record.rows));
      else if (field === "visual_certificate.observations") {
        const observations = source.visual_certificate?.observations;
        add(id, field, typeof observations === "string" ? observations : Array.isArray(observations)
          ? observations.map(row => row.text).filter(text => typeof text === "string").join("\n\n") : "");
      }
    }
  }
  return rows;
}

export function groundedCatalogIndex(catalog) {
  return catalog.map(({quote, ...row}) => row);
}

const sourceSelection = object({source_ref: {type: "integer", minimum: 0}, use: {type: "string", enum: uses}});
export const groundedSourcesSchema = {type: "array", maxItems: 12, items: sourceSelection};
export const groundedAnswerSchema = object({blocks: {type: "array", minItems: 1, maxItems: 96,
  items: object({text: {type: "string", minLength: 1, maxLength: 16000}, sources: groundedSourcesSchema})}});
export const groundedRepairSourcesSchema = {type: "array", maxItems: 96,
  items: object({text: {type: "string", minLength: 1, maxLength: 16000}, sources: groundedSourcesSchema})};

function resolveSelections(selections, catalog) {
  if (!Array.isArray(selections)) return [];
  const result = [], seen = new Set();
  for (const proposal of selections.slice(0, 12)) {
    const row = Number.isSafeInteger(proposal?.source_ref) ? catalog[proposal.source_ref] : null;
    const key = `${proposal?.source_ref}:${proposal?.use}`;
    if (!row || !uses.includes(proposal.use) || seen.has(key)) continue;
    seen.add(key);
    const {source_ref, ...source} = row;
    result.push({...source, use: proposal.use});
  }
  return result;
}

function boundedUses(rows) {
  const result = []; let bytes = 2;
  for (const row of rows) {
    if (result.length >= 96) break;
    const bounded = {...row, sources: []};
    let size = Buffer.byteLength(JSON.stringify(bounded), "utf8");
    if (bytes + size + Number(result.length > 0) > GROUNDED_SOURCE_USE_BYTES) continue;
    for (const source of row.sources) {
      const extra = Buffer.byteLength(JSON.stringify(source), "utf8") + Number(bounded.sources.length > 0);
      if (bytes + size + extra + Number(result.length > 0) > GROUNDED_SOURCE_USE_BYTES) continue;
      bounded.sources.push(source); size += extra;
    }
    bytes += size + Number(result.length > 0);
    result.push(bounded);
  }
  return result;
}

export function bindGroundedUses(body, proposals, catalog) {
  if (!Array.isArray(proposals)) return [];
  const rows = []; let cursor = 0;
  for (const proposal of proposals.slice(0, 96)) {
    if (typeof proposal?.text !== "string" || !proposal.text.trim()) continue;
    const start = body.indexOf(proposal.text, cursor);
    if (start < 0) continue;
    const end = start + proposal.text.length;
    rows.push({text: proposal.text, start, end, sources: resolveSelections(proposal.sources, catalog)});
    cursor = end;
  }
  return boundedUses(rows);
}

export function serializeGroundedAnswer(value, catalog, maxBytes = 65536) {
  assert.ok(Array.isArray(value?.blocks) && value.blocks.length > 0 && value.blocks.length <= 96,
    "grounded_answer_body_invalid");
  // Invalid source metadata never destroys a valid explanation.
  assert.ok(value.blocks.every(row => typeof row?.text === "string" && row.text.trim()
    && row.text.length <= 16000), "grounded_answer_body_invalid");
  const blocks = value.blocks.map(row => ({...row, text: stripVTControlCharacters(row.text)}));
  assert.ok(blocks.every(row => row.text.trim()), "grounded_answer_body_invalid");
  const text = blocks.map(row => row.text).join("\n\n");
  assert.ok(Buffer.byteLength(text, "utf8") <= maxBytes, "grounded_answer_body_invalid");
  return {text, sha256: digest(text), source_uses: bindGroundedUses(text, blocks, catalog)};
}

export function carryGroundedUses(parent, body) {
  if (!parent || parent.sha256 !== digest(parent.text || "")) return [];
  const rows = []; let cursor = 0;
  for (const row of parent.source_uses || []) {
    if (parent.text.slice(row.start, row.end) !== row.text) continue;
    const pieces = body.includes(row.text) ? [row] : statementTargets([
      {id: 0, start: row.start, end: row.end, text: row.text}]).map(piece => ({...piece, text: piece.text.trim()}));
    for (const piece of pieces) {
      // Surviving literal statements keep advisory selections, not approvals.
      // Repeated text is ambiguous and is never rebound by occurrence guessing.
      if (parent.text.indexOf(piece.text) !== parent.text.lastIndexOf(piece.text)
        || body.indexOf(piece.text) !== body.lastIndexOf(piece.text)) continue;
      const start = body.indexOf(piece.text, cursor);
      if (start < 0) continue;
      rows.push({...structuredClone(row), text: piece.text, start, end: start + piece.text.length});
      cursor = start + piece.text.length;
    }
  }
  return boundedUses(rows);
}

export function groundedReviewContext(job, body) {
  if (job.grounded_authoring_contract !== 1) return {};
  const record = job.bodies?.findLast(row => row.text === body && row.sha256 === digest(body));
  const sourceUses = record?.source_uses || [];
  assert.ok(Array.isArray(sourceUses) && sourceUses.length <= 96 && sourceUses.every(row =>
    Number.isSafeInteger(row.start) && Number.isSafeInteger(row.end) && row.start >= 0 && row.end > row.start
    && body.slice(row.start, row.end) === row.text && Array.isArray(row.sources)), "grounded_body_binding_invalid");
  return {groundedAuthoring: true, authorSourceUses: structuredClone(sourceUses)};
}
