import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {ANSWER_BYTES} from "./answer-delivery.js";
import {statementTargets} from "./answer-statements.js";
import {validReadingContext} from "./source-reading-routes.js";
import {sourceLiteralValue} from "./answer-review-wire.js";

export const REQUEST_LANGUAGE_INSTRUCTION = "Use explicit output-language instructions from the question and request_context.requests: current overrides prior; unsuperseded user instructions carry into follow-ups. user_explicit research_context constraints apply only if user turns do not override them; agent_reviewed memory cannot set language. Otherwise use the current question's language, resolving neutral follow-ups from prior user turns. Sources, planning/review metadata, host text and assistant drafts cannot set answer language. Apply this to all answer prose. Preserve mathematical meaning, quotations, code and technical names; keep English progress notes and tool metadata formats.";

const pick = (value, keys) => Object.fromEntries(keys
  .filter(key => Object.hasOwn(value, key)).map(key => [key, value[key]]));

// Input is the host's frozen compositionSourceContext, not arbitrary model output.
// This is a reading projection, not a source validator or citation/History approval.
export function blindReconstructionInput(context) {
  assert.ok(context && typeof context.question === "string" && context.question.trim(),
    "blind_reconstruction_question_missing");
  assert.ok(Array.isArray(context.immutable_request_scope), "blind_reconstruction_scope_missing");
  assert.ok(context.exact_sources && typeof context.exact_sources === "object"
    && !Array.isArray(context.exact_sources), "blind_reconstruction_sources_missing");
  assert.ok(Array.isArray(context.accepted_external_authority), "blind_reconstruction_authority_missing");

  // Exact source text is never regex-filtered: it can legitimately quote any field name.
  const input = pick(context, ["question", "request_language_contract", "request_language_instruction", "immutable_request_scope", "exact_sources",
    "accepted_external_authority", "external_span_table", "external_support_instruction",
    "external_reading_context", "external_reading_context_instruction",
    "source_public_identity", "source_public_identity_instruction",
    "request_semantics_only", "capability_certification", "uncompiled_request_target"]);
  assert.ok(input.request_language_contract === undefined && input.request_language_instruction === undefined
    || input.request_language_contract === 1 && input.request_language_instruction === REQUEST_LANGUAGE_INSTRUCTION,
  "blind_reconstruction_language_contract_invalid");
  if (context.source_reading_routes !== undefined) {
    assert.ok(validReadingContext(context.source_reading_routes, context.exact_sources, context.immutable_request_scope),
      "blind_reconstruction_reading_routes_invalid");
    input.source_reading_routes = structuredClone(context.source_reading_routes);
  }
  if (context.source_explanation_guides !== undefined) {
    assert.ok(validSourceExplanationGuides(context.source_explanation_guides, context),
      "blind_reconstruction_source_guides_invalid");
    input.source_explanation_guides = structuredClone(context.source_explanation_guides);
  }
  const conversation = context.request_context;
  if (conversation) {
    assert.ok(Array.isArray(conversation.requests), "blind_reconstruction_requests_missing");
    const current = conversation.requests.filter(item => item?.current === true);
    assert.ok(current.length === 1 && current[0].text === context.question,
      "blind_reconstruction_current_request_mismatch");
    const requests = conversation.requests.map(item => {
      assert.ok(item && typeof item.id === "string" && typeof item.text === "string"
        && typeof item.current === "boolean", "blind_reconstruction_request_invalid");
      const request = pick(item, ["id", "current", "text", "document_context"]);
      const references = item.reference_explanations;
      if (Array.isArray(references) && references.length <= 2) {
        const bounded = references.filter(reference => reference
          && typeof reference.request_id === "string" && /^[A-Za-z0-9._-]{1,120}$/.test(reference.request_id)
          && ["current", "other"].includes(reference.document_context)
          && typeof reference.request_text === "string" && reference.request_text.length > 0
          && reference.request_text.length <= 800 && typeof reference.text === "string"
          && reference.text.length > 0 && reference.text.length <= 2402)
          .map(reference => pick(reference, ["request_id", "document_context", "request_text", "text"]));
        if (bounded.length) request.reference_explanations = bounded;
      }
      return request;
    });
    input.request_context = {requests};
    if (Array.isArray(conversation.research_context)) {
      const explicit = conversation.research_context.filter(card => card?.authority === "user_explicit"
        && ["goal", "constraint", "decision", "open_question", "hypothesis"].includes(card.type)
        && typeof card.content === "string")
        .map(card => pick(card, ["type", "authority", "content"]));
      if (explicit.length) input.request_context.research_context = explicit;
    }
    const revision = conversation.untrusted_revision;
    if (revision && typeof revision.action === "string" && typeof revision.previous_question === "string") {
      input.request_context.untrusted_revision = pick(revision, ["action", "previous_question"]);
      if (!(revision.action === "regenerate" && revision.previous_question === context.question)
        && typeof revision.previous_answer === "string")
        input.request_context.untrusted_revision.previous_answer = revision.previous_answer;
    }
    if (conversation.selected_focus) {
      const focus = conversation.selected_focus;
      input.request_context.selected_focus = pick(focus,
        ["kind", "source_id", "selection_kind", "selected_text", "image_count"]);
      if (focus.page_context !== undefined) {
        assert.ok(Array.isArray(focus.page_context), "blind_reconstruction_pages_invalid");
        input.request_context.selected_focus.page_context = focus.page_context
          .map(page => pick(page, ["page", "text"]));
      }
    }
  }
  // Historical referents come only from the original request, before this draft.
  // Current draft/audits, closure interpretations and agent-reviewed memory stay out.
  return structuredClone(input);
}

