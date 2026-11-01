import { createHash } from 'node:crypto';
import {mathematicalNegativeSettled} from './math-counterexample-validation.js';
import {sourceFacetRows} from './answer-review-wire.js';

export const answerHash = text => createHash('sha256').update(text, 'utf8').digest('hex');
export const ANSWER_BYTES = 65536;

export function mathematicalFindingUnverified(finding) {
  return finding?.faithful === false && finding.negative_basis === 'unverified';
}

export function mathematicalFindingContradicted(finding, {uncertaintyVerified = false} = {}) {
  // Old or malformed negative rows never gain the new uncertainty exemption.
  return finding?.negative_basis === 'contradicted'
    || finding?.faithful === false && !(uncertaintyVerified && mathematicalFindingUnverified(finding));
}

// Only the strict projection caller may supply its independently revalidated component.
function verifiedUncertainty(component, id, verifiedMath, reviewInput) {
  if (!verifiedMath || !mathematicalFindingUnverified(verifiedMath.value?.claims?.[id])
    || !mathematicalFindingUnverified(verifiedMath.review_observations?.claims?.[id])) return false;
  if (JSON.stringify(component) === JSON.stringify(verifiedMath)) return true;
  if (component.rejected !== true || ['answer_sha256', 'input_sha256', 'generation', 'review_context_sha256']
    .some(key => verifiedMath[key] === undefined || component[key] !== verifiedMath[key])
    || !/^[a-f0-9]{64}$/.test(component.submission_sha256 || '')) return false;
  if (verifiedMath.math_partition) return verifiedMath.math_partition.accepted.some(part => {
    const input = reviewInput?.input_sha256 === verifiedMath.input_sha256
      && reviewInput?.answer_sha256 === verifiedMath.answer_sha256 ? reviewInput : null;
    const raw = part.raw_value?.claims?.[id], facets = sourceFacetRows(raw?.source_comparison?.source_meaning, input);
    return part.native_submission_sha256 === component.submission_sha256
      && (mathematicalFindingUnverified(raw)
        || raw?.faithful === true && raw.negative_basis === 'none'
          && facets?.some(row => row?.status === 'unverified')
          && !facets.some(row => row?.status === 'contradicted'));
  });
  return verifiedMath.admitted_submission_sha256 === component.submission_sha256
    && verifiedMath.review_observations.submission_sha256 === component.submission_sha256;
}

export function authorPhaseOrder(job) {
  const calls = Array.isArray(job.calls) ? job.calls : [];
  const fresh = calls.findLastIndex(call => call?.stage === 'fresh_recovery');
  const local = calls.findLastIndex(call => call?.stage === 'local_correction');
  // Dispatch order establishes recency, never completion or review authority.
  return local >= 0 && fresh > local
    ? {initial: 0, local_revision: 1, fresh_recovery: 2}
    : {initial: 0, fresh_recovery: 1, local_revision: 2};
}

export function answerHasBlockingReview(job, text, {verifiedMath = null, reviewInput = null} = {}) {
  const digest = answerHash(text);
  const audits = (job.audits || []).filter(audit => audit.answer_sha256 === digest);
  const components = (job.quality_components || []).filter(audit => audit.answer_sha256 === digest);
  const semanticNegative = value => ['refusal', 'unusable'].includes(value?.quality)
    || value?.claims?.some(claim => claim.verdict === 'contradicted');
  return audits.some(audit => semanticNegative(audit.value)) || components.some(audit =>
    audit.role === 'semantic_reviewer' ? semanticNegative(audit.value)
      : audit.role === 'math_fidelity_reviewer'
        && Object.entries(audit.value?.claims || {}).some(([id, finding]) => !mathematicalNegativeSettled(audit, id, verifiedMath)
          && mathematicalFindingContradicted(finding,
          {uncertaintyVerified: verifiedUncertainty(audit, id, verifiedMath, reviewInput)})));
}

export function isSourceExcerpt(job, draft) {
  if (draft.origin) return draft.origin === 'source_excerpt';
  // Old checkpoints did not bind the fallback flag to a body. Only an exact
  // completed SDK emission can disambiguate those records without guessing.
  return Boolean(job.used_source_excerpt_fallback) && !(job.public_emissions || [])
    .some(item => ['initial', 'fresh_recovery'].includes(item.phase) && item.text === draft.text);
}

