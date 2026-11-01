import { createHash } from "node:crypto";
import {
  containsUnsafeJson,
  errorResult,
  query,
  register,
  requestImage,
  requestJson,
  safeJson,
  textResult,
} from "./docpin-client.js";
import { createAgentOrchestrator } from "./pi-agent-orchestrator.js";
import { createSpineExecutionGate } from "./spine-execution-gate.js";

const STRUCTURE_ID_RE = /^(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}$/i;
const ARTIFACT_ID_RE = /^(?:tbl|fig|cap|eq)-\d{4,8}-[0-9a-f]{8}$/i;
const SPINE_KEY_RE = /^[A-Za-z0-9._-]{1,64}$/;
const SOURCE_ID_RE = /^[A-Za-z0-9._-]{1,120}$/;
const HEX_ID_RE = /^[0-9a-f]{32}$/;
const KNOWLEDGE_KINDS = new Set([
  "concept", "claim", "method", "result", "equation", "table", "figure",
  "dataset", "limitation", "finding", "unknown",
]);
const KNOWLEDGE_RELATIONS = new Set([
  "defines", "supports", "contradicts", "qualifies", "uses", "implements",
  "derives", "evaluates", "produces", "measures", "compares", "extends",
  "cites", "part_of", "related",
]);
const KNOWLEDGE_STATUSES = new Set(["supported", "contested"]);
const MAX_INVENTORY_LIMIT = 60;
const MAX_INVENTORY_QUERIES = 12;
const MAX_SUBMISSIONS = 3;
const MAX_CONTRACT_REJECTIONS = 1;
const MAX_REVIEW_SUBMISSIONS = 2;

function claimFromEnvironment() {
  const claimId = String(process.env.DOCPIN_SPINE_CLAIM_ID || "");
  const sourceId = String(process.env.DOCPIN_SPINE_SOURCE_ID || "");
  const artifactGeneration = String(process.env.DOCPIN_SPINE_ARTIFACT_GENERATION || "");
  if (!HEX_ID_RE.test(claimId) || !SOURCE_ID_RE.test(sourceId) || !HEX_ID_RE.test(artifactGeneration)) {
    throw new Error("semantic_spine_claim_invalid");
  }
  return { claimId, sourceId, artifactGeneration };
}

function collectIds(value, target) {
  if (Array.isArray(value)) {
    for (const item of value) collectIds(item, target);
    return;
  }
  if (!value || typeof value !== "object") return;
  for (const [key, child] of Object.entries(value)) {
    if ((key === "id" || key.endsWith("_id")) && typeof child === "string" && STRUCTURE_ID_RE.test(child)) target.add(child);
    collectIds(child, target);
  }
}

function navigationQuery(sourceId, params = {}) {
  if (typeof params.cursor === "string" && params.cursor) return { source_id: sourceId, cursor: params.cursor };
  const scope = ["document", "kind", "page", "section"].includes(params.scope) ? params.scope : "document";
  const values = {
    source_id: sourceId,
    scope,
    limit: Number.isInteger(params.limit) ? Math.max(1, Math.min(MAX_INVENTORY_LIMIT, params.limit)) : 60,
  };
  if (scope === "kind" && typeof params.kind === "string") values.kind = params.kind;
  if (scope === "page" && Number.isInteger(params.page)) values.page = params.page;
  if (scope === "section" && typeof params.section_id === "string") values.section_id = params.section_id;
  return values;
}

function visibleResult(data) {
  return safeJson(data && typeof data === "object" ? data : {});
}

