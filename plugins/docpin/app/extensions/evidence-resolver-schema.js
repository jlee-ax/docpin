import { supportFactsParameters } from "./evidence-program.js";

const STRUCTURE_ID_PATTERN = "^(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-[0-9]{4,8}-[0-9a-fA-F]{8}$";
const EXTERNAL_ID_PATTERN = "^web-[0-9a-fA-F]{12}$";
export const MAX_SELECTION_BATCH_IDS = 16;
export const MAX_SELECTED_IDS = 32;
export const MAX_OBLIGATIONS = 8;

export function permittedVisualObligationIds(scopePlan) {
  return scopePlan.flatMap((unit) => unit.capabilities?.visual === true
    ? unit.visual_policy === undefined
      ? unit.obligations.map((item) => item.id)
      : [...unit.visual_policy.required_obligation_ids, ...unit.visual_policy.conditional_obligation_ids]
    : []);
}

function visualRequestSchema(obligationIds, minItems = 1, evidenceIds = null) {
  const evidenceIdSchema = Array.isArray(evidenceIds)
    ? { type: "string", enum: evidenceIds }
    : { type: "string", pattern: STRUCTURE_ID_PATTERN };
  return {
    type: "array",
    minItems,
    maxItems: minItems === 0 ? 0 : 3,
    items: {
      type: "object",
      properties: {
        evidence_id: evidenceIdSchema,
        obligation_ids: {
          type: "array",
          minItems: 1,
          maxItems: MAX_OBLIGATIONS,
          items: { type: "string", enum: obligationIds },
        },
      },
      required: ["evidence_id", "obligation_ids"],
      additionalProperties: false,
    },
  };
}

function selectionSchema(obligationIds) {
  return {
    type: "object",
    properties: {
      evidence_ids: {
        type: "array",
        minItems: 1,
        maxItems: MAX_SELECTION_BATCH_IDS,
        items: { type: "string", pattern: STRUCTURE_ID_PATTERN },
      },
      observations: {
        type: "array",
        maxItems: 12,
        items: {
          type: "object",
          properties: {
            evidence_id: { type: "string", pattern: STRUCTURE_ID_PATTERN },
            text: { type: "string", maxLength: 320 },
          },
          required: ["evidence_id", "text"],
          additionalProperties: false,
        },
      },
      missing_evidence: { type: "array", maxItems: 8, items: { type: "string", maxLength: 240 } },
      visual_requests: visualRequestSchema(obligationIds, 0),
    },
    required: ["evidence_ids", "observations", "missing_evidence", "visual_requests"],
    additionalProperties: false,
  };
}

function closureSchema(scopePlan) {
  const obligationIds = scopePlan.flatMap((unit) => unit.obligations.map((item) => item.id));
  return {
    type: "object",
    properties: {
      units: {
        type: "array",
        minItems: scopePlan.length,
        maxItems: scopePlan.length,
        items: {
          type: "object",
          properties: {
            request_unit: { type: "integer", minimum: 0, maximum: Math.max(0, scopePlan.length - 1) },
            state: { type: "string", enum: ["closed", "open", "contested"] },
            support_joins: {
              type: "array",
              maxItems: MAX_OBLIGATIONS,
              items: {
                type: "object",
                properties: {
                  obligation_id: { type: "string", enum: obligationIds },
                  facts: supportFactsParameters(),
                  document_ids: {
                    type: "array",
                    minItems: 1,
                    maxItems: MAX_SELECTED_IDS,
                    items: { type: "string", pattern: STRUCTURE_ID_PATTERN },
                  },
                  external_ids: {
                    type: "array",
                    maxItems: 3,
                    items: { type: "string", pattern: EXTERNAL_ID_PATTERN },
                  },
                },
                required: ["obligation_id", "document_ids", "external_ids", "facts"],
                additionalProperties: false,
              },
            },
            unresolved_obligation_ids: {
              type: "array",
              maxItems: MAX_OBLIGATIONS,
              items: { type: "string", enum: obligationIds },
            },
            gap: { type: "string", maxLength: 640 },
          },
          required: ["request_unit", "state", "support_joins", "unresolved_obligation_ids", "gap"],
          additionalProperties: false,
        },
      },
    },
    required: ["units"],
    additionalProperties: false,
  };
}

