import {createHash} from 'node:crypto';
import {isRecord, unsafeString} from './docpin-client.js';
import {answerPartsSchema, checkPresentedAssembly, presentationBudget, serializeAnswerParts, serializeMappedAnswerParts} from './answer-presentation.js';
import {combineLayouts} from '../assets/answer-layout.js';
import {sealLayout} from './answer-layout.js';

export const HISTORY_ANSWER_VERSION = 2;
const MAPPED_RECORD_VERSION = 3;
export const HISTORY_AUTHOR_PRESENTATION = 2;
export const historyAnswerHash = text => createHash('sha256').update(text, 'utf8').digest('hex');
export const historyEvidenceKey = (source, id) => JSON.stringify([source, id]);
const KINDS = ['source', 'deduction', 'boundary'];
const QUALITY = ['useful_complete', 'useful_limited', 'scope_response', 'unusable'];
const SOURCE_ID = /^[A-Za-z0-9._-]{1,120}$/;
const ID = /\[((?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8})\]/gi;
const revisionLineage = new WeakMap();
const preparedSignatures = new WeakMap();
const recordSignature = record => historyAnswerHash(JSON.stringify([record.version, record.draft_sha256,
  record.blocks.map(block => [block.index, block.kind, block.text, ...(record.version === MAPPED_RECORD_VERSION ? [block.layout] : []), block.reference_indices.map(index => {
    const ref = record.references[index];
    return [ref.source_id, ref.generation, ref.evidence_id];
  })])]));

function checkPreparedRecord(record) {
  if (record.version === HISTORY_ANSWER_VERSION && record.blocks.some(block => Object.hasOwn(block, 'layout'))) {
    throw Error('history_presentation_version_invalid');
  }
  if ((record.version === MAPPED_RECORD_VERSION || preparedSignatures.has(record))
    && preparedSignatures.get(record) !== recordSignature(record)) throw Error('history_review_record_changed');
}

export function historyBlockParameters({indexed = false} = {}) {
  const schema = {type: 'array', minItems: 1, maxItems: 64, items: {
    type: 'object', properties: {
      text: {type: 'string', minLength: 1, maxLength: 16000,
        description: 'One independently reviewable claim, qualified report, or inseparable explained deduction. Keep necessary assumptions and source qualification local; separate independently assessable assertions, not by paper headings. A block may span sentences. A separate source-availability boundary cannot repair false attribution in another block. For a comparison or parallel findings, default to a compact Markdown table plus explanatory prose, unless prose is clearer or the user requests another format. Choose the layout before writing: if two or more items share meaningful comparison axes, lead with that comparison table instead of separate prose descriptions, then explain the differences. Keep the complete table in one block and support every factual cell with its references; do not invent missing values or merge unrelated claims. Derivations may use prose and LaTeX instead. Choosing prose instead of a table never lowers semantic sufficiency or warrants another attempt. The chosen layout must satisfy the author tool schema. No citation markers; the host adds them.'},
      kind: {type: 'string', enum: KINDS,
        description: 'source reports what the original says; deduction explains a calculation, comparison or clearly labeled new illustration from cited premises; boundary states a verified limit. A new worked example is not a quotation.'},
      references: {type: 'array', maxItems: 8, items: {type: 'object', properties: {
        source_id: {type: 'string'},
        evidence_ids: {type: 'array', minItems: 1, maxItems: 16, uniqueItems: true, items: {type: 'string'}},
      }, required: ['source_id', 'evidence_ids'], additionalProperties: false}},
    }, required: ['text', 'kind', 'references'], additionalProperties: false,
  }};
  if (indexed) {
    delete schema.items.properties.references;
    schema.items.properties.evidence_indices = {type: 'array', maxItems: 128, uniqueItems: true,
      description: 'Exact evidence_index values returned by successful evidence fetches in this request. The host preserves their original source and generation.',
      items: {type: 'integer', minimum: 0, maximum: 127}};
    const {evidence_indices, kind, text} = schema.items.properties;
    const parts = {...answerPartsSchema, description: text.description + ' ' + answerPartsSchema.description};
    schema.items.properties = {evidence_indices, kind, parts};
    schema.items.required = ['evidence_indices', 'kind', 'parts'];
  }
  return schema;
}

// Readback tools can replay a prior indexed model record without reauthoring its bytes.
export function decodeHistoryBlocks(blocks, availableEvidence) {
  return indexedHistoryBlocks(blocks, availableEvidence, null);
}

export function decodeAuthoredHistoryBlocks(blocks, availableEvidence, budget = presentationBudget(), version = 1) {
  if (version !== 1 && version !== 2) throw Error('history_presentation_version_invalid');
  const decoded = indexedHistoryBlocks(blocks, availableEvidence, budget, version);
  if (version === 1) checkPresentedAssembly(decoded.map(row => row.text).join('\n\n'));
  return decoded;
}

function indexedHistoryBlocks(blocks, availableEvidence, budget, version) {
  if (!Array.isArray(blocks) || blocks.length > 64) throw Error('history_blocks_invalid');
  return blocks.map(block => {
    if (!isRecord(block) || Object.keys(block).sort().join(',') !== (budget ? 'evidence_indices,kind,parts' : 'evidence_indices,kind,text')
      || !Array.isArray(block.evidence_indices) || block.evidence_indices.length > 128
      || new Set(block.evidence_indices).size !== block.evidence_indices.length
      || block.evidence_indices.some(index => !Number.isInteger(index) || index < 0 || index >= 128 || !availableEvidence[index])) {
      throw Error('history_block_reference_unobserved');
    }
    const refs = new Map();
    for (const index of block.evidence_indices) {
      const {source_id, evidence_id} = availableEvidence[index];
      if (!refs.has(source_id)) refs.set(source_id, []);
      refs.get(source_id).push(evidence_id);
    }
    const authored = version === 2 ? serializeMappedAnswerParts(block.parts, budget, 16000)
      : {text: budget ? serializeAnswerParts(block.parts, budget) : block.text};
    return {...authored, kind: block.kind,
      references: [...refs].map(([source_id, evidence_ids]) => ({source_id, evidence_ids}))};
  });
}

