import { containsUnsafeJson } from "./docpin-client.js";
import { LOCATOR_BOUNDS, proposeExternalDiscoveryLocators } from "./external-discovery-locator.js";

// These getters must expose host-certified request bindings, never document or Parent data.
export function createExternalDiscoveryRecovery({ childRunner, ctx, thinkingLevel,
  searchRequirements, externalEvidenceFocus, trustedRequestTexts } = {}) {
  const requirementsFor = (targets) => {
    if (!Array.isArray(targets) || !targets.length || targets.length > 24
      || new Set(targets).size !== targets.length || targets.some(id => typeof id !== "string" || !/^unit-\d+-obligation-\d+$/u.test(id))) return [];
    try {
      const texts = trustedRequestTexts(), focus = externalEvidenceFocus(), requirements = searchRequirements();
      if (!Array.isArray(texts) || !Array.isArray(focus) || !Array.isArray(requirements)
        || requirements.length > LOCATOR_BOUNDS.requirements) return [];
      const explicitIds = new Set(focus.flatMap(unit => (unit?.external_requirement === "explicit_source_required"
        || (unit?.external_requirement === "none" && unit?.capabilities?.external === true))
        && typeof unit.request_span === "string" && unit.request_span.trim()
        && texts.some(text => typeof text === "string" && text.includes(unit.request_span))
        ? (unit.obligations || []).filter(item => !Array.isArray(unit.external_obligation_ids)
          || unit.external_obligation_ids.includes(item.id)).map(item => item.id) : []));
      if (!targets.every(id => explicitIds.has(id))) return [];
      return requirements.filter(item => Array.isArray(item?.obligation_ids)
        && item.obligation_ids.some(id => targets.includes(id))
        && [["naming_spans", 4, 60], ["source_identity_spans", 2, 60], ["resource_identity_spans", 2, 100]]
          .every(([key, count, length]) => Array.isArray(item[key]) && item[key].length <= count
            && item[key].every(name => typeof name === "string" && name.trim() && name.length <= length
              && !/[\u0000-\u001f\u007f]/u.test(name) && !containsUnsafeJson({ name })
              && texts.some(text => typeof text === "string" && text.includes(name))))
        && item.naming_spans.length > 0 && item.source_identity_spans.length > 0)
        .map(({ naming_spans, source_identity_spans, resource_identity_spans }) => ({
          naming_spans: [...naming_spans], source_identity_spans: [...source_identity_spans],
          resource_identity_spans: [...resource_identity_spans],
        }));
    } catch { return []; }
  };
  return {
    requireActualQuery: ({ target_obligation_ids = [] } = {}) => requirementsFor(target_obligation_ids).length > 0,
    discoveryLocators: async ({ signal, public_query, search_observed, target_obligation_ids = [] } = {}) => {
      const requirements = requirementsFor(target_obligation_ids);
      return proposeExternalDiscoveryLocators({ childRunner, ctx, signal, thinkingLevel,
        authorized: requirements.length > 0, requirements, publicQuery: public_query, searchObserved: search_observed });
    },
  };
}