export function evidenceDispositionSchema(scopePlan, evidenceIds = null) {
  const obligationIds = scopePlan.flatMap((unit) => unit.obligations.map((item) => item.id));
  return {
    type: "array",
    minItems: 1,
    maxItems: evidenceIds?.length ?? MAX_SELECTED_IDS,
    items: {
      type: "object",
      properties: {
        evidence_id: evidenceIds
          ? { type: "string", enum: evidenceIds }
          : { type: "string", pattern: STRUCTURE_ID_PATTERN },
        status: { type: "string", enum: ["supporting", "redundant", "irrelevant"] },
        obligation_ids: {
          type: "array",
          maxItems: MAX_OBLIGATIONS,
          items: { type: "string", enum: obligationIds },
        },
      },
      required: ["evidence_id", "status", "obligation_ids"],
      additionalProperties: false,
    },
  };
}

export function evidenceResolverParameters(scopePlan) {
  const obligationIds = scopePlan.flatMap((unit) => unit.obligations.map((item) => item.id));
  const visualIds = permittedVisualObligationIds(scopePlan);
  return {
    anyOf: [
      {
        type: "object",
        properties: {
          phase: { type: "string", enum: ["selection"] },
          selection: selectionSchema(obligationIds),
        },
        required: ["phase", "selection"],
        additionalProperties: false,
      },
      ...(visualIds.length ? [{
        type: "object",
        properties: {
          phase: { type: "string", enum: ["visual_request"] },
          visual_requests: visualRequestSchema(visualIds),
        },
        required: ["phase", "visual_requests"],
        additionalProperties: false,
      }] : []),
      {
        type: "object",
        properties: {
          phase: { type: "string", enum: ["closure"] },
          closure: closureSchema(scopePlan),
          evidence_dispositions: evidenceDispositionSchema(scopePlan),
        },
        required: ["phase", "closure", "evidence_dispositions"],
        additionalProperties: false,
      },
    ],
  };
}

export function visualRecoveryParameters(evidenceIds, obligationIds, maxRequests = 3, allowedObligationsByEvidence = null) {
  if (!Number.isInteger(maxRequests) || maxRequests < 1 || maxRequests > 3) {
    throw new Error("visual_recovery_limit_invalid");
  }
  const requests = {...visualRequestSchema(obligationIds, 1, evidenceIds), maxItems: maxRequests};
  if (allowedObligationsByEvidence !== null) {
    if (typeof allowedObligationsByEvidence !== "object" || Array.isArray(allowedObligationsByEvidence)
      || Object.keys(allowedObligationsByEvidence).length !== evidenceIds.length
      || evidenceIds.some(id => !Object.hasOwn(allowedObligationsByEvidence, id)
        || !Array.isArray(allowedObligationsByEvidence[id]) || !allowedObligationsByEvidence[id].length
        || new Set(allowedObligationsByEvidence[id]).size !== allowedObligationsByEvidence[id].length
        || allowedObligationsByEvidence[id].some(obligation => !obligationIds.includes(obligation)))) {
      throw new Error("visual_recovery_targets_invalid");
    }
    requests.items = {anyOf: evidenceIds.map(id => visualRequestSchema(allowedObligationsByEvidence[id], 1, [id]).items)};
  }
  return {
    type: "object",
    properties: {
      phase: { type: "string", enum: ["visual_request"] },
      visual_requests: requests,
    },
    required: ["phase", "visual_requests"],
    additionalProperties: false,
  };
}

export function normalizeEvidenceDispositions(
  value,
  selectedIds,
  obligationIds,
  closure,
  privateOutputDetected,
  unverifiedIds = new Set(),
) {
  const dispositions = Array.isArray(value?.evidence_dispositions) ? value.evidence_dispositions : [];
  const selected = selectedIds instanceof Set ? selectedIds : new Set(selectedIds);
  const obligations = obligationIds instanceof Set ? obligationIds : new Set(obligationIds);
  const joinedByEvidence = new Map([...selected].map((id) => [id, new Set()]));
  for (const unit of Array.isArray(closure?.units) ? closure.units : []) {
    for (const join of Array.isArray(unit?.support_joins) ? unit.support_joins : []) {
      if (!obligations.has(join?.obligation_id)) return null;
      for (const evidenceId of Array.isArray(join?.document_ids) ? join.document_ids : []) {
        if (joinedByEvidence.has(evidenceId)) joinedByEvidence.get(evidenceId).add(join.obligation_id);
      }
    }
  }
  if (
    dispositions.length !== selected.size
    || new Set(dispositions.map((item) => item?.evidence_id)).size !== dispositions.length
    || dispositions.some((item) => {
      const ids = Array.isArray(item?.obligation_ids) ? item.obligation_ids : [];
      const joined = joinedByEvidence.get(item?.evidence_id);
      const expected = joined ? [...joined] : [];
      return (
        !joined
        || (!["supporting", "redundant", "irrelevant"].includes(item?.status)
          && !(item?.status === "unverified" && unverifiedIds.has(item.evidence_id)))
        || ids.length > MAX_OBLIGATIONS
        || new Set(ids).size !== ids.length
        || ids.some((id) => !obligations.has(id))
        || (item.status === "supporting" && (
          expected.length < 1
          || ids.length !== expected.length
          || ids.some((id) => !joined.has(id))
        ))
        || (item.status !== "supporting" && (expected.length > 0 || ids.length > 0))
      );
    })
    || privateOutputDetected(dispositions)
  ) return null;
  return dispositions.map((item) => ({
    evidence_id: item.evidence_id,
    status: item.status,
    obligation_ids: [...item.obligation_ids],
  }));
}

