import assert from "node:assert/strict";

const record = value => value !== null && typeof value === "object" && !Array.isArray(value);
const sameKeys = (value, keys) => record(value) && Object.keys(value).length === keys.length
  && keys.every(key => Object.hasOwn(value, key));

// Only explicit booleans in a complete host-known domain can become decisions.
export function citationDecisionJudgment(row, ids) {
  if (!Array.isArray(ids) || !sameKeys(row, ["statement_decisions", "issue"])
    || !sameKeys(row.statement_decisions, ids) || typeof row.issue !== "string" || row.issue.length > 600
    || !ids.every(id => typeof row.statement_decisions[id] === "boolean")) return null;
  const selected = ids.filter(id => row.statement_decisions[id]);
  return {supported: selected.length > 0, statement_ids: selected,
    issue: !selected.length && !row.issue.trim()
      ? "No statement binding was approved for this exact target." : row.issue};
}

// The caller supplies a cloned correction schema; never remove a required decision.
export function narrowTotalCitationDecisions(row, excluded) {
  const decisions = row?.properties?.statement_decisions;
  const ids = Object.keys(decisions?.properties || {});
  assert.ok(decisions?.type === "object" && decisions.additionalProperties === false
    && Array.isArray(decisions.required) && decisions.required.length === ids.length
    && ids.every(id => decisions.required.includes(id) && decisions.properties[id].type === "boolean")
    && Array.isArray(excluded) && excluded.length > 0 && new Set(excluded).size === excluded.length
    && excluded.every(id => ids.includes(id) && (!decisions.properties[id].enum
      || decisions.properties[id].enum.includes(false))), "math_partition_binding_exclusions_invalid");
  for (const id of excluded) decisions.properties[id].enum = [false];
}
