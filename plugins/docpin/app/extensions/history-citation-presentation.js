import {isRecord, unsafeString} from './docpin-client.js';
import {historyAnswerHash} from './history-answer.js';

const MAX_ROWS = 32;
const MAX_BYTES = 48 * 1024;
const key = ref => JSON.stringify([ref.source_id, ref.generation, ref.evidence_id]);
const text = (value, limit) => typeof value === 'string' && value.trim()
  && [...value].length <= limit && !unsafeString(value);

// Presentation is deliberately outside the verdict schema: malformed decoration
// must not spend a protocol recovery or change a negative/positive review.
export function historyCitationPresentationWire(wire) {
  const parameters = structuredClone(wire.parameters);
  parameters.properties.citation_explanations = {description:
    'Optional display-only array (or null), at most 32 entries. Each entry is {block_index, evidence_index, assertion, quote, kind, reason}. Use exact block.index and fetched evidence_index. assertion is an exact unique substring of that block (max 1200 characters, include table row labels when needed); quote is an exact substring of that fetched content.text or content.preview (max 1600). kind is direct_fact or derivation_premise, judged for THIS assertion and source, never copied from block kind. reason briefly explains the observable support relationship (max 240 characters), in the answer language, not private reasoning. Describe only supported claims; complementary premises do not individually prove the entire conclusion. Use only attached citations actually used as support. Do not invent quotes from pixel readings. Omit unavailable mappings. This field cannot approve a claim, change a verdict, or request a correction.'};
  return {...wire, parameters,
    instruction: [wire.instruction,
      'After deciding the unchanged review verdict, populate citation_explanations for the supported attached citations whose exact text is available, up to 32 mappings. Explain the source-to-assertion relationship you just checked; this is a user-visible source card, not another review or private reasoning. Quote a short exact passage from that fetched content.text or content.preview and an exact unique assertion substring from the block; for a table use its relevant row or cell, not the whole table when only one side is supported. Assign direct_fact only to what that source states, and derivation_premise when that source supplies a premise of the written inference. State each source\'s own contribution, not that every premise individually proves the conclusion. Do not skip these mappings merely because the answer is complete. Use null only when no trustworthy mapping is available; omit unreadable or unsupported pairs, never invent them. This display field cannot alter any verdict or trigger correction.',
    ].filter(Boolean).join('\n'),
    decode(value) {
      if (!isRecord(value)) return wire.decode(value);
      const {citation_explanations: _display, ...verdict} = value;
      return wire.decode(verdict);
    },
  };
}

// The provider requires a concrete schema; SDK admission remains permissive.
// Normalize only this optional decoration before the SDK validates that schema.
export function historyCitationSamplingParameters(parameters) {
  if (!Object.hasOwn(parameters?.properties || {}, 'citation_explanations')) return parameters;
  const fields = {
    block_index: {type: 'integer', minimum: 0},
    evidence_index: {type: 'integer', minimum: 0},
    assertion: {type: 'string', maxLength: 1200},
    quote: {type: 'string', maxLength: 1600},
    kind: {type: 'string', enum: ['direct_fact', 'derivation_premise']},
    reason: {type: 'string', maxLength: 240},
  };
  return {...parameters, properties: {...parameters.properties, citation_explanations: {
    ...parameters.properties.citation_explanations, type: ['array', 'null'], maxItems: MAX_ROWS,
    items: {type: 'object', properties: fields, required: Object.keys(fields), additionalProperties: false},
  }}};
}