export function normalizeSelection(value, allowedIds, privateOutputDetected) {
  const selection = value?.phase === "selection" ? value.selection : null;
  const ids = Array.isArray(selection?.evidence_ids) ? selection.evidence_ids : [];
  const observations = Array.isArray(selection?.observations) ? selection.observations : [];
  const missing = Array.isArray(selection?.missing_evidence) ? selection.missing_evidence : [];
  if (
    !selection
    || ids.length < 1
    || ids.length > MAX_SELECTION_BATCH_IDS
    || new Set(ids).size !== ids.length
    || ids.some((id) => !allowedIds.has(id))
    || observations.length > 12
    || observations.some((item) => !ids.includes(item?.evidence_id) || typeof item?.text !== "string" || !item.text.trim())
    || missing.length > 8
    || missing.some((item) => typeof item !== "string" || !item.trim())
    || !Array.isArray(selection.visual_requests)
    || selection.visual_requests.length !== 0
    || privateOutputDetected(selection)
  ) return null;
  return {
    evidence_ids: [...ids],
    observations: observations.map((item) => ({ evidence_id: item.evidence_id, text: item.text.trim() })),
    missing_evidence: missing.map((item) => item.trim()),
    visual_requests: [],
  };
}

export function normalizeVisualRequests(value, selectedIds, obligationIds, privateOutputDetected, maxRequests = 3, allowedObligationsByEvidence = null) {
  const requests = value?.phase === "visual_request" && Array.isArray(value.visual_requests)
    ? value.visual_requests
    : [];
  if (
    !Number.isInteger(maxRequests) || maxRequests < 1 || maxRequests > 3
    || requests.length < 1
    || requests.length > maxRequests
    || new Set(requests.map((item) => item?.evidence_id)).size !== requests.length
    || requests.some((item) => (
      !selectedIds.has(item?.evidence_id)
      || !Array.isArray(item?.obligation_ids)
      || item.obligation_ids.length < 1
      || item.obligation_ids.length > MAX_OBLIGATIONS
      || new Set(item.obligation_ids).size !== item.obligation_ids.length
      || item.obligation_ids.some((id) => !obligationIds.has(id))
      || (allowedObligationsByEvidence !== null && (!Object.hasOwn(allowedObligationsByEvidence, item.evidence_id)
        || !Array.isArray(allowedObligationsByEvidence[item.evidence_id])
        || item.obligation_ids.some(id => !allowedObligationsByEvidence[item.evidence_id].includes(id))))
    ))
    || privateOutputDetected(value)
  ) return null;
  return requests.map((item) => ({ evidence_id: item.evidence_id, obligation_ids: [...item.obligation_ids] }));
}

export function visualCertificatesMatchRequests(certificates, requests, privateOutputDetected) {
  if (!Array.isArray(certificates) || certificates.length !== requests.length || privateOutputDetected(certificates)) return false;
  const targetById = new Map(requests.map((item) => [item.evidence_id, new Set(item.obligation_ids)]));
  const seen = new Set();
  for (const item of certificates) {
    const evidenceId = typeof item?.evidence_id === "string" ? item.evidence_id : "";
    const supported = Array.isArray(item?.supported_obligation_ids) ? item.supported_obligation_ids : [];
    const unresolved = Array.isArray(item?.unresolved_obligation_ids) ? item.unresolved_obligation_ids : [];
    const accounted = [...supported, ...unresolved];
    const target = targetById.get(evidenceId);
    if (
      !target
      || seen.has(evidenceId)
      || !["resolved", "partial", "unresolved"].includes(item?.status)
      || new Set(accounted).size !== accounted.length
      || accounted.length !== target.size
      || accounted.some((id) => !target.has(id))
      || (item.status === "resolved" && unresolved.length !== 0)
      || (item.status === "partial" && (!supported.length || !unresolved.length))
      || (item.status === "unresolved" && supported.length !== 0)
    ) return false;
    seen.add(evidenceId);
  }
  return seen.size === targetById.size;
}