// Source-qualified references, not opaque model-generated claim ids, own citation identity.
export function prepareHistoryAnswer(blocks, {fetchedBySource, ledger, generations, presentationVersion = 1}) {
  if (!Array.isArray(blocks) || !blocks.length || blocks.length > 64) throw Error('history_blocks_invalid');
  if (![1, 2].includes(presentationVersion)) throw Error('history_presentation_version_invalid');
  const mapped = presentationVersion === 2;
  const references = [], known = new Map(), sourceCounts = new Map();
  const normalized = blocks.map((block, index) => {
    if (!isRecord(block) || Object.keys(block).sort().join(',') !== (mapped ? 'kind,layout,references,text' : 'kind,references,text')
      || typeof block.text !== 'string' || !block.text.trim() || block.text.length > 16000
      || unsafeString(block.text) || !KINDS.includes(block.kind)
      || !Array.isArray(block.references) || block.references.length > 8
      || [...block.text.matchAll(ID)].length) throw Error('history_block_invalid');
    const referenceIndices = [];
    for (const ref of block.references) {
      if (!isRecord(ref) || Object.keys(ref).sort().join(',') !== 'evidence_ids,source_id'
        || !Array.isArray(ref.evidence_ids) || !ref.evidence_ids.length || ref.evidence_ids.length > 16
        || new Set(ref.evidence_ids).size !== ref.evidence_ids.length) throw Error('history_block_reference_invalid');
      const generation = generations.get(ref.source_id);
      if (!generation) throw Error('history_source_generation_missing');
      for (const id of ref.evidence_ids) {
        const key = historyEvidenceKey(ref.source_id, id);
        if (!fetchedBySource.get(ref.source_id)?.has(id) || !isRecord(ledger.get(key))) {
          throw Error('history_block_reference_unobserved');
        }
        if (!known.has(key)) {
          known.set(key, references.length);
          references.push({source_id: ref.source_id, generation, evidence_id: id});
          sourceCounts.set(ref.source_id, (sourceCounts.get(ref.source_id) || 0) + 1);
        }
        const slot = known.get(key);
        if (!referenceIndices.includes(slot)) referenceIndices.push(slot);
      }
    }
    if (block.kind !== 'boundary' && !referenceIndices.length) throw Error('history_factual_block_uncited');
    return {index, text: block.text, kind: block.kind, reference_indices: referenceIndices,
      ...(mapped ? {layout: block.layout} : {})};
  });
  if (sourceCounts.size > 8 || [...sourceCounts.values()].some(count => count > 16)) throw Error('history_answer_sources_exceeded');
  const text = normalized.map(block => block.text).join('\n\n');
  if (Buffer.byteLength(text) > 60 * 1024) throw Error('history_answer_too_large');
  const citationMap = [...sourceCounts.keys()].map(source_id => ({source_id,
    evidence_ids: references.filter(ref => ref.source_id === source_id).map(ref => ref.evidence_id)}));
  if (mapped) {
    let start = 0;
    // Check global budgets on the complete assembly, including untouched originals after a repair.
    combineLayouts(text, normalized.map(block => {
      const entry = {start, text: block.text, layout: block.layout};
      start += block.text.length + 2;
      return entry;
    }));
  }
  const record = {version: mapped ? MAPPED_RECORD_VERSION : HISTORY_ANSWER_VERSION, draft_sha256: historyAnswerHash(text), blocks: normalized,
    references, citation_map: citationMap,
    evidence: references.map(ref => ({...ref, content: ledger.get(historyEvidenceKey(ref.source_id, ref.evidence_id))}))};
  const lineage = revisionLineage.get(blocks);
  if (mapped) preparedSignatures.set(record, recordSignature(record));
  if (lineage) {
    if (lineage.version !== record.version || lineage.assembled !== historyAnswerHash(JSON.stringify(blocks))) {
      throw Error('history_revision_lineage_invalid');
    }
    revisionLineage.set(record, {...lineage, prepared: recordSignature(record)});
  }
  return record;
}

// Models see the same fetched-evidence indexes during writing, correction and review.
// The canonical record and its independently checked citation bindings stay unchanged.
export function historyModelRecord(record, availableEvidence) {
  checkPreparedRecord(record);
  const key = ref => JSON.stringify([ref.source_id, ref.generation, ref.evidence_id]);
  const slots = new Map();
  const evidence = availableEvidence.map((row, evidence_index) => {
    if (!isRecord(row) || ![row.source_id, row.generation, row.evidence_id].every(value =>
      typeof value === 'string' && value.length) || slots.has(key(row))) {
      throw Error('history_review_evidence_identity_invalid');
    }
    slots.set(key(row), evidence_index);
    return {...row, evidence_index};
  });
  const {evidence: _duplicate, references, citation_map: _citations, blocks, ...body} = record;
  const projected = blocks.map(({reference_indices, ...block}) => ({...block,
    evidence_indices: reference_indices.map(index => {
      const ref = references[index];
      if (!ref || !slots.has(key(ref))) throw Error('history_review_evidence_unobserved');
      return slots.get(key(ref));
    })}));
  return {record: {...body, blocks: projected}, available_evidence: evidence};
}

export function historyMaterialRelations(graph) {
  const selected = new Set(graph?.selected_node_ids || []);
  const nodes = new Map((graph?.nodes || []).map(node => [node.id, node]));
  return (graph?.edges || []).flatMap((edge, edge_index) => selected.has(edge.source)
    && selected.has(edge.target) && new Set(edge.source_refs.map(ref => ref.source_id)).size > 1
    ? [{edge_index, source_refs: edge.source_refs, source_ids: [...new Set([
      ...edge.source_refs, ...(nodes.get(edge.source)?.source_refs || []), ...(nodes.get(edge.target)?.source_refs || []),
    ].map(ref => ref.source_id))]}] : []);
}

