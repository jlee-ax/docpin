import { containsUnsafeJson, unsafeString } from "./docpin-client.js";
import { normalizeComposerParts, serializeComposerParts } from "./math-presentation.js";

export function contextReferences(value) {
  if (!Array.isArray(value) || value.length > 2) return [];
  if (value.some((item) => !item || typeof item !== "object" || Array.isArray(item)
    || Object.keys(item).length !== 4 || typeof item.request_id !== "string" || !/^[A-Za-z0-9._-]{1,120}$/.test(item.request_id)
    || !["current", "other"].includes(item.document_context)
    || typeof item.request_text !== "string" || !item.request_text.trim() || item.request_text.length > 1600
    || typeof item.text !== "string" || !item.text.trim() || item.text.length > 4804
    || containsUnsafeJson(item))) return [];
  return value.map(({ request_id, document_context, request_text, text }) => ({ request_id, document_context, request_text, text }));
}

export function additionalContextGaps(packet) {
  const review = packet?.closure_review;
  const units = packet?.closure?.units;
  const plan = packet?.scope_plan;
  if (review?.accepted !== true || !Array.isArray(units) || !Array.isArray(plan)
    || !Array.isArray(review.units) || review.units.length !== units.length || plan.length !== units.length
    || review.units.some((item, index) => item?.request_unit !== index || item.valid !== true
      || item.issue !== "none" || item.recovery_action !== "none" || item.declared_state !== units[index]?.state)) return [];
  return review.units.flatMap((item, index) => {
    if (!["open", "contested"].includes(item.declared_state)) return [];
    const gaps = units[index]?.unresolved_obligation_ids;
    const obligations = plan[index]?.obligations;
    if (!Array.isArray(gaps) || !gaps.length || !Array.isArray(obligations)
      || gaps.some((id) => !obligations.some((obligation) => obligation.id === id))) return [];
    return [{ request_unit: index, obligation_indexes: obligations.flatMap((obligation, i) => gaps.includes(obligation.id) ? [i] : []) }];
  });
}

// Optional content must never make a valid main submission fail validation.
export function withoutAdditionalContext(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return value;
  const { additional_context: ignored, ...main } = value;
  return main;
}

export function bindAdditionalContext(value, packet) {
  const gaps = additionalContextGaps(packet);
  if (!gaps.length || !Array.isArray(value) || value.length > 2) return [];
  const bound = [];
  for (const item of value) {
    try {
      if (!item || typeof item !== "object" || Array.isArray(item)
        || Object.keys(item).some((key) => !["request_unit", "obligation_indexes", "parts"].includes(key))) continue;
      const gap = gaps.find((entry) => entry.request_unit === item.request_unit);
      const indexes = item.obligation_indexes;
      if (!gap || !Array.isArray(indexes) || !indexes.length || indexes.length > 8
        || new Set(indexes).size !== indexes.length || indexes.some((i) => !gap.obligation_indexes.includes(i))) continue;
      const text = serializeComposerParts(normalizeComposerParts(item.parts)).trim();
      if (!text || text.length > 1200 || containsUnsafeJson(text) || unsafeString(text)
        || /https?:\/\/|file:\/\/|\b(?:web-[0-9a-f]{12}|(?:doc|pg|sec|txt|eq|fig|tbl|cap|ref|unk)-\d{4,8}-[0-9a-f]{8})\b|<\/?[a-z][^>]*>/i.test(text)
        || bound.some((entry) => entry.text === text)) continue;
      bound.push({ request_unit: item.request_unit,
        obligation_ids: indexes.map((i) => packet.scope_plan[item.request_unit].obligations[i].id), text });
    } catch {
      // Invalid optional math or shape is omitted; the main answer still proceeds.
    }
  }
  return bound;
}

export function reviewedAdditionalContext(items, audit) {
  if (!Array.isArray(items) || !items.length || items.length > 2 || !Array.isArray(audit)
    || audit.length !== items.length || audit.some((item, index) => item?.index !== index
      || typeof item.accepted !== "boolean" || Object.keys(item).some((key) => !["index", "accepted"].includes(key)))) return [];
  return items.filter((_, index) => audit[index].accepted);
}

export const ADDITIONAL_CONTEXT_POLICY = "Optional Additional context is separate from the Evidence answer. The main blocks must still state every supported answer and remaining limitation honestly. Only for the supplied terminal gap indexes, you may add at most two short explanations (at most 1200 characters each) that materially help the user understand the unresolved part through general knowledge or an explicitly assumed illustration. When the user explicitly asks for general guidance despite missing source data, provide that guidance here if it can be correct and useful under these boundaries; a missing paper-specific value alone is not a reason to withhold an independent general explanation. Prefer omission to repetition or irrelevant background. This is not a second Quick answer. Respect the current intent and any source-only/no-speculation constraint. Do not reconstruct missing paper text, an unreadable equation, a specific value, an experiment, an author's position, a contested factual premise, or a missing external source. Do not claim a gap is resolved. Any assumptions and the difference from this paper's findings must be explicit in the explanation. No URLs, citations, document actions, tool calls, or purported search results. Valid derivations from accepted premises belong in the main answer, not here. Use the user's language. Submit optional additional_context as an array of {request_unit, obligation_indexes, parts}; parts use the same text/inline_math/display_math objects as main blocks. Omit the field or use [] when no explanation genuinely helps. External search has already run or exhausted its authorized recovery; this field cannot influence research or request sufficiency.";

export const ADDITIONAL_CONTEXT_REVIEW_POLICY = "Review the following optional Additional context separately; it is unverified general explanation, not evidence and not part of the main answer claims. For each item in order submit additional_context=[{index,accepted}]. Accept only when it materially helps the exact unresolved obligation, honors source-only constraints and the user's intent, is substantively correct, clearly states any hypothetical assumptions, stays consistent with the main answer, and neither repeats that answer nor invents missing paper-specific content, external support, or resolution of the gap. Check any math. Reject when those conditions are uncertain. Do not require fetched citations for a correct general explanation, but never use it to support main claims or improve main fulfillment/sufficiency. Reject an optional item independently without rejecting or revising a valid main answer. A missing or malformed optional audit discards all optional items.";