function validSpineCards(cards, evidenceLedger) {
  if (!Array.isArray(cards) || !cards.length || cards.length > 24) return false;
  const keys = cards.map((card) => card?.key);
  if (keys.some((key) => typeof key !== "string" || !SPINE_KEY_RE.test(key)) || new Set(keys).size !== keys.length) return false;
  const keySet = new Set(keys);
  const cardByKey = new Map(cards.map((card) => [card.key, card]));
  const valid = cards.every((card) => {
    const evidenceIds = card.evidence_ids;
    const artifactIds = card.artifact_ids;
    const unresolved = card.unresolved;
    const links = card.links;
    const aliases = card.aliases;
    return Object.keys(card).every((key) => ["key", "label", "kind", "summary", "aliases", "evidence_ids", "artifact_ids", "unresolved", "links"].includes(key))
      && typeof card.label === "string"
      && card.label.trim().length > 0
      && card.label.length <= 120
      && !card.label.includes("#/")
      && KNOWLEDGE_KINDS.has(card.kind)
      && Array.isArray(aliases)
      && aliases.length <= 8
      && new Set(aliases.map((item) => typeof item === "string" ? item.toLocaleLowerCase() : item)).size === aliases.length
      && aliases.every((item) => typeof item === "string" && item.trim().length > 0 && item.length <= 120 && !item.includes("#/"))
      && typeof card.summary === "string"
      && card.summary.trim().length > 0
      && card.summary.length <= 1200
      && !card.summary.includes("#/")
      && Array.isArray(evidenceIds)
      && evidenceIds.length > 0
      && evidenceIds.length <= 16
      && new Set(evidenceIds).size === evidenceIds.length
      && evidenceIds.every((id) => STRUCTURE_ID_RE.test(id) && evidenceLedger.has(id))
      && Array.isArray(artifactIds)
      && artifactIds.length <= 8
      && new Set(artifactIds).size === artifactIds.length
      && artifactIds.every((id) => ARTIFACT_ID_RE.test(id) && evidenceIds.includes(id))
      && Array.isArray(unresolved)
      && unresolved.length <= 8
      && unresolved.every((item) => typeof item === "string" && item.trim().length > 0 && item.length <= 240 && !item.includes("#/"))
      && Array.isArray(links)
      && links.length <= 8
      && links.every((link) => (
        link
        && typeof link === "object"
        && Object.keys(link).every((key) => ["target", "relation", "status", "evidence_ids"].includes(key))
        && SPINE_KEY_RE.test(link.target || "")
        && keySet.has(link.target)
        && link.target !== card.key
        && KNOWLEDGE_RELATIONS.has(link.relation)
        && KNOWLEDGE_STATUSES.has(link.status)
        && Array.isArray(link.evidence_ids)
        && link.evidence_ids.length > 0
        && link.evidence_ids.length <= 16
        && new Set(link.evidence_ids).size === link.evidence_ids.length
        && link.evidence_ids.every((id) => (
          STRUCTURE_ID_RE.test(id)
          && evidenceLedger.has(id)
          && [...card.evidence_ids, ...(cardByKey.get(link.target)?.evidence_ids || [])].includes(id)
        ))
      ));
  });
  if (!valid) return false;
  const edgeKeys = cards.flatMap((card) => card.links.map((link) => `${card.key}\u0000${link.target}\u0000${link.relation}`));
  return new Set(edgeKeys).size === edgeKeys.length;
}

