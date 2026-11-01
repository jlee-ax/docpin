import {isRecord} from './docpin-client.js';
import {historyRevisionContract, validateHistoryRecordReview} from './history-answer.js';

const key = ref => JSON.stringify([ref.source_id, ref.generation, ref.evidence_id]);
const validRef = ref => isRecord(ref) && ['source_id', 'generation', 'evidence_id']
  .every(name => typeof ref[name] === 'string' && ref[name].length);

function evidenceDomain(evidence) {
  if (evidence == null || (Array.isArray(evidence) && !evidence.length)) return null;
  if (!Array.isArray(evidence) || evidence.length > 128) throw Error('support_usage_domain_invalid');
  const keys = evidence.map((ref, index) => {
    if (!validRef(ref) || (Object.hasOwn(ref, 'evidence_index') && ref.evidence_index !== index)) {
      throw Error('support_usage_domain_invalid');
    }
    return key(ref);
  });
  if (new Set(keys).size !== keys.length) throw Error('support_usage_domain_invalid');
  return keys;
}

function validateUsage(rows, indices, domain) {
  if (!Array.isArray(rows) || rows.length !== indices.length) throw Error('support_usage_invalid');
  const seen = new Set();
  return rows.map(row => {
    if (!isRecord(row) || Object.keys(row).sort().join(',') !== 'index,support_evidence_indices'
      || !indices.includes(row.index) || seen.has(row.index)
      || !Array.isArray(row.support_evidence_indices) || row.support_evidence_indices.length > 128
      || new Set(row.support_evidence_indices).size !== row.support_evidence_indices.length
      || row.support_evidence_indices.some(index => !Number.isInteger(index) || index < 0 || index >= domain.length)) {
      throw Error('support_usage_invalid');
    }
    seen.add(row.index);
    return {index: row.index, support_evidence_indices: [...row.support_evidence_indices]};
  });
}

// Fresh History review only; the canonical source and body decoder remains authoritative.
export function historySupportUsageWire(wire, record, availableEvidence) {
  const domain = evidenceDomain(availableEvidence);
  if (!domain) return {...wire, readUsage: () => null};
  const indices = record.blocks.map(block => block.index);
  const parameters = structuredClone(wire.parameters);
  const row = parameters.properties.blocks.items;
  if (Object.hasOwn(row.properties, 'support_evidence_indices')) throw Error('support_usage_wire_invalid');
  row.properties.support_evidence_indices = {type: 'array', minItems: 0,
    maxItems: domain.length, uniqueItems: true,
    items: {type: 'integer', enum: domain.map((_, index) => index)},
    description: 'Exact frozen fetched evidence_index values actually supplying this block\'s material premises, including declared dependency premises. Report actual use even outside attached citations. Optional background or counterevidence is not support. This fallible diagnostic never attaches citations or approves a passage.'};
  row.required.push('support_evidence_indices');
  const readUsage = value => {
    if (!isRecord(value) || !Array.isArray(value.blocks)) throw Error('support_usage_invalid');
    return validateUsage(value.blocks.map(row => {
      if (!isRecord(row)) throw Error('support_usage_invalid');
      return {index: row.index, support_evidence_indices: row.support_evidence_indices};
    }), indices, domain);
  };
  return {...wire, parameters, readUsage,
    decode(value) {
      readUsage(value);
      return wire.decode({...value, blocks: value.blocks.map(({support_evidence_indices: _usage, ...row}) => row)});
    }};
}

