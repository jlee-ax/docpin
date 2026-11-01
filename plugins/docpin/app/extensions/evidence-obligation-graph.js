const MAX_DERIVATIONS_PER_UNIT = 8;
const MAX_DESCRIPTION_CHARS = 320;

function unique(values) {
  return [...new Set(values)];
}

function sameSet(left, right) {
  return Array.isArray(left)
    && Array.isArray(right)
    && left.length === right.length
    && new Set(left).size === left.length
    && left.every((item) => right.includes(item));
}

export function relatedObligationIds(unit, ids) {
  const related = new Set(unit.obligations.map(item => item.id).filter(id => ids.includes(id)));
  let changed = true;
  while (changed) {
    const size = related.size;
    for (const derivation of unit.derivations || []) {
      if (derivation.depends_on.some(id => related.has(id))) {
        for (const id of derivation.depends_on) related.add(id);
      }
    }
    changed = related.size !== size;
  }
  return unit.obligations.map(item => item.id).filter(id => related.has(id));
}

export function isUnresolvedSupportBoundary(closureUnit, obligationIds, derivationIds = []) {
  return ["open", "contested"].includes(closureUnit?.state)
    && Array.isArray(obligationIds)
    && obligationIds.length > 0
    && new Set(obligationIds).size === obligationIds.length
    && Array.isArray(derivationIds)
    && derivationIds.length === 0
    && Array.isArray(closureUnit.unresolved_obligation_ids)
    && obligationIds.every((id) => closureUnit.unresolved_obligation_ids.includes(id));
}

export function normalizedDerivations(unit, unitIndex) {
  const obligations = Array.isArray(unit?.obligations) ? unit.obligations : [];
  const obligationIds = obligations.map((item) => item?.id);
  const raw = unit?.derivations === undefined ? [] : unit.derivations;
  if (!Array.isArray(raw) || raw.length > MAX_DERIVATIONS_PER_UNIT) return null;
  const normalized = [];
  for (const [derivationIndex, item] of raw.entries()) {
    const id = `unit-${unitIndex}-derivation-${derivationIndex}`;
    const description = typeof item?.description === "string" ? item.description.trim() : "";
    const dependsOn = Array.isArray(item?.depends_on) ? item.depends_on : [];
    if (
      item?.id !== id
      || !description
      || description.length > MAX_DESCRIPTION_CHARS
      || dependsOn.length < 1
      || dependsOn.length > obligationIds.length
      || unique(dependsOn).length !== dependsOn.length
      || dependsOn.some((dependencyId) => !obligationIds.includes(dependencyId))
    ) return null;
    normalized.push({ id, description, depends_on: [...dependsOn] });
  }
  return normalized;
}

export function derivationsFromSubmission(raw, unitIndex, obligationCount) {
  if (!Array.isArray(raw) || raw.length > MAX_DERIVATIONS_PER_UNIT) return null;
  const normalized = [];
  for (const [derivationIndex, item] of raw.entries()) {
    const description = typeof item?.description === "string" ? item.description.trim() : "";
    const indexes = Array.isArray(item?.depends_on_obligation_indexes)
      ? item.depends_on_obligation_indexes
      : [];
    if (
      !item
      || typeof item !== "object"
      || Array.isArray(item)
      || Object.keys(item).some((key) => !["description", "depends_on_obligation_indexes"].includes(key))
      || !description
      || description.length > MAX_DESCRIPTION_CHARS
      || indexes.length < 1
      || indexes.length > obligationCount
      || unique(indexes).length !== indexes.length
      || indexes.some((index) => !Number.isInteger(index) || index < 0 || index >= obligationCount)
    ) return null;
    normalized.push({
      id: `unit-${unitIndex}-derivation-${derivationIndex}`,
      description,
      depends_on: indexes.map((index) => `unit-${unitIndex}-obligation-${index}`),
    });
  }
  return normalized;
}

export function materializeDerivedObligations(unit, supportJoins, visualIds = new Set()) {
  const derivations = Array.isArray(unit?.derivations) ? unit.derivations : [];
  const joins = new Map(
    (Array.isArray(supportJoins) ? supportJoins : []).map((join) => [join.obligation_id, join]),
  );
  const derived = [];
  const unresolved = [];
  for (const derivation of derivations) {
    const dependencies = derivation.depends_on.map((id) => joins.get(id));
    if (dependencies.some((join) => !join)) {
      unresolved.push(derivation.id);
      continue;
    }
    const documentIds = unique(dependencies.flatMap((join) => join.document_ids));
    const externalIds = unique(dependencies.flatMap((join) => join.external_ids));
    derived.push({
      obligation_id: derivation.id,
      dependency_obligation_ids: [...derivation.depends_on],
      document_ids: documentIds,
      external_ids: externalIds,
      visual_ids: documentIds.filter((id) => visualIds.has(id)),
    });
  }
  return { derived, unresolved };
}

function derivationPartition(unit, closureUnit) {
  const planned = Array.isArray(unit?.derivations) ? unit.derivations : [];
  const derived = Array.isArray(closureUnit?.derived_obligations) ? closureUnit.derived_obligations : [];
  const unresolved = Array.isArray(closureUnit?.unresolved_derivation_ids)
    ? closureUnit.unresolved_derivation_ids
    : [];
  const plannedIds = planned.map((item) => item?.id);
  const derivedIds = derived.map((item) => item?.obligation_id);
  if (
    new Set(derivedIds).size !== derivedIds.length
    || new Set(unresolved).size !== unresolved.length
    || derivedIds.some((id) => unresolved.includes(id))
    || !sameSet([...derivedIds, ...unresolved], plannedIds)
    || (closureUnit?.state === "closed" && unresolved.length > 0)
  ) return null;
  return { planned, derived, unresolved, derivedIds };
}

