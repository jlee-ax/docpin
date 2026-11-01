import {historyAnswerHash} from './history-answer.js';
import {unsafeString} from './docpin-client.js';

// Retention is not semantic approval and cannot create citations or route memory.
export function retainedHistoryResult(answer, graphRevision, status, reason) {
  const reasons = {unreviewed: 'review_protocol_incomplete', source_extract: 'bounded_explanation_incomplete',
    navigation_summary: 'bounded_navigation_incomplete'};
  if (!Object.hasOwn(reasons, status) || reasons[status] !== reason || !answer?.trim()
    || Buffer.byteLength(answer) > 65536 || unsafeString(answer)
    || /\[(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}\]/i.test(answer)) {
    throw Error('history_retained_body_invalid');
  }
  return {ok: true, answer, history_trace: {mode: 'history', graph_revision: graphRevision,
    node_ids: [], source_ids: [], citation_map: [], citation_ids: [], sufficiency: 'insufficient',
    delivery_status: status,
    retention: {version: 1, body_sha256: historyAnswerHash(answer), reason},
    semantic_review: {performed: false, accepted: false, evidence_supported: false}}};
}

// Operational facts only: missing excerpts do not establish absence in the papers.
export function historyNavigationSummary(scope) {
  const count = value => Number.isSafeInteger(value) && value >= 0 ? value : 0;
  return `History search reached ${count(scope.observed_node_count)} knowledge nodes and fetched ${count(scope.fetched_record_count)} source records in this run. No readable original passage was retained for a source-checked explanation.\n\n`
    + 'This search result does not establish that the requested information is absent from the papers. The next research step is to inspect an original passage for the relevant concept, then develop the explanation from its stated conditions. No factual conclusion or verified citation has been created from this search alone.';
}

export function originalHistoryExtract(ledger) {
  const passages = [];
  for (const detail of ledger.values()) {
    const text = typeof detail.text === 'string' ? detail.text.trim() : '';
    if (!text || unsafeString(text) || Buffer.byteLength(text) > 16000
      || /\[(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}\]/i.test(text)
      || passages.includes(text)) continue;
    passages.push(text.split('\n').map(line => `> ${line}`).join('\n'));
    if (passages.length === 3) break;
  }
  return passages.join('\n\n');
}