export function historyRecordReviewParameters(record, relations, researchSources) {
  const indices = record.blocks.map(block => block.index);
  const parameters = {type: 'object', properties: {
    quality: {type: 'string', enum: QUALITY},
    request_fulfilled: {type: 'boolean'}, requested_evidence_available: {type: 'boolean'},
    scope_proportionate: {type: 'boolean'}, explanation_complete: {type: 'boolean'},
    request_gap: {type: 'string', maxLength: 600,
      description: 'Exact requested reasoning absent from every passage, and whether the fetched premises permit it. Empty if none. Existing wrong or incomplete passages belong in their own defect, not here. No optional extensions or unavailable new facts.'},
    blocks: {type: 'array', minItems: indices.length, maxItems: indices.length, items: {
      type: 'object', properties: {
        index: {type: 'integer', enum: indices}, supported: {type: 'boolean'},
        original_source_met: {type: 'boolean'}, scope_appropriate: {type: 'boolean'},
        standalone: {type: 'boolean'},
        depends_on: {type: 'array', maxItems: indices.length, uniqueItems: true, items: {type: 'integer', enum: indices}},
        defect: {type: 'string', maxLength: 500},
      }, required: ['index', 'supported', 'original_source_met', 'scope_appropriate', 'standalone', 'depends_on', 'defect'], additionalProperties: false,
    }},
  }, required: ['quality', 'request_fulfilled', 'requested_evidence_available', 'scope_proportionate', 'explanation_complete', 'request_gap', 'blocks'], additionalProperties: false};
  if (relations) {
    parameters.properties.relation_checks = {type: 'array', minItems: relations.length, maxItems: relations.length,
      items: {type: 'object', properties: {
        edge_index: relations.length ? {type: 'integer', enum: relations.map(row => row.edge_index)} : {type: 'integer'},
        block_indices: {type: 'array', maxItems: indices.length, uniqueItems: true,
          items: {type: 'integer', enum: indices}},
        required_source_ids: {type: 'array', maxItems: 8, uniqueItems: true, items: {type: 'string'}},
      }, required: ['edge_index', 'block_indices', 'required_source_ids'], additionalProperties: false}};
    parameters.required.push('relation_checks');
  }
  if (researchSources) {
    parameters.properties.research_targets = {type: 'array', maxItems: Math.min(3, researchSources.length),
      items: {type: 'object', properties: {
        source_id: researchSources.length ? {type: 'string', enum: researchSources} : {type: 'string'},
        reason: {type: 'string', minLength: 1, maxLength: 300},
      }, required: ['source_id', 'reason'], additionalProperties: false}};
    parameters.required.push('research_targets');
  }
  return parameters;
}

// An empty observed domain has exactly one value; it needs no model-authored rows.
export function historyRecordReviewWire(record, relations, researchSources, requests) {
  const parameters = historyRecordReviewParameters(record, relations, researchSources);
  const fixed = [];
  if (Array.isArray(requests)) {
    parameters.properties = {request_coverage: {type: 'array', minItems: 1, maxItems: 12,
      description: 'Resolve the actual requested members and reasoning steps from the user turns before grading the draft. Map each indispensable part, not optional extensions.',
      items: {type: 'object', properties: {
        turn_indices: {type: 'array', minItems: 1, maxItems: requests.length, uniqueItems: true,
          items: {type: 'integer', enum: requests.map((_, index) => index)}},
        requirement: {type: 'string', minLength: 1, maxLength: 300},
        status: {type: 'string', enum: ['covered', 'missing', 'unavailable']},
        block_indices: {type: 'array', maxItems: record.blocks.length, uniqueItems: true,
          items: {type: 'integer', enum: record.blocks.map(block => block.index)}},
      }, required: ['turn_indices', 'requirement', 'status', 'block_indices'], additionalProperties: false}},
      constraint_checks: {type: 'array', maxItems: 12,
        description: 'Explicit whole-answer restrictions, separate from required explanatory content.',
        items: {type: 'object', properties: {
          turn_indices: {type: 'array', minItems: 1, maxItems: requests.length, uniqueItems: true,
            items: {type: 'integer', enum: requests.map((_, index) => index)}},
          requirement: {type: 'string', minLength: 1, maxLength: 300},
          status: {type: 'string', enum: ['satisfied', 'violated']},
          effect: {type: 'string', enum: ['passage_exclusion', 'answer_quality'],
            description: 'passage_exclusion for content outside the permitted entities, source scope or explicitly excluded subject; answer_quality for presentation, repetition, organization or depth. Quality issues do not negate factual support or source attribution.'},
          block_indices: {type: 'array', maxItems: record.blocks.length, uniqueItems: true,
            items: {type: 'integer', enum: record.blocks.map(block => block.index)}},
        }, required: ['turn_indices', 'requirement', 'status', 'effect', 'block_indices'], additionalProperties: false}},
      ...parameters.properties};
    parameters.required.unshift('request_coverage', 'constraint_checks');
  }
  if (Array.isArray(relations)) {
    delete parameters.properties.relation_checks;
    parameters.required = parameters.required.filter(key => key !== 'relation_checks');
    parameters.properties.relation_bindings = {type: 'array', maxItems: 128, items: {
      type: 'object', properties: {
        edge_index: {type: 'integer', enum: relations.map(row => row.edge_index)},
        block_index: {type: 'integer', enum: record.blocks.map(block => block.index)},
        required_source_ids: {type: 'array', minItems: 2, maxItems: 8, uniqueItems: true,
          items: {type: 'string', enum: [...new Set(relations.flatMap(row => row.source_ids || row.source_refs.map(ref => ref.source_id)))]}},
      }, required: ['edge_index', 'block_index', 'required_source_ids'], additionalProperties: false,
    }};
    parameters.required.push('relation_bindings');
  }
  for (const [name, domain] of [['relation_bindings', relations], ['research_targets', researchSources]]) {
    if (!Array.isArray(domain) || domain.length) continue;
    delete parameters.properties[name];
    parameters.required = parameters.required.filter(key => key !== name);
    fixed.push(name);
  }
  return {parameters, decode(value) {
    if (!isRecord(value) || fixed.some(key => Object.hasOwn(value, key))
      || Object.hasOwn(value, 'relation_binding_version')
      || Object.hasOwn(value, 'source_binding_version') || Object.hasOwn(value, 'source_bindings')
      || (!Array.isArray(requests) && Object.hasOwn(value, 'constraint_checks'))
      || (Array.isArray(relations) && Object.hasOwn(value, 'relation_checks'))) throw Error('history_record_review_invalid');
    const decoded = {...value, ...Object.fromEntries(fixed.map(key => [key, []])),
      ...(Array.isArray(relations) ? {relation_binding_version: 2} : {})};
    if (Array.isArray(relations)) {
      if (!Array.isArray(decoded.relation_bindings) || decoded.relation_bindings.some(row =>
        !isRecord(row) || Object.hasOwn(row, 'assertion'))) throw Error('history_relation_review_invalid');
      // The immutable passage index already identifies the text; never ask the model to copy it.
      decoded.relation_bindings = decoded.relation_bindings.map(row => ({...row,
        assertion: record.blocks[row.block_index]?.text || ''}));
    }
    if (Array.isArray(requests)) {
      if (!Array.isArray(value.request_coverage)) throw Error('history_request_coverage_invalid');
      decoded.request_coverage = {context_sha256: historyAnswerHash(JSON.stringify(requests)),
        turn_count: requests.length, items: value.request_coverage};
      const checks = value.constraint_checks;
      if (!Array.isArray(checks) || checks.length > 12 || checks.some(row => !isRecord(row)
        || Object.keys(row).sort().join(',') !== (Object.hasOwn(row, 'effect')
          ? 'block_indices,effect,requirement,status,turn_indices' : 'block_indices,requirement,status,turn_indices')
        || (Object.hasOwn(row, 'effect') && !['passage_exclusion', 'answer_quality'].includes(row.effect))
        || typeof row.requirement !== 'string' || !row.requirement.trim() || row.requirement.length > 300
        || unsafeString(row.requirement) || !['satisfied', 'violated'].includes(row.status)
        || !Array.isArray(row.turn_indices) || !row.turn_indices.length
        || new Set(row.turn_indices).size !== row.turn_indices.length
        || row.turn_indices.some(index => !Number.isInteger(index) || index < 0 || index >= requests.length)
        || !Array.isArray(row.block_indices) || new Set(row.block_indices).size !== row.block_indices.length
        || row.block_indices.some(index => !Number.isInteger(index) || !record.blocks[index])
        || (row.status === 'violated' && !row.block_indices.length))) {
        throw Error('history_constraint_review_invalid');
      }
      // Valid locations on a satisfied restriction are diagnostics, never support or coverage.
      delete decoded.constraint_checks;
      const violations = checks.filter(row => row.status === 'violated');
      if (violations.length) {
        const valid = validateHistoryRecordReview(decoded, record, relations, researchSources, requests);
        if (valid !== true && valid !== 'history_record_review_contradiction') throw Error(valid);
        // Keep quality defects repairable without turning them into factual exclusion.
        // Captured older wire rows retain their original exclusion semantics.
        decoded.blocks = decoded.blocks.map(block => {
          const applicable = violations.filter(row => row.block_indices.includes(block.index));
          const notes = applicable.map(row => `Violated answer constraint: ${row.requirement}`);
          if (!notes.length) return block;
          const defect = [block.defect, ...notes].filter(Boolean).join(' ');
          return {...block, ...(applicable.some(row => row.effect !== 'answer_quality')
            ? {scope_appropriate: false} : {}),
            defect: defect.length <= 500 ? defect : block.defect.trim() ? block.defect : notes[0]};
        });
        decoded.request_fulfilled = false;
        if (violations.some(row => row.effect !== 'answer_quality')) decoded.scope_proportionate = false;
        if (decoded.quality === 'useful_complete') decoded.quality = 'useful_limited';
      }
    }
    if (decoded.quality === 'useful_complete' && parameters.required.every(key => Object.hasOwn(value, key))) {
      const preflight = validateHistoryRecordReview(decoded, record, relations, researchSources, requests);
      // Lower only the redundant grade; malformed certificates and every substantive finding stay unchanged.
      if (preflight === 'history_record_review_contradiction' || (preflight === true
        && (decoded.blocks.some(row => row.defect.trim())
          || decoded.request_coverage?.items.some(row => row.status !== 'covered')))) {
        decoded.quality = 'useful_limited';
      }
    }
    return decoded;
  }};
}

