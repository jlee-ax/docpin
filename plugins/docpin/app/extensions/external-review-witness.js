const object = properties => ({type: "object", additionalProperties: false,
  properties, required: Object.keys(properties)});
const sameKeys = (value, keys) => value && typeof value === "object" && !Array.isArray(value)
  && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
const web = id => typeof id === "string" && id.startsWith("web-");

export const EXTERNAL_SOURCE_GUIDANCE = "External facts are limited to the accepted support_spans identified by external_span_table, independently of closure acceptance. Direct facts must follow those spans; valid deductions may go beyond their literal wording with explicit premises and reasoning. Orientation supports teaching/navigation, never factual or theorem premises. Titles, coverage items, prior review issues and unaccepted passages are not source facts. Preserve supported content and state unavailable limits; do not invent missing results or demand an unrequested full proof.";
export const EXTERNAL_WITNESS_GUIDANCE = "For every positive external assertion, nonempty external source_material and available-but-missing external explanation, independently select external_witnesses as {support_ref,use}. support_ref=wSOURCE.originalSPAN:OBLIGATION,OBLIGATION selects that exact original support_spans entry and only its table-listed allowed obligation indexes. Do not copy a quotation or select an expanded binding-row index. External source/obligation relations come only from these atoms; local_* fields select local support or uncited boundaries, never a second external binding. use=direct_fact reports the span's fact; derivation_premise supplies a premise of valid explicit reasoning; orientation is teaching/navigation only, never a factual or theorem premise. A derived result need not occur verbatim. Empty witnesses cannot certify a claim. For derivation premise availability only, the host also joins exact already-checked external_requirements witnesses from THIS submission to the frozen depends_on ids. Do not mark a premise unavailable merely because that receipt was not enumerated twice. This pool does not establish actual citation use, complete reasoning or faithfulness; independently judge every deduction and preserve genuine missing premises and negative findings. Conditional external eligibility is not a mandatory dependency when exact local evidence supplies the premise; explicit outside-source requirements and actually web-dependent claims still need support. An unavailable theorem elsewhere in the paper is not available support. Preserve supported explanation and unavailable limits, not missing-available invented results. Leave external source_material empty for irrelevance/redundancy and explain that judgment in issue. Preserve all independent negative judgments.";

// The caller has already checked each certificate against the exact record.
export function externalSpanTable(exactSources, authority) {
  return authority.flatMap(certificate => {
    if (!exactSources[certificate.source_id]) return [];
    return (certificate.support_bindings || []).flatMap(binding => binding.obligation_ids.map(obligation_id => ({
      evidence_id: certificate.source_id, obligation_id, span_index: binding.span_index,
      support_scope: certificate.support_scope, source_content_sha256: certificate.source_content_sha256,
    })));
  });
}

export const externalReviewEnabled = input => Array.isArray(input.base?.external_span_table);
export const requestedExternalObligations = input => [...new Set((input.base?.immutable_request_scope || [])
  .filter(unit => unit.external_requirement === "explicit_source_required")
  .flatMap(unit => unit.external_obligation_ids || []))].filter(id => input.obligationIds.includes(id));
export const externalObligationIds = input => [...new Set([
  ...requestedExternalObligations(input),
  ...(input.base?.external_span_table || []).map(row => row.obligation_id),
])].filter(id => input.obligationIds.includes(id));

export function externalDependencyIds(input, obligationIds, row, evidenceIds = row?.evidence_ids) {
  const localOnly = Array.isArray(evidenceIds) && evidenceIds.length > 0 && !row?.external_witnesses?.length
    && evidenceIds.every(id => !web(id) && input.base.exact_sources[id]?.available_content?.length);
  const external = externalObligationIds(input), required = requestedExternalObligations(input);
  return obligationIds.filter(id => external.includes(id) && (!localOnly || required.includes(id)));
}