export function resolvedDerivationIds(unit, closureUnit) {
  const partition = derivationPartition(unit, closureUnit);
  return partition ? [...partition.derivedIds] : null;
}

export function derivedObligationBindingIssue(unit, closureUnit, derivationIds) {
  const partition = derivationPartition(unit, closureUnit);
  if (!partition || !sameSet(derivationIds, partition.derivedIds)) return "derivation_binding_invalid";
  const { planned, derived, unresolved } = partition;
  const joins = (Array.isArray(closureUnit?.support_joins) ? closureUnit.support_joins : [])
    .filter((join) => !closureUnit.unresolved_obligation_ids?.includes(join.obligation_id));
  for (const item of planned) {
    const certificate = derived.find((candidate) => candidate?.obligation_id === item?.id);
    const dependencies = Array.isArray(item?.depends_on) ? item.depends_on : [];
    const dependencyJoins = dependencies.map((id) => joins.find((join) => join?.obligation_id === id));
    if (unresolved.includes(item?.id)) {
      if (certificate || dependencyJoins.every(Boolean)) return "derivation_binding_invalid";
      continue;
    }
    if (
      !certificate
      || dependencyJoins.some((join) => !join)
      || !sameSet(certificate.dependency_obligation_ids, dependencies)
    ) return "derivation_binding_invalid";
    const documentIds = unique(dependencyJoins.flatMap((join) => join.document_ids || []));
    const externalIds = unique(dependencyJoins.flatMap((join) => join.external_ids || []));
    if (!sameSet(certificate.document_ids, documentIds) || !sameSet(certificate.external_ids, externalIds)) {
      return "derivation_provenance_invalid";
    }
  }
  return null;
}

export function selectedDerivedObligationBindingIssue(
  unit,
  closureUnit,
  obligationIds,
  derivationIds,
  allowPartial = false,
) {
  const partition = derivationPartition(unit, closureUnit);
  const plannedObligationIds = Array.isArray(unit?.obligations)
    ? unit.obligations.map((item) => item?.id)
    : [];
  if (
    !partition
    || !Array.isArray(obligationIds)
    || !Array.isArray(derivationIds)
    || new Set(obligationIds).size !== obligationIds.length
    || new Set(derivationIds).size !== derivationIds.length
    || obligationIds.some((id) => !plannedObligationIds.includes(id))
    || derivationIds.some((id) => !partition.derivedIds.includes(id))
  ) return "derivation_binding_invalid";
  const fullIssue = derivedObligationBindingIssue(unit, closureUnit, partition.derivedIds);
  if (fullIssue) return fullIssue;
  for (const derivationId of derivationIds) {
    const derivation = partition.planned.find((item) => item?.id === derivationId);
    if (
      !derivation
      || (allowPartial
        ? !derivation.depends_on.some((dependencyId) => obligationIds.includes(dependencyId))
        : derivation.depends_on.some((dependencyId) => !obligationIds.includes(dependencyId)))
    ) return "derivation_binding_invalid";
  }
  return null;
}

export function derivedAnswerCoverageIssue(unit, closureUnit, bindings) {
  const resolved = resolvedDerivationIds(unit, closureUnit);
  if (!resolved) return "derivation_binding_invalid";
  for (const id of resolved) {
    const obligations = unique(bindings.filter(binding => binding.derivation_ids.includes(id))
      .flatMap(binding => binding.obligation_ids));
    const issue = selectedDerivedObligationBindingIssue(unit, closureUnit, obligations, [id]);
    if (issue) return issue;
  }
  return null;
}

export function claimSupportObligationIds(closureUnit, obligationIds, derivationIds) {
  return unique([...obligationIds, ...(closureUnit?.derived_obligations || [])
    .filter(item => derivationIds.includes(item.obligation_id))
    .flatMap(item => item.dependency_obligation_ids)]);
}

export function validReviewedObligationBinding(closureUnit, originalIds, revisedIds, matchedIds) {
  return Array.isArray(revisedIds) && revisedIds.length > 0
    && new Set(revisedIds).size === revisedIds.length
    && revisedIds.every(id => originalIds.includes(id) || (
      !closureUnit?.unresolved_obligation_ids?.includes(id)
      && closureUnit?.support_joins?.some(join => join.obligation_id === id
        && join.document_ids.some(evidenceId => matchedIds.includes(evidenceId)))
    ));
}

export function reviewedClaimSupportJoins(closureUnit, originalIds, derivationIds, revisedIds = null) {
  const original = claimSupportObligationIds(closureUnit, originalIds, derivationIds);
  const selected = claimSupportObligationIds(closureUnit, revisedIds || originalIds, derivationIds);
  // A reviewed paper-premise correction cannot expand external research authority.
  return (closureUnit?.support_joins || []).filter(join => selected.includes(join.obligation_id))
    .map(join => ({...join, external_ids: original.includes(join.obligation_id) ? join.external_ids : []}));
}

export function preservesAnswerBindings(before, after) {
  for (const unit of unique(before.map(claim => claim.request_unit))) {
    const original = before.filter(claim => claim.request_unit === unit);
    const revised = after.filter(claim => claim.request_unit === unit);
    for (const derivation of [null, ...unique(original.flatMap(claim => claim.derivation_ids || []))]) {
      const obligations = claims => claims
        .filter(claim => derivation === null || claim.derivation_ids?.includes(derivation))
        .flatMap(claim => claim.obligation_ids || []);
      const retained = new Set(obligations(revised));
      if (obligations(original).some(id => !retained.has(id))) return false;
    }
  }
  return true;
}
