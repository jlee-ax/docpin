import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {singleDollarMathEnd} from "../assets/chat-math.js";

// Reuses the exact-coverage Intl.Segmenter contract from the isolated
// statement-review prototype; syntax protection follows math-presentation.js.
export function statementProtectedRanges(text) {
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
export function statementTargets(parts, {joinLayoutBreaks = true} = {}) {
  const statements = [], segmenter = new Intl.Segmenter("und", {granularity: "sentence"});
  for (const part of parts) {
    const text = part.text, protectedRanges = statementProtectedRanges(text);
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