export function historyBodyReviewWire(record, sourceIds, researchIds, requests) {
  if (!Array.isArray(sourceIds) || new Set(sourceIds).size !== sourceIds.length
    || sourceIds.some(source => typeof source !== 'string' || !SOURCE_ID.test(source))
    || record.references.some(ref => !sourceIds.includes(ref.source_id))) throw Error('history_source_review_invalid');
  const sources = new Set(sourceIds);
  const base = historyRecordReviewWire(record, undefined, researchIds, requests);
  const parameters = structuredClone(base.parameters);
  parameters.properties.blocks.items.properties.original_source_met.description =
    'Passage attribution only: true for an accurately attributed original or secondary report. False for presenting a secondary report as direct original verification. A missing-original notice need not repeat in each accurately attributed passage; original availability and its explanation remain separate request-coverage requirements. A disclaimer never supplies factual support or repairs false attribution.';
  if (sources.size) {
    parameters.properties.blocks.items.properties.required_source_ids = {
      type: 'array', minItems: 0, maxItems: 8, uniqueItems: true, items: {type: 'string', enum: [...sources]},
      description: 'Exact observed source ids supplying this passage\'s indispensable premises, including declared dependency blocks. A paper mentioning another paper does not itself require that original. A cited source-attribution boundary binds the containing reporting document; only an uncited nonfactual boundary with no source premise uses an empty list. Citation presence alone never establishes support.',
    };
    parameters.properties.blocks.items.required.push('required_source_ids');
  }
  return {parameters, decode(value) {
    if (!isRecord(value) || ['source_binding_version', 'source_bindings', 'relation_binding_version',
      'relation_bindings', 'relation_checks'].some(key => Object.hasOwn(value, key))
      || !Array.isArray(value.blocks)) throw Error('history_record_review_invalid');
    const bindings = [];
    const blocks = value.blocks.map(row => {
      if (!isRecord(row) || (sources.size ? !Object.hasOwn(row, 'required_source_ids')
        : Object.hasOwn(row, 'required_source_ids'))) throw Error('history_source_review_invalid');
      const {required_source_ids: required = [], ...block} = row;
      if (!Array.isArray(required) || required.length > 8 || new Set(required).size !== required.length
        || required.some(source => !sources.has(source))) throw Error('history_source_review_invalid');
      if (required.length) bindings.push({block_index: row.index,
        assertion: record.blocks[row.index]?.text || '', required_source_ids: [...required]});
      return block;
    });
    const decoded = base.decode({...value, blocks});
    const preflight = validateHistoryRecordReview(decoded, record, undefined, researchIds, requests);
    if (preflight !== true) throw Error(preflight);
    // A missing binding can remove confidence in one passage, never supply its sources.
    for (const row of decoded.blocks) {
      if (!row.supported || !record.blocks[row.index].reference_indices.length
        || bindings.some(binding => binding.block_index === row.index)) continue;
      const defect = [row.defect, 'Cited passage has no declared required source binding.'].filter(Boolean).join(' ');
      row.supported = false;
      row.defect = defect.length <= 500 ? defect : row.defect;
      decoded.request_fulfilled = false;
      decoded.explanation_complete = false;
      if (decoded.quality === 'useful_complete') decoded.quality = 'useful_limited';
    }
    Object.assign(decoded, {source_binding_version: 1, source_bindings: bindings});
    const valid = validateHistoryRecordReview(decoded, record, undefined, researchIds, requests);
    if (valid !== true) throw Error(valid);
    return decoded;
  }};
}