// SDK public text is recorded before formatting and review can fail. Only a
// completed author phase belongs here; research notes are never answer bodies.
export function recoverPublicAnswer(job, {validateBlindState} = {}) {
  const emissions = Array.isArray(job.public_emissions) ? job.public_emissions : [];
  const drafts = Array.isArray(job.bodies) ? job.bodies : [];
  let publicBlindBody = null;
  const state = job.fresh_recovery;
  if (!job.source_integrity_lost && state?.mode === 'blind' && [2, 3].includes(state.version)
    && state.proposal && state.rendered && typeof validateBlindState === 'function') {
    // Reuse the host's source-bound renderer validation without importing its caller.
    if (validateBlindState(job) !== state) throw new Error('blind_reconstruction_checkpoint_invalid');
    const proposal = JSON.parse(state.proposal.text);
    const native = Array.isArray(job.native_tools) ? job.native_tools : [];
    const submitted = native.some((end, index) => end?.tool === 'docpin_submit_reconstruction'
      && end.event === 'tool_execution_end' && end.status === 'complete'
      && typeof end.tool_call_id === 'string' && end.tool_call_id.length > 0
      && native.slice(0, index).some(start => start?.tool === end.tool
        && start.event === 'tool_execution_start' && start.tool_call_id === end.tool_call_id));
    if (proposal.schema_version === 2 && typeof proposal.answer === 'string'
      && state.proposal.text === JSON.stringify({schema_version: 2,
        input_sha256: proposal.input_sha256, answer: proposal.answer})
      && proposal.answer === state.rendered.text && submitted) publicBlindBody = state.rendered;
  }
  const candidates = [];
  for (const phase of ['initial', 'fresh_recovery']) {
    if (phase === 'fresh_recovery' && job.fresh_recovery?.mode === 'blind') continue;
    const text = emissions.filter(item => item?.phase === phase && typeof item.text === 'string')
      .map(item => item.text).join('\n\n');
    if (text.trim()) candidates.push({text, origin: `sdk_${phase}`, phase});
  }
  for (const draft of drafts) {
    const projection = job.fresh_recovery?.negative_projection;
    if (draft.sha256 === projection?.candidate?.sha256 && projection.status !== 'reviewed') continue;
    if (draft.phase === 'fresh_recovery' && job.fresh_recovery?.mode === 'blind'
      && (!publicBlindBody || draft.text !== publicBlindBody.text
        || draft.sha256 !== publicBlindBody.sha256)) continue;
    if (typeof draft?.text !== 'string' || !draft.text.trim()
      || draft.sha256 !== answerHash(draft.text)) continue;
    if (isSourceExcerpt(job, draft)) continue;
    const phase = draft.phase || candidates.find(item => item.text === draft.text)?.phase || 'local_revision';
    candidates.push({text: draft.text, origin: 'stored_draft', phase,
      derivedSubset: draft.origin === 'supported_subset'});
  }
  const phaseOrder = authorPhaseOrder(job);
  // A filtered fragment is useful only after its own review. If that review
  // fails, retain an intact eligible draft before falling back to a fragment.
  candidates.sort((left, right) => Number(Boolean(right.derivedSubset)) - Number(Boolean(left.derivedSubset))
    || (phaseOrder[left.phase] ?? 2) - (phaseOrder[right.phase] ?? 2));
  for (const candidate of candidates.reverse()) {
    const digest = answerHash(candidate.text);
    if (answerHasBlockingReview(job, candidate.text)) continue;
    if (Buffer.byteLength(candidate.text, 'utf8') > ANSWER_BYTES) continue;
    const {derivedSubset, ...retained} = candidate;
    return {...retained, sha256: digest};
  }
  return null;
}

export function unreviewedDelivery(job, candidate, warnings = []) {
  const projection = job.fresh_recovery?.negative_projection;
  if (!candidate || candidate.sha256 !== answerHash(candidate.text)
    || candidate.sha256 === projection?.candidate?.sha256 && projection.status !== 'reviewed'
    || !candidate.text.trim() || Buffer.byteLength(candidate.text, 'utf8') > ANSWER_BYTES
    || answerHasBlockingReview(job, candidate.text)
    || !job.request_id || !job.claim_id || !job.source_id || !job.generation)
    throw new Error('answer_delivery_identity_invalid');
  // A transport receipt confirms bytes and ownership, never semantic truth.
  return {
    request_id: job.request_id,
    claim_id: job.claim_id,
    status: 'processed',
    message: candidate.text,
    evidence_trace: {
      mode: 'evidence', source_id: job.source_id, artifact_generation: job.generation,
      sufficiency: 'processing_failed', selected_evidence_ids: [], citation_ids: [],
      external_citation_ids: [], external_sources: [],
      semantic_review: {performed: false, request_fulfilled: false,
        requested_evidence_available: false, evidence_supported: false,
        scope_proportionate: false, explanation_complete: false},
      claim_evidence_verified: false, request_fulfillment_verified: false,
      scope_audit_verified: false, finalization_observed: true,
      warnings: [...new Set(['semantic_reviewer_failed', ...warnings])].slice(0, 8),
    },
  };
}
