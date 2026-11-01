import {
  materializeDerivedObligations,
  normalizedDerivations,
} from "./evidence-obligation-graph.js";
import { containsUnsafeJson, unsafeString } from "./docpin-client.js";

export const SUPPORT_FACT_POLICY = "For each structured or external support join, preserve the source facts needed to fulfill that exact obligation in facts. Each fact contains a source-grounded statement, its material conditions or limitations (empty only if none), and only the exact joined evidence_ids establishing it. Preserve equations, numbers, quantifiers and source distinctions. Do not supply an answer, derivation, interpretation, instructions or a summary of unrelated material. Visual observations already retain exact certified content; do not transcribe them again. A boundary-only join records only what was established, never its unresolved premise.";

export function supportFactsParameters(allowedEvidenceIds = null) {
  return {
    type: "array", maxItems: 8,
    items: {
      type: "object", additionalProperties: false,
      properties: {
        statement: { type: "string", minLength: 1, maxLength: 1600 },
        conditions: { type: "string", maxLength: 800 },
        evidence_ids: { type: "array", minItems: 1, maxItems: 19, uniqueItems: true,
          items: allowedEvidenceIds === null
            ? { type: "string", pattern: "^(?:(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-[0-9]{4,8}-[0-9a-fA-F]{8}|web-[0-9a-fA-F]{12})$" }
            : { type: "string", enum: allowedEvidenceIds } },
      },
      required: ["statement", "conditions", "evidence_ids"],
    },
  };
}

const MAX_REQUEST_UNITS = 12;
const MAX_OBLIGATIONS_PER_UNIT = 8;
const MAX_GAP_CHARS = 640;
const OBLIGATION_ID_RE = /^unit-(\d+)-obligation-(\d+)$/;
const STRUCTURE_ID_RE = /^(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}$/i;
const EXTERNAL_ID_RE = /^web-[0-9a-f]{12}$/i;
const CLOSURE_STATES = new Set(["closed", "open", "contested"]);
const RESOLUTION_MODES = new Set(["evidence_or_grounded_correction", "direct_evidence_required"]);
const EXTERNAL_REQUIREMENTS = new Set(["none", "explicit_source_required", "prerequisite_if_gap"]);
const REPEATABLE_OPERATIONS = new Set(["inspect_structure", "fetch_evidence", "inspect_visual", "search_external"]);
const CONDITIONAL_OPERATIONS = new Map([
  ["inspect_visual", "visualUsed"],
  ["search_external", "externalUsed"],
]);
const CANONICAL_STEPS = [
  { id: "tx-inspect-structure", operation: "inspect_structure", depends_on: [], when: "always" },
  { id: "tx-fetch-evidence", operation: "fetch_evidence", depends_on: ["tx-inspect-structure"], when: "always" },
  { id: "tx-inspect-visual", operation: "inspect_visual", depends_on: ["tx-fetch-evidence"], when: "if_gap" },
  { id: "tx-search-external", operation: "search_external", depends_on: ["tx-fetch-evidence"], when: "if_gap" },
  { id: "tx-close-evidence", operation: "close_evidence", depends_on: ["tx-inspect-visual", "tx-search-external"], when: "always" },
  { id: "tx-draft-answer", operation: "draft_answer", depends_on: ["tx-close-evidence"], when: "always" },
];

export function unitAllowsExternalOnlySupport(unit) {
  return unit?.external_requirement === "explicit_source_required"
    || unit?.external_requirement === "prerequisite_if_gap"
    || (unit?.external_requirement === "none" && unit?.capabilities?.external === true);
}

export class EvidenceProgramError extends Error {
  constructor(code, details = {}) {
    super(code);
    this.name = "EvidenceProgramError";
    this.code = code;
    this.details = details;
  }
}

function fail(code, details = {}) {
  throw new EvidenceProgramError(code, details);
}