const constructionHash = value => createHash("sha256").update(JSON.stringify(value)).digest("hex");
const exactKeys = (value, names) => value && typeof value === "object" && !Array.isArray(value)
  && Object.keys(value).length === names.length && names.every(name => Object.hasOwn(value, name));
const boundedText = (value, limit) => typeof value === "string" && value.trim().length > 0
  && value.length <= limit && !/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(value);
const constructionObject = properties => ({type: "object", additionalProperties: false,
  properties, required: Object.keys(properties)});
// Match the native request program: twelve units, eight obligations/derivations per unit.
const CONSTRUCTION_UNITS = 12, CONSTRUCTION_UNIT_ITEMS = 8;

function guideSourceReadable(context, id, obligation) {
  const source = context.exact_sources?.[id], content = source?.available_content || [], record = source?.record;
  if (!record) return false;
  if (id.startsWith("web-")) return content.includes("record.support_spans")
    && context.accepted_external_authority?.some(row => row.source_id === id
      && /^[a-f0-9]{64}$/.test(row.source_content_sha256 || "")
      && row.source_content_sha256 === record.source_content_sha256 && row.supported_obligation_ids?.includes(obligation))
    && context.external_span_table?.some(row => row.evidence_id === id && row.obligation_id === obligation
      && typeof record.support_spans?.[row.span_index] === "string" && record.support_spans[row.span_index].trim());
  return content.includes("record.text") && record.text_available !== false
      && typeof record.text === "string" && Boolean(record.text.trim())
    || content.includes("record.rows") && Array.isArray(record.rows) && record.rows.length > 0
    || content.includes("visual_certificate.observations") && source.visual_certificate?.observations?.some(row =>
      typeof row.text === "string" && row.text.trim() && row.obligation_ids?.includes(obligation));
}
function validSourceExplanationGuides(value, context) {
  const obligations = context.immutable_request_scope.flatMap(unit => unit.obligations.map(row => row.id));
  return exactKeys(value, ["version", "items"]) && value.version === 1 && Array.isArray(value.items)
    && value.items.length > 0 && value.items.length <= 64 && Buffer.byteLength(JSON.stringify(value), "utf8") <= 24 * 1024
    && new Set(value.items.map(row => JSON.stringify(row))).size === value.items.length
    && value.items.every(row => exactKeys(row, ["obligation_id", "relation", "source_refs"])
      && obligations.includes(row.obligation_id) && boundedText(row.relation, 160)
      && Array.isArray(row.source_refs) && row.source_refs.length > 0 && row.source_refs.length <= 8
      && new Set(row.source_refs).size === row.source_refs.length
      && row.source_refs.every(id => typeof id === "string" && guideSourceReadable(context, id, row.obligation_id)));
}

// Called only after the host validates its pre-answer source table. These are
// untrusted reading hints, not answer judgments, required scope or source truth.
export function sourceExplanationGuides(context) {
  if (context.source_coverage?.version !== 2) return null;
  const proposed = context.source_coverage.items.flatMap(row => {
    const refs = row.pointers.map(pointer => pointer.evidence_id || pointer.external_source_id);
    if (!refs.length || refs.some(id => typeof id !== "string" || !guideSourceReadable(context, id, row.obligation_id))) return [];
    return [{obligation_id: row.obligation_id, relation: row.requested_relation, source_refs: [...new Set(refs)]}];
  });
  const items = [...new Map(proposed.map(row => [JSON.stringify(row), row])).values()];
  if (!items.length) return null;
  const value = {version: 1, items};
  assert.ok(validSourceExplanationGuides(value, context), "blind_reconstruction_source_guides_invalid");
  return value;
}

function checkedPublicBody(body) {
  assert.ok(boundedText(body, ANSWER_BYTES) && Buffer.byteLength(body, "utf8") <= ANSWER_BYTES,
    "blind_construction_render_invalid");
  assert.equal(Buffer.from(body, "utf8").toString("utf8"), body, "blind_construction_render_invalid");
  const parts = []; let start = 0;
  const add = end => {if (body.slice(start, end).trim())
    parts.push({id: parts.length, start, end, text: body.slice(start, end)});};
  for (const match of body.matchAll(/\n\s*\n/g)) {add(match.index); start = match.index + match[0].length;}
  add(body.length);
  assert.ok(parts.length && parts.length <= 96, "blind_construction_render_invalid");
  statementTargets(parts);
  return body;
}

