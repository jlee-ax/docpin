import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {stripVTControlCharacters} from "node:util";
import {statementTargets} from "./answer-statements.js";
import {answerPartsSchema, checkPresentedAssembly, presentationBudget, serializeAnswerParts,
  serializeMappedAnswerParts} from "./answer-presentation.js";
import {combineLayouts, sliceLayout} from "../assets/answer-layout.js";
import {sealLayout, verifyLayout} from "./answer-layout.js";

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
export const presentedGroundedSchema = object({blocks: {...groundedAnswerSchema.properties.blocks,
  items: object({sources: groundedSourcesSchema, parts: answerPartsSchema})}});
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

export function serializePresentedGroundedAnswer(value, catalog, maxBytes = 65536, version = 1) {
  assert.ok([1, 2].includes(version) && (!Object.hasOwn(value || {}, "answer_presentation_version")
    || value.answer_presentation_version === version), "grounded_presentation_version_invalid");
  assert.ok(Array.isArray(value?.blocks) && value.blocks.length > 0 && value.blocks.length <= 96,
    "grounded_answer_body_invalid");
  const budget = presentationBudget();
  const blocks = value.blocks.map(row => {
    assert.ok(row && !Object.hasOwn(row, "text"), "grounded_answer_body_invalid");
    return {sources: row.sources, ...(version === 2 ? serializeMappedAnswerParts(row.parts, budget, 16000)
      : {text: serializeAnswerParts(row.parts, budget)})};
  });
  if (version === 1) checkPresentedAssembly(blocks.map(row => row.text).join("\n\n"));
  const result = serializeGroundedAnswer({blocks}, catalog, maxBytes);
  if (version === 2) {
    let start = 0;
    const placements = blocks.map(({text, layout}) => {
      const row = {start, text, layout}; start += text.length + 2; return row;
    });
    const seal = sealPlacements(result.text, placements);
    if (seal) result.answer_presentation = seal;
  }
  return result;
}

// Display metadata is optional. It must not consume an author attempt or change
// a reviewed byte when an exact projection is unavailable.
function sealPlacements(text, placements) {
  try {
    if (!placements.length || placements.some(p => !p.layout || text.slice(p.start, p.start + p.text.length) !== p.text)) return null;
    const layout = combineLayouts(text, placements);
    // Fixed review segment boundaries cannot divide one generated structure.
    // Preserve the exact prose as literal v2 from the outset in that case.
    if ([...text.matchAll(/\n\s*\n/g)].some(m => [...layout.spans, ...layout.tables]
      .some(row => row.start < m.index + m[0].length && row.end > m.index))) return null;
    return layout && sealLayout(text, layout);
  } catch {return null;}
}

// Operations are exact source copies (from/to), mapped replacements, or host
// literals. No reparsing or substring matching, even for repeated statements.
export function projectGroundedLayout(parent, text, operations, literalParent = false) {
  try {
    const envelope = parent?.answer_presentation;
    if (!parent || (envelope ? !verifyLayout(parent.text, envelope) : !literalParent)) return null;
    let output = "";
    const placements = [];
    for (const op of operations) {
      const start = output.length;
      if (Object.hasOwn(op, "from")) {
        if (!Number.isSafeInteger(op.from) || !Number.isSafeInteger(op.to)
          || op.from < 0 || op.to < op.from || op.to > parent.text.length) return null;
        if (op.from === op.to) continue;
        const piece = parent.text.slice(op.from, op.to);
        if (envelope) placements.push({start, text: piece, layout: sliceLayout(parent.text, envelope.layout, op.from, op.to)});
        output += piece;
      } else {
        if (typeof op.text !== "string") return null;
        if (Object.hasOwn(op, "layout")) placements.push({start, text: op.text, layout: op.layout});
        output += op.text;
      }
    }
    return output === text ? sealPlacements(text, placements) : null;
  } catch {return null;}
}

// The model selects sources for the actual replacement, not a second copy of text
// that could ambiguously match a different occurrence in the assembled body.
export function presentedRepairWire(plan, version = 1) {
  assert.ok(version === 1 || version === 2, "grounded_presentation_version_invalid");
  const parameters = structuredClone(plan.parameters);
  const item = parameters.properties.patches.items;
  const limit = item.properties.replacement.maxLength;
  parameters.properties.patches.items = object({target_id: item.properties.target_id,
    sources: groundedSourcesSchema, parts: answerPartsSchema});
  return {parameters, encodePrompt: structuredClone,
    decode(value, mapped = new Map()) {
      assert.ok(Array.isArray(value?.patches) && value.patches.length === plan.targets.length
        && (Object.keys(value).length === 1 || version === 2 && Object.keys(value).length === 2
          && value.answer_presentation_version === version), "grounded_repair_invalid");
      const budget = presentationBudget();
      return {patches: value.patches.map(row => {
        assert.ok(row && Object.keys(row).sort().join(",") === "parts,sources,target_id", "grounded_repair_invalid");
        if (version === 1) return {target_id: row.target_id, replacement: serializeAnswerParts(row.parts, budget, limit)};
        const part = serializeMappedAnswerParts(row.parts, budget, limit);
        mapped.set(row.target_id, part);
        return {target_id: row.target_id, replacement: part.text};
      })};
    }};
}