export function validateHistoryRecordReview(value, record, relations, researchSources, requests) {
  const booleans = ['request_fulfilled', 'requested_evidence_available', 'scope_proportionate', 'explanation_complete'];
  const keys = ['quality', ...booleans, 'blocks', ...(Object.hasOwn(value || {}, 'request_gap') ? ['request_gap'] : []),
    ...(Object.hasOwn(value || {}, 'relation_checks') ? ['relation_checks'] : []),
    ...(Object.hasOwn(value || {}, 'relation_binding_version') ? ['relation_binding_version'] : []),
    ...(Object.hasOwn(value || {}, 'relation_bindings') ? ['relation_bindings'] : []),
    ...(Object.hasOwn(value || {}, 'source_binding_version') ? ['source_binding_version'] : []),
    ...(Object.hasOwn(value || {}, 'source_bindings') ? ['source_bindings'] : []),
    ...(Object.hasOwn(value || {}, 'request_coverage') ? ['request_coverage'] : []),
    ...(Object.hasOwn(value || {}, 'research_targets') ? ['research_targets'] : [])];
  if (!isRecord(value) || Object.keys(value).sort().join(',') !== keys.sort().join(',')
    || !QUALITY.includes(value.quality) || booleans.some(key => typeof value[key] !== 'boolean')
    || (Object.hasOwn(value, 'request_gap') && (typeof value.request_gap !== 'string'
      || value.request_gap.length > 600 || unsafeString(value.request_gap)))
    || !Array.isArray(value.blocks) || value.blocks.length !== record.blocks.length) return 'history_record_review_invalid';
  const seen = new Set();
  for (const row of value.blocks) {
    if (!isRecord(row) || Object.keys(row).sort().join(',') !== 'defect,depends_on,index,original_source_met,scope_appropriate,standalone,supported'
      || !Number.isInteger(row.index) || !record.blocks[row.index] || seen.has(row.index)
      || ['supported', 'original_source_met', 'scope_appropriate', 'standalone'].some(key => typeof row[key] !== 'boolean')
      || typeof row.defect !== 'string' || row.defect.length > 500 || unsafeString(row.defect)
      || !Array.isArray(row.depends_on) || new Set(row.depends_on).size !== row.depends_on.length
      || row.depends_on.some(index => !Number.isInteger(index) || !record.blocks[index] || index === row.index)
      || ((!row.supported || !row.original_source_met || !row.scope_appropriate) && !row.defect.trim())) return 'history_record_review_invalid';
    seen.add(row.index);
  }
  if (requests || Object.hasOwn(value, 'request_coverage')) {
    const coverage = value.request_coverage;
    if (!isRecord(coverage) || Object.keys(coverage).sort().join(',') !== 'context_sha256,items,turn_count'
      || typeof coverage.context_sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(coverage.context_sha256)
      || !Number.isInteger(coverage.turn_count) || coverage.turn_count < 1 || coverage.turn_count > 25
      || (requests && (coverage.context_sha256 !== historyAnswerHash(JSON.stringify(requests))
        || coverage.turn_count !== requests.length))
      || !Array.isArray(coverage.items) || !coverage.items.length || coverage.items.length > 12
      || coverage.items.some(row => !isRecord(row)
        || Object.keys(row).sort().join(',') !== 'block_indices,requirement,status,turn_indices'
        || typeof row.requirement !== 'string' || !row.requirement.trim() || row.requirement.length > 300
        || unsafeString(row.requirement) || !['covered', 'missing', 'unavailable'].includes(row.status)
        || !Array.isArray(row.turn_indices) || !row.turn_indices.length
        || new Set(row.turn_indices).size !== row.turn_indices.length
        || row.turn_indices.some(index => !Number.isInteger(index) || index < 0 || index >= coverage.turn_count)
        || !Array.isArray(row.block_indices) || new Set(row.block_indices).size !== row.block_indices.length
        || row.block_indices.some(index => !Number.isInteger(index) || !record.blocks[index])
        || (row.status === 'covered' && !row.block_indices.length))
      || !coverage.items.some(row => row.turn_indices.includes(coverage.turn_count - 1))) return 'history_request_coverage_invalid';
  }
  if (Object.hasOwn(value, 'source_binding_version') || Object.hasOwn(value, 'source_bindings')) {
    if (value.source_binding_version !== 1
      || ['relation_binding_version', 'relation_bindings', 'relation_checks'].some(key => Object.hasOwn(value, key))
      || !Array.isArray(value.source_bindings) || value.source_bindings.length > record.blocks.length) return 'history_source_review_invalid';
    const seenBindings = new Set();
    for (const row of value.source_bindings) {
      if (!isRecord(row) || Object.keys(row).sort().join(',') !== 'assertion,block_index,required_source_ids'
        || !Number.isInteger(row.block_index) || !record.blocks[row.block_index] || seenBindings.has(row.block_index)
        || typeof row.assertion !== 'string' || !row.assertion.trim() || row.assertion.length > 16000
        || row.assertion !== record.blocks[row.block_index].text
        || !Array.isArray(row.required_source_ids) || !row.required_source_ids.length || row.required_source_ids.length > 8
        || new Set(row.required_source_ids).size !== row.required_source_ids.length
        || row.required_source_ids.some(source => typeof source !== 'string' || !SOURCE_ID.test(source))) return 'history_source_review_invalid';
      seenBindings.add(row.block_index);
    }
    if (value.blocks.some(row => row.supported === true && record.blocks[row.index].reference_indices.length
      && !seenBindings.has(row.index))) return 'history_source_review_invalid';
  } else if (Object.hasOwn(value, 'relation_binding_version') || Object.hasOwn(value, 'relation_bindings')) {
    if (value.relation_binding_version !== 2 || Object.hasOwn(value, 'relation_checks')
      || !Array.isArray(value.relation_bindings) || value.relation_bindings.length > 128) return 'history_relation_review_invalid';
    const seenBindings = new Set();
    for (const row of value.relation_bindings) {
      const relation = relations?.find(edge => edge.edge_index === row?.edge_index);
      const sources = relation && new Set(relation.source_ids || relation.source_refs.map(ref => ref.source_id));
      const key = JSON.stringify([row?.edge_index, row?.block_index]);
      if (!isRecord(row) || Object.keys(row).sort().join(',') !== 'assertion,block_index,edge_index,required_source_ids'
        || !Number.isInteger(row.edge_index) || row.edge_index < 0 || row.edge_index >= 128
        || (relations && !relation) || !Number.isInteger(row.block_index) || !record.blocks[row.block_index]
        || seenBindings.has(key) || typeof row.assertion !== 'string' || !row.assertion.trim()
        || row.assertion.length > 16000 || !record.blocks[row.block_index].text.includes(row.assertion)
        || !Array.isArray(row.required_source_ids) || row.required_source_ids.length < 2 || row.required_source_ids.length > 8
        || new Set(row.required_source_ids).size !== row.required_source_ids.length
        || row.required_source_ids.some(source => typeof source !== 'string' || !/^[A-Za-z0-9._-]{1,120}$/.test(source)
          || (sources && !sources.has(source)))) return 'history_relation_review_invalid';
      seenBindings.add(key);
    }
  } else if (relations || Object.hasOwn(value, 'relation_checks')) {
    const seenEdges = new Set();
    if (!Array.isArray(value.relation_checks) || value.relation_checks.length > 128
      || (relations && value.relation_checks.length !== relations.length)) return 'history_relation_review_invalid';
    for (const row of value.relation_checks) {
      const relation = relations?.find(edge => edge.edge_index === row?.edge_index);
      const sources = relation && new Set(relation.source_ids || relation.source_refs.map(ref => ref.source_id));
      if (!isRecord(row) || Object.keys(row).sort().join(',') !== 'block_indices,edge_index,required_source_ids'
        || !Number.isInteger(row.edge_index) || row.edge_index < 0 || row.edge_index >= 128
        || seenEdges.has(row.edge_index) || (relations && !relations.some(edge => edge.edge_index === row.edge_index))
        || !Array.isArray(row.block_indices) || row.block_indices.length > record.blocks.length
        || new Set(row.block_indices).size !== row.block_indices.length
        || row.block_indices.some(index => !Number.isInteger(index) || !record.blocks[index])
        || !Array.isArray(row.required_source_ids) || row.required_source_ids.length > 8
        || new Set(row.required_source_ids).size !== row.required_source_ids.length
        || row.required_source_ids.some(source => typeof source !== 'string' || !/^[A-Za-z0-9._-]{1,120}$/.test(source)
          || (sources && !sources.has(source)))
        || (row.block_indices.length ? row.required_source_ids.length < 2 : row.required_source_ids.length !== 0)) return 'history_relation_review_invalid';
      seenEdges.add(row.edge_index);
    }
  }
  if (researchSources || Object.hasOwn(value, 'research_targets')) {
    if (!Array.isArray(value.research_targets) || value.research_targets.length > 3
      || new Set(value.research_targets.map(row => row?.source_id)).size !== value.research_targets.length
      || value.research_targets.some(row => !isRecord(row) || Object.keys(row).sort().join(',') !== 'reason,source_id'
        || typeof row.source_id !== 'string' || !/^[A-Za-z0-9._-]{1,120}$/.test(row.source_id)
        || (researchSources && !researchSources.includes(row.source_id))
        || typeof row.reason !== 'string' || !row.reason.trim() || row.reason.length > 300 || unsafeString(row.reason))) {
      return 'history_record_review_invalid';
    }
  }
  if (value.quality === 'useful_complete' && (!booleans.every(key => value[key]) || value.request_gap?.trim()
    || value.research_targets?.length
    || value.blocks.some(row => !row.supported || !row.original_source_met || !row.scope_appropriate))) return 'history_record_review_contradiction';
  if (value.quality === 'scope_response' && (record.references.length
    || record.blocks.some(block => block.kind !== 'boundary') || value.requested_evidence_available)) return 'history_scope_review_invalid';
  return true;
}