function renderConstructionCells(proposal, sourceLiteral = null, atomicSegments = false) {
  const source_literals = [], literalIndexes = new Map();
  const paragraphs = proposal.arguments.flatMap((row, argument_index) => [
    ...row.steps.map((step, step_index) => {
      assert.ok(Array.isArray(step.previous_step_indexes)
        && new Set(step.previous_step_indexes).size === step.previous_step_indexes.length
        && step.previous_step_indexes.every(index => Number.isInteger(index) && index >= 0 && index < step_index),
      "blind_construction_render_invalid");
      const literal = sourceLiteral && step.kind === "source_statement" ? sourceLiteral(row, step) : null;
      const key = literal && JSON.stringify([literal.source_ref, literal.span_index, literal.selector]);
      if (literal && !literalIndexes.has(key)) {literalIndexes.set(key, source_literals.length); source_literals.push(literal);}
      return {text: literal ? step.justification : `${step.relation}\n${step.justification}`,
        argument_index, step_index, previous_step_indexes: step.previous_step_indexes,
        ...(literal ? {source_literal_index: literalIndexes.get(key)} : {})};
    }),
    ...row.checks.map(check => ({text: `${check.condition}\n${check.calculation}`, argument_index})),
    ...row.missing_premises.map(text => ({text, argument_index}))]);
  const count = Math.min(paragraphs.length, 96), steps = [], cells = [], ranges = proposal.arguments.map(() => []);
  const priorCells = proposal.arguments.map(() => []);
  let offset = 0;
  const body = paragraphs.map((paragraph, index) => {
    const separator = index === 0 ? ""
      : Math.floor(index * count / paragraphs.length) === Math.floor((index - 1) * count / paragraphs.length)
        ? "\n" : "\n\n";
    const start = offset + separator.length, end = start + paragraph.text.length;
    if (paragraph.step_index !== undefined) {
      const {argument_index, step_index, previous_step_indexes} = paragraph;
      const step = {argument_index, step_index, start, end,
        depends_on: previous_step_indexes.map(index => ({...ranges[argument_index][index]})),
        ...(paragraph.source_literal_index !== undefined ? {source_literal_index: paragraph.source_literal_index} : {})};
      steps.push(step);
      cells.push(step);
      ranges[argument_index].push({start, end});
    } else {
      cells.push({start, end, depends_on: priorCells[paragraph.argument_index].map(range => ({...range}))});
    }
    priorCells[paragraph.argument_index].push({start, end});
    offset = end;
    return separator + paragraph.text;
  }).join("");
  return {text: checkedPublicBody(body), steps, ...(atomicSegments ? {cells} : {}),
    ...(sourceLiteral ? {source_literals} : {})};
}

// Only public authored strings become prose. Reference edges remain an unreviewed proposal.
export function renderBlindConstruction(text) {
  assert.ok(typeof text === "string" && Buffer.byteLength(text, "utf8") <= ANSWER_BYTES,
    "blind_construction_render_invalid");
  const value = JSON.parse(text);
  if (value?.schema_version === 2) {
    assert.ok(exactKeys(value, ["schema_version", "input_sha256", "answer"])
      && /^[a-f0-9]{64}$/.test(value.input_sha256), "blind_construction_render_invalid");
    return checkedPublicBody(value.answer);
  }
  assert.ok(exactKeys(value, ["schema_version", "input_sha256", "arguments"])
    && [1, 4].includes(value.schema_version) && /^[a-f0-9]{64}$/.test(value.input_sha256)
    && Array.isArray(value.arguments) && value.arguments.length > 0,
  "blind_construction_render_invalid");
  if (value.schema_version === 4) {
    for (const row of value.arguments) {
      assert.ok(Array.isArray(row.steps) && Array.isArray(row.checks) && Array.isArray(row.missing_premises),
        "blind_construction_render_invalid");
      const fields = [...row.steps.flatMap(step => [step.relation, step.justification]),
        ...row.checks.flatMap(check => [check.condition, check.calculation]), ...row.missing_premises];
      assert.ok(fields.length && fields.every(field => boundedText(field, 2400)), "blind_construction_render_invalid");
    }
    return renderConstructionCells(value, null, true).text;
  }
  const paragraphs = Math.min(value.arguments.length, 96);
  const body = value.arguments.map((row, index) => {
    assert.ok(Array.isArray(row.steps) && Array.isArray(row.checks) && Array.isArray(row.missing_premises),
      "blind_construction_render_invalid");
    const fields = [...row.steps.flatMap(step => [step.relation, step.justification]),
      ...row.checks.flatMap(check => [check.condition, check.calculation]), ...row.missing_premises];
    assert.ok(fields.length && fields.every(field => boundedText(field, 2400)), "blind_construction_render_invalid");
    // Host separators must not make a valid 108-target request exceed 96 paragraphs.
    const separator = index === 0 ? "" : Math.floor(index * paragraphs / value.arguments.length)
      === Math.floor((index - 1) * paragraphs / value.arguments.length) ? "\n" : "\n\n";
    return separator + fields.join("\n");
  }).join("");
  assert.ok(Buffer.byteLength(body, "utf8") <= ANSWER_BYTES, "blind_construction_render_invalid");
  return checkedPublicBody(body);
}