export function projectRepairLayout(body, parent, targets, mapped) {
  if (!parent || parent.sha256 !== digest(parent.text)) return null;
  let cursor = 0;
  const ops = [];
  for (const target of [...targets].sort((a, b) => a.start - b.start || a.end - b.end || a.target_id.localeCompare(b.target_id))) {
    const replacement = mapped.get(target.target_id);
    if (target.start < cursor || !replacement?.layout) return null;
    ops.push({from: cursor, to: target.start});
    if (target.kind === "insert_after") ops.push({text: "\n\n"});
    ops.push(replacement); cursor = target.end;
  }
  ops.push({from: cursor, to: parent.text.length});
  return projectGroundedLayout(parent, body, ops, true);
}

export function bindPresentedRepair(body, parent, targets, proposal, encoded, catalog, version = 1) {
  let delta = 0;
  const introduced = [...targets].sort((a, b) => a.start - b.start || a.end - b.end
    || a.target_id.localeCompare(b.target_id)).map(target => {
    const patch = proposal.patches.find(row => row.target_id === target.target_id);
    const selection = encoded.patches.find(row => row.target_id === target.target_id);
    const prefixLength = target.kind === "insert_after" ? 2 : 0;
    const start = target.start + delta + prefixLength, text = patch.replacement, end = start + text.length;
    assert.equal(body.slice(start, end), text, "grounded_repair_binding_invalid");
    delta += text.length + prefixLength - (target.end - target.start);
    return {text, start, end, sources: resolveSelections(selection.sources, catalog)};
  });
  return boundedUses([...carryGroundedUses(parent, body, version).filter(row =>
    !introduced.some(item => item.start < row.end && item.end > row.start)), ...introduced].sort((a, b) => a.start - b.start));
}

export function carryGroundedUses(parent, body, version) {
  if (!parent || parent.sha256 !== digest(parent.text || "")) return [];
  const rows = []; let cursor = 0;
  for (const row of parent.source_uses || []) {
    if (parent.text.slice(row.start, row.end) !== row.text) continue;
    let pieces = [row];
    if (!body.includes(row.text)) {
      if (version === 2) {
        const slice = projectGroundedLayout(parent, row.text, [{from: row.start, to: row.end}]);
        if (parent.answer_presentation && !slice) continue;
        pieces = statementTargets([{id: 0, start: 0, end: row.text.length, text: row.text}], {
          body: row.text, answerPresentationVersion: 2, answerPresentation: slice});
      } else pieces = statementTargets([{id: 0, start: row.start, end: row.end, text: row.text}]);
      pieces = pieces.map(piece => ({...piece, text: piece.text.trim()}));
    }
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

export function groundedReviewContext(job, body, exactRecord) {
  if (job.grounded_authoring_contract !== 1) return {};
  const records = job.bodies?.filter(row => row.text === body && row.sha256 === digest(body)) || [];
  const record = exactRecord === undefined ? records.at(-1) : exactRecord;
  if (exactRecord) assert.ok(records.includes(record), "grounded_body_binding_invalid");
  const sourceUses = record?.source_uses || [];
  assert.ok(Array.isArray(sourceUses) && sourceUses.length <= 96 && sourceUses.every(row =>
    Number.isSafeInteger(row.start) && Number.isSafeInteger(row.end) && row.start >= 0 && row.end > row.start
    && body.slice(row.start, row.end) === row.text && Array.isArray(row.sources)), "grounded_body_binding_invalid");
  let presentation;
  if (job.answer_presentation_version === 2) {
    const envelope = record?.answer_presentation;
    const unambiguous = exactRecord !== undefined || records.every(row =>
      row.answer_presentation?.layout_sha256 === envelope?.layout_sha256);
    presentation = {answerPresentationVersion: 2, answerPresentation: unambiguous && verifyLayout(body, envelope)
      ? structuredClone(envelope) : null};
  }
  return {groundedAuthoring: true, authorSourceUses: structuredClone(sourceUses), ...presentation};
}