export function compileEvidenceProgram(scopePlan) {
  const unitCount = Array.isArray(scopePlan) ? scopePlan.length : 0;
  if (unitCount < 1 || unitCount > MAX_REQUEST_UNITS) fail("evidence_program_invalid");
  const requestUnits = Array.from({ length: unitCount }, (_unused, index) => index);
  const visualPolicies = [];
  for (const [unitIndex, unit] of scopePlan.entries()) {
    const obligations = Array.isArray(unit?.obligations) ? unit.obligations : [];
    const derivations = normalizedDerivations(unit, unitIndex);
    const capabilities = unit?.capabilities;
    const externalRequirement = unit?.external_requirement;
    if (
      obligations.length < 1
      || obligations.length > MAX_OBLIGATIONS_PER_UNIT
      || obligations.some((item, obligationIndex) => (
        item?.id !== `unit-${unitIndex}-obligation-${obligationIndex}`
        || typeof item?.description !== "string"
        || !item.description.trim()
        || item.description.length > 320
      ))
      || !capabilities
      || typeof capabilities !== "object"
      || Array.isArray(capabilities)
      || Object.keys(capabilities).some((key) => !["visual", "external"].includes(key))
      || typeof capabilities.visual !== "boolean"
      || typeof capabilities.external !== "boolean"
      || !EXTERNAL_REQUIREMENTS.has(externalRequirement)
      || capabilities.external !== (externalRequirement !== "none")
      || !RESOLUTION_MODES.has(unit?.resolution_mode)
      || !derivations
    ) fail("evidence_program_invalid", { unit_index: unitIndex });
    const obligationIds = obligations.map((item) => item.id);
    const policy = unit?.visual_policy;
    const requiredIds = policy === undefined
      ? capabilities.visual ? obligationIds : []
      : policy?.required_obligation_ids;
    const conditionalIds = policy === undefined ? [] : policy?.conditional_obligation_ids;
    if (
      !Array.isArray(requiredIds)
      || !Array.isArray(conditionalIds)
      || (policy !== undefined && (
        !policy
        || typeof policy !== "object"
        || Array.isArray(policy)
        || Object.keys(policy).some((key) => !["required_obligation_ids", "conditional_obligation_ids"].includes(key))
      ))
      || requiredIds.length > obligationIds.length
      || conditionalIds.length > obligationIds.length
      || new Set(requiredIds).size !== requiredIds.length
      || new Set(conditionalIds).size !== conditionalIds.length
      || requiredIds.some((id) => !obligationIds.includes(id))
      || conditionalIds.some((id) => !obligationIds.includes(id) || requiredIds.includes(id))
      || capabilities.visual !== (requiredIds.length > 0 || conditionalIds.length > 0)
    ) fail("evidence_program_invalid", { unit_index: unitIndex });
    visualPolicies.push({
      required_obligation_ids: [...requiredIds],
      conditional_obligation_ids: [...conditionalIds],
    });
  }
  const requiredVisualUnits = requestUnits.filter((index) => visualPolicies[index].required_obligation_ids.length > 0);
  const conditionalVisualUnits = requestUnits.filter((index) => visualPolicies[index].conditional_obligation_ids.length > 0);
  const requestUnitsFor = (operation) => {
    if (operation === "inspect_visual") return [...new Set([...requiredVisualUnits, ...conditionalVisualUnits])].sort((left, right) => left - right);
    if (operation === "search_external") return requestUnits.filter((index) => scopePlan[index].external_requirement !== "none");
    return [...requestUnits];
  };
  return {
    version: 8,
    canonical: true,
    steps: CANONICAL_STEPS.map((step) => ({
      ...step,
      request_units: requestUnitsFor(step.operation),
      ...(step.operation === "inspect_visual" ? {
        required_request_units: [...requiredVisualUnits],
        conditional_request_units: [...conditionalVisualUnits],
        recovery_request_units: requestUnitsFor("inspect_visual"),
      } : {}),
      depends_on: [...step.depends_on],
    })),
  };
}