// Coverage can preserve or lower a verdict, never authorize a claim or another review round.
export function enforceHistoryRequestCoverage(record, audit, requests) {
  if (validateHistoryRecordReview(audit, record, undefined, undefined, requests) !== true) {
    throw Error('history_request_coverage_invalid');
  }
  if (!audit.request_coverage) return audit;
  const checked = structuredClone(audit);
  for (const item of checked.request_coverage.items) {
    if (item.status === 'covered') continue;
    checked.request_fulfilled = false;
    checked.explanation_complete = false;
    if (checked.quality === 'useful_complete') checked.quality = 'useful_limited';
    if (item.status === 'unavailable') {
      checked.requested_evidence_available = false;
      continue;
    }
    if (item.block_indices.length) {
      for (const index of item.block_indices) {
        const block = checked.blocks.find(row => row.index === index);
        block.defect = [block.defect, `Missing requested explanation: ${item.requirement}`].filter(Boolean).join(' ').slice(0, 500);
      }
    } else {
      checked.request_gap = [checked.request_gap, item.requirement].filter(Boolean).join('; ').slice(0, 600);
    }
  }
  return checked;
}

// Only declared passage premises create source obligations; topology grants no support.
export function enforceHistoryRelationSupport(record, audit, relations) {
  if (validateHistoryRecordReview(audit, record, relations) !== true) throw Error('history_relation_review_invalid');
  const checked = structuredClone(audit);
  let missing = false;
  // Legacy certificates retain their original interpretation; new bindings are passage-local.
  const bodyBound = checked.source_binding_version === 1;
  const bindings = bodyBound ? checked.source_bindings.map(row => ({...row, block_indices: [row.block_index]}))
    : checked.relation_binding_version === 2
    ? checked.relation_bindings.map(row => ({...row, block_indices: [row.block_index]}))
    : checked.relation_checks;
  for (const binding of bindings) {
    for (const index of binding.block_indices) {
      const premises = new Set([index]);
      for (const premise of premises) for (const dependency of checked.blocks.find(row => row.index === premise).depends_on) {
        premises.add(dependency);
      }
      const refs = [...premises].flatMap(premise => record.blocks[premise].reference_indices.map(slot => record.references[slot]));
      // Historical graph anchors navigate; the new claim may cite different fetched original passages.
      if (binding.required_source_ids.every(source => refs.some(ref => ref.source_id === source))) continue;
      const row = checked.blocks.find(row => row.index === index);
      row.supported = false;
      const defect = bodyBound ? 'Body passage lacks exact cited support from a required source side.'
        : `Material relation at graph edge ${binding.edge_index} lacks exact cited support from a required source side.`;
      row.defect = `${row.defect ? `${row.defect} ` : ''}${defect}`.slice(0, 500);
      missing = true;
    }
  }
  if (missing) {
    checked.request_fulfilled = false;
    checked.explanation_complete = false;
    if (checked.quality === 'useful_complete') checked.quality = 'useful_limited';
  }
  return checked;
}

