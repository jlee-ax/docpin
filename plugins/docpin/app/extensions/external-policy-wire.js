export const EXTERNAL_POLICY_SOURCE_STRATEGIES = Object.freeze({
  none: "none",
  named_artifact: "canonical_then_relation",
  direct_support: "primary_relation_only",
  learning_orientation: "official_relation_only",
});

const REQUIREMENTS = ["none", "explicit_source_required", "prerequisite_if_gap"];
const VISUAL_DISPOSITIONS = ["required", "conditional", "not_needed"];
const UNIT_KEYS = ["external_requirement", "source_strategy", "external_obligation_ids",
  "boundary_choice", "visual_dispositions"];
// Host advertisement budget, not a provider guarantee; reject rather than prune legal choices.
export const MAX_EXTERNAL_POLICY_ADVERTISEMENT_BYTES = 512 * 1024;

function exactKeys(value, keys) {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    && [Object.prototype, null].includes(Object.getPrototypeOf(value))
    && Reflect.ownKeys(value).length === keys.length
    && keys.every(key => Object.hasOwn(value, key));
}

function splitsSurrogate(text, offset) {
  return offset > 0 && offset < text.length
    && text.charCodeAt(offset - 1) >= 0xd800 && text.charCodeAt(offset - 1) <= 0xdbff
    && text.charCodeAt(offset) >= 0xdc00 && text.charCodeAt(offset) <= 0xdfff;
}