// Invoke after unchanged-finding/lineage preservation and before relation enforcement.
// A declaration cannot change body, citations, dependencies, source authority or budgets.
export function enforceUsage(record, audit, usage, availableEvidence) {
  const domain = evidenceDomain(availableEvidence);
  if (!domain) return audit;
  if (validateHistoryRecordReview(audit, record) !== true) throw Error('support_usage_review_invalid');
  const rows = validateUsage(usage, record.blocks.map(block => block.index), domain);
  const known = new Set(domain);
  if (!Array.isArray(record.references) || record.references.some(ref => !validRef(ref) || !known.has(key(ref)))
    || record.blocks.some(block => !Array.isArray(block.reference_indices)
      || block.reference_indices.some(index => !Number.isInteger(index) || !record.references[index]))) {
    throw Error('support_usage_record_invalid');
  }
  const checked = structuredClone(audit), findings = new Map(checked.blocks.map(row => [row.index, row]));
  for (const usageRow of rows) {
    const block = record.blocks[usageRow.index], row = findings.get(usageRow.index);
    const premises = new Set([block.index]);
    for (const index of premises) for (const dependency of findings.get(index).depends_on) premises.add(dependency);
    const closure = new Set([...premises].flatMap(index => record.blocks[index].reference_indices
      .map(slot => key(record.references[slot]))));
    const missing = usageRow.support_evidence_indices.filter(index => !closure.has(domain[index]));
    const emptyFactual = !usageRow.support_evidence_indices.length
      && (block.kind !== 'boundary' || block.reference_indices.length);
    if (!missing.length && !emptyFactual) continue;
    const note = missing.length
      ? `Support usage outside closure: ${JSON.stringify(missing)}. Fallible; no automatic citation.`
      : 'Missing factual support usage: []. Fallible; no automatic citation.';
    // A new diagnostic must not erase the independent reviewer's original defect.
    const combined = [row.defect, note].filter(Boolean).join(' ');
    if (combined.length <= 500) row.defect = combined;
    row.supported = false;
    checked.request_fulfilled = false;
    checked.explanation_complete = false;
    if (checked.quality === 'useful_complete') checked.quality = 'useful_limited';
  }
  if (validateHistoryRecordReview(checked, record) !== true) throw Error('support_usage_review_invalid');
  return checked;
}

// A proposed reference repair, never approval: the caller spends the existing
// correction allowance and independently reviews the complete assembly again.
export function historyReferenceRepair(record, audit, contentAudit, usage, availableEvidence) {
  if (!usage || !contentAudit || validateHistoryRecordReview(contentAudit, record) !== true
    || validateHistoryRecordReview(audit, record) !== true
    || contentAudit.quality !== 'useful_complete'
    || !contentAudit.request_fulfilled || !contentAudit.explanation_complete
    || !contentAudit.requested_evidence_available || !contentAudit.scope_proportionate
    || (contentAudit.request_gap || '').trim() || (audit.request_gap || '').trim()
    || contentAudit.research_targets?.length || audit.research_targets?.length
    || contentAudit.blocks.some(row => !row.supported || !row.original_source_met
      || !row.scope_appropriate || row.defect.trim())) return null;
  const domain = evidenceDomain(availableEvidence);
  if (!domain) return null;
  const rows = new Map(validateUsage(usage, record.blocks.map(block => block.index), domain)
    .map(row => [row.index, row.support_evidence_indices]));
  const contract = historyRevisionContract(record, audit, contentAudit);
  if (!contract.required.length || contract.allowed.includes(contract.append)
    || contract.required.some(index => !contract.referenceOnly.includes(index))) return null;
  const generations = new Map(record.references.map(ref => [ref.source_id, ref.generation]));
  const union = new Map();
  const collect = ref => {
    if (generations.has(ref.source_id) && generations.get(ref.source_id) !== ref.generation) return false;
    generations.set(ref.source_id, ref.generation);
    if (!union.has(ref.source_id)) union.set(ref.source_id, new Set());
    union.get(ref.source_id).add(ref.evidence_id);
    return union.size <= 8 && union.get(ref.source_id).size <= 16;
  };
  for (const ref of record.references) if (!domain.includes(key(ref)) || !collect(ref)) return null;
  const edits = [];
  for (const index of contract.required) {
    const block = record.blocks[index], used = rows.get(index);
    if (!used.length) return null;
    const refs = new Map(block.reference_indices.map(slot => [key(record.references[slot]), record.references[slot]]));
    const originalSize = refs.size;
    for (const slot of used) {
      const ref = availableEvidence[slot];
      if (!collect(ref)) return null;
      refs.set(key(ref), ref);
    }
    // Unchanged negative findings cannot be re-approved by a mechanical retry.
    if (refs.size === originalSize) return null;
    const grouped = new Map();
    for (const ref of refs.values()) {
      if (!grouped.has(ref.source_id)) grouped.set(ref.source_id, []);
      grouped.get(ref.source_id).push(ref.evidence_id);
    }
    edits.push({index, blocks: [{text: block.text, kind: block.kind,
      references: [...grouped].map(([source_id, evidence_ids]) => ({source_id, evidence_ids}))}]});
  }
  return contract.assemble({edits});
}