function spineCardContractIssues(cards, evidenceLedger) {
  if (!Array.isArray(cards) || !cards.length || cards.length > 24) {
    return { issues: ["card_count_invalid"], locations: [{ code: "card_count_invalid" }] };
  }
  const issues = new Set();
  const locations = [];
  const addIssue = (code, cardIndex, linkIndex) => {
    issues.add(code);
    if (locations.length >= 24) return;
    const location = { code };
    if (Number.isInteger(cardIndex)) location.card_index = cardIndex;
    if (Number.isInteger(linkIndex)) location.link_index = linkIndex;
    if (!locations.some((item) => item.code === code && item.card_index === location.card_index && item.link_index === location.link_index)) locations.push(location);
  };
  const keys = cards.map((card) => card?.key);
  keys.forEach((key, cardIndex) => {
    if (typeof key !== "string" || !SPINE_KEY_RE.test(key)) addIssue("card_key_invalid", cardIndex);
    if (keys.indexOf(key) !== cardIndex) addIssue("card_key_duplicate", cardIndex);
  });
  const keySet = new Set(keys.filter((key) => typeof key === "string"));
  const cardByKey = new Map(cards.filter((card) => card && typeof card === "object").map((card) => [card.key, card]));
  const edgeKeys = new Set();
  for (const [cardIndex, card] of cards.entries()) {
    if (!card || typeof card !== "object") {
      addIssue("card_shape_invalid", cardIndex);
      continue;
    }
    if (!Object.keys(card).every((key) => ["key", "label", "kind", "summary", "aliases", "evidence_ids", "artifact_ids", "unresolved", "links"].includes(key))) addIssue("card_fields_invalid", cardIndex);
    if (typeof card.label !== "string" || !card.label.trim() || card.label.length > 120 || card.label.includes("#/")) addIssue("card_label_invalid", cardIndex);
    if (!KNOWLEDGE_KINDS.has(card.kind)) addIssue("card_kind_invalid", cardIndex);
    if (!Array.isArray(card.aliases) || card.aliases.length > 8 || new Set((card.aliases || []).map((item) => typeof item === "string" ? item.toLocaleLowerCase() : item)).size !== (card.aliases || []).length || !(card.aliases || []).every((item) => typeof item === "string" && item.trim() && item.length <= 120 && !item.includes("#/"))) addIssue("card_aliases_invalid", cardIndex);
    if (typeof card.summary !== "string" || !card.summary.trim() || card.summary.length > 1200 || card.summary.includes("#/")) addIssue("card_summary_invalid", cardIndex);
    const evidenceIds = Array.isArray(card.evidence_ids) ? card.evidence_ids : [];
    if (!Array.isArray(card.evidence_ids) || !evidenceIds.length || evidenceIds.length > 16 || new Set(evidenceIds).size !== evidenceIds.length || !evidenceIds.every((id) => STRUCTURE_ID_RE.test(id) && evidenceLedger.has(id))) addIssue("card_evidence_invalid", cardIndex);
    const artifactIds = Array.isArray(card.artifact_ids) ? card.artifact_ids : [];
    if (!Array.isArray(card.artifact_ids) || artifactIds.length > 8 || new Set(artifactIds).size !== artifactIds.length || !artifactIds.every((id) => ARTIFACT_ID_RE.test(id) && evidenceIds.includes(id))) addIssue("card_artifacts_invalid", cardIndex);
    if (!Array.isArray(card.unresolved) || card.unresolved.length > 8 || !card.unresolved.every((item) => typeof item === "string" && item.trim() && item.length <= 240 && !item.includes("#/"))) addIssue("card_unresolved_invalid", cardIndex);
    if (!Array.isArray(card.links) || card.links.length > 8) {
      addIssue("card_links_invalid", cardIndex);
      continue;
    }
    for (const [linkIndex, link] of card.links.entries()) {
      if (!link || typeof link !== "object") {
        addIssue("card_link_shape_invalid", cardIndex, linkIndex);
        continue;
      }
      const linkedEvidence = Array.isArray(link.evidence_ids) ? link.evidence_ids : [];
      if (!Object.keys(link).every((key) => ["target", "relation", "status", "evidence_ids"].includes(key))) addIssue("card_link_fields_invalid", cardIndex, linkIndex);
      if (!SPINE_KEY_RE.test(link.target || "") || !keySet.has(link.target) || link.target === card.key) addIssue("card_link_target_invalid", cardIndex, linkIndex);
      if (!KNOWLEDGE_RELATIONS.has(link.relation) || !KNOWLEDGE_STATUSES.has(link.status)) addIssue("card_link_type_invalid", cardIndex, linkIndex);
      if (!Array.isArray(link.evidence_ids) || !linkedEvidence.length || linkedEvidence.length > 16 || new Set(linkedEvidence).size !== linkedEvidence.length || !linkedEvidence.every((id) => STRUCTURE_ID_RE.test(id) && evidenceLedger.has(id))) addIssue("card_link_evidence_invalid", cardIndex, linkIndex);
      if (!linkedEvidence.every((id) => [...evidenceIds, ...(cardByKey.get(link.target)?.evidence_ids || [])].includes(id))) addIssue("card_link_endpoint_evidence_invalid", cardIndex, linkIndex);
      if (typeof card.key === "string" && typeof link.target === "string" && typeof link.relation === "string") {
        const edgeKey = `${card.key}\u0000${link.target}\u0000${link.relation}`;
        if (edgeKeys.has(edgeKey)) addIssue("card_link_duplicate", cardIndex, linkIndex);
        edgeKeys.add(edgeKey);
      }
    }
  }
  return { issues: [...issues].slice(0, 12), locations };
}

