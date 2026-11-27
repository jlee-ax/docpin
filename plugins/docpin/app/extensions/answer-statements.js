import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {singleDollarMathEnd} from "../assets/chat-math.js";
import {reviewPresentationLayout} from "./review-presentation.js";

// Reuses the exact-coverage Intl.Segmenter contract from the isolated
// statement-review prototype; syntax protection follows math-presentation.js.
export function statementProtectedRanges(text, options = {}) {
  const layout = reviewPresentationLayout(options);
  if (layout !== undefined) {
    const {start = 0, body} = options, end = start + text.length;
    assert.ok(Number.isSafeInteger(start) && start >= 0 && body.slice(start, end) === text,
      "review_presentation_slice_invalid");
    if (!layout) return [];
    // A table protects its cells, spans and escapes as a single editing unit.
    const ranges = [...layout.tables, ...layout.spans].sort((a, b) => a.start - b.start || b.end - a.end);
    const result = [];
    for (const range of ranges) {
      if (range.start >= end || range.end <= start) continue;
      assert.ok(start <= range.start && range.end <= end, "review_presentation_structure_split");
      if (!result.length || result.at(-1).end <= range.start - start)
        result.push({start: range.start - start, end: range.end - start});
    }
    return result;
  }
  const ranges = [];
  for (let cursor = 0; cursor < text.length;) {
    const opener = ["```", "$$", "\\[", "\\(", "`"].find(value => text.startsWith(value, cursor));
    if (!opener) {
      const end = text[cursor] === "$" ? singleDollarMathEnd(text, cursor) : -1;
      if (end >= 0) {ranges.push({start: cursor, end: end + 1}); cursor = end + 1;}
      else cursor++;
      continue;
    }
    const closer = opener === "\\[" ? "\\]" : opener === "\\(" ? "\\)" : opener;
    const end = text.indexOf(closer, cursor + opener.length);
    if (end < 0) {cursor += opener.length; continue;}
    ranges.push({start: cursor, end: end + closer.length}); cursor = end + closer.length;
  }
  return ranges;
}
export function statementTargets(parts, options = {}) {
  const {joinLayoutBreaks = true, body} = options;
  const layout = reviewPresentationLayout(options);
  if (layout !== undefined) {
    let last = 0;
    for (const part of parts) {
      assert.ok(Number.isSafeInteger(part.start) && part.start >= last
        && body.startsWith(part.text, part.start), "review_presentation_slice_invalid");
      last = part.start + part.text.length;
    }
    if (layout) assert.ok([...layout.spans, ...layout.tables].every(range =>
      parts.some(part => part.start <= range.start && range.end <= part.start + part.text.length)),
    "review_presentation_structure_split");
  }
  const statements = [], segmenter = new Intl.Segmenter("und", {granularity: "sentence"});
  for (const part of parts) {
    const text = part.text, protectedRanges = layout === undefined ? statementProtectedRanges(text)
      : (layout?.spans ?? []).filter(range => part.start <= range.start && range.end <= part.start + text.length)
        .map(range => ({start: range.start - part.start, end: range.end - part.start}));
    let start = 0, cursor = 0, index = 0;
    for (const segment of segmenter.segment(text)) {
      assert.equal(segment.index, cursor);
      cursor += segment.segment.length;
      if (protectedRanges.some(range => range.start < cursor && cursor < range.end)) continue;
      // A layout break cannot detach a formula from its unfinished sentence.
      if (joinLayoutBreaks && cursor < text.length && /[\r\n]\s*$/.test(segment.segment)
        && !/[.!?。！？]["'’”\)\]}]*$/.test(text.slice(start, cursor).trimEnd())) continue;
      const statement = text.slice(start, cursor);
      statements.push({id: `${part.id}:${index++}`, segment_id: part.id, start: part.start + start,
        end: part.start + cursor, text: statement,
        sha256: createHash("sha256").update(statement).digest("hex")}); start = cursor;
    }
    assert.equal(start, text.length);
  }
  assert.ok(statements.length && statements.length <= 256, "answer_statement_bound");
  return statements;
}