export function prepareHistoryCitationArguments(value) {
  if (!isRecord(value) || !Object.hasOwn(value, 'citation_explanations')) return value;
  const rows = value.citation_explanations;
  const valid = Array.isArray(rows) && rows.length <= MAX_ROWS
    && Buffer.byteLength(JSON.stringify(rows)) <= MAX_BYTES;
  return {...value, citation_explanations: valid ? rows.filter(row => isRecord(row)
    && Object.keys(row).length === 6
    && Number.isSafeInteger(row.block_index) && row.block_index >= 0
    && Number.isSafeInteger(row.evidence_index) && row.evidence_index >= 0
    && ['direct_fact', 'derivation_premise'].includes(row.kind)
    && text(row.assertion, 1200) && text(row.quote, 1600) && text(row.reason, 240)) : null};
}

export function readHistoryCitationPresentation(value, record, audit, usage, evidence) {
  const rows = value?.citation_explanations;
  if (!Array.isArray(rows) || rows.length > MAX_ROWS
    || Buffer.byteLength(JSON.stringify(rows)) > MAX_BYTES) return [];
  const findings = new Map(audit.blocks.map(row => [row.index, row]));
  const used = new Map((usage || []).map(row => [row.index, row.support_evidence_indices]));
  const seen = new Set(), result = [];
  for (const row of rows) {
    if (!isRecord(row) || !Number.isSafeInteger(row.block_index) || row.block_index < 0
      || !Number.isSafeInteger(row.evidence_index) || row.evidence_index < 0
      || !['direct_fact', 'derivation_premise'].includes(row.kind)
      || !text(row.assertion, 1200) || !text(row.quote, 1600) || !text(row.reason, 240)) continue;
    const block = record.blocks[row.block_index], ref = evidence[row.evidence_index];
    const finding = findings.get(row.block_index);
    if (!block || !ref || !finding?.supported || !finding.original_source_met || !finding.scope_appropriate
      || !used.get(row.block_index)?.includes(row.evidence_index)
      || !block.reference_indices.some(index => key(record.references[index]) === key(ref))) continue;
    const sourceText = ref.content?.text || ref.content?.preview || '';
    const start = block.text.indexOf(row.assertion);
    if (start < 0 || block.text.indexOf(row.assertion, start + 1) !== -1
      || typeof sourceText !== 'string' || !sourceText.includes(row.quote)) continue;
    const entry = {block_index: block.index, block_sha256: historyAnswerHash(block.text),
      source_id: ref.source_id, generation: ref.generation, evidence_id: ref.evidence_id,
      source_text_sha256: historyAnswerHash(sourceText),
      assertion_range: [[...block.text.slice(0, start)].length, [...row.assertion].length],
      kind: row.kind, quote: row.quote, reason: row.reason};
    const identity = JSON.stringify(entry);
    if (seen.has(identity)) continue;
    seen.add(identity); result.push(entry);
  }
  return result;
}

export function projectHistoryCitationPresentation(rendered, decision, annotations) {
  if (!Array.isArray(annotations) || !annotations.length || annotations.length > MAX_ROWS) return null;
  const items = [], record = rendered.answer_record;
  let occurrence = 0;
  for (const [position, block] of record.blocks.entries()) {
    for (const ref of block.references) {
      const uses = annotations.filter(row => row.block_index === decision.indices[position]
        && row.block_sha256 === block.text_sha256 && row.source_id === ref.source_id
        && row.evidence_id === ref.evidence_id && row.generation === record.source_generations[ref.source_id])
        .slice(0, 4).map(row => ({kind: row.kind, quote: row.quote, reason: row.reason,
          assertion_range: [block.start + row.assertion_range[0], row.assertion_range[1]]}));
      if (uses.length) {
        const row = annotations.find(row => row.block_index === decision.indices[position]
          && row.source_id === ref.source_id && row.evidence_id === ref.evidence_id);
        items.push({occurrence, ...ref, generation: record.source_generations[ref.source_id],
          source_text_sha256: row.source_text_sha256, uses});
      }
      occurrence += 1;
    }
  }
  const presentation = {version: 1, body_sha256: record.body_sha256, items};
  return items.length && Buffer.byteLength(JSON.stringify(presentation)) <= MAX_BYTES ? presentation : null;
}