export function externalDerivationDependencies(input, task, mathematical) {
  const row = mathematical?.derivations?.[task.id];
  const claims = (input.base.exact_statements || []).filter(statement => row?.segment_ids?.includes(statement.segment_id))
    .map(statement => mathematical?.claims?.[statement.id]).filter(Boolean);
  const policy = input.base.citation_policy, table = input.base.external_span_table || [];
  return task.depends_on.filter(obligationId => {
    // Availability and another dependency's selected web premise are not this dependency's support.
    const external_witnesses = [row, ...claims].flatMap(item => item?.external_witnesses || [])
      .filter(witness => table[witness.span_ref]?.obligation_id === obligationId);
    const joined = policy?.units.flatMap(unit => unit.support_joins
      .filter(join => join.obligation_id === obligationId).flatMap(join => join.document_ids)) || [];
    const evidenceIds = claims.flatMap(claim => (claim.evidence_ids || []).filter(id => !web(id)
      && (!policy || joined.includes(id) || (claim.supplementary_bindings || []).some(binding =>
        binding.obligation_id === obligationId && binding.evidence_id === id
        && input.base.supplementary_local_candidates?.bindings.some(candidate =>
          candidate.obligation_id === obligationId && candidate.evidence_id === id)))));
    return externalDependencyIds(input, [obligationId], {external_witnesses}, evidenceIds).length > 0;
  });
}

function unavailableExternalPremises(value, input, task) {
  if (!sameKeys(value?.external_requirements, externalObligationIds(input))) return [];
  return externalDerivationDependencies(input, task, value).filter(id => {
    const row = value.external_requirements[id];
    return sameKeys(row, ["available", "external_witnesses", "issue"]) && row.available === false
      && typeof row.issue === "string" && row.issue.length <= 600 && row.issue.trim()
      && externalWitnessesValid(row.external_witnesses, input, {obligationIds: [id]});
  });
}

// Navigation discharges availability only; mathematical premise callers keep it disabled.
export function sameAuditDependencyAvailable(value, input, obligationId, {navigation = false} = {}) {
  if (!sameKeys(value?.external_requirements, externalObligationIds(input))) return false;
  const row = value.external_requirements[obligationId];
  return sameKeys(row, ["available", "external_witnesses", "issue"]) && row.available === true
    && typeof row.issue === "string" && row.issue.length <= 600
    && externalWitnessesValid(row.external_witnesses, input,
      {obligationIds: [obligationId], requireObligations: [obligationId], allowOrientation: navigation
        && Array.isArray(row.external_witnesses) && row.external_witnesses.every(witness => witness?.use === "orientation")});
}

// Availability receipts are not the derivation's assertion/citation-use ledger.
export function externalDerivationPremisePool(value, input, task) {
  const frozen = (input.base?.immutable_request_scope || []).flatMap(unit => unit.derivations || [])
    .find(item => item.id === task?.id);
  if (!frozen || !Array.isArray(task.depends_on) || frozen.depends_on.length !== task.depends_on.length
    || frozen.depends_on.some((id, index) => id !== task.depends_on[index])) return [];
  return task.depends_on.flatMap(id => sameAuditDependencyAvailable(value, input, id)
    ? value.external_requirements[id].external_witnesses.map(witness => ({...witness})) : []);
}

// Routing observations only: they never fill a derivation's missing witnesses.
export function externalDerivationAvailability(value, input, task) {
  const result = {available_unwitnessed: [], unavailable: []};
  const witnesses = value?.derivations?.[task.id]?.external_witnesses;
  if (!externalReviewEnabled(input) || !sameKeys(value?.external_requirements, externalObligationIds(input))
    || !externalWitnessesValid(witnesses, input, {obligationIds: task.depends_on, allowOrientation: false})) return result;
  result.unavailable = unavailableExternalPremises(value, input, task);
  result.available_unwitnessed = externalDerivationDependencies(input, task, value).filter(id => {
    // Navigation receipts do not require a mathematical premise or route its insertion.
    return sameAuditDependencyAvailable(value, input, id)
      && !witnesses.some(witness => input.base.external_span_table[witness.span_ref].obligation_id === id);
  });
  return result;
}

// Unavailable or unwitnessed premises can only lower the redundant derivation flags.
export function projectExternalDerivationAvailability(value, input) {
  if (!externalReviewEnabled(input)) return value;
  let result = value;
  for (const unit of input.base.immutable_request_scope || []) for (const task of unit.derivations || []) {
    const row = value?.derivations?.[task.id];
    if (typeof row?.complete !== "boolean" || typeof row.premises_available !== "boolean"
      || typeof row.issue !== "string" || row.issue.length > 600
      || !row.complete && !row.premises_available
      || !externalWitnessesValid(row.external_witnesses, input,
        {obligationIds: task.depends_on, allowOrientation: false})) continue;
    const unavailable = unavailableExternalPremises(value, input, task);
    const missing = externalDerivationDependencies(input, task, value).filter(id =>
      !sameAuditDependencyAvailable(value, input, id, {navigation: true})
      && !row.external_witnesses.some(witness => input.base.external_span_table[witness.span_ref].obligation_id === id));
    if (!unavailable.length && !missing.length) continue;
    if (result === value) result = structuredClone(value);
    Object.assign(result.derivations[task.id], {complete: false, premises_available: false,
      issue: [row.issue, unavailable.length && "A planned external premise is unavailable in this same mathematical review.",
        missing.length && `Unverified external derivation dependencies: ${missing.join(", ")}.`]
        .filter(Boolean).join("; ").slice(0, 600)});
  }
  return result;
}