export function createEvidenceProgramRuntime(program) {
  const steps = new Map(program.steps.map((step) => [step.id, step]));
  const stepsByOperation = new Map(program.steps.map((step) => [step.operation, step]));
  const statuses = new Map(program.steps.map((step) => [step.id, "pending"]));
  const recoveredRequestUnits = new Map();
  const authorizedRequestUnits = (step) => {
    const recovered = recoveredRequestUnits.get(step?.operation) || new Set();
    return new Set([...(step?.request_units || []), ...recovered]);
  };
  const isAuthorized = (step) => authorizedRequestUnits(step).size > 0;
  const transitionable = (step) => step.depends_on.every((id) => ["active", "complete", "skipped"].includes(statuses.get(id)));
  const sealDependencies = (step) => {
    for (const dependencyId of step.depends_on) {
      const dependency = steps.get(dependencyId);
      const status = statuses.get(dependencyId);
      if (!dependency || status === "pending") return false;
      if (status === "active") {
        if (!sealDependencies(dependency)) return false;
        statuses.set(dependencyId, "complete");
      }
    }
    return true;
  };
  const startOperation = (operation) => {
    const step = stepsByOperation.get(operation);
    if (step && !isAuthorized(step)) {
      return { ok: false, error: "evidence_program_operation_not_authorized", operation };
    }
    const status = step ? statuses.get(step.id) : "";
    const repeatable = REPEATABLE_OPERATIONS.has(operation);
    if (!step || !(repeatable ? ["pending", "active"].includes(status) : status === "pending") || !transitionable(step)) {
      return { ok: false, error: "evidence_program_step_not_ready" };
    }
    if (!repeatable && !sealDependencies(step)) {
      return { ok: false, error: "evidence_program_step_not_ready" };
    }
    const nextStatus = repeatable ? "active" : "complete";
    statuses.set(step.id, nextStatus);
    return { ok: true, step_id: step.id, operation, status: nextStatus };
  };
  return {
    isAuthorized(operation) {
      const step = stepsByOperation.get(operation);
      return Boolean(step && isAuthorized(step));
    },
    canStart(operation) {
      const step = stepsByOperation.get(operation);
      const status = step ? statuses.get(step.id) : "";
      const repeatable = REPEATABLE_OPERATIONS.has(operation);
      return Boolean(step && isAuthorized(step) && (repeatable ? ["pending", "active"].includes(status) : status === "pending") && transitionable(step));
    },
    isComplete(operation) {
      const step = stepsByOperation.get(operation);
      return Boolean(step && statuses.get(step.id) === "complete");
    },
    start(operation) {
      if (operation === "close_evidence") {
        const unresolved = [...CONDITIONAL_OPERATIONS.keys()].some((item) => {
          const step = stepsByOperation.get(item);
          return step && statuses.get(step.id) === "pending";
        });
        if (unresolved) return { ok: false, error: "evidence_program_step_not_ready" };
      }
      return startOperation(operation);
    },
    adoptVisualAuthorization(nextProgram) {
      const current = stepsByOperation.get("inspect_visual");
      const next = nextProgram?.steps?.find(step => step.operation === "inspect_visual");
      const fields = ["request_units", "conditional_request_units", "recovery_request_units"];
      const allowed = new Set(stepsByOperation.get("fetch_evidence")?.request_units || []);
      if (
        !next || !current
        || !["pending", "active"].includes(statuses.get(current.id))
        || statuses.get(stepsByOperation.get("close_evidence")?.id) !== "pending"
        || nextProgram.steps.length !== steps.size
        || nextProgram.steps.some(step => step.operation !== "inspect_visual"
          && JSON.stringify(step) !== JSON.stringify(steps.get(step.id)))
        || fields.some(field => !Array.isArray(next[field])
          || new Set(next[field]).size !== next[field].length
          || next[field].some(unit => !allowed.has(unit))
          || (current[field] || []).some(unit => !next[field].includes(unit)))
        || JSON.stringify({ ...next, ...Object.fromEntries(fields.map(field => [field, current[field]])) })
          !== JSON.stringify(current)
        || next.request_units.some(unit => !next.recovery_request_units.includes(unit)
          || !(next.required_request_units.includes(unit) || next.conditional_request_units.includes(unit)))
      ) return { ok: false, error: "evidence_program_visual_authorization_invalid" };
      steps.set(next.id, next);
      stepsByOperation.set(next.operation, next);
      return { ok: true };
    },
    authorizeRecovery(operation, requestUnits) {
      if (operation !== "inspect_visual") {
        return { ok: false, error: "evidence_program_recovery_not_supported", operation };
      }
      const step = stepsByOperation.get(operation);
      const allowed = new Set(Array.isArray(step?.recovery_request_units) ? step.recovery_request_units : []);
      if (
        !step
        || !Array.isArray(requestUnits)
        || requestUnits.length < 1
        || new Set(requestUnits).size !== requestUnits.length
        || requestUnits.some((item) => !Number.isInteger(item) || !allowed.has(item))
        || !["pending", "active"].includes(statuses.get(step.id))
        || !transitionable(step)
      ) {
        return { ok: false, error: "evidence_program_recovery_invalid", operation };
      }
      const recovered = recoveredRequestUnits.get(operation) || new Set();
      for (const requestUnit of requestUnits) recovered.add(requestUnit);
      recoveredRequestUnits.set(operation, recovered);
      return { ok: true, operation, request_units: [...recovered].sort((left, right) => left - right) };
    },
    prepareClose(usage = {}) {
      const visualStep = stepsByOperation.get("inspect_visual");
      if (
        Array.isArray(visualStep?.required_request_units)
        && visualStep.required_request_units.length > 0
        && usage.visualUsed !== true
        && usage.visualDisposition !== "unavailable"
      ) {
        return { ok: false, error: "evidence_program_required_visual_unobserved", operation: "inspect_visual" };
      }
      for (const [operation, usageKey] of CONDITIONAL_OPERATIONS) {
        const step = stepsByOperation.get(operation);
        if (usage[usageKey] === true && !isAuthorized(step)) {
          return { ok: false, error: "evidence_program_operation_not_authorized", operation };
        }
        if (usage[usageKey] === true && statuses.get(step.id) === "pending") {
          return { ok: false, error: "evidence_program_operation_unobserved", operation };
        }
      }
      for (const [operation, usageKey] of CONDITIONAL_OPERATIONS) {
        const step = stepsByOperation.get(operation);
        if (usage[usageKey] !== true && statuses.get(step.id) === "pending") {
          if (!transitionable(step)) {
            return { ok: false, error: "evidence_program_step_not_ready", operation };
          }
          statuses.set(step.id, "skipped");
        }
      }
      for (const step of program.steps) {
        if (REPEATABLE_OPERATIONS.has(step.operation) && statuses.get(step.id) === "active") {
          statuses.set(step.id, "complete");
        }
      }
      return startOperation("close_evidence");
    },
    snapshot() {
      return program.steps.map((step) => ({ id: step.id, operation: step.operation, status: statuses.get(step.id) }));
    },
  };
}

