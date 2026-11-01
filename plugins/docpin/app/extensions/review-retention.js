const record = value => value !== null && typeof value === "object" && !Array.isArray(value);
const segmentSetValid = ids => Array.isArray(ids) && ids.length <= 96
  && new Set(ids).size === ids.length && Array.from(ids).every(id => Number.isInteger(id) && id >= 0 && id < 96);

export function retentionContextSchema(segmentIds) {
  if (!segmentSetValid(segmentIds)) throw new Error("retention_segment_scope_invalid");
  return {type: "object", maxProperties: segmentIds.length,
    propertyNames: segmentIds.length ? {enum: segmentIds.map(String)} : {pattern: "^$"},
    additionalProperties: {type: ["array", "null"], maxItems: Math.max(0, segmentIds.length - 1),
      uniqueItems: true, items: {type: "integer", ...(segmentIds.length ? {enum: [...segmentIds]} : {})}}};
}

export function validRetentionContext(value, segmentIds) {
  return segmentSetValid(segmentIds) && record(value) && Object.keys(value).length <= segmentIds.length
    && Object.entries(value).every(([key, needed]) => segmentIds.some(id => String(id) === key)
      && (needed === null || Array.isArray(needed) && needed.length < Math.max(1, segmentIds.length)
        && new Set(needed).size === needed.length
        && Array.from(needed).every(id => Number.isInteger(id) && segmentIds.includes(id) && String(id) !== key)));
}

// Callers select eligible claims and bind both original audit receipts first.
export function retentionClosure(eligibleIds, semanticTable, mathTable, segmentIds) {
  if (!segmentSetValid(eligibleIds) || !segmentSetValid(segmentIds)
    || !eligibleIds.every(id => segmentIds.includes(id))
    || !validRetentionContext(semanticTable, segmentIds) || !validRetentionContext(mathTable, segmentIds)) return [];
  const kept = new Set(eligibleIds.filter(id => Object.hasOwn(semanticTable, id) && Object.hasOwn(mathTable, id)
    && Array.isArray(semanticTable[id]) && Array.isArray(mathTable[id])));
  let changed;
  do {
    changed = false;
    for (const id of kept) if ([...semanticTable[id], ...mathTable[id]].some(dependency => !kept.has(dependency))) {
      kept.delete(id); changed = true;
    }
  } while (changed);
  return segmentIds.filter(id => kept.has(id));
}