export function registerSemanticSpineBuilder(pi, options = {}) {
  const claim = claimFromEnvironment();
  const gate = options.executionGate || createSpineExecutionGate(claim);
  const orchestrator = options.orchestrator || createAgentOrchestrator();
  const observedIds = new Set();
  const evidenceLedger = new Map();
  const visualImages = new Map();
  const inventoryQueries = new Set();
  let previousInventoryFingerprint = "";
  let visualCalls = 0;
  let submissions = 0;
  let contractRejections = 0;
  let reviewSubmissions = 0;
  let proposalKeys = null;
  let completed = false;

  pi.on("before_provider_request", async (_event, ctx) => {
    if (completed) return;
    try { await gate.wait(); }
    catch (error) { ctx.abort(); throw error; }
  });
  const registerGated = (api, spec) => register(api, {
    ...spec,
    async run(params, signal, ctx) {
      await gate.wait(signal);
      return spec.run(params, signal, ctx);
    },
  });

  registerGated(pi, {
    name: "docpin_spine_inventory",
    label: "DocPin spine inventory",
    description: "Inspect one bounded page of the claim-bound structural inventory while preparing a source-versioned Semantic Spine.",
    parameters: {
      type: "object",
      properties: {
        cursor: { type: "string" },
        scope: { type: "string", enum: ["document", "kind", "page", "section"] },
        kind: { type: "string", enum: ["document", "page", "section", "text", "table", "figure", "caption", "equation", "reference", "unknown"] },
        page: { type: "number" },
        section_id: { type: "string" },
        limit: { type: "number" },
      },
      additionalProperties: false,
    },
    async run(params, signal) {
      const inventoryQuery = navigationQuery(claim.sourceId, params);
      const queryKey = JSON.stringify(inventoryQuery);
      if (inventoryQueries.has(queryKey)) {
        return textResult({ ok: true, repeated: true, message: "This exact immutable inventory page was already returned. Continue from a new cursor or use the ids already observed." });
      }
      if (inventoryQueries.size >= MAX_INVENTORY_QUERIES) {
        return errorResult("spine_inventory_limit", "The bounded inventory review is complete. Build the Semantic Spine only from ids already observed and fetched.");
      }
      const result = await requestJson(`/api/paper-agent/inventory${query(inventoryQuery)}`, {
        signal,
        spineClaimId: claim.claimId,
      });
      if (!result.ok) return textResult(result.data);
      inventoryQueries.add(queryKey);
      const visible = visibleResult(result.data);
      const recovery = visible.spine_recovery;
      if (proposalKeys === null && recovery?.review?.accepted === false && Array.isArray(recovery.cards)) {
        proposalKeys = recovery.cards.map(card => card.key);
        for (const card of recovery.cards) {
          for (const id of card.evidence_ids) observedIds.add(id);
        }
      }
      collectIds(visible, observedIds);
      if (visible.inventory) {
        const fingerprint = createHash("sha256").update(JSON.stringify(visible.inventory)).digest("hex");
        if (fingerprint === previousInventoryFingerprint) {
          delete visible.inventory;
          visible.inventory_unchanged = true;
        }
        previousInventoryFingerprint = fingerprint;
      }
      return textResult(visible);
    },
  });

  registerGated(pi, {
    name: "docpin_spine_evidence",
    label: "DocPin spine evidence",
    description: "Fetch exact details for stable ids observed from the claim-bound inventory.",
    parameters: {
      type: "object",
      properties: { evidence_ids: { type: "array", minItems: 1, maxItems: 24, items: { type: "string" } } },
      required: ["evidence_ids"],
      additionalProperties: false,
    },
    async run(params, signal) {
      const ids = Array.isArray(params.evidence_ids) ? [...new Set(params.evidence_ids.filter((id) => typeof id === "string"))] : [];
      if (!ids.length || ids.length > 24 || ids.some((id) => !STRUCTURE_ID_RE.test(id) || !observedIds.has(id))) {
        return errorResult("spine_evidence_id_unobserved", "Fetch only exact stable ids observed from this claim-bound inventory.");
      }
      const result = await requestJson("/api/paper-agent/evidence", {
        method: "POST",
        body: { source_id: claim.sourceId, ids },
        signal,
        spineClaimId: claim.claimId,
      });
      if (!result.ok) return textResult(result.data);
      const visible = visibleResult(result.data);
      const details = Array.isArray(visible.selected_details) ? visible.selected_details : Array.isArray(visible.evidence) ? visible.evidence : [];
      for (const detail of details) {
        const id = typeof detail?.id === "string" ? detail.id : "";
        if (ids.includes(id) && !containsUnsafeJson(detail)) evidenceLedger.set(id, detail);
      }
      return textResult(visible);
    },
  });

  registerGated(pi, {
    name: "docpin_spine_neighbors",
    label: "DocPin spine neighbors",
    description: "Traverse one bounded hop of actual contains/caption relations from observed stable ids.",
    parameters: {
      type: "object",
      properties: {
        evidence_ids: { type: "array", minItems: 1, maxItems: 16, items: { type: "string" } },
        direction: { type: "string", enum: ["incoming", "outgoing", "both"] },
        relation_types: { type: "array", minItems: 1, maxItems: 2, items: { type: "string", enum: ["contains", "caption"] } },
        limit: { type: "number", minimum: 1, maximum: 60 },
      },
      required: ["evidence_ids", "direction", "relation_types", "limit"],
      additionalProperties: false,
    },
    async run(params, signal) {
      const ids = Array.isArray(params.evidence_ids) ? [...new Set(params.evidence_ids.filter((id) => typeof id === "string"))] : [];
      const relationTypes = Array.isArray(params.relation_types) ? [...new Set(params.relation_types)] : [];
      if (
        !ids.length
        || ids.some((id) => !observedIds.has(id))
        || !["incoming", "outgoing", "both"].includes(params.direction)
        || !relationTypes.length
        || relationTypes.some((item) => !["contains", "caption"].includes(item))
        || !Number.isInteger(params.limit)
        || params.limit < 1
        || params.limit > 60
      ) {
        return errorResult("spine_neighbors_invalid", "Use observed stable ids and one bounded actual structural relation hop.");
      }
      const result = await requestJson("/api/paper-agent/neighbors", {
        method: "POST",
        body: { source_id: claim.sourceId, ids, direction: params.direction, relation_types: relationTypes, limit: params.limit },
        signal,
        spineClaimId: claim.claimId,
      });
      if (!result.ok) return textResult(result.data);
      const visible = visibleResult(result.data);
      collectIds(visible, observedIds);
      return textResult(visible);
    },
  });

  registerGated(pi, {
    name: "docpin_spine_visual_evidence",
    label: "DocPin spine visual evidence",
    description: "Inspect one observed equation, table, figure, or caption as a bounded Pi-native PNG when its exact visual form matters.",
    parameters: {
      type: "object",
      properties: { evidence_id: { type: "string" } },
      required: ["evidence_id"],
      additionalProperties: false,
    },
    async run(params, signal, ctx) {
      const evidenceId = typeof params.evidence_id === "string" ? params.evidence_id : "";
      if (!ctx?.model?.input?.includes("image")) return errorResult("spine_visual_model_unsupported", "The current Pi model does not accept image evidence.");
      if (!observedIds.has(evidenceId) || visualCalls >= 3) return errorResult("spine_visual_invalid", "Inspect at most three exact observed inventory ids.");
      visualCalls += 1;
      const result = await requestImage(`/api/paper-agent/visual-evidence${query({ source_id: claim.sourceId, evidence_id: evidenceId })}`, {
        signal,
        spineClaimId: claim.claimId,
      });
      if (!result.ok) return textResult(result.data);
      const image = { type: "image", data: result.data, mimeType: result.mimeType };
      visualImages.set(evidenceId, image);
      const details = { ok: true, evidence_id: evidenceId, page: result.metadata.page, kind: result.metadata.kind, bbox: result.metadata.bbox, bytes: result.metadata.bytes, visual_evidence: true };
      return { content: [{ type: "text", text: JSON.stringify(details) }, image], details };
    },
  });

  registerGated(pi, {
    name: "docpin_submit_spine",
    label: "DocPin submit Semantic Spine",
    description: "Audit a bounded Parent-proposed Semantic Spine in a fresh Pi session and finalize it only when every card is accepted.",
    parameters: {
      type: "object",
      properties: {
        cards: {
          type: "array",
          minItems: 1,
          maxItems: 24,
          items: {
            type: "object",
            properties: {
              key: { type: "string", minLength: 1, maxLength: 64, pattern: "^[A-Za-z0-9._-]+$", description: "Unique stable key, not a display label. Link targets use this exact key." },
              label: { type: "string", minLength: 1, maxLength: 120 },
              kind: { type: "string", enum: [...KNOWLEDGE_KINDS] },
              summary: { type: "string", minLength: 1, maxLength: 1200 },
              aliases: { type: "array", maxItems: 8, uniqueItems: true, items: { type: "string", minLength: 1, maxLength: 120 }, description: "Distinct useful alternative labels, unique case-insensitively. Do not repeat the same alias with different capitalization." },
              evidence_ids: { type: "array", minItems: 1, maxItems: 16, uniqueItems: true, items: { type: "string" }, description: "Exact fetched ids supporting every factual detail in this card, including its label, aliases, summary, quantities, and units. Evidence declared only on another card does not support this card." },
              artifact_ids: { type: "array", maxItems: 8, uniqueItems: true, items: { type: "string" }, description: "Only equation, table, figure or caption ids already included in this card's evidence_ids." },
              unresolved: { type: "array", maxItems: 8, items: { type: "string", maxLength: 240 } },
              links: {
                type: "array",
                description: "Outgoing edges read: source card -> relation -> target card. The source is the actor, not the object: a method uses a dataset; an implementation implements an architecture; an evaluation evaluates a method; a limitation qualifies a result; a component is part_of a system. Do not add a reciprocal edge unless its own direction and predicate are independently supported.",
                maxItems: 8,
                items: {
                  type: "object",
                  properties: {
                    target: { type: "string", minLength: 1, maxLength: 64, pattern: "^[A-Za-z0-9._-]+$", description: "Exact key of a different submitted card, never this card's own key or a display label." },
                    relation: { type: "string", enum: [...KNOWLEDGE_RELATIONS] },
                    status: { type: "string", enum: [...KNOWLEDGE_STATUSES] },
                    evidence_ids: { type: "array", minItems: 1, maxItems: 16, uniqueItems: true, items: { type: "string" }, description: "Exact fetched ids from the endpoint cards supporting this directed relationship itself, not merely mentioning an endpoint." },
                  },
                  required: ["target", "relation", "status", "evidence_ids"],
                  additionalProperties: false,
                },
              },
            },
            required: ["key", "label", "kind", "summary", "aliases", "evidence_ids", "artifact_ids", "unresolved", "links"],
            additionalProperties: false,
          },
        },
      },
      required: ["cards"],
      additionalProperties: false,
    },
    async run(params, signal, ctx) {
      if (completed) return errorResult("spine_already_finalized", "This source generation already has a finalized Semantic Spine.");
      if (submissions >= MAX_SUBMISSIONS) return errorResult("spine_submission_limit", "Only one structural correction and one semantic revision are allowed per claim.");
      submissions += 1;
      const cards = Array.isArray(params.cards) ? params.cards : [];
      const candidateKeys = cards.map((card) => card?.key);
      if (
        proposalKeys === null
        && candidateKeys.length
        && candidateKeys.every((key) => typeof key === "string" && SPINE_KEY_RE.test(key))
        && new Set(candidateKeys).size === candidateKeys.length
      ) {
        proposalKeys = [...candidateKeys];
      }
      if (
        proposalKeys !== null
        && (candidateKeys.length !== proposalKeys.length || candidateKeys.some((key, index) => key !== proposalKeys[index]))
      ) {
        return errorResult("spine_card_set_changed", "Correct the same proposed cards; do not remove, add, or reorder cards during bounded correction.");
      }
      if (!validSpineCards(cards, evidenceLedger)) {
        if (contractRejections >= MAX_CONTRACT_REJECTIONS) {
          return errorResult("spine_submission_limit", "The bounded structural correction has already been used.");
        }
        contractRejections += 1;
        const diagnostics = spineCardContractIssues(cards, evidenceLedger);
        return errorResult(
          "spine_card_contract_invalid",
          "Correct only the reported card contract fields, then submit the same bounded Semantic Spine once more.",
          diagnostics,
        );
      }
      if (reviewSubmissions >= MAX_REVIEW_SUBMISSIONS) {
        return errorResult("spine_submission_limit", "The bounded semantic revision has already been used.");
      }
      reviewSubmissions += 1;
      const visualEvidence = [...new Set(cards.flatMap((card) => card.artifact_ids))]
        .filter((id) => visualImages.has(id))
        .slice(0, 3)
        .map((id) => ({ evidence_id: id, image: visualImages.get(id) }));
      let review;
      try {
        review = await orchestrator.reviewSpine(ctx, signal, { cards, evidenceLedger, visualEvidence, beforeRequest: gate.wait });
      } catch {
        return errorResult("spine_review_failed", "The isolated Semantic Spine reviewer could not complete its audit.");
      }
      let acceptedCards = cards;
      let acceptedReview = review;
      let audit = safeJson(review?.audit || {});
      if (audit.accepted !== true) {
        await gate.wait(signal);
        const checkpoint = await requestJson("/api/paper-agent/spine-result", {
          method: "POST",
          body: { source_id: claim.sourceId, artifact_generation: claim.artifactGeneration,
            claim_id: claim.claimId, status: "checkpoint", spine: { cards, review: audit } },
          signal,
        });
        if (!checkpoint.ok) return errorResult("spine_checkpoint_failed", "The unapproved proposal could not be checkpointed under this source-generation claim.");
        if (reviewSubmissions < MAX_REVIEW_SUBMISSIONS) {
          return textResult({ ok: true, accepted: false, audit, revision_available: true });
        }
        return { ...textResult({ ok: true, accepted: false, audit, revision_available: false }), terminate: true };
      }
      await gate.wait(signal);
      const result = await requestJson("/api/paper-agent/spine-result", {
        method: "POST",
        body: {
          source_id: claim.sourceId,
          artifact_generation: claim.artifactGeneration,
          claim_id: claim.claimId,
          status: "ready",
          spine: { cards: acceptedCards, review: audit },
        },
        signal,
      });
      if (!result.ok) return errorResult("spine_result_rejected", "The reviewed Semantic Spine did not satisfy the current source-generation contract.");
      completed = true;
      return { ...textResult({
        ok: true,
        accepted: true,
        spine_status: "ready",
        source_id: claim.sourceId,
        artifact_generation: claim.artifactGeneration,
        card_count: acceptedCards.length,
        scheduling: gate.snapshot(),
        reviewer: {
          generation: Number.isInteger(acceptedReview?.generation) ? acceptedReview.generation : 0,
          duration_ms: Number.isInteger(acceptedReview?.duration_ms) ? Math.max(0, acceptedReview.duration_ms) : 0,
          usage: acceptedReview?.usage && typeof acceptedReview.usage === "object" ? safeJson(acceptedReview.usage) : {},
        },
      }), terminate: true };
    },
  });
}

export default function semanticSpineBuilder(pi) {
  registerSemanticSpineBuilder(pi);
}
