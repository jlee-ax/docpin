import {isDeepStrictEqual} from "node:util";

const MAX_SELECTIONS = 6;
const MAX_EXCERPT_CHARS = 24_000;
export const MAX_EXTERNAL_FRAGMENT_CONTEXT_RANGES = MAX_SELECTIONS * 2;
const fail = () => {throw new Error("external_source_fragment_response_invalid");};
const hash = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
const fragmentId = value => typeof value === "string" && /^fragment-[a-f0-9]{12}$/.test(value);

function exactRead(read) {
  const {source, fragmentIds, snapshot} = read || {};
  if (!snapshot || typeof snapshot.path !== "string" || !snapshot.path || !hash(snapshot.sha256)
    || source?.ok !== true || typeof source.source_id !== "string" || !/^web-[a-f0-9]{12}$/.test(source.source_id)
    || !hash(source.source_content_sha256) || source.fragment_selection_applied !== true
    || !Array.isArray(fragmentIds) || !fragmentIds.length || fragmentIds.length > MAX_SELECTIONS
    || new Set(fragmentIds).size !== fragmentIds.length || !fragmentIds.every(fragmentId)
    || source.selected_fragment_count !== fragmentIds.length
    || typeof source.excerpt !== "string" || source.excerpt.length > MAX_EXCERPT_CHARS
    || !Array.isArray(source.fragment_spans) || source.fragment_spans.length !== fragmentIds.length) fail();
  const raw = Array.from(source.excerpt);
  if (raw.length > MAX_EXCERPT_CHARS) fail();
  let offset = 0;
  const fragments = source.fragment_spans.map((span, index) => {
    if (!span || typeof span !== "object" || Array.isArray(span) || Object.keys(span).length !== 6
      || Object.keys(span).some(key => !["fragment_id", "start", "end", "offset_unit", "page_start", "page_end"].includes(key))
      || span.fragment_id !== fragmentIds[index] || span.offset_unit !== "codepoint"
      || span.start !== offset || !Number.isInteger(span.end) || span.end <= offset || span.end > raw.length
      || !Number.isInteger(span.page_start) || !Number.isInteger(span.page_end)
      || span.page_start < 1 || span.page_end < span.page_start || span.page_end > 1_000_000) fail();
    const text = raw.slice(span.start, span.end).join(""), header = `[Page ${span.page_start}]\n`;
    const content = text.slice(header.length);
    if (!text.startsWith(header) || !content.trim() || Array.from(content).length > 4_000
      || (index < fragmentIds.length - 1 && raw.slice(span.end, span.end + 2).join("") !== "\n\n")) fail();
    offset = span.end + 2;
    return {span: {...span}, text};
  });
  if (offset - 2 !== raw.length) fail();
  return fragments;
}

// Both reads have already passed the native snapshot digest check. This join
// preserves their raw text and identities; only the later authority review judges support.
export function mergeExternalFragmentReads(first, refinement) {
  const initial = exactRead(first), incoming = exactRead(refinement);
  if (!isDeepStrictEqual(first.snapshot, refinement.snapshot)
    || ["source_id", "source_content_sha256", "display_url", "title", "source_format", "source_type", "page_count"]
      .some(key => !isDeepStrictEqual(first.source[key], refinement.source[key]))) fail();
  const byId = new Map(initial.map(fragment => [fragment.span.fragment_id, fragment]));
  for (const fragment of incoming) {
    const duplicate = byId.get(fragment.span.fragment_id);
    if (duplicate && (duplicate.text !== fragment.text
      || duplicate.span.page_start !== fragment.span.page_start || duplicate.span.page_end !== fragment.span.page_end)) fail();
  }
  const union = [...initial, ...incoming.filter(fragment => !byId.has(fragment.span.fragment_id))];
  const full = union.map(fragment => fragment.text).join("\n\n");
  // Preserve the original view when both fit; otherwise the final scout selection owns the budget.
  const ordered = full.length <= MAX_EXCERPT_CHARS && Array.from(full).length <= MAX_EXCERPT_CHARS
    ? union : [...incoming, ...initial];
  let excerpt = "", codepoints = 0;
  const spans = [], included = new Set();
  for (const fragment of ordered) {
    if (included.has(fragment.span.fragment_id)) continue;
    const size = Array.from(fragment.text).length, separator = spans.length ? "\n\n" : "";
    if (codepoints + separator.length + size > MAX_EXCERPT_CHARS
      || excerpt.length + separator.length + fragment.text.length > MAX_EXCERPT_CHARS) continue;
    const start = codepoints + separator.length;
    excerpt += separator + fragment.text;
    codepoints = start + size;
    spans.push({...fragment.span, start, end: codepoints});
    included.add(fragment.span.fragment_id);
  }
  if (!incoming.every(fragment => included.has(fragment.span.fragment_id))) fail();
  if (spans.length > MAX_EXTERNAL_FRAGMENT_CONTEXT_RANGES) fail();
  // Selection counters belong to each original read, not the assembled context.
  const {fragment_selection_applied, selected_fragment_count, ...source} = first.source;
  return {...source, excerpt, fragment_spans: spans};
}