export function externalWitnessSchema(input) {
  const count = input.base.external_span_table.length;
  return {type: "array", maxItems: count, items: object({
    span_ref: {type: "integer", minimum: 0, maximum: Math.max(0, count - 1)},
    use: {type: "string", enum: ["direct_fact", "derivation_premise", "orientation"]},
  }), description: "Exact accepted-span witnesses; see the review witness policy."};
}

export function externalWitnessesValid(rows, input, {evidenceIds = null, obligationIds = null,
  requireSources = [], requireObligations = [], allowOrientation = true} = {}) {
  if (!externalReviewEnabled(input)) return rows === undefined;
  const table = input.base.external_span_table;
  if (!Array.isArray(rows) || rows.length > table.length || new Set(rows.map(row => row?.span_ref)).size !== rows.length)
    return false;
  const selected = [];
  for (const row of rows) {
    const entry = table[row?.span_ref];
    const span = entry && input.base.exact_sources[entry.evidence_id]?.record.support_spans?.[entry.span_index];
    if (!sameKeys(row, ["span_ref", "use"]) || !Number.isInteger(row.span_ref) || !entry
      || evidenceIds && !evidenceIds.includes(entry.evidence_id)
      || obligationIds && !obligationIds.includes(entry.obligation_id)
      || !["direct_fact", "derivation_premise", "orientation"].includes(row.use)
      || (entry.support_scope === "orientation") !== (row.use === "orientation")
      || !allowOrientation && row.use === "orientation"
      || typeof span !== "string" || !span.trim()) return false;
    selected.push(entry);
  }
  return requireSources.every(id => selected.some(row => row.evidence_id === id))
    && requireObligations.every(id => selected.some(row => row.obligation_id === id));
}

export function externalWitnessReferences(input) {
  const table = input.base.external_span_table || [], sources = [...new Set(table.map(row => row.evidence_id))];
  const spans = new Map();
  table.forEach((row, binding_ref) => {
    const span_identity = `w${sources.indexOf(row.evidence_id)}.${row.span_index}`;
    if (!spans.has(span_identity)) spans.set(span_identity, {span_identity, evidence_id: row.evidence_id,
      support_scope: row.support_scope, source_content_sha256: row.source_content_sha256, bindings: []});
    spans.get(span_identity).bindings.push({binding_ref, obligation_ref: input.obligationIds.indexOf(row.obligation_id)});
  });
  return [...spans.values()];
}

export function externalReviewPromptContext(base, input) {
  if (!externalReviewEnabled(input)) return base;
  const notes = value => {
    if (Array.isArray(value)) return value.map(notes);
    if (!value || typeof value !== "object") return value;
    return Object.fromEntries(Object.entries(value).map(([key, row]) =>
      [key, key === "external_witnesses" ? externalWitnessAtoms(row, input) : notes(row)]));
  };
  const result = {...base};
  if (Array.isArray(result.accepted_external_authority)) result.accepted_external_authority = result.accepted_external_authority
    .map(({support_spans, ...certificate}) => ({...certificate,
      support_spans_ref: ["exact_sources", certificate.source_id, "record", "support_spans"]}));
  for (const key of ["binding_repair", "prior_review_findings", "same_body_negative_review_notes"])
    if (result[key]) result[key] = notes(result[key]);
  return !Object.hasOwn(base, "external_span_table") ? result : {...result,
    external_span_table: externalWitnessReferences(input).map(({bindings, ...span}) =>
    ({...span, allowed_obligation_refs: bindings.map(binding => binding.obligation_ref)})),
  obligation_reference_table: input.obligationIds};
}