function normalizedEvidenceClosureUnit(
  rawUnit,
  requestUnit,
  scopePlan,
  evidenceLedger,
  visualIds,
  acceptedExternalIds,
  requireRequestUnit,
) {
    const unitCount = Array.isArray(scopePlan) ? scopePlan.length : 0;
    if (
      unitCount < 1
      || !Number.isInteger(requestUnit)
      || requestUnit < 0
      || requestUnit >= unitCount
      || !(evidenceLedger instanceof Map)
      || !(visualIds instanceof Set)
      || !(acceptedExternalIds instanceof Set)
      || (requireRequestUnit && rawUnit?.request_unit !== requestUnit)
    ) fail("evidence_closure_invalid", { unit_index: requestUnit });
    const state = rawUnit?.state;
    const obligations = Array.isArray(scopePlan[requestUnit]?.obligations) ? scopePlan[requestUnit].obligations : [];
    const obligationIds = obligations.map((item) => item.id);
    const supportJoins = Array.isArray(rawUnit?.support_joins) ? rawUnit.support_joins : [];
    const unresolvedObligationIds = Array.isArray(rawUnit?.unresolved_obligation_ids)
      ? rawUnit.unresolved_obligation_ids
      : [];
    const gap = typeof rawUnit?.gap === "string" ? rawUnit.gap.trim() : "";
    const failure = (code, issue = null) => fail(code, { unit_index: requestUnit, ...(issue ? { issue } : {}) });
    if (!CLOSURE_STATES.has(state)) failure("evidence_closure_state_invalid");
    if (!obligationIds.length || obligationIds.some((id, index) => id !== `unit-${requestUnit}-obligation-${index}`)) {
      failure("evidence_closure_obligations_invalid");
    }
    if (!Array.isArray(rawUnit?.support_joins) || supportJoins.length > obligationIds.length) {
      failure("evidence_closure_support_joins_invalid");
    }
    const joinedObligationIds = [];
    const normalizedJoins = supportJoins.map((join, joinIndex) => {
      const obligationId = typeof join?.obligation_id === "string" ? join.obligation_id : "";
      const documentIds = Array.isArray(join?.document_ids) ? join.document_ids : [];
      const externalIds = Array.isArray(join?.external_ids) ? join.external_ids : [];
      if (!obligationIds.includes(obligationId)) failure("evidence_closure_obligation_unknown");
      if (joinedObligationIds.includes(obligationId)) failure("evidence_closure_obligation_duplicate");
      joinedObligationIds.push(obligationId);
      if (!Array.isArray(join?.document_ids)) failure("evidence_closure_document_ids_invalid", {
        join_index: joinIndex, obligation_id: obligationId,
        correction: "Provide fetched document ids, or omit this support join and leave the obligation unresolved.",
      });
      if (!Array.isArray(join?.external_ids)) failure("evidence_closure_external_ids_invalid");
      if (
        documentIds.length < 1
        && !(unitAllowsExternalOnlySupport(scopePlan[requestUnit]) && externalIds.length > 0)
      ) failure("evidence_closure_document_ids_invalid", {
        join_index: joinIndex, obligation_id: obligationId,
        correction: "An unsupported obligation needs no empty support join; omit the join and leave it unresolved.",
      });
      if (documentIds.some((id) => typeof id !== "string" || !STRUCTURE_ID_RE.test(id))) failure("evidence_closure_document_id_invalid");
      if (documentIds.some((id) => !evidenceLedger.has(id))) failure("evidence_closure_document_unfetched");
      if (externalIds.some((id) => typeof id !== "string" || !EXTERNAL_ID_RE.test(id))) failure("evidence_closure_external_id_invalid");
      if (externalIds.some((id) => !evidenceLedger.has(id))) failure("evidence_closure_external_unfetched");
      if (externalIds.some((id) => !acceptedExternalIds.has(id))) failure("evidence_closure_external_unaccepted");
      if (new Set(documentIds).size !== documentIds.length || new Set(externalIds).size !== externalIds.length) {
        failure("evidence_closure_duplicate_id");
      }
      const result = { obligation_id: obligationId, document_ids: [...documentIds], external_ids: [...externalIds] };
      // Older persisted closures contain ids only. New tool schemas require facts.
      if (join.facts !== undefined) {
        const allowed = new Set([...documentIds, ...externalIds]);
        const factPath = ["closure", "units", requestUnit, "support_joins", joinIndex, "facts"];
        const invalidFact = (path, keyword, details = {}) => failure("evidence_closure_facts_invalid", { path, keyword, ...details });
        if (!Array.isArray(join.facts) || join.facts.length > 8
          || containsUnsafeJson(join.facts) || unsafeString(JSON.stringify(join.facts))) invalidFact(factPath, "shape_or_private_content");
        for (const [factIndex, fact] of join.facts.entries()) {
          const path = [...factPath, factIndex];
          if (!fact || typeof fact !== "object" || Array.isArray(fact)
            || Object.keys(fact).some(key => !["statement", "conditions", "evidence_ids"].includes(key))) invalidFact(path, "shape");
          if (typeof fact.statement !== "string" || !fact.statement.trim() || fact.statement.length > 1600) invalidFact([...path, "statement"], "text_bounds");
          if (typeof fact.conditions !== "string" || fact.conditions.length > 800) invalidFact([...path, "conditions"], "text_bounds");
          if (!Array.isArray(fact.evidence_ids) || !fact.evidence_ids.length || fact.evidence_ids.length > 19
            || new Set(fact.evidence_ids).size !== fact.evidence_ids.length) invalidFact([...path, "evidence_ids"], "id_list_bounds");
          const unexpectedIds = fact.evidence_ids.filter(id => !allowed.has(id));
          if (unexpectedIds.length) invalidFact([...path, "evidence_ids"], "join_source_mismatch", {
            allowed_ids: [...allowed], unexpected_ids: unexpectedIds, obligation_id: obligationId,
          });
        }
        const represented = new Set(join.facts.flatMap(fact => fact.evidence_ids));
        const missing = [...allowed].filter(id => !visualIds.has(id) && !represented.has(id));
        if (missing.length) failure("evidence_closure_fact_source_missing", {
          path: ["closure", "units", requestUnit, "support_joins", joinIndex, "facts"],
          keyword: "unrepresented_join_sources", missing_ids: missing,
        });
        result.facts = structuredClone(join.facts);
      }
      return result;
    });
    if (
      !Array.isArray(rawUnit?.unresolved_obligation_ids)
      || unresolvedObligationIds.some((id) => typeof id !== "string" || !OBLIGATION_ID_RE.test(id) || !obligationIds.includes(id))
      || new Set(unresolvedObligationIds).size !== unresolvedObligationIds.length
    ) failure("evidence_closure_unresolved_obligations_invalid");
    const accounted = new Set([...joinedObligationIds, ...unresolvedObligationIds]);
    if (accounted.size !== obligationIds.length || obligationIds.some((id) => !accounted.has(id))) {
      failure("evidence_closure_obligation_coverage_incomplete", {
        path: ["closure", "units", requestUnit], keyword: "unaccounted_obligations",
        missing_ids: obligationIds.filter(id => !accounted.has(id)),
      });
    }
    if (state === "closed" && (unresolvedObligationIds.length > 0 || joinedObligationIds.length !== obligationIds.length)) {
      failure("evidence_closure_closed_obligation_incomplete");
    }
    if (state === "closed" && gap) failure("evidence_closure_closed_with_gap");
    if (state !== "closed" && (!gap || unresolvedObligationIds.length < 1)) failure("evidence_closure_gap_required");
    if (state !== "closed" && gap.length > MAX_GAP_CHARS) failure("evidence_closure_gap_too_large");
    const documentIds = [...new Set(normalizedJoins.flatMap((join) => join.document_ids))];
    const externalIds = [...new Set(normalizedJoins.flatMap((join) => join.external_ids))];
    const externalRequirement = scopePlan[requestUnit]?.external_requirement;
    if (externalRequirement === "none" && scopePlan[requestUnit]?.capabilities?.external !== true && externalIds.length > 0) {
      failure("evidence_closure_external_not_authorized");
    }
    if (externalRequirement === "explicit_source_required" && state === "closed" && externalIds.length === 0) {
      failure("evidence_closure_explicit_external_missing");
    }
    if (externalRequirement === "explicit_source_required" && state === "closed"
      && scopePlan[requestUnit].external_obligation_ids?.some(id => (
        !normalizedJoins.some(join => join.obligation_id === id && join.external_ids.length > 0)
      ))) failure("evidence_closure_explicit_external_missing");
    const selectedVisualIds = documentIds.filter((id) => visualIds.has(id));
    // Boundary citations do not establish the unresolved premise of a derivation.
    const resolvedJoins = normalizedJoins.filter((join) => !unresolvedObligationIds.includes(join.obligation_id));
    const derived = materializeDerivedObligations(scopePlan[requestUnit], resolvedJoins, visualIds);
    if (state === "closed" && derived.unresolved.length > 0) {
      failure("evidence_closure_derivation_incomplete");
    }
    return {
      request_unit: requestUnit,
      state,
      support_joins: normalizedJoins,
      unresolved_obligation_ids: [...unresolvedObligationIds],
      document_ids: documentIds,
      external_ids: externalIds,
      visual_ids: selectedVisualIds,
      derived_obligations: derived.derived,
      unresolved_derivation_ids: derived.unresolved,
      gap,
    };
}