export function historyRecordDecision(record, audit, {allowSubset = false} = {}) {
  if (validateHistoryRecordReview(audit, record) !== true || audit.quality === 'unusable') return null;
  const safe = new Set(audit.blocks.filter(row => row.supported && row.original_source_met && row.scope_appropriate).map(row => row.index));
  let changed = true;
  while (changed) {
    changed = false;
    for (const row of audit.blocks) if (safe.has(row.index) && row.depends_on.some(index => !safe.has(index))) {
      safe.delete(row.index); changed = true;
    }
  }
  const complete = safe.size === record.blocks.length;
  if (!complete && !allowSubset) return null;
  const indices = record.blocks.filter(block => safe.has(block.index)
    && (complete || audit.blocks.find(row => row.index === block.index).standalone)).map(block => block.index);
  // Removing a non-standalone premise cannot leave its dependent conclusion behind.
  let kept = indices;
  while (true) {
    const next = kept.filter(index => audit.blocks.find(row => row.index === index).depends_on.every(dep => kept.includes(dep)));
    if (next.length === kept.length) break;
    kept = next;
  }
  // Delivery kind follows the reviewed record, not a second model quality classification.
  const scopeOnly = !record.references.length && record.blocks.every(block => block.kind === 'boundary');
  if (!kept.length || (!record.references.length && !scopeOnly)
    || (record.references.length && !kept.some(index => record.blocks[index].kind !== 'boundary'))) return null;
  return {indices: kept, status: scopeOnly ? 'scope_response'
    : complete && audit.quality === 'useful_complete' ? 'reviewed_complete' : 'reviewed_limited'};
}

// A partial patch does not erase negative findings about unchanged exact claims.
export function preserveHistoryUnchangedFindings(previous, previousAudit, record, audit, {fallback = false} = {}) {
  if (validateHistoryRecordReview(previousAudit, previous) !== true
    || validateHistoryRecordReview(audit, record) !== true) throw Error('history_record_review_invalid');
  // Reverse fallback projection matches exact claims, not forward replacement slots.
  const lineage = fallback ? null : revisionLineage.get(record);
  if (lineage && (lineage.previous !== recordSignature(previous) || lineage.prepared !== recordSignature(record))) {
    throw Error('history_revision_lineage_invalid');
  }
  const key = (value, block) => JSON.stringify([block.kind, block.text,
    block.reference_indices.map(index => value.references[index]).map(ref =>
      JSON.stringify([ref.source_id, ref.generation, ref.evidence_id])).sort()]);
  const positions = new Map();
  for (const block of record.blocks) {
    const signature = key(record, block);
    if (!positions.has(signature)) positions.set(signature, []);
    positions.get(signature).push(block.index);
  }
  const unchanged = new Map(previous.blocks.map(block => [block.index, positions.get(key(previous, block)) || []]));
  const checked = structuredClone(audit);
  for (const earlier of previousAudit.blocks) for (const index of unchanged.get(earlier.index)) {
    const current = checked.blocks.find(row => row.index === index);
    for (const flag of ['supported', 'original_source_met', 'scope_appropriate']) {
      if (!earlier[flag]) current[flag] = false;
    }
    const dependencies = earlier.depends_on.flatMap(dependency => lineage ? lineage.slots[dependency] : unchanged.get(dependency));
    current.depends_on = [...new Set([...current.depends_on, ...dependencies])].filter(dependency => dependency !== index);
    if ((lineage || fallback) && earlier.depends_on.some(dependency => {
      const matches = lineage ? lineage.slots[dependency] : unchanged.get(dependency);
      return !matches.length || matches.includes(index);
    })) {
      current.supported = false;
      if (!current.defect.trim()) current.defect = fallback
        ? 'A required premise is unavailable or collapses into this same claim in the fallback candidate.'
        : 'A required premise was removed or replaced by this same claim during correction.';
    }
    if (!earlier.supported || !earlier.original_source_met || !earlier.scope_appropriate) {
      current.defect = [current.defect, earlier.defect].filter(Boolean).join(' ').slice(0, 500);
    }
  }
  if (checked.blocks.some(row => !row.supported || !row.original_source_met || !row.scope_appropriate)) {
    checked.request_fulfilled = false;
    checked.explanation_complete = false;
    if (checked.quality === 'useful_complete') checked.quality = 'useful_limited';
  }
  return checked;
}

