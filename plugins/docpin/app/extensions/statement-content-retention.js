import assert from "node:assert/strict";
import {fixedExternalPlan, fixedExternalBindingsValid} from "./fixed-external-review.js";

// This preserves approved literal links, not paragraph support or explanation sufficiency.
export function directStatementContent(input, semantic, mathematical, acceptedSourceIds, rejectedStatementIds, retainedSegmentIds = null) {
  assert.ok(Array.isArray(rejectedStatementIds) && new Set(rejectedStatementIds).size === rejectedStatementIds.length
    && rejectedStatementIds.every(id => input.statements.some(row => row.id === id)), "statement_content_rejections_invalid");
  const plan = fixedExternalPlan(semantic, input);
  if (!plan) return null;
  assert.ok(fixedExternalBindingsValid(mathematical, input, plan), "statement_content_bindings_invalid");
  const body = input.base.exact_body;
  const parts = input.base.segments;
  if (retainedSegmentIds !== null) assert.ok(Array.isArray(retainedSegmentIds) && retainedSegmentIds.length > 0
    && new Set(retainedSegmentIds).size === retainedSegmentIds.length
    && retainedSegmentIds.every((id, index) => Number.isInteger(id) && parts.some(part => part.id === id)
      && (index === 0 || retainedSegmentIds[index - 1] < id)), "statement_content_segments_invalid");
  if (/\[(?:(?:doc|pg|sec|txt|eq|fig|tbl|cap|ref|unk)-\d{4,8}-[a-f0-9]{8}|web-[a-f0-9]{12})\]/.test(body)) return null;
  const bindings = input.statements.flatMap(statement => {
    if (retainedSegmentIds !== null && !retainedSegmentIds.includes(statement.segment_id)) return [];
    if (rejectedStatementIds.includes(statement.id)) return [];
    const targets = plan.targets.filter(target => target.statement_ids.includes(statement.id)
      && target.witness.use === "direct_fact" && target.source.support_scope === "direct"
      && acceptedSourceIds.includes(target.source.evidence_id)
      && mathematical.claims[statement.id]?.faithful === true
      && mathematical.fixed_external_bindings.judgments[target.id]?.supported === true
      && mathematical.fixed_external_bindings.judgments[target.id].statement_ids.includes(statement.id));
    if (!targets.length) return [];
    assert.equal(body.slice(statement.start, statement.end), statement.text, "statement_content_literal_invalid");
    return [{statement_id: statement.id, start: statement.start, end: statement.end,
      target_ids: targets.map(target => target.id),
      source_ids: [...new Set(targets.map(target => target.source.evidence_id))]}];
  });
  if (!bindings.length) return null;
  const render = (text, offset, rows) => {
    let value = text;
    for (const row of [...rows].reverse()) {
      const literal = body.slice(row.start, row.end), tail = literal.match(/\s*$/)[0].length;
      const position = row.end - offset - tail;
      value = value.slice(0, position) + " " + row.source_ids.map(id => `[${id}]`).join(" ") + value.slice(position);
    }
    return value;
  };
  const rendered = retainedSegmentIds === null || retainedSegmentIds.length === parts.length
    ? render(body, 0, bindings)
    : parts.filter(part => retainedSegmentIds.includes(part.id)).map(part => {
      assert.equal(body.slice(part.start, part.end), part.text, "statement_content_literal_invalid");
      return render(part.text, part.start, bindings.filter(row => row.start >= part.start && row.end <= part.end));
    }).join("\n\n");
  return {body: rendered, bindings, source_ids: [...new Set(bindings.flatMap(row => row.source_ids))]};
}