export function validateEvidenceClosureUnit(
  rawUnit,
  requestUnit,
  scopePlan,
  evidenceLedger,
  visualIds,
  acceptedExternalIds = new Set(),
) {
  return normalizedEvidenceClosureUnit(
    rawUnit,
    requestUnit,
    scopePlan,
    evidenceLedger,
    visualIds,
    acceptedExternalIds,
    true,
  );
}

export function validateEvidenceClosure(value, scopePlan, evidenceLedger, visualIds, acceptedExternalIds = new Set()) {
  const unitCount = Array.isArray(scopePlan) ? scopePlan.length : 0;
  const rawUnits = value && typeof value === "object" && Array.isArray(value.units) ? value.units : [];
  if (unitCount < 1 || !(evidenceLedger instanceof Map) || !(visualIds instanceof Set) || !(acceptedExternalIds instanceof Set)) {
    fail("evidence_closure_invalid");
  }
  if (rawUnits.length !== unitCount) {
    fail("evidence_closure_unit_count_mismatch", {
      expected_unit_count: unitCount,
      actual_unit_count: rawUnits.length,
    });
  }
  const units = rawUnits.map((rawUnit, requestUnit) => normalizedEvidenceClosureUnit(
    rawUnit,
    requestUnit,
    scopePlan,
    evidenceLedger,
    visualIds,
    acceptedExternalIds,
    false,
  ));
  return {
    version: 1,
    units,
    closed_unit_indexes: units.filter((unit) => unit.state === "closed").map((unit) => unit.request_unit),
  };
}