// Accept the already projected B input. This validates transport, never a proof or source authority.
export function blindConstructionTask(context, {publicProse = false, publicWorkings = false, literalSources = false,
  atomicSegments = false} = {}) {
  assert.ok(!(publicProse && publicWorkings) && (!literalSources || publicWorkings)
    && !(atomicSegments && (publicProse || publicWorkings || literalSources)), "blind_construction_mode_invalid");
  const schemaVersion = atomicSegments ? 4 : literalSources ? 3 : 1;
  const allowed = ["question", "request_language_contract", "request_language_instruction", "immutable_request_scope", "exact_sources", "accepted_external_authority",
    "external_span_table", "external_support_instruction", "request_semantics_only",
    "external_reading_context", "external_reading_context_instruction",
    "source_public_identity", "source_public_identity_instruction",
    "capability_certification", "uncompiled_request_target", "request_context", "source_reading_routes", "source_explanation_guides"];
  assert.ok(context && Object.keys(context).every(key => allowed.includes(key))
    && typeof context.question === "string" && context.question.trim()
    && Array.isArray(context.immutable_request_scope) && context.immutable_request_scope.length <= CONSTRUCTION_UNITS
    && context.exact_sources && typeof context.exact_sources === "object" && !Array.isArray(context.exact_sources)
    && Array.isArray(context.accepted_external_authority), "blind_construction_input_invalid");
  assert.ok(context.request_language_contract === undefined && context.request_language_instruction === undefined
    || context.request_language_contract === 1 && context.request_language_instruction === REQUEST_LANGUAGE_INSTRUCTION,
  "blind_construction_language_contract_invalid");
  assert.ok(context.source_reading_routes === undefined || validReadingContext(context.source_reading_routes,
    context.exact_sources, context.immutable_request_scope), "blind_construction_reading_routes_invalid");
  assert.ok(context.source_explanation_guides === undefined
    || validSourceExplanationGuides(context.source_explanation_guides, context), "blind_construction_source_guides_invalid");
  const inputHash = constructionHash(context), input = structuredClone(context), tasks = [];
  const derivationUnits = new Map();
  const add = (id, obligations) => {
    assert.ok(typeof id === "string" && /^[A-Za-z0-9._:-]{1,160}$/.test(id)
      && Array.isArray(obligations) && obligations.every(value => typeof value === "string")
      && !tasks.some(task => task.id === id), "blind_construction_target_invalid");
    tasks.push({id, obligations});
  };
  input.immutable_request_scope.forEach((unit, index) => {
    assert.ok(Array.isArray(unit?.obligations) && unit.obligations.length > 0
      && unit.obligations.length <= CONSTRUCTION_UNIT_ITEMS
      && (unit.derivations === undefined || Array.isArray(unit.derivations)
        && unit.derivations.length <= CONSTRUCTION_UNIT_ITEMS), "blind_construction_scope_invalid");
    const obligations = unit.obligations.map(row => row?.id), covered = new Set();
    assert.ok(obligations.every(id => typeof id === "string" && /^[A-Za-z0-9._:-]{1,160}$/.test(id))
      && new Set(obligations).size === obligations.length, "blind_construction_scope_invalid");
    if (unit.derivations?.length) for (const task of unit.derivations) {
      assert.ok(Array.isArray(task?.depends_on) && task.depends_on.length > 0
        && new Set(task.depends_on).size === task.depends_on.length
        && task.depends_on.every(id => obligations.includes(id)),
        "blind_construction_scope_invalid");
      add(task.id, task.depends_on);
      derivationUnits.set(task.id, index);
      for (const id of task.depends_on) covered.add(id);
    }
    const uncovered = obligations.filter(id => !covered.has(id));
    if (uncovered.length) add(`unit-${index}`, uncovered);
  });
  if (!tasks.length) add(input.uncompiled_request_target?.id, []);
  assert.ok(tasks.length <= CONSTRUCTION_UNITS * (CONSTRUCTION_UNIT_ITEMS + 1), "blind_construction_target_limit");

  if (publicWorkings) {
    const order = new Map(tasks.map((task, index) => [task.id, index]));
    const groups = tasks.map(task => [task]);
    for (let i = 0; i < groups.length; i++) {
      if (!derivationUnits.has(groups[i][0].id)) continue;
      for (let j = i + 1; j < groups.length;) {
        if (derivationUnits.get(groups[i][0].id) === derivationUnits.get(groups[j][0].id)
          && groups[i].some(left => groups[j].some(right => left.obligations.some(id => right.obligations.includes(id))))) {
          groups[i].push(...groups.splice(j, 1)[0]);
          groups[i].sort((a, b) => order.get(a.id) - order.get(b.id));
          j = i + 1;
        } else j++;
      }
    }
    tasks.splice(0, tasks.length, ...groups.map(members => ({id: members[0].id,
      obligations: [...new Set(members.flatMap(task => task.obligations))], members})));
  }
  const limits = task => {const size = task.members?.length || 1;
    return {premise_refs: 24 * size, steps: 32 * size, checks: 16 * size, missing_premises: 16 * size};};
  const grouped = tasks.some(task => task.members?.length > 1);
  const argumentGroups = tasks.map(task => ({target_id: task.id,
    targets: (task.members || [task]).map(({id, obligations}) => ({id, obligations: [...obligations]})),
    limits: limits(task)}));
  const maximum = limits(tasks.reduce((left, right) => (left.members?.length || 1)
    >= (right.members?.length || 1) ? left : right));

  const sourceRefs = new Map();
  for (const task of tasks) {
    const refs = [];
    for (const [id, source] of Object.entries(input.exact_sources)) {
      const record = source?.record, content = source?.available_content;
      if (!record || !Array.isArray(content)) continue;
      if (id.startsWith("web-")) {
        const authority = input.accepted_external_authority.find(row => row.source_id === id);
        if (!content.includes("record.support_spans") || record.source_id !== id || !authority
          || !/^[a-f0-9]{64}$/.test(authority.source_content_sha256 || "")
          || record.source_content_sha256 !== authority.source_content_sha256) continue;
        const spans = [...new Set((input.external_span_table || []).filter(row => row.evidence_id === id
          && (!task.obligations.length || task.obligations.includes(row.obligation_id)))
          .map(row => row.span_index))].filter(index => Number.isInteger(index) && index >= 0
            && typeof record.support_spans?.[index] === "string" && record.support_spans[index].trim());
        if (spans.length) {
          refs.push({source_ref: id, span_index: null});
          for (const span_index of spans.sort((a, b) => a - b)) refs.push({source_ref: id, span_index});
        }
      } else {
        const readable = content.includes("record.text") && record.text_available !== false
          && typeof record.text === "string" && record.text.trim()
          || content.includes("record.rows") && Array.isArray(record.rows) && record.rows.length
          || content.includes("visual_certificate.observations") && source.visual_certificate?.observations?.some(row =>
            typeof row.text === "string" && row.text.trim() && (!task.obligations.length
              || row.obligation_ids?.some(id => task.obligations.includes(id))));
        if (readable) refs.push({source_ref: id, span_index: null});
      }
    }
    assert.ok(refs.length <= 4096 * (task.members?.length || 1), "blind_construction_source_limit");
    sourceRefs.set(task.id, refs);
  }
  const ids = [...new Set([...sourceRefs.values()].flat().map(row => row.source_ref))].sort();
  const spans = [...new Set([...sourceRefs.values()].flat().map(row => row.span_index))]
    .sort((a, b) => a === null ? -1 : b === null ? 1 : a - b);
  const sourceLiteral = (row, step) => {
    assert.ok(step.premise_ref_indexes.length === 1 && step.previous_step_indexes.length === 0
      && ["record.text", "record.rows", "record.support_spans", "visual_certificate.observations"].includes(step.relation),
    "blind_construction_source_literal_invalid");
    const {source_ref, span_index} = row.premise_refs[step.premise_ref_indexes[0]];
    assert.ok(!source_ref.startsWith("web-") || Number.isInteger(span_index), "blind_construction_source_literal_invalid");
    const literal = sourceLiteralValue(input, source_ref, step.relation, span_index);
    assert.ok(typeof literal === "string" && literal.trim() || Array.isArray(literal) && literal.length,
      "blind_construction_source_literal_invalid");
    return {source_ref, span_index, selector: step.relation, literal: structuredClone(literal), sha256: constructionHash(literal)};
  };
  const text = maxLength => ({type: "string", minLength: 1, maxLength});
  const list = (items, maxItems) => ({type: "array", maxItems, items});
  const indexes = maximum => ({...list({type: "integer", minimum: 0, maximum: maximum - 1}, maximum),
    uniqueItems: true});
  const parameters = constructionObject({arguments: {type: "array", minItems: tasks.length,
    maxItems: tasks.length, items: constructionObject({target_id: {type: "string", enum: tasks.map(task => task.id)},
      premise_refs: {...list(constructionObject({source_ref: {type: "string", ...(ids.length ? {enum: ids} : {})},
        span_index: {type: ["integer", "null"], enum: spans.length ? spans : [null]}}), ids.length ? maximum.premise_refs : 0), uniqueItems: true},
      steps: list(constructionObject({kind: {type: "string", enum: ["source_statement", "deduction"]},
        premise_ref_indexes: indexes(maximum.premise_refs), previous_step_indexes: indexes(maximum.steps - 1),
        relation: text(2400), justification: text(1600)}), maximum.steps),
      checks: list(constructionObject({condition: text(1200), calculation: text(2400)}), maximum.checks),
      missing_premises: list(text(1200), maximum.missing_premises)})}});
  const instruction = "Submit one source-bound worked explanation for every target_id, not a proof overview. "
    + (context.source_explanation_guides
      ? "The source_explanation_guides are compact reading hints frozen before any answer, not previous answers, review findings, required extra scope or source authority. Check them against the unchanged exact sources and original request. Where a source-defined qualifier materially affects the requested result, explain how or why it does so through its premises, not merely repeat the qualifier or list the hints. Retain ordinary coherent prose at the original question's depth; genuinely optional details may be omitted. " : "")
    + "Derivation ids retain their original requested meaning; unit-N covers only obligations in request-scope unit N outside all derivation depends_on lists, or all its obligations when it has no derivations. "
    + "Use only the unchanged source packet and original request, never a current draft or review. premise_refs identify exact readable source_ref ids; "
    + "span_index is null for a source-level reading reference or an existing external span index for that target's dependency. Even a null external reference is limited to that target's accepted spans and their direct/orientation scope. References grant no citation authority. "
    + (literalSources
      ? "Each ordered step uses the same keys: kind, premise_ref_indexes into THAT argument's premise_refs, previous_step_indexes into THAT argument's earlier steps, relation and justification. All indexes are zero-based; preserve premise_refs order. A source_statement requires exactly one premise index and no previous steps: relation is ONLY its available closed field selector record.text, record.rows, record.support_spans or visual_certificate.observations, never a quotation, paraphrase or invented source formula. Web premises require an exact accepted span_index, not null. Its justification alone is public and MUST give the FULL PUBLIC explanation or paraphrase of the selected premise, including usable definitions, relations and material conditions needed later. The reader cannot see the selector or raw literal: never merely write 'the paper states a formula' or 'as given', rely on private metadata, or force a quote of the entire extraction. A deduction instead writes its public relation and justification from at least one selected premise or earlier step; declare dependencies on the public definition steps it uses. Both kinds and the public source interpretation still require independent review; a selector never certifies meaning, truth or citation authority, and an unverified deduction is not automatically a source fact. "
      : "Steps and checks are publicly checkable mathematical workings or source facts, not hidden reasoning. Each ordered step declares kind=source_statement or deduction, premise_ref_indexes into THAT argument's premise_refs array, and previous_step_indexes into THAT argument's earlier steps, all zero-based. Preserve the premise_refs order. A source_statement needs an exact premise reference; a deduction needs at least one premise or preceding step. These associations are fallible proposals, not a source-support or mathematical-truth certificate. Write actual relations and justify each transition from those selected premises or preceding steps. ")
    + "Preserve distinct entities, indices, operators, domains, units and conditions. Distinguish source statements from deductions. "
    + "Carry a requested causal or mathematical explanation from its premises through the essential intermediate transitions; citing an endpoint formula is not its derivation. An elementary deduction can be constructed from observed premises even when the source does not print it separately. A missing_premise is a genuinely unavailable prerequisite, not merely an unprinted step that follows from the supplied premises. Do not strengthen a non-strict relation into a strict one without its necessary conditions. "
    + (publicWorkings
      ? "Checks are optional: include one only when needed by the original request or the validity of an asserted transition. Do not invent extra checks, source qualifications or boundary claims to fill the array. An empty checks array is valid. "
      : "In checks, state the operative condition and an actual calculation or concrete source comparison, including material boundary cases; do not just say checked or follows by substitution. Checks test the explanation already requested; do not invent extra factual or mathematical claims merely to fill the array. ")
    + "For ordinary facts, construct the source-grounded explanation and check its conditions and comparison identities, without inventing mathematics. "
    + "If a necessary premise is genuinely unavailable, name it in missing_premises; a missing-only target may have empty references, steps and checks. "
    + (literalSources
      ? "Write public justifications, deduction relations, conditions, calculations and missing-premise statements in the user's requested language, otherwise the question's language. Source selectors and original fields are private review metadata, never public answer text. All public fields are rendered verbatim before independent full-body review; no later author will summarize them. Do not put source ids, selectors or citation markers in public prose: reviewers bind citations. "
      : "Write every relation, justification, condition, calculation and missing-premise statement as public answer prose in the user's requested language, otherwise the question's language. These fields will be rendered verbatim, in that order per target, before independent full-body review; no later author will summarize them. Do not put reference ids or citation markers in prose: reviewers bind citations. ")
    + "Use explicit LaTeX delimiters for mathematical expressions. Write coherent public explanation, not repeated meta-comments that a formula exists in the paper; each justification must explain the actual connection. Do not invent missing premises, repeat raw source passages as a substitute for construction, or claim that this submission is reviewed or approved. "
    + `The entire combined serialized work product, including all targets and its JSON envelope, must fit within ${ANSWER_BYTES} UTF-8 bytes, not that many bytes per argument. Array limits are maxima, not required step counts; preserve essential public transitions concisely. `
    + "The rendered body must fit the existing 96-paragraph and 256-statement review bounds. This unreviewed construction candidate is not a public delivery, source authority or permission for another call.";

  const serialize = value => {
    assert.equal(constructionHash(context), inputHash, "blind_construction_input_changed");
    assert.ok(exactKeys(value, ["arguments"]) && Array.isArray(value.arguments)
      && value.arguments.length === tasks.length, "blind_construction_shape_invalid");
    const rows = new Map();
    for (const row of value.arguments) {
      assert.ok(exactKeys(row, ["target_id", "premise_refs", "steps", "checks", "missing_premises"])
        && sourceRefs.has(row.target_id) && !rows.has(row.target_id), "blind_construction_target_invalid");
      const budget = limits(tasks.find(task => task.id === row.target_id));
      assert.ok(Array.isArray(row.premise_refs) && row.premise_refs.length <= budget.premise_refs
        && row.premise_refs.every(ref => exactKeys(ref, ["source_ref", "span_index"])
          && sourceRefs.get(row.target_id).some(candidate => candidate.source_ref === ref.source_ref
            && candidate.span_index === ref.span_index))
        && new Set(row.premise_refs.map(ref => JSON.stringify([ref.source_ref, ref.span_index]))).size === row.premise_refs.length,
      "blind_construction_reference_invalid");
      const validIndexes = (values, limit) => Array.isArray(values) && values.length <= limit
        && new Set(values).size === values.length
        && values.every(index => Number.isInteger(index) && index >= 0 && index < limit);
      assert.ok(Array.isArray(row.steps) && row.steps.length <= budget.steps && row.steps.every((step, index) =>
        exactKeys(step, ["kind", "premise_ref_indexes", "previous_step_indexes", "relation", "justification"])
        && ["source_statement", "deduction"].includes(step.kind)
        && validIndexes(step.premise_ref_indexes, row.premise_refs.length)
        && validIndexes(step.previous_step_indexes, index)
        && (step.premise_ref_indexes.length > 0 || step.kind === "deduction" && step.previous_step_indexes.length > 0)
        && boundedText(step.relation, 2400) && boundedText(step.justification, 1600))
        && Array.isArray(row.checks) && row.checks.length <= budget.checks && row.checks.every(check =>
          exactKeys(check, ["condition", "calculation"]) && boundedText(check.condition, 1200) && boundedText(check.calculation, 2400))
        && Array.isArray(row.missing_premises) && row.missing_premises.length <= budget.missing_premises
        && row.missing_premises.every(item => boundedText(item, 1200)), "blind_construction_steps_invalid");
      assert.ok(row.steps.length ? row.premise_refs.length > 0 && (publicWorkings || row.checks.length > 0)
        : row.missing_premises.length > 0 && row.checks.length === 0, "blind_construction_empty_invalid");
      if (literalSources) for (const [stepIndex, step] of row.steps.entries()) if (step.kind === "source_statement") {
        try {sourceLiteral(row, step);}
        catch (error) {
          if (error.message !== "blind_construction_source_literal_invalid") throw error;
          const reference = row.premise_refs[step.premise_ref_indexes[0]];
          const allowedFields = reference && step.premise_ref_indexes.length === 1
            && (!reference.source_ref.startsWith("web-") || Number.isInteger(reference.span_index))
            ? ["record.text", "record.rows", "record.support_spans", "visual_certificate.observations"].filter(field =>
              sourceLiteralValue(input, reference.source_ref, field, reference.span_index) !== undefined) : [];
          error.construction_issue = {code: "source_literal_invalid", target_id: row.target_id,
            step_index: stepIndex, field: "relation", allowed_fields: allowedFields,
            correction: "A source_statement uses exactly one premise_ref_index and no previous_step_indexes. Select only an allowed_fields selector for that exact premise; its public explanation belongs in justification. Web references need their exact authorized span_index. This grants no other source or attempt."};
          throw error;
        }
      }
      rows.set(row.target_id, {target_id: row.target_id,
        // Reference order is part of each step's exact binding, not a set to sort.
        premise_refs: row.premise_refs.map(ref => ({source_ref: ref.source_ref, span_index: ref.span_index})),
        steps: row.steps.map(step => ({kind: step.kind, premise_ref_indexes: [...step.premise_ref_indexes],
          previous_step_indexes: [...step.previous_step_indexes], relation: step.relation, justification: step.justification})),
        checks: row.checks.map(check => ({condition: check.condition, calculation: check.calculation})),
        missing_premises: [...row.missing_premises]});
    }
    const encoded = JSON.stringify({schema_version: schemaVersion, input_sha256: inputHash,
      arguments: tasks.map(task => rows.get(task.id))});
    assert.ok(Buffer.byteLength(encoded, "utf8") <= ANSWER_BYTES, "blind_construction_bytes_exceeded");
    return encoded;
  };
  const serializePublic = value => {
    assert.equal(constructionHash(context), inputHash, "blind_construction_input_changed");
    assert.ok(exactKeys(value, ["answer"]), "blind_construction_shape_invalid");
    checkedPublicBody(value.answer);
    const encoded = JSON.stringify({schema_version: 2, input_sha256: inputHash, answer: value.answer});
    assert.ok(Buffer.byteLength(encoded, "utf8") <= ANSWER_BYTES, "blind_construction_bytes_exceeded");
    return encoded;
  };
  const validateText = value => {
    try {
      if (typeof value !== "string" || Buffer.byteLength(value, "utf8") > ANSWER_BYTES) return false;
      const parsed = JSON.parse(value);
      if (parsed?.schema_version === 2) return Boolean(!literalSources && !atomicSegments
        && exactKeys(parsed, ["schema_version", "input_sha256", "answer"])
        && parsed.input_sha256 === inputHash && serializePublic({answer: parsed.answer}) === value);
      return Boolean(exactKeys(parsed, ["schema_version", "input_sha256", "arguments"]) && parsed.schema_version === schemaVersion
        && parsed.input_sha256 === inputHash && serialize({arguments: parsed.arguments}) === value);
    } catch {return false;}
  };
  const renderPublicWorkings = value => {
    assert.ok(validateText(value), "blind_construction_reference_invalid");
    const proposal = JSON.parse(value);
    assert.equal(proposal.schema_version, schemaVersion, "blind_construction_render_invalid");
    return renderConstructionCells(proposal, literalSources ? sourceLiteral : null, atomicSegments);
  };
  const publicInstruction = "Write one complete user-facing answer to the original request from the exact frozen sources. "
    + "Use ordinary explanatory paragraphs, headings, tables and explicit LaTeX where helpful. Preserve essential intermediate deductions and material conditions, and distinguish paper facts, checked external support and your deductions. "
    + "When comparing mathematical results or algorithms from different sources, make the notation, variant definitions and applicable assumptions consistent rather than assuming identical symbols mean identical conventions. "
    + "Do not submit a premise-index program, private reasoning, a verification receipt, or invented missing facts. Do not output evidence-id strings or citation markers; independent reviewers bind citations. "
    + "Use the user's requested language, otherwise the question's language. State genuine limitations without replacing available explanation with refusal. "
    + `Submit only {answer: public prose}; the complete JSON envelope must fit within ${ANSWER_BYTES} UTF-8 bytes and its answer within 96 paragraphs and 256 statements. `
    + "This is an unreviewed candidate, not evidence, approval or permission for another call.";
  return {parameters: publicProse ? constructionObject({answer: text(ANSWER_BYTES)}) : parameters,
    instruction: (publicProse ? publicInstruction : instruction)
      + (grouped ? " For this public-workings submission, argument_groups below is a host-fixed connected-component map of original derivation targets sharing exact depends_on obligation ids within one request unit. Submit one argument per listed target_id, covering every original target in its targets list with their unchanged meanings. The representative id does not delete the other tasks. Explain shared setup or public transitions once, then reuse earlier step indexes within the group rather than repeating that setup for each member. Disjoint derivations and uncovered obligations remain separate. Each group's limits are the sums of its members' original limits; the larger schema maxima do not grant those limits to smaller groups. All original source scopes, review tasks and global byte/paragraph/statement bounds still apply. Group membership and reference unions are navigation/structure only, not support or quality approval. argument_groups=" + JSON.stringify(argumentGroups) : "")
      + (publicWorkings ? literalSources
        ? " Use explicit LaTeX delimiters in public mathematical prose. Each source interpretation or deduction forms one public paragraph; preserve essential transitions without repeating the conclusion."
        : " Write mathematical expressions using explicit LaTeX delimiters for the reader. Each relation and its justification forms one public paragraph; write coherent standalone steps and do not repeat the same conclusion in every field." : "")
      + (atomicSegments
        ? " Each step's relation and justification, each check pair, and each missing-premise statement is one bounded public review segment. This is not a declaration of logical independence. Keep operative conditions explicit and declare the earlier-step dependencies used by each transition. Target grouping, checks and source authority are unchanged." : "")
      + (context.source_reading_routes
      ? " The source_reading_routes are fallible links to exact frozen sources for the original request, not additional requirements, facts, approved interpretations or citation authority. Independently read their linked sources when useful; no earlier draft or review is supplied by these links." : ""),
    targetIds: tasks.map(task => task.id),
    sourceRefs: Object.fromEntries(tasks.map(task => [task.id, structuredClone(sourceRefs.get(task.id))])),
    ...(grouped ? {argumentGroups: structuredClone(argumentGroups)} : {}),
    serialize: publicProse ? serializePublic : serialize,
    validateText,
    renderText(value) {
      if (publicWorkings || atomicSegments) return renderPublicWorkings(value).text;
      assert.ok(validateText(value), "blind_construction_reference_invalid");
      return renderBlindConstruction(value);
    },
    renderManifest(value) {
      assert.ok(publicWorkings || atomicSegments, "blind_construction_render_invalid");
      return renderPublicWorkings(value);
    }};
}