export function externalWitnessAtoms(rows, input) {
  if (!externalWitnessesValid(rows, input)) throw new Error("fixture_external_witness_unrepresentable");
  const spans = externalWitnessReferences(input), atoms = new Map();
  for (const witness of rows) {
    const span = spans.find(span => span.bindings.some(binding => binding.binding_ref === witness.span_ref));
    const id = `${span.span_identity}:${witness.use}`;
    if (!atoms.has(id)) atoms.set(id, {span, use: witness.use, refs: []});
    atoms.get(id).refs.push(span.bindings.find(binding => binding.binding_ref === witness.span_ref).obligation_ref);
  }
  return [...atoms.values()].map(({span, use, refs}) => ({support_ref: `${span.span_identity}:${refs.join(",")}`, use}));
}

export function externalReviewIssueBatch(issues) {
  if (!issues.length) return null;
  const result = {path: issues[0].path, conflict: issues[0].conflict, issues: [], truncated: false,
    instruction: EXTERNAL_WITNESS_GUIDANCE};
  for (const {instruction: ignored, ...issue} of issues) {
    result.issues.push(issue);
    if (result.issues.length > 128 || new TextEncoder().encode(JSON.stringify(result)).length > 24 * 1024) {
      result.issues.pop(); result.truncated = true; break;
    }
  }
  return result;
}

// Both selections must already be validated against this exact source table.
export function externalWitnessPairCompatible(left, right, input) {
  if (!Number.isInteger(left?.span_ref) || left.span_ref !== right?.span_ref) return false;
  const entry = input.base.external_span_table[left.span_ref];
  return entry?.support_scope === "direct"
    ? ["direct_fact", "derivation_premise"].includes(left.use) && ["direct_fact", "derivation_premise"].includes(right.use)
    : entry?.support_scope === "orientation" && left.use === "orientation" && right.use === "orientation";
}

export function externalReviewSchemas(schemas, input) {
  if (!externalReviewEnabled(input)) return schemas;
  const add = row => {
    row.properties.external_witnesses = externalWitnessSchema(input);
    row.required.push("external_witnesses");
  };
  add(schemas.semantic.properties.claims.items);
  for (const row of Object.values(schemas.mathematical.properties.claims.properties)) add(row);
  for (const [id, row] of Object.entries(schemas.semantic.properties.coverage.properties)) if (web(id)) add(row);
  const obligations = externalObligationIds(input);
  for (const id of obligations) add(schemas.semantic.properties.obligations.properties[id]);
  for (const item of input.sourceCoverage?.items || []) if (obligations.includes(item.obligation_id))
    add(schemas.semantic.properties.explanation_items.properties[item.id]);
  const requirements = Object.fromEntries(obligations.map(id => [id, object({
    available: {type: "boolean", description: "Whether exact accepted spans supply this obligation's material facts/premises. Not whether a known result exists elsewhere."},
    external_witnesses: externalWitnessSchema(input),
    issue: {type: "string", maxLength: 600},
  })]));
  schemas.mathematical.properties.external_requirements = object(requirements);
  schemas.mathematical.required.push("external_requirements");
  for (const unit of input.base.immutable_request_scope || []) for (const task of unit.derivations || [])
    if (task.depends_on.some(id => obligations.includes(id))) {
      const row = schemas.mathematical.properties.derivations.properties[task.id];
      add(row);
      row.properties.premises_available.description = "Judge local premises independently. A valid same-review external_requirements.available=false or a valid derivation witness subset missing a required external dependency caps premises_available and complete to false. Availability=true never supplies a derivation witness or promotes completeness; invalid witnesses still reject the submission.";
    }
  return schemas;
}