// References name original request intervals, never model-authored quotations.
export function createExternalPolicyWire(requests, scopePlan, maxBoundaryChars = 900) {
  const current = Array.isArray(requests) ? requests.filter(item => item?.current === true) : [];
  if (current.length !== 1 || typeof current[0].text !== "string" || !current[0].text
    || !Array.isArray(scopePlan) || !scopePlan.length
    || !Number.isInteger(maxBoundaryChars) || maxBoundaryChars < 2 || maxBoundaryChars > 900) {
    throw new Error("external_policy_request_invalid");
  }
  const text = current[0].text;
  const units = structuredClone(scopePlan);
  const refs = new Map();
  const cuts = new Set([0, text.length]);
  const add = (id, start, end) => {
    if (end > start && end - start <= maxBoundaryChars
      && !splitsSurrogate(text, start) && !splitsSurrogate(text, end)) refs.set(id, {start, end});
  };
  add("request", 0, text.length);
  for (const [index, unit] of units.entries()) {
    const span = unit?.request_span;
    const start = typeof span === "string" && span ? text.indexOf(span) : -1;
    const ids = unit?.obligations?.map(item => item?.id);
    if (start < 0 || !Array.isArray(ids) || !ids.length || new Set(ids).size !== ids.length
      || ids.some(id => typeof id !== "string" || !/^unit-[0-9]+-obligation-[0-9]+$/.test(id))
      || !["evidence_or_grounded_correction", "direct_evidence_required"].includes(unit.resolution_mode)) {
      throw new Error("external_policy_request_invalid");
    }
    add(`unit-${index}`, start, start + span.length);
    for (const cut of [start, start + span.length]) {
      if (!splitsSurrogate(text, cut)) cuts.add(cut);
    }
  }
  const chunkSize = Math.floor(maxBoundaryChars / 2);
  const boundaries = [...cuts].sort((a, b) => a - b);
  let chunk = 0;
  for (let interval = 1; interval < boundaries.length; interval += 1) {
    for (let start = boundaries[interval - 1]; start < boundaries[interval];) {
      let end = Math.min(start + chunkSize, boundaries[interval]);
      if (splitsSurrogate(text, end)) end += end - start === 1 ? 1 : -1;
      add(`span-${chunk++}`, start, end);
      start = end;
    }
  }
  // Short clause aliases keep a source condition separate from adjacent private context.
  // Dense punctuation is grouped uniformly; the complete chunk partition remains available.
  const clauseEnds = [0, ...text.matchAll(/(?:[.!?;,:][ \t]+|[。！？；，：][ \t]*|\r\n|\r|\n)/g)].map(
    item => typeof item === "number" ? item : item.index + item[0].length);
  if (clauseEnds.at(-1) !== text.length) clauseEnds.push(text.length);
  const stride = Math.max(1, Math.ceil((clauseEnds.length - 1) / 128));
  for (let index = 0, clause = 0; index < clauseEnds.length - 1; index += stride) {
    const start = clauseEnds[index], end = clauseEnds[Math.min(index + stride, clauseEnds.length - 1)];
    if (text.slice(start, end).trim()) add(`clause-${clause++}`, start, end);
  }
  const intervals = new Map();
  for (const [startId, start] of refs) for (const [endId, end] of refs) {
    if (start.start > end.start || start.end > end.end || end.end - start.start > maxBoundaryChars) continue;
    const key = `${start.start}:${end.end}`;
    if (!intervals.has(key) && text.slice(start.start, end.end).trim()) {
      intervals.set(key, {start: start.start, end: end.end, startId, endId});
    }
  }
  const choices = units.map((unit, index) => {
    const atoms = new Map([["unit:none..none", {span: "", scope: "unit"}]]);
    const own = refs.get(`unit-${index}`);
    for (const interval of intervals.values()) {
      const span = text.slice(interval.start, interval.end);
      const endpoints = `${interval.startId}..${interval.endId}`;
      atoms.set(`request:${endpoints}`, {span, scope: "request"});
      if (unit.request_span.includes(span.trim())) {
        const unitEndpoints = own?.start === interval.start && own.end === interval.end
          ? `unit-${index}..unit-${index}` : endpoints;
        atoms.set(`unit:${unitEndpoints}`, {span, scope: "unit"});
      }
    }
    return atoms;
  });
  const properties = Object.fromEntries(units.map((unit, index) => {
    const ids = unit.obligations.map(item => item.id);
    return [`unit-${index}`, {
      type: "object",
      properties: {
        external_requirement: {type: "string", enum: [...REQUIREMENTS]},
        source_strategy: {
          type: "string", enum: Object.keys(EXTERNAL_POLICY_SOURCE_STRATEGIES),
          description: "none predicts no outside requirement; preserve any actual source restriction in boundary_choice. named_artifact resolves an exact externally named artifact; direct_support requires primary or issuer-official factual support, including official API behavior; learning_orientation is for learning paths, prerequisite maps or field orientation, not factual API claims.",
        },
        external_obligation_ids: {type: "array", maxItems: ids.length,
          items: {type: "string", enum: ids}},
        boundary_choice: {type: "string", enum: [...choices[index].keys()]},
        visual_dispositions: {type: "object", additionalProperties: false, required: ids,
          properties: Object.fromEntries(ids.map(id => [id, {type: "string", enum: [...VISUAL_DISPOSITIONS]}]))},
      },
      required: [...UNIT_KEYS], additionalProperties: false,
    }];
  }));
  const unitKeys = Object.keys(properties);
  const parameters = {type: "object", properties: {
    units: {type: "object", properties, required: unitKeys, additionalProperties: false},
  }, required: ["units"], additionalProperties: false};
  const boundaryCatalog = [...refs].map(([id, {start, end}]) => ({id, text: text.slice(start, end)}));
  const schemaBytes = Buffer.byteLength(JSON.stringify(parameters));
  const catalogBytes = Buffer.byteLength(JSON.stringify(boundaryCatalog));
  if (schemaBytes + catalogBytes > MAX_EXTERNAL_POLICY_ADVERTISEMENT_BYTES) {
    throw Object.assign(new Error("external_policy_advertisement_too_large"), {
      schema_bytes: schemaBytes, catalog_bytes: catalogBytes, limit_bytes: MAX_EXTERNAL_POLICY_ADVERTISEMENT_BYTES,
    });
  }

  function decode(submission) {
    if (!exactKeys(submission, ["units"]) || !exactKeys(submission.units, unitKeys)) return null;
    const decoded = [];
    for (const [index, planned] of units.entries()) {
      const unit = submission.units[`unit-${index}`];
      const ids = planned.obligations.map(item => item.id);
      if (!exactKeys(unit, UNIT_KEYS) || !REQUIREMENTS.includes(unit.external_requirement)
        || typeof unit.source_strategy !== "string"
        || !Object.hasOwn(EXTERNAL_POLICY_SOURCE_STRATEGIES, unit.source_strategy)
        || !Array.isArray(unit.external_obligation_ids)
        || new Set(unit.external_obligation_ids).size !== unit.external_obligation_ids.length
        || unit.external_obligation_ids.some(id => !ids.includes(id))
        || typeof unit.boundary_choice !== "string" || !choices[index].has(unit.boundary_choice)
        || !exactKeys(unit.visual_dispositions, ids)
        || ids.some(id => !VISUAL_DISPOSITIONS.includes(unit.visual_dispositions[id]))) return null;
      const boundary = choices[index].get(unit.boundary_choice);
      const checks = ids.map(id => ({obligation_id: id, disposition: unit.visual_dispositions[id]}));
      decoded.push({
        request_unit: index,
        resolution_mode: planned.resolution_mode,
        absence_disposition: planned.resolution_mode === "evidence_or_grounded_correction"
          ? "correction_fulfills_request" : "direct_evidence_absence_is_shortage",
        external_requirement: unit.external_requirement,
        source_strategy: EXTERNAL_POLICY_SOURCE_STRATEGIES[unit.source_strategy],
        external_obligation_ids: [...unit.external_obligation_ids],
        boundary_span: boundary.span, boundary_scope: boundary.scope,
        visual_required_obligation_ids: ids.filter(id => unit.visual_dispositions[id] === "required"),
        visual_conditional_obligation_ids: ids.filter(id => unit.visual_dispositions[id] === "conditional"),
        visual_fidelity_checks: checks,
      });
    }
    return {units: decoded};
  }
  return {parameters, boundaryCatalog, decode};
}