export function historyRevisionContract(record, audit, contentAudit = null) {
  checkPreparedRecord(record);
  const mapped = record.version === MAPPED_RECORD_VERSION;
  const previous = recordSignature(record);
  if (contentAudit !== null && validateHistoryRecordReview(contentAudit, record) !== true) {
    throw Error('history_record_review_invalid');
  }
  const correctionTargets = findings => {
    const affected = new Set(findings.blocks.filter(row => !row.supported || !row.original_source_met
      || !row.scope_appropriate || row.defect.trim()).map(row => row.index));
    let changed = true;
    while (changed) {
      changed = false;
      for (const row of findings.blocks) if (!affected.has(row.index) && row.depends_on.some(index => affected.has(index))) {
        affected.add(row.index); changed = true;
      }
    }
    return affected;
  };
  const affected = correctionTargets(audit);
  const contentTargets = contentAudit ? correctionTargets(contentAudit) : affected;
  // Mechanical citation failures cannot authorize rewriting semantically accepted prose.
  // A mixed or earlier negative finding still permits ordinary content correction.
  const referenceOnly = [...affected].filter(index => !contentTargets.has(index)).sort((a, b) => a - b);
  const append = record.blocks.length;
  // Legacy certificates keep their original contract; new ones authorize only a named missing explanation.
  const canAppend = !Object.hasOwn(audit, 'request_gap') || Boolean(audit.request_gap.trim());
  const allowed = [...affected].sort((a, b) => a - b).concat(canAppend ? [append] : []);
  const original = record.blocks.map(block => {
    const grouped = new Map();
    for (const slot of block.reference_indices) {
      const ref = record.references[slot];
      if (!grouped.has(ref.source_id)) grouped.set(ref.source_id, []);
      grouped.get(ref.source_id).push(ref.evidence_id);
    }
    return {text: block.text, kind: block.kind, ...(mapped ? {layout: block.layout} : {}),
      references: [...grouped].map(([source_id, evidence_ids]) => ({source_id, evidence_ids}))};
  });
  const known = record.blocks.map(block => block.index).concat(canAppend ? [append] : []);
  const select = value => {
    if (!isRecord(value) || Object.keys(value).join(',') !== 'edits' || !Array.isArray(value.edits)
      || !value.edits.length || value.edits.length > known.length) throw Error('history_revision_invalid');
    const seen = new Set(), selected = [];
    for (const edit of value.edits) {
      if (!isRecord(edit) || Object.keys(edit).sort().join(',') !== 'blocks,index'
        || !known.includes(edit.index) || seen.has(edit.index) || !Array.isArray(edit.blocks)
        || edit.blocks.length > 64) throw Error('history_revision_invalid');
      seen.add(edit.index);
      // Unaffected originals belong to the host, not to the proposed rewrite.
      if (allowed.includes(edit.index)) selected.push(edit);
    }
    if (!selected.length) throw Error('history_revision_missing_target');
    return selected;
  };
  return {allowed, required: [...affected], referenceOnly, append, select, presentationVersion: mapped ? 2 : 1,
    parameters: {type: 'object', properties: {edits: {type: 'array', minItems: 1,
      maxItems: known.length, items: {type: 'object', properties: {
        index: {type: 'integer', enum: known, description: 'Only authorized correction targets are applied; unaffected original passages are preserved by the host.'}, blocks: {...historyBlockParameters(), minItems: 0},
      }, required: ['index', 'blocks'], additionalProperties: false}}}, required: ['edits'], additionalProperties: false},
    assemble(value, {authored = false} = {}) {
      const edits = new Map(select(value).map(edit => [edit.index, edit.blocks]));
      const blocks = [], slots = [];
      for (const [index, block] of original.entries()) {
        let replacement = edits.has(index) ? edits.get(index) : [block];
        if (referenceOnly.includes(index) && edits.has(index)) {
          if (replacement.length > 1) throw Error('history_revision_reference_only');
          replacement = replacement.map(value => ({...block, references: value.references}));
        }
        slots.push(replacement.map((_, offset) => blocks.length + offset));
        blocks.push(...replacement);
      }
      blocks.push(...(edits.get(append) || []));
      if (blocks.some(block => Object.hasOwn(block, 'layout') !== mapped)) throw Error('history_presentation_version_invalid');
      if (authored && !mapped) checkPresentedAssembly(blocks.map(row => row.text).join('\n\n'));
      // Only this validated slot assembly can attach lineage; no public record fields carry it.
      revisionLineage.set(blocks, {previous, version: record.version, slots, assembled: historyAnswerHash(JSON.stringify(blocks))});
      return blocks;
    }};
}

// Revision references select existing exact fetched records; they never regenerate source/id strings.
export function historyRevisionWire(revision, availableEvidence) {
  const evidence = availableEvidence.map(({source_id, evidence_id}) => ({source_id, evidence_id}));
  const parameters = structuredClone(revision.parameters);
  const version = revision.presentationVersion;
  if (version !== 1 && version !== 2) throw Error('history_presentation_version_invalid');
  const item = parameters.properties.edits.items.properties.blocks.items;
  delete item.properties.references;
  item.properties.evidence_indices = {type: 'array', maxItems: 128, uniqueItems: true,
    items: evidence.length ? {type: 'integer', enum: evidence.map((_, index) => index)} : {type: 'integer'},
    ...(evidence.length ? {} : {maxItems: 0})};
  const {kind, parts} = historyBlockParameters({indexed: true}).items.properties;
  item.properties = {evidence_indices: item.properties.evidence_indices, kind, parts};
  item.required = ['evidence_indices', 'kind', 'parts'];
  return {parameters, evidence,
    assemble(value) {
      if (!isRecord(value) || !Array.isArray(value.edits)) throw Error('history_revision_invalid');
      const tagged = Object.hasOwn(value, 'answer_presentation_version');
      if (tagged && value.answer_presentation_version !== version) {
        throw Error('history_presentation_version_invalid');
      }
      if (Object.keys(value).length !== (tagged ? 2 : 1)) throw Error('history_revision_invalid');
      const budget = presentationBudget();
      const edits = revision.select({edits: value.edits}).map(edit => {
        if (!isRecord(edit) || !Array.isArray(edit.blocks)) throw Error('history_revision_invalid');
        try { return {...edit, blocks: decodeAuthoredHistoryBlocks(edit.blocks, evidence, budget, version)}; }
        catch { throw Error('history_revision_reference_invalid'); }
      });
      return revision.assemble({edits}, {authored: true});
    }};
}

export function renderHistoryRecord(record, decision, review) {
  checkPreparedRecord(record);
  let answer = '';
  const fragments = [];
  const blocks = [], sourceGenerations = {}, citations = new Map();
  for (const index of decision.indices) {
    const block = record.blocks[index];
    const refs = block.reference_indices.map(slot => record.references[slot]);
    // Public markers stay verbatim; ordered block references bind each occurrence to its source.
    const suffix = refs.map(ref => `[${ref.evidence_id}]`).join(' ');
    if (answer) answer += '\n\n';
    if (record.version === MAPPED_RECORD_VERSION) fragments.push({start: answer.length, text: block.text, layout: block.layout});
    const start = [...answer].length;
    answer += block.text;
    const end = [...answer].length;
    if (suffix) answer += ` ${suffix}`;
    blocks.push({start, end, kind: block.kind, text_sha256: historyAnswerHash(block.text),
      references: refs.map(({source_id, evidence_id}) => ({source_id, evidence_id}))});
    for (const ref of refs) {
      sourceGenerations[ref.source_id] = ref.generation;
      if (!citations.has(ref.source_id)) citations.set(ref.source_id, new Set());
      citations.get(ref.source_id).add(ref.evidence_id);
    }
  }
  if (Buffer.byteLength(answer) > 65536) throw Error('history_answer_too_large');
  const citation_map = [...citations].map(([source_id, ids]) => ({source_id, evidence_ids: [...ids]}));
  return {answer, citation_map, citation_ids: [...new Set(citation_map.flatMap(row => row.evidence_ids))],
    answer_record: {version: record.version, body_sha256: historyAnswerHash(answer),
      ...(record.version === MAPPED_RECORD_VERSION ? {answer_presentation: sealLayout(answer, combineLayouts(answer, fragments))} : {}),
      draft_sha256: record.draft_sha256, delivery_status: decision.status,
      source_generations: sourceGenerations, blocks,
      review: {quality: decision.status === 'scope_response' ? 'scope_response' : review.quality,
        retained_indices: decision.indices, original_block_count: record.blocks.length}}};
}