// Return paths so the existing bounded correction can repair only invalid rows.
export function externalReviewIssues(value, input, mathematical = false) {
  if (!externalReviewEnabled(input)) return [];
  const issues = [], obligations = externalObligationIds(input);
  const check = (row, path, options) => {
    if (externalWitnessesValid(row?.external_witnesses, input, options)) return;
    const details = {};
    if (externalWitnessesValid(row?.external_witnesses, input)) {
      const selected = row.external_witnesses.map(witness => input.base.external_span_table[witness.span_ref]);
      for (const [kind, required, field] of [["obligation", options.requireObligations, "obligation_id"],
        ["evidence", options.requireSources, "evidence_id"]]) if (required?.length) {
        details[`expected_${kind}_ids`] = [...new Set(required)];
        details[`selected_${kind}_ids`] = [...new Set(selected.map(entry => entry[field]))];
        details[`missing_${kind}_ids`] = required.filter(id => !selected.some(entry => entry[field] === id));
      }
    }
    issues.push({path: [...path, "external_witnesses"], conflict: "external_exact_span_witness_required",
      ...details, instruction: EXTERNAL_WITNESS_GUIDANCE});
  };
  if (mathematical) {
    for (const [id, row] of Object.entries(value?.claims || {})) check(row, ["claims", id], {
      evidenceIds: row?.evidence_ids || [], requireSources: row?.faithful ? (row.evidence_ids || []).filter(web) : [],
    });
    if (!sameKeys(value?.external_requirements, obligations)) issues.push({path: ["external_requirements"],
      conflict: "external_requirement_keys_invalid", instruction: EXTERNAL_WITNESS_GUIDANCE});
    else for (const [id, row] of Object.entries(value.external_requirements)) {
      check(row, ["external_requirements", id], {obligationIds: [id], requireObligations: row?.available ? [id] : []});
      if (typeof row?.available !== "boolean" || typeof row?.issue !== "string" || row.issue.length > 600
        || !row.available && !row.issue.trim()) issues.push({path: ["external_requirements", id],
        conflict: "external_requirement_invalid", instruction: EXTERNAL_WITNESS_GUIDANCE});
    }
    for (const unit of input.base.immutable_request_scope || []) for (const task of unit.derivations || []) {
      if (task.depends_on.some(id => obligations.includes(id))) {
        const row = value?.derivations?.[task.id];
        const unavailable = unavailableExternalPremises(value, input, task);
        if (unavailable.length && (row?.premises_available === true || row?.complete === true))
          issues.push({path: ["derivations", task.id, "premises_available"],
            conflict: "external_derivation_availability_conflict", unavailable_obligation_ids: unavailable,
            instruction: "Preserve the same mathematical review's unavailable external premise. The dependent planned derivation cannot be available or complete; do not invent support or change the dependency list."});
        check(row, ["derivations", task.id], {obligationIds: task.depends_on, allowOrientation: false,
          requireObligations: row?.premises_available || row?.complete ? externalDerivationDependencies(input, task, value)
            .filter(id => !sameAuditDependencyAvailable(value, input, id, {navigation: true})) : []});
      }
    }
    return issues;
  }
  for (const [index, row] of (Array.isArray(value?.claims) ? value.claims : []).entries()) check(row, ["claims", index], {
    evidenceIds: row?.evidence_ids || [], obligationIds: row?.obligation_ids || [],
    requireSources: ["supported", "conditional"].includes(row?.verdict) ? (row.evidence_ids || []).filter(web) : [],
    requireObligations: ["supported", "conditional"].includes(row?.verdict) && row?.support_type === "content"
      ? (row.obligation_ids || []).filter(id => requestedExternalObligations(input).includes(id)) : [],
  });
  for (const [id, row] of Object.entries(value?.coverage || {})) if (web(id)) check(row, ["coverage", id], {
    evidenceIds: [id], obligationIds: row?.obligation_ids?.length ? row.obligation_ids : null,
    requireSources: ["covered", "missing"].includes(row?.status)
      || typeof row?.source_material === "string" && row.source_material.trim() ? [id] : [],
  });
  for (const id of obligations) {
    const row = value?.obligations?.[id];
    check(row, ["obligations", id], {evidenceIds: row?.evidence_ids || [], obligationIds: [id],
      requireObligations: row?.availability === "available" ? externalDependencyIds(input, [id], row) : []});
  }
  for (const item of input.sourceCoverage?.items || []) if (obligations.includes(item.obligation_id)) {
    const row = value?.explanation_items?.[item.id];
    const parent = value?.obligations?.[item.obligation_id];
    check(row, ["explanation_items", item.id], {obligationIds: [item.obligation_id],
      requireObligations: row?.status !== "missing" ? [] : parent
        ? externalDependencyIds(input, [item.obligation_id], row, parent.evidence_ids)
        : requestedExternalObligations(input).filter(id => id === item.obligation_id)});
  }
  return issues;
}

// This is a bound audit observation, not an authority upgrade or proof engine.
export function externalFindingWitnesses(review, input, obligationId, rows) {
  if (!externalObligationIds(input).includes(obligationId)) return undefined;
  const mathematical = review.independent_math?.external_requirements?.[obligationId];
  if (mathematical?.available !== true || !externalWitnessesValid(rows, input,
    {obligationIds: [obligationId], requireObligations: [obligationId]})
    || !externalWitnessesValid(mathematical.external_witnesses, input,
      {obligationIds: [obligationId], requireObligations: [obligationId]})) return null;
  const agreed = rows.filter(row => mathematical.external_witnesses.some(other => externalWitnessPairCompatible(row, other, input)));
  return agreed.length ? agreed : null;
}
