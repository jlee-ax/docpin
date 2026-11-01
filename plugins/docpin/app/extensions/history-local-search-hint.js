import {isRecord, unsafeString} from './docpin-client.js';

export function historyLocalSearchHintWire(wire, requests) {
  if (!Array.isArray(requests) || !requests.length) return {...wire, readHint: () => null};
  const trustedRequests = [...requests];
  const parameters = structuredClone(wire.parameters);
  parameters.properties.local_search_hint = {type: 'array', maxItems: 1,
    description: 'Optional local discovery diagnostic for a missing or unavailable coverage item. Use [] when none. An exact trusted-user entity span suggests navigation only, never a source identity, evidence, approval or additional budget.',
    items: {type: 'object', properties: {
      turn_index: {type: 'integer', enum: trustedRequests.map((_, index) => index)},
      entity_span: {type: 'string', minLength: 1, maxLength: 80,
        description: 'Trimmed exact contiguous substring of that trusted user turn; no invented query, private material or line breaks.'},
      coverage_index: {type: 'integer', minimum: 0, maximum: 11},
    }, required: ['turn_index', 'entity_span', 'coverage_index'], additionalProperties: false}};
  parameters.required = [...parameters.required, 'local_search_hint'];
  const readHint = value => {
    if (!isRecord(value)) return null;
    if (!Object.hasOwn(value, 'local_search_hint')) return null;
    const hints = value.local_search_hint;
    if (!Array.isArray(hints) || hints.length > 1) return null;
    if (!hints.length) return null;
    const hint = hints[0];
    if (!isRecord(hint) || Object.keys(hint).sort().join(',') !== 'coverage_index,entity_span,turn_index'
      || !Number.isInteger(hint.turn_index) || hint.turn_index < 0 || hint.turn_index >= trustedRequests.length
      || typeof hint.entity_span !== 'string' || !hint.entity_span.length || hint.entity_span.length > 80
      || hint.entity_span !== hint.entity_span.trim()
      || /[\u0000-\u001F\u007F-\u009F\u2028\u2029]/.test(hint.entity_span) || unsafeString(hint.entity_span)
      || typeof trustedRequests[hint.turn_index] !== 'string'
      || !trustedRequests[hint.turn_index].includes(hint.entity_span)
      || !Number.isInteger(hint.coverage_index) || hint.coverage_index < 0 || hint.coverage_index > 11
      || !Array.isArray(value.request_coverage)) return null;
    const coverage = value.request_coverage[hint.coverage_index];
    if (!isRecord(coverage) || !['missing', 'unavailable'].includes(coverage.status)
      || !Array.isArray(coverage.turn_indices) || !coverage.turn_indices.includes(hint.turn_index)) {
      return null;
    }
    return {...hint};
  };
  return {...wire, parameters, readHint,
    decode(value) {
      if (!isRecord(value)) return wire.decode(value);
      const {local_search_hint: _hint, ...certificate} = value;
      // Discard invalid advice, not the independent certificate it accompanies.
      // The base decoder still rejects every malformed authority field.
      return wire.decode(certificate);
    }};
}
