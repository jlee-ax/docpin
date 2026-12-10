import { createHash, createHmac, randomBytes, timingSafeEqual } from "node:crypto";
import { AsyncLocalStorage } from "node:async_hooks";
import { performance } from "node:perf_hooks";
import { setTimeout as delay } from "node:timers/promises";

import { activeSourceId, config, containsUnsafeJson, errorResult, evidenceWorkTargets, isRecord, parseToolError, query, register as registerTool, requestImage, requestJson, safeJson, sourceParameters, textResult } from "./docpin-client.js";
import { candidateLimit, candidatesFromDetails, collectCandidateIds, inventoryFrom } from "./evidence-candidates.js";
import {
  claimSupportObligationIds,
  isUnresolvedSupportBoundary,
  normalizedDerivations,
  preservesAnswerBindings,
  relatedObligationIds,
  resolvedDerivationIds,
  reviewedClaimSupportJoins,
  selectedDerivedObligationBindingIssue,
  validReviewedObligationBinding,
} from "./evidence-obligation-graph.js";
import { renderedMathTextStatus } from "./math-presentation.js";
import { contextReferences } from "./additional-context.js";
import {
  EvidenceProgramError,
  compileEvidenceProgram,
  createEvidenceProgramRuntime,
  unitAllowsExternalOnlySupport,
  validateEvidenceClosure,
} from "./evidence-program.js";
import { registerExternalSources, scopedExternalEvidenceFocus, sourceReviewObligationIds } from "./external-sources.js";
import { createHistoryEnrichmentProviderRunner, createHistoryRelationCheckpointRunner, HistoryRelationDispatchYield } from "./history-relation-checkpoints.js";
import { loadHistoryGraph, registerHistoryMode } from "./history-mode.js";
import {
  CHILD_PROVIDER_FAILURE_CODES,
  MAX_CLOSURE_SUPPORT_BOUNDARY_CHARS,
  MAX_VISUAL_OBSERVATION_CHARS,
  closureRecoveryMatchesIssue,
  closureReviewValidationIssue,
  createAgentOrchestrator,
  evidencePlanParameters,
  isFinalReviewValidationCode,
  nextClosureRecoveryAction,
  requireRecoverableDirectClosureWork,
  runStructuredChild,
  validAcceptedExternalAuthorityCertificate,
  validateClosureExternalObligationBindings,
  validateClosureVisualObligationBindings,
  validateClosureRepairEvidenceIds,
  validateEvidenceProgramCommitSubmission,
  validateEvidencePlanSubmission,
  validateVisualScoutSubmission,
  validateVisualRecoveryReceipt,
} from "./pi-agent-orchestrator.js";
import { visualizableEvidenceIds } from "./evidence-resolver.js";
import { visualCertificateSizeValid } from "./source-anchored/runtime-visual-evidence.js";

const MAX_NAVIGATION_LIMIT = 60;
const MAX_COVERAGE_RECEIPTS = 24;
const MAX_COVERAGE_PASSES = 16;
const MAX_FINAL_ANSWER_CHARS = 64 * 1024;
const MAX_DRAFT_BLOCKS = 12;
const MAX_DOCUMENT_CITATIONS = 16;
const MAX_CLAIM_ITEMS = 24;
const MAX_CLAIM_TEXT_CHARS = 1200;
const MAX_RENDERED_CLAIM_TEXT_CHARS = MAX_CLAIM_TEXT_CHARS + 512;
const MAX_REQUEST_UNITS = 12;
const MAX_REQUEST_OBLIGATIONS = 8;
const MAX_REQUEST_MAPPINGS = 24;
const MAX_REQUEST_TEXT_CHARS = 1200;
const MAX_SCOPE_OBJECTIVE_CHARS = 320;
const MAX_COMPLETION_CONDITION_CHARS = 320;
const PRESENTATION_REQUIREMENTS = new Set(["typeset_math", "bounded_conceptual_synopsis"]);
const EXTERNAL_SOURCE_STRATEGIES = new Set(["none", "canonical_then_relation", "primary_relation_only", "official_relation_only"]);
const MAX_REQUEST_ANSWER_CHARS = 2400;
const MAX_LEDGER_ITEM_CHARS = 96 * 1024;
const MAX_INLINE_REVIEW_LEDGER_ITEM_CHARS = 8 * 1024;
const MAX_SCOUT_CANDIDATES = 240;
const MAX_SCOUT_TEXT_CHARS = 600;
const MAX_STRUCTURE_SCOUT_SELECTED_IDS = 16;
const MAX_STRUCTURE_SCOUT_PASSES = 4;
const MAX_STRUCTURE_SCOUT_PAGE_ITEMS = 60;
const MAX_POST_SCOUT_RELATION_PASSES = 2;
const MAX_POST_SCOUT_EVIDENCE_IDS = 16;
const MAX_EXTERNAL_FAILURES = 4;
const MAX_TRUSTED_CONTEXT_ENVELOPE_CHARS = 48 * 1024;
const MAX_TRUSTED_CONTEXT_ITEMS = 25;
const MAX_TRUSTED_CONTEXT_ITEM_CHARS = 8_000;
const MAX_PUBLIC_METADATA_ITEM_CHARS = 240;
export const MAX_EXTERNAL_SEARCHES = 6;
export const MAX_EXTERNAL_FETCH_ATTEMPTS = 6;
const MAX_EXTERNAL_CITATIONS = 3;
const MAX_EXTERNAL_SEARCH_TRACE = MAX_EXTERNAL_SEARCHES;
const MAX_DRAFT_SUBMISSIONS = 2;
const MAX_REVIEW_ATTEMPTS = 2;
const MAX_KNOWLEDGE_COMPILE_MS = 600_000;
const MAX_RESEARCH_CONTEXT_COMPILE_MS = 300_000;
const MAX_RESEARCH_CONTEXT_ACTIONS = 12;
const RESEARCH_CONTEXT_TYPES = ["goal", "constraint", "decision", "open_question", "hypothesis"];
const RESEARCH_CONTEXT_ACTIONS = ["upsert", "resolve", "dismiss"];
const RESEARCH_CONTEXT_CARD_ID_RE = /^rc-[0-9a-f]{24}$/;
const RESEARCH_CONTEXT_REQUEST_ID_RE = /^[A-Za-z0-9._-]{1,120}$/;
const HISTORY_HEARTBEAT_MS = 2_000;
const BACKGROUND_PROVIDER_COOLDOWN_MS = 60_000;
const MAX_CLOSURE_REVIEW_ATTEMPTS = 3;
const MAX_CLOSURE_REVIEWER_FAILURES = 2;
const MAX_INVENTORY_PREVIEW_CHARS = 600;
const MAX_STRUCTURE_OUTLINE_ITEMS = 36;
const MAX_STRUCTURE_KIND_ITEMS = 6;
const MAX_STRUCTURE_INDEX_TEXT_CHARS = 240;
const MAX_SPINE_CARD_KEYS = 6;
const MAX_SPINE_INDEX_CARDS = 24;
const MAX_SPINE_INDEX_SUMMARY_CHARS = 320;
const MAX_SPINE_CARD_SUMMARY_CHARS = 1200;
const MAX_VISUAL_PAGE_FETCHES = 12;
const MAX_VISUAL_SCOUT_ANCHORS = 3;
const MAX_VISUAL_RECOVERY_REQUESTS = 3;
const MAX_VISUAL_CERTIFICATES = 12;
const MAX_COMPOSITION_PACKET_CHARS = 96 * 1024;
// The process-local capsule preserves the full audited research state; the
// model-facing packet below remains limited to its accepted citation subset.
const MAX_COMPOSITION_CAPSULE_CHARS = 1024 * 1024;
const MAX_COMPOSITION_CAPSULES = 8;
const COMPOSITION_CAPSULE_TTL_MS = 15 * 60 * 1000;
const COMPOSITION_CAPSULE_STORE = Symbol.for("docpin.composition-capsules.v1");
const HISTORY_EXACT_DIGEST_RE = /^[0-9a-f]{64}$/;
const HISTORY_EXACT_METADATA = [
  "revision",
  "catalog_epoch",
  "canonical_order_epoch",
  "semantic_input_epoch",
  "relation_input_epoch",
  "relation_universe_digest",
  "source_identity_digest",
  "canonical_digest",
  "node_count",
  "edge_count",
];
const MAX_RELATION_HISTORY_HTTP_PAGES = 256;
function historyExactConflict(error) {
  return { ok: false, status: 409, data: { error } };
}

function historyExactPage(data, expectedPage, nodeOffset, edgeOffset) {
  const graph = isRecord(data?.graph) ? data.graph : null;
  if (
    !graph
    || !Array.isArray(graph.nodes)
    || !Array.isArray(graph.edges)
    || !Number.isSafeInteger(graph.page_index)
    || graph.page_index !== expectedPage
    || !Number.isSafeInteger(graph.node_offset)
    || graph.node_offset !== nodeOffset
    || !Number.isSafeInteger(graph.edge_offset)
    || graph.edge_offset !== edgeOffset
    || typeof graph.truncated !== "boolean"
    || typeof graph.main_node_id !== "string"
    || !Array.isArray(data?.library)
    || (expectedPage > 0 && data.library.length > 0)
  ) return null;
  const integerKeys = HISTORY_EXACT_METADATA.filter((key) => !key.endsWith("digest"));
  if (integerKeys.some((key) => !Number.isSafeInteger(graph[key]) || graph[key] < 0)) return null;
  if (graph.canonical_order_epoch < 1) return null;
  if (
    !HISTORY_EXACT_DIGEST_RE.test(graph.relation_universe_digest || "")
    || !HISTORY_EXACT_DIGEST_RE.test(graph.source_identity_digest || "")
    || !HISTORY_EXACT_DIGEST_RE.test(graph.canonical_digest || "")
  ) return null;
  if (typeof data.snapshot !== "string" || data.snapshot !== graph.canonical_digest) return null;
  const nextCursor = typeof graph.next_cursor === "string" && graph.next_cursor ? graph.next_cursor : "";
  if (graph.truncated !== Boolean(nextCursor)) return null;
  return { graph, nextCursor };
}

function historyExactSourceIdentities(library) {
  const keys = ["archived", "artifact_generation", "source_fingerprint", "source_id", "studied"];
  const seen = new Set();
  const identities = [];
  for (const entry of library) {
    if (
      !isRecord(entry)
      || JSON.stringify(Object.keys(entry).sort()) !== JSON.stringify(keys)
      || typeof entry.source_id !== "string"
      || !/^[A-Za-z0-9._:-]{1,160}$/.test(entry.source_id)
      || seen.has(entry.source_id)
      || typeof entry.artifact_generation !== "string"
      || typeof entry.source_fingerprint !== "string"
      || typeof entry.archived !== "boolean"
      || typeof entry.studied !== "boolean"
    ) return null;
    seen.add(entry.source_id);
    identities.push({
      source_id: entry.source_id,
      artifact_generation: entry.artifact_generation,
      source_fingerprint: entry.source_fingerprint,
      archived: entry.archived,
      studied: entry.studied,
    });
  }
  return identities;
}

function historyLegacyWireOrder(value, keys) {
  const entries = [];
  const seen = new Set();
  for (const key of keys) {
    if (!Object.hasOwn(value, key)) continue;
    entries.push([key, value[key]]);
    seen.add(key);
  }
  for (const entry of Object.entries(value)) if (!seen.has(entry[0])) entries.push(entry);
  return Object.fromEntries(entries);
}

function historyLegacySourceRef(ref) {
  return isRecord(ref)
    ? historyLegacyWireOrder(ref, ["source_id", "generation", "evidence_ids"])
    : ref;
}

function historyLegacyNode(node) {
  const ordered = historyLegacyWireOrder(node, [
    "id", "label", "kind", "summary", "aliases", "source_refs", "support_count", "updated_at",
  ]);
  if (Array.isArray(ordered.source_refs)) ordered.source_refs = ordered.source_refs.map(historyLegacySourceRef);
  return ordered;
}

function historyLegacyEdge(edge) {
  const ordered = historyLegacyWireOrder(edge, [
    "id", "source", "target", "relation", "source_refs", "status", "support_count",
  ]);
  if (Array.isArray(ordered.source_refs)) ordered.source_refs = ordered.source_refs.map(historyLegacySourceRef);
  return ordered;
}

export async function loadLegacyRelationHistoryGraph(signal, pageRequester = requestJson) {
  let cursor = "";
  let first = null;
  let revision = null;
  const nodes = [];
  const edges = [];
  const seen = new Set();
  for (let page = 0; page < MAX_RELATION_HISTORY_HTTP_PAGES; page += 1) {
    const path = cursor
      ? `/api/history?consumer=relation&cursor=${encodeURIComponent(cursor)}`
      : "/api/history?consumer=relation";
    const result = await pageRequester(path, { signal });
    if (!result.ok) return result;
    const data = isRecord(result.data) ? result.data : {};
    const graph = isRecord(data.graph) ? data.graph : {};
    const pageRevision = Number.isInteger(graph.revision) ? graph.revision : null;
    if (pageRevision === null || (revision !== null && pageRevision !== revision)) {
      return historyExactConflict("history_graph_changed");
    }
    if (first === null) first = data;
    revision = pageRevision;
    if (Array.isArray(graph.nodes)) nodes.push(...graph.nodes);
    if (Array.isArray(graph.edges)) edges.push(...graph.edges);
    const next = typeof graph.next_cursor === "string" && graph.next_cursor ? graph.next_cursor : "";
    if (!next) {
      return {
        ok: true,
        status: result.status,
        data: {
          ...first,
          graph: {
            revision,
            node_count: Number.isInteger(graph.node_count) ? graph.node_count : nodes.length,
            edge_count: Number.isInteger(graph.edge_count) ? graph.edge_count : edges.length,
            nodes,
            edges,
            truncated: false,
            next_cursor: null,
          },
        },
      };
    }
    if (seen.has(next)) return { ok: false, status: 502, data: { error: "history_cursor_repeated" } };
    seen.add(next);
    cursor = next;
  }
  return { ok: false, status: 502, data: { error: "history_page_limit_exceeded" } };
}

// Candidate transport only. The production relation caller remains legacy_full until cutover.
export async function loadExactHistoryGraph(signal, pageRequester = requestJson) {
  let cursor = "";
  let first = null;
  let metadata = null;
  let pageIndex = 0;
  let sawEdges = false;
  const nodes = [];
  const edges = [];
  const nodeIds = new Set();
  const edgeIds = new Set();
  const cursors = new Set();
  while (true) {
    const path = cursor
      ? `/api/history?consumer=relation&cursor=${encodeURIComponent(cursor)}`
      : "/api/history?consumer=relation";
    const result = await pageRequester(path, { signal });
    if (!result?.ok) return result;
    const data = isRecord(result.data) ? result.data : {};
    const parsed = historyExactPage(data, pageIndex, nodes.length, edges.length);
    if (!parsed) return historyExactConflict("history_graph_page_invalid");
    const { graph, nextCursor } = parsed;
    const currentMetadata = {
      ...Object.fromEntries(HISTORY_EXACT_METADATA.map((key) => [key, graph[key]])),
      main_node_id: graph.main_node_id,
    };
    if (metadata === null) {
      const identities = historyExactSourceIdentities(data.library);
      if (!identities || contentReceipt(identities) !== graph.source_identity_digest) {
        return historyExactConflict("history_source_identity_changed");
      }
      first = { ...data, library: identities };
      metadata = currentMetadata;
    } else if ([...HISTORY_EXACT_METADATA, "main_node_id"].some((key) => currentMetadata[key] !== metadata[key])) {
      return historyExactConflict("history_graph_changed");
    }
    if (sawEdges && graph.nodes.length) return historyExactConflict("history_graph_order_invalid");
    sawEdges ||= graph.edges.length > 0;
    for (const node of graph.nodes) {
      if (!isRecord(node) || typeof node.id !== "string" || nodeIds.has(node.id)) {
        return historyExactConflict("history_graph_page_invalid");
      }
      nodeIds.add(node.id);
      nodes.push(node);
    }
    for (const edge of graph.edges) {
      if (!isRecord(edge) || typeof edge.id !== "string" || edgeIds.has(edge.id)) {
        return historyExactConflict("history_graph_page_invalid");
      }
      edgeIds.add(edge.id);
      edges.push(edge);
    }
    if (nodes.length > metadata.node_count || edges.length > metadata.edge_count) {
      return historyExactConflict("history_graph_page_invalid");
    }
    if (!nextCursor) {
      if (nodes.length !== metadata.node_count || edges.length !== metadata.edge_count) {
        return historyExactConflict("history_graph_incomplete");
      }
      const canonicalGraph = {
        revision: metadata.revision,
        node_count: metadata.node_count,
        edge_count: metadata.edge_count,
        main_node_id: metadata.main_node_id,
        nodes,
        edges,
        truncated: false,
      };
      if (contentReceipt(canonicalGraph) !== metadata.canonical_digest) {
        return historyExactConflict("history_graph_digest_mismatch");
      }
      return {
        ok: true,
        status: result.status,
        data: {
          ...first,
          graph: {
            revision: metadata.revision,
            node_count: metadata.node_count,
            edge_count: metadata.edge_count,
            nodes: nodes.map(historyLegacyNode),
            edges: edges.map(historyLegacyEdge),
            truncated: false,
            next_cursor: null,
          },
        },
      };
    }
    if (graph.nodes.length + graph.edges.length === 0 || nextCursor === cursor || cursors.has(nextCursor)) {
      return historyExactConflict("history_cursor_repeated");
    }
    cursors.add(nextCursor);
    cursor = nextCursor;
    pageIndex += 1;
  }
}

export async function loadRelationHistoryGraph(
  signal,
  transport,
  legacyLoader = loadLegacyRelationHistoryGraph,
  exactLoader = loadExactHistoryGraph,
) {
  if (transport === "legacy_full") return legacyLoader(signal);
  if (transport === "sqlite_exact") return exactLoader(signal);
  throw new Error("history_relation_transport_invalid");
}
const HANDOFF_NONCE_RE = /^[0-9a-f]{32}$/i;
const SOURCE_FINGERPRINT_RE = /^[0-9a-f]{64}$/;
const HISTORY_SOURCE_ID_RE = /^[A-Za-z0-9._:-]{1,160}$/;
const HISTORY_SCOUT_CURSOR_RE = /^kg-[0-9a-f]{16}\|kg-[0-9a-f]{16}$/;
const HISTORY_NODE_ID_RE = /^kg-[0-9a-f]{16}$/;
const HISTORY_RELATION_PROPOSAL_ID_RE = /^hr-[0-9a-f]{24}$/;
const STRUCTURE_SCOUT_ENABLED = process.env.PI_DOCPIN_STRUCTURE_SCOUT === "1";
const SEARCH_CANDIDATE_SCOUT_ENABLED = process.env.PI_DOCPIN_SEARCH_CANDIDATE_SCOUT !== "0";
const EVIDENCE_DAG_V2_ENABLED = process.env.PI_DOCPIN_EVIDENCE_DAG_V2 !== "0";
const BACKGROUND_PLAN_ENABLED = process.env.PI_DOCPIN_BACKGROUND_PLAN === "1";
const LATE_PROGRAM_COMMIT_ENABLED = process.env.PI_DOCPIN_LATE_PROGRAM_COMMIT === "1";
const BACKGROUND_PROGRAM_CERTIFICATION_ENABLED = process.env.PI_DOCPIN_BACKGROUND_PROGRAM_CERTIFICATION === "1";
const PARENT_CLOSURE_ENABLED = process.env.PI_DOCPIN_PARENT_CLOSURE === "1";
const PROGRAM_EXECUTOR_ENABLED = process.env.PI_DOCPIN_PROGRAM_EXECUTOR === "1";
const SAME_SESSION_RESOLVER_ENABLED = process.env.PI_DOCPIN_SAME_SESSION_RESOLVER === "1";
const SINGLE_WRITER_CLOSURE_ENABLED = process.env.PI_DOCPIN_SINGLE_WRITER_CLOSURE === "1";
const PUBLIC_PROGRESS_TOOL = "docpin_public_progress";
const MAX_PUBLIC_PROGRESS_NOTES = 8;
const PUBLIC_PROGRESS_TARGETS = Object.freeze([
  "docpin_connect",
  "docpin_state",
  "docpin_status",
  "docpin_prepare",
  "docpin_experience",
  "docpin_begin_evidence",
  "docpin_execute_program",
  "docpin_spine",
  "docpin_inventory",
  "docpin_neighbors",
  "docpin_evidence_candidates",
  "docpin_structure_scout",
  "docpin_evidence",
  "docpin_visual_evidence",
  "docpin_visual_scout",
  "docpin_external_research",
  "docpin_close_evidence",
  "docpin_composition_packet",
  "docpin_submit_draft",
  "docpin_review_draft",
  "docpin_submit_answer",
]);
const PUBLIC_PROGRESS_TARGET_SET = new Set(PUBLIC_PROGRESS_TARGETS);
const PUBLIC_PROGRESS_TEXT_RE = /^[\x20-\x7e]+$/;
const PUBLIC_PROGRESS_PRIVATE_RE = /(?:\b(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}\b|\bweb-[0-9a-f]{12}\b|https?:\/\/|data:image|authorization\s*:|x-api-key\s*:|\bbearer\s+|\b(?:app|openai)_token\b|\/(?:Users|private|tmp|var|home)\/)/i;

export function visualRecoveryCapacity({
  usedPages = 0,
  unresolvedPages = 0,
  usedCertificates = 0,
} = {}) {
  const pageCount = Number.isInteger(usedPages) ? Math.max(0, usedPages) : 0;
  const unresolvedCount = Number.isInteger(unresolvedPages) ? Math.max(0, unresolvedPages) : 0;
  const certificateCount = Number.isInteger(usedCertificates) ? Math.max(0, usedCertificates) : 0;
  const remainingCertificates = Math.max(0, MAX_VISUAL_CERTIFICATES - certificateCount);
  return {
    remainingPages: Math.min(
      Math.max(0, MAX_VISUAL_PAGE_FETCHES - pageCount),
      unresolvedCount,
      remainingCertificates,
    ),
    remainingCertificates,
  };
}

export function effectiveResearchStrategy(strategy, structureScoutEnabled = STRUCTURE_SCOUT_ENABLED) {
  return strategy === "structure_scout" && structureScoutEnabled ? "structure_scout" : "parent";
}
const BOOTSTRAP_TOOL_NAMES = Object.freeze([
  "docpin_connect",
  "docpin_state",
  "docpin_status",
  "docpin_prepare",
  "docpin_experience",
  "docpin_spine",
  "docpin_inventory",
]);
const COMPOSITION_TOOL_NAMES = Object.freeze([
  "docpin_composition_packet",
  "docpin_submit_draft",
  "docpin_review_draft",
  "docpin_submit_answer",
]);
const STATUS_CHUNK_ID_RE = /^ev-[0-9a-f]{16}$/i;
const STRUCTURE_ID_RE = /^(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}$/i;
const EXTERNAL_ID_RE = /^web-[0-9a-f]{12}$/i;
const RESOLUTION_MODES = new Set(["evidence_or_grounded_correction", "direct_evidence_required"]);
const EXTERNAL_REQUIREMENTS = new Set(["none", "explicit_source_required", "prerequisite_if_gap"]);
const PRIVATE_LEDGER_RE = /(?:data:image|authorization\s*:\s*bearer|\b(?:app|openai)_token\b|\/(?:Users|private|tmp)\/)/i;
const LEDGER_CONTROL_CHAR_RE = /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g;
const SAFE_REVIEW_FAILURE_CODES = new Set([
  "review_request_context_missing",
  "review_scope_plan_invalid",
  "review_draft_invalid",
  "review_evidence_ledger_invalid",
  "review_evidence_ledger_missing",
  "review_evidence_ledger_too_large",
  "review_evidence_ledger_private_marker",
  "review_evidence_closure_invalid",
  "review_closure_certificate_invalid",
  "review_certificate_invalid",
  "review_external_authority_certificate_invalid",
  "review_external_authority_certificate_mismatch",
  "review_visual_evidence_invalid",
  "pi_child_concurrency_limit",
  "pi_child_context_unavailable",
  "pi_child_capability_violation",
  ...CHILD_PROVIDER_FAILURE_CODES,
  "pi_child_submission_missing",
]);
const SAFE_COMPOSER_FAILURE_STAGES = new Set([
  "composer_packet_invalid",
  "composer_draft_invalid",
  "composer_submission_invalid",
  "composer_block_count_invalid",
  "composer_block_shape_invalid",
  "composer_block_index_invalid",
  "composer_block_text_invalid",
  "composer_math_parts_required",
  "composer_math_parts_invalid",
  "composer_text_contains_math_delimiters",
  "composer_block_text_too_long",
  "composer_math_invalid",
  "composer_request_unit_invalid",
  "composer_obligation_binding_invalid",
  "composer_derivation_binding_invalid",
  "composer_derivation_provenance_invalid",
  "composer_document_binding_invalid",
  "composer_external_binding_invalid",
  "composer_citation_join_invalid",
  "composer_citation_index_invalid",
  "composer_citation_join_incomplete",
  "composer_coverage_invalid",
  "composer_answer_document_unanchored",
  "composer_revision_invalid",
  "composer_repair_invalid",
  "child_submission_invalid",
  "pi_agent_sdk_unavailable",
  "pi_child_concurrency_limit",
  "pi_child_context_unavailable",
  "pi_child_capability_violation",
  ...CHILD_PROVIDER_FAILURE_CODES,
  "pi_child_submission_missing",
]);
const SAFE_EVIDENCE_PROGRAM_FAILURE_STAGES = new Set([
  "evidence_program_request_invalid",
  "evidence_program_result_invalid",
  "evidence_program_certificate_invalid",
  "evidence_program_policy_alignment_required",
  "evidence_program_policy_alignment_invalid",
  "evidence_program_policy_alignment_failed",
  "external_policy_certificate_invalid",
  "external_policy_boundary_invalid",
  "pi_agent_sdk_unavailable",
  "pi_child_concurrency_limit",
  "pi_child_context_unavailable",
  "pi_child_capability_violation",
  ...CHILD_PROVIDER_FAILURE_CODES,
  "pi_child_submission_missing",
]);

function normalizedVisualPolicy(unit) {
  const obligationIds = Array.isArray(unit?.obligations) ? unit.obligations.map((item) => item?.id) : [];
  const policy = unit?.visual_policy;
  const requiredIds = policy === undefined
    ? unit?.capabilities?.visual === true ? obligationIds : []
    : policy?.required_obligation_ids;
  const conditionalIds = policy === undefined ? [] : policy?.conditional_obligation_ids;
  if (
    obligationIds.length < 1
    || obligationIds.some((id) => typeof id !== "string")
    || !Array.isArray(requiredIds)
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
    || unit?.capabilities?.visual !== (requiredIds.length > 0 || conditionalIds.length > 0)
  ) return null;
  return {
    required_obligation_ids: [...requiredIds],
    conditional_obligation_ids: [...conditionalIds],
  };
}

export function safeComposerFailureStage(error) {
  const code = error instanceof Error ? error.message : "";
  return SAFE_COMPOSER_FAILURE_STAGES.has(code) ? code : "composer_runtime_error";
}

export function safeEvidenceProgramFailureStage(error) {
  const code = error instanceof Error ? error.message : "";
  return SAFE_EVIDENCE_PROGRAM_FAILURE_STAGES.has(code)
    ? code
    : "evidence_program_runtime_error";
}

function processCompositionCapsules() {
  const existing = globalThis[COMPOSITION_CAPSULE_STORE];
  if (existing instanceof Map) return existing;
  const store = new Map();
  Object.defineProperty(globalThis, COMPOSITION_CAPSULE_STORE, {
    value: store,
    configurable: false,
    enumerable: false,
    writable: false,
  });
  return store;
}

function pruneCompositionCapsules(now = Date.now()) {
  const store = processCompositionCapsules();
  for (const [nonce, entry] of store) {
    if (!entry || entry.expires_at <= now) {
      entry?.composer?.dispose();
      store.delete(nonce);
    }
  }
  while (store.size >= MAX_COMPOSITION_CAPSULES) {
    const nonce = store.keys().next().value;
    store.get(nonce)?.composer?.dispose();
    store.delete(nonce);
  }
  return store;
}

export function safeCompositionCapsule(value) {
  let encoded;
  try {
    encoded = JSON.stringify(value);
  } catch {
    return null;
  }
  if (
    !encoded
    || encoded.length > MAX_COMPOSITION_CAPSULE_CHARS
    || PRIVATE_LEDGER_RE.test(encoded)
    || containsUnsafeJson(value)
  ) return null;
  return JSON.parse(encoded);
}

function storeCompositionCapsule(nonce, value, composer = null, sourceCurrent = null) {
  if (!HANDOFF_NONCE_RE.test(nonce)) return false;
  const capsule = safeCompositionCapsule(value);
  if (!capsule) return false;
  const store = pruneCompositionCapsules();
  if (store.has(nonce)) return false;
  store.set(nonce, { expires_at: Date.now() + COMPOSITION_CAPSULE_TTL_MS, capsule, composer, sourceCurrent });
  return true;
}

function consumeCompositionCapsule(nonce) {
  if (!HANDOFF_NONCE_RE.test(nonce)) return null;
  const store = pruneCompositionCapsules();
  const entry = store.get(nonce);
  store.delete(nonce);
  if (!entry) return null;
  if (entry.sourceCurrent?.() === false) {
    entry.composer?.dispose();
    throw new Error("source_generation_changed");
  }
  const capsule = safeCompositionCapsule(entry.capsule);
  if (!capsule) {
    entry.composer?.dispose();
    return null;
  }
  return { capsule, composer: entry.composer, sourceCurrent: entry.sourceCurrent };
}

function visibleAnswerText(text) {
  if (typeof text !== "string") return "";
  const visible = [];
  let index = 0;
  let closer = "";
  while (index < text.length) {
    if (closer) {
      if (text.startsWith(closer, index)) {
        index += closer.length;
        closer = "";
      } else {
        if (text[index] === "\n") visible.push("\n");
        index += 1;
      }
      continue;
    }
    const opener = ["```", "$$", "\\[", "\\(", "`"].find((value) => text.startsWith(value, index));
    if (opener) {
      closer = { "```": "```", "$$": "$$", "\\[": "\\]", "\\(": "\\)", "`": "`" }[opener];
      index += opener.length;
      continue;
    }
    visible.push(text[index]);
    index += 1;
  }
  return visible.join("");
}

function orderedMatches(text, pattern) {
  const values = [];
  for (const match of visibleAnswerText(text).matchAll(pattern)) {
    if (!values.includes(match[1])) values.push(match[1]);
  }
  return values;
}

function orderedStructureIds(text) {
  return orderedMatches(text, /\[((?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8})\]/g);
}

function orderedExternalIds(text) {
  return orderedMatches(text, /\[(web-[0-9a-f]{12})\]/g);
}

function sameOrderedIds(actual, expected) {
  return actual.length === expected.length && actual.every((id, index) => id === expected[index]);
}

function sameIdSet(actual, expected) {
  const actualSet = new Set(actual);
  const expectedSet = new Set(expected);
  return actualSet.size === expectedSet.size && [...actualSet].every((id) => expectedSet.has(id));
}

function renderCitedBlockText(text, documentIds, externalIds) {
  const citations = [...documentIds, ...externalIds].map((id) => `[${id}]`).join(" ");
  if (!citations) return text;
  const punctuation = text.match(/([.!?。！？])$/u);
  if (!punctuation) return `${text} ${citations}`;
  return `${text.slice(0, -punctuation[1].length)} ${citations}${punctuation[1]}`;
}

function validIdLists(documentIds, externalIds, supportBoundary = false) {
  return (
    Array.isArray(documentIds)
    && documentIds.length <= MAX_DOCUMENT_CITATIONS
    && documentIds.every((id) => typeof id === "string" && STRUCTURE_ID_RE.test(id))
    && new Set(documentIds).size === documentIds.length
    && Array.isArray(externalIds)
    && (documentIds.length + externalIds.length > 0 || supportBoundary)
    && externalIds.length <= 3
    && externalIds.every((id) => typeof id === "string" && EXTERNAL_ID_RE.test(id))
    && new Set(externalIds).size === externalIds.length
  );
}

export function draftCitationBudgetIssue(blocks) {
  if (!Array.isArray(blocks) || blocks.length < 1 || blocks.length > MAX_DRAFT_BLOCKS) {
    return "draft_invalid";
  }
  if (blocks.some((block) => (
    !Array.isArray(block?.documentIds)
    || block.documentIds.length > MAX_DOCUMENT_CITATIONS
    || !Array.isArray(block?.externalIds)
  ))) {
    return "draft_citation_limit";
  }
  const externalIds = new Set(blocks.flatMap((block) => block.externalIds));
  return externalIds.size > MAX_EXTERNAL_CITATIONS ? "draft_citation_limit" : null;
}

function requestItemIssue(item, answer, boundaryTexts) {
  if (
    !item
    || typeof item.request_text !== "string"
    || item.request_text.length < 1
    || item.request_text.length > MAX_REQUEST_TEXT_CHARS
    || typeof item.answer_text !== "string"
    || item.answer_text.length < 1
    || item.answer_text.length > MAX_REQUEST_ANSWER_CHARS
  ) {
    return "request_item_invalid";
  }
  if (!answer.includes(item.answer_text)) {
    return "request_answer_span_missing";
  }
  if (!validIdLists(item.document_ids, item.external_ids, boundaryTexts.has(item.answer_text))) {
    return "request_id_list_invalid";
  }
  if (
    !sameOrderedIds(orderedStructureIds(item.answer_text), item.document_ids)
    || !sameOrderedIds(orderedExternalIds(item.answer_text), item.external_ids)
  ) {
    return "request_citation_mismatch";
  }
  return "";
}

function claimIssue(claim, answer, boundaryTexts) {
  if (
    !claim
    || typeof claim.text !== "string"
    || claim.text.length < 1
    || claim.text.length > MAX_RENDERED_CLAIM_TEXT_CHARS
  ) {
    return "claim_item_invalid";
  }
  if (!answer.includes(claim.text)) {
    return "claim_answer_span_missing";
  }
  if (!validIdLists(claim.document_ids, claim.external_ids, boundaryTexts.has(claim.text))) {
    return "claim_id_list_invalid";
  }
  if (
    !sameOrderedIds(orderedStructureIds(claim.text), claim.document_ids)
    || !sameOrderedIds(orderedExternalIds(claim.text), claim.external_ids)
  ) {
    return "claim_citation_mismatch";
  }
  return "";
}

function scopeItemIssue(item, answer, trustedRequestTexts, boundaryTexts) {
  if (
    !item
    || typeof item.answer_text !== "string"
    || item.answer_text.length < 1
    || item.answer_text.length > MAX_REQUEST_ANSWER_CHARS
    || !answer.includes(item.answer_text)
    || !["requested", "required_prerequisite", "optional"].includes(item.relation)
    || typeof item.request_text !== "string"
    || item.request_text.length > MAX_REQUEST_TEXT_CHARS
  ) {
    return "scope_item_invalid";
  }
  if (item.relation === "requested" && (!item.request_text || !trustedRequestTexts.some((text) => text.includes(item.request_text)))) {
    return "scope_request_span_invalid";
  }
  if (!validIdLists(item.document_ids, item.external_ids, boundaryTexts.has(item.answer_text))) return "scope_id_list_invalid";
  if (
    !sameOrderedIds(orderedStructureIds(item.answer_text), item.document_ids)
    || !sameOrderedIds(orderedExternalIds(item.answer_text), item.external_ids)
  ) {
    return "scope_citation_mismatch";
  }
  return "";
}

function trustedRequestTexts() {
  try {
    const value = JSON.parse(process.env.DOCPIN_TRUSTED_SEARCH_CONTEXT || "[]");
    return Array.isArray(value)
      ? value.filter((item) => typeof item === "string" && item.trim()).slice(-4).map((item) => item.trim().slice(0, MAX_TRUSTED_CONTEXT_ITEM_CHARS))
      : [];
  } catch {
    return [];
  }
}

function safeLedgerItem(value) {
  let serialized;
  try {
    serialized = JSON.stringify(value, (_key, child) => (
      typeof child === "string" ? child.replace(LEDGER_CONTROL_CHAR_RE, " ") : child
    ));
  } catch {
    return null;
  }
  if (!serialized || serialized.length > MAX_LEDGER_ITEM_CHARS || PRIVATE_LEDGER_RE.test(serialized)) return null;
  const normalized = JSON.parse(serialized);
  return containsUnsafeJson(normalized) ? null : normalized;
}

function reviewLedgerMetadata(id, value) {
  const metadata = { id };
  if (!value || typeof value !== "object") return metadata;
  for (const key of ["kind", "title", "source_format", "source_url", "display_url"]) {
    if (typeof value[key] === "string" && value[key].trim()) metadata[key] = value[key].trim();
  }
  for (const key of ["page", "page_no", "page_count"]) {
    if (Number.isInteger(value[key]) && value[key] > 0) metadata[key] = value[key];
  }
  if (Array.isArray(value.pages)) metadata.pages = value.pages.filter((item) => Number.isInteger(item) && item > 0).slice(0, 8);
  return metadata;
}

function projectedReviewLedgerItem(id, value, visualCertificate) {
  const serialized = JSON.stringify(value);
  if (
    serialized.length <= MAX_INLINE_REVIEW_LEDGER_ITEM_CHARS
    || (EXTERNAL_ID_RE.test(id) && serialized.length <= MAX_LEDGER_ITEM_CHARS)
  ) return value;
  if (visualCertificate && ["resolved", "partial", "unresolved"].includes(visualCertificate.status)) {
    return { ...reviewLedgerMetadata(id, value), exact_visual_certificate: visualCertificateHasSupport(visualCertificate) };
  }
  return null;
}

function rememberEvidenceLedger(value, ledger) {
  if (!value || typeof value !== "object") return;
  for (const key of ["selected_details", "evidence"]) {
    const items = Array.isArray(value[key]) ? value[key] : [];
    for (const item of items) {
      const id = typeof item?.id === "string" ? item.id : "";
      const safe = STRUCTURE_ID_RE.test(id) ? safeLedgerItem(item) : null;
      if (safe) ledger.set(id, safe);
    }
  }
}

function boundedScoutBbox(value) {
  if (typeof value === "string") {
    const bbox = value.trim();
    return bbox && bbox.length <= 160 && !PRIVATE_LEDGER_RE.test(bbox) ? bbox : null;
  }
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const keys = Object.keys(value);
  if (keys.some((key) => !["l", "t", "r", "b"].includes(key))) return null;
  const bbox = {};
  for (const key of ["l", "t", "r", "b"]) {
    if (!Number.isFinite(value[key])) return null;
    bbox[key] = value[key];
  }
  return bbox;
}

function boundedScoutCandidate(value) {
  const id = typeof value?.id === "string" ? value.id : "";
  if (!STRUCTURE_ID_RE.test(id)) return null;
  const candidate = { id };
  for (const key of ["kind", "label", "title", "section_id", "preview", "expression", "text", "excerpt", "caption"]) {
    if (typeof value[key] === "string" && value[key].trim()) candidate[key] = value[key].trim().slice(0, MAX_SCOUT_TEXT_CHARS);
  }
  for (const key of ["page", "page_no"]) {
    if (Number.isInteger(value[key]) && value[key] > 0) candidate[key] = value[key];
  }
  if (Array.isArray(value.pages)) candidate.pages = value.pages.filter((item) => Number.isInteger(item) && item > 0).slice(0, 8);
  if (value.visual_available === true) candidate.visual_available = true;
  const bbox = boundedScoutBbox(value.bbox);
  if (bbox) candidate.bbox = bbox;
  const serialized = JSON.stringify(candidate);
  return serialized.length <= 8 * 1024 && !PRIVATE_LEDGER_RE.test(serialized) ? candidate : null;
}

function liveDocumentTargets(ids, candidates) {
  return ids.slice(0, 3).map((id) => {
    const item = candidates.get(id) || {};
    const page = item.page || item.page_no || item.pages?.[0];
    const kind = item.kind || "Document passage";
    return {
      label: ["section", "heading", "document"].includes(kind) ? item.title || item.label || kind : kind,
      detail: page ? `Page ${page}` : "Selected document evidence",
      state: "reading",
    };
  }).filter((target, index, targets) => targets.findIndex((item) => item.label === target.label && item.detail === target.detail) === index);
}

function documentNavigationQueries(plan) {
  const queries = [];
  for (let index = 0; index < 4; index += 1) {
    for (const unit of plan) {
      const value = unit.navigation_queries?.[index];
      if (value && !queries.includes(value)) queries.push(value);
      if (queries.length === 4) return queries;
    }
  }
  return queries;
}

async function expandedStructureScoutCandidates(sourceId, signal, navigationQueries = []) {
  const candidates = new Map();
  const navigations = [];
  const seenCursors = new Set();
  let cursor = "";
  for (let pass = 0; pass < MAX_STRUCTURE_SCOUT_PASSES && candidates.size < MAX_SCOUT_CANDIDATES; pass += 1) {
    const requestQuery = cursor
      ? { source_id: sourceId, cursor }
      : { source_id: sourceId, scope: "document", limit: MAX_STRUCTURE_SCOUT_PAGE_ITEMS };
    const result = await requestJson(`/api/paper-agent/inventory${query(requestQuery)}`, { signal });
    if (!result.ok) throw new Error("structure_scout_inventory_unavailable");
    const navigation = boundedNavigation(result.data?.navigation);
    if (!navigation) throw new Error("structure_scout_navigation_invalid");
    navigations.push(navigation);
    for (const item of navigation.items) {
      const candidate = boundedScoutCandidate(item);
      if (candidate) candidates.set(candidate.id, candidate);
      if (candidates.size >= MAX_SCOUT_CANDIDATES) break;
    }
    if (pass === 0 && Number(result.data?.paper_agent?.page_count) > 200 && navigationQueries.length) {
      const queries = [...new Set(navigationQueries)].slice(0, 4);
      const queryBudget = Math.floor((MAX_SCOUT_CANDIDATES - candidates.size) / queries.length);
      const limit = Math.min(12, queryBudget);
      for (const textQuery of queries) {
        const focused = await requestJson(`/api/paper-agent/inventory${query({ source_id: sourceId, scope: "document", text_query: textQuery, limit })}`, { signal });
        if (!focused.ok) throw new Error("structure_scout_inventory_unavailable");
        const selected = boundedNavigation(focused.data?.navigation);
        if (!selected) throw new Error("structure_scout_navigation_invalid");
        navigations.push(selected);
        for (const item of selected.items) {
          const candidate = boundedScoutCandidate(item);
          if (candidate) candidates.set(candidate.id, candidate);
        }
        const pages = [...new Set(selected.items.flatMap(item => item.pages || []))].slice(0, 2);
        const pageLimit = Math.min(MAX_STRUCTURE_SCOUT_PAGE_ITEMS, Math.floor((queryBudget - selected.items.length) / Math.max(1, pages.length)));
        for (const page of pages) {
          if (pageLimit < 1) break;
          const nearby = await requestJson(`/api/paper-agent/inventory${query({ source_id: sourceId, scope: "page", page, limit: pageLimit })}`, { signal });
          if (!nearby.ok) throw new Error("structure_scout_inventory_unavailable");
          const context = boundedNavigation(nearby.data?.navigation);
          if (!context) throw new Error("structure_scout_navigation_invalid");
          navigations.push(context);
          for (const item of context.items) {
            const candidate = boundedScoutCandidate(item);
            if (candidate) candidates.set(candidate.id, candidate);
          }
        }
      }
    }
    if (!navigation.has_more) break;
    const nextCursor = typeof navigation.next_cursor === "string" ? navigation.next_cursor : "";
    if (!nextCursor || seenCursors.has(nextCursor)) throw new Error("structure_scout_cursor_invalid");
    seenCursors.add(nextCursor);
    cursor = nextCursor;
  }
  return { candidates, navigations };
}

function semanticSpineScoutBundle(data, sourceId) {
  const index = boundedSemanticSpine(data, sourceId);
  if (index.spine_status !== "ready" || !Array.isArray(index.cards) || !index.cards.length) return null;
  const cardKeys = index.cards.map((card) => card.key).filter(Boolean).slice(0, MAX_SPINE_INDEX_CARDS);
  const details = boundedSemanticSpine(data, sourceId, cardKeys);
  const candidates = [];
  const candidateMap = new Map();
  for (const card of details.cards || []) {
    const evidenceIds = [...new Set([...(card.refs || []), ...(card.artifact_ids || [])])]
      .filter((id) => STRUCTURE_ID_RE.test(id));
    if (!evidenceIds.length) continue;
    candidates.push({
      card_key: card.key,
      summary: card.summary,
      evidence_ids: evidenceIds,
      unresolved: card.unresolved,
      links: card.links,
    });
    for (const id of evidenceIds) candidateMap.set(id, { id, card_key: card.key });
  }
  return candidates.length && candidateMap.size ? { candidates, candidateMap } : null;
}

function rememberScoutCandidates(value, ledger) {
  if (ledger.size >= MAX_SCOUT_CANDIDATES) return;
  if (Array.isArray(value)) {
    for (const item of value) rememberScoutCandidates(item, ledger);
    return;
  }
  if (!value || typeof value !== "object") return;
  const candidate = boundedScoutCandidate(value);
  if (candidate) {
    const merged = boundedScoutCandidate({ ...ledger.get(candidate.id), ...candidate });
    if (merged) ledger.set(candidate.id, merged);
  }
  for (const child of Object.values(value)) rememberScoutCandidates(child, ledger);
}

function boundedScoutOutput(value, allowedIds, allowedObligationIds = new Set()) {
  const selected = Array.isArray(value?.evidence_ids)
    ? [...new Set(value.evidence_ids.filter((id) => typeof id === "string" && allowedIds.has(id)))].slice(0, MAX_STRUCTURE_SCOUT_SELECTED_IDS)
    : [];
  if (Array.isArray(value?.evidence_ids) && selected.length !== value.evidence_ids.length) return null;
  const observations = [];
  const sourceObservations = Array.isArray(value?.observations) ? value.observations : [];
  for (const item of sourceObservations.slice(0, 12)) {
    const evidenceId = typeof item?.evidence_id === "string" ? item.evidence_id : "";
    const text = typeof item === "string" ? item.trim() : typeof item?.text === "string" ? item.text.trim() : "";
    if (!allowedIds.has(evidenceId) || !text || text.length > 320 || PRIVATE_LEDGER_RE.test(text)) return null;
    observations.push({ evidence_id: evidenceId, text });
  }
  const missing = Array.isArray(value?.missing_evidence)
    ? value.missing_evidence.filter((item) => typeof item === "string" && item.trim() && item.length <= 240 && !PRIVATE_LEDGER_RE.test(item)).slice(0, 8)
    : [];
  if (Array.isArray(value?.missing_evidence) && missing.length !== value.missing_evidence.length) return null;
  const visualRequests = [];
  const rawVisualRequests = Array.isArray(value?.visual_requests) ? value.visual_requests : [];
  const seenVisualIds = new Set();
  for (const item of rawVisualRequests) {
    const evidenceId = typeof item?.evidence_id === "string" ? item.evidence_id : "";
    const obligationIds = Array.isArray(item?.obligation_ids) ? item.obligation_ids : [];
    if (
      !selected.includes(evidenceId)
      || seenVisualIds.has(evidenceId)
      || obligationIds.length < 1
      || obligationIds.length > 8
      || new Set(obligationIds).size !== obligationIds.length
      || obligationIds.some((id) => !allowedObligationIds.has(id))
    ) return null;
    seenVisualIds.add(evidenceId);
    visualRequests.push({ evidence_id: evidenceId, obligation_ids: [...obligationIds] });
  }
  if (visualRequests.length > MAX_VISUAL_SCOUT_ANCHORS) return null;
  return { evidence_ids: selected, observations, missing_evidence: missing, visual_requests: visualRequests };
}

function visualCertificateKey(sourceId, evidenceId) {
  return `${sourceId}\u0000${evidenceId}`;
}

function boundedVisualScoutCertificates(value, sourceId, targets, result, sourceChecked = false) {
  const rawItems = Array.isArray(value?.items) ? value.items : [];
  const targetById = new Map((Array.isArray(targets) ? targets : []).map((item) => [item.evidence_id, item.obligation_ids]));
  const byId = new Map();
  if (targetById.size < 1 || rawItems.length !== targetById.size) return null;
  if (sourceChecked) {
    if (rawItems.some(item => !visualCertificateSizeValid(item))
      || !validateVisualScoutSubmission(value, targets)) return null;
  } else if (rawItems.some(item => Object.hasOwn(item || {}, "source_audit_rejections"))) return null;
  for (const raw of rawItems) {
    const evidenceId = typeof raw?.evidence_id === "string" ? raw.evidence_id : "";
    const status = raw?.status;
    const targetIds = targetById.get(evidenceId) || [];
    const supportedIds = Array.isArray(raw?.supported_obligation_ids) ? raw.supported_obligation_ids : [];
    const unresolvedIds = Array.isArray(raw?.unresolved_obligation_ids) ? raw.unresolved_obligation_ids : [];
    const observations = Array.isArray(raw?.observations)
      ? raw.observations.map((item) => ({
          text: typeof item?.text === "string" ? item.text.trim() : "",
          obligation_ids: Array.isArray(item?.obligation_ids) ? item.obligation_ids : [],
        }))
      : [];
    const missingEvidence = Array.isArray(raw?.missing_evidence)
      ? raw.missing_evidence.map((item) => ({
          text: typeof item?.text === "string" ? item.text.trim() : "",
          obligation_ids: Array.isArray(item?.obligation_ids) ? item.obligation_ids : [],
        }))
      : [];
    const accountedIds = [...supportedIds, ...unresolvedIds];
    const observationIds = new Set(observations.flatMap((item) => item.obligation_ids));
    const missingIds = new Set(missingEvidence.flatMap((item) => item.obligation_ids));
    if (
      !targetById.has(evidenceId)
      || byId.has(evidenceId)
      || !["resolved", "partial", "unresolved"].includes(status)
      || !sameIdSet(accountedIds, targetIds)
      || new Set(accountedIds).size !== accountedIds.length
      || (status === "resolved" && (supportedIds.length !== targetIds.length || unresolvedIds.length || missingEvidence.length))
      || (status === "partial" && (!supportedIds.length || (!unresolvedIds.length && !missingEvidence.length)))
      || (status === "unresolved" && (supportedIds.length || unresolvedIds.length !== targetIds.length))
      || observations.length !== (Array.isArray(raw?.observations) ? raw.observations.length : -1)
      || observations.length > 12
      || observations.some((item) => (
        !item.text
        || item.text.length > MAX_VISUAL_OBSERVATION_CHARS
        || PRIVATE_LEDGER_RE.test(item.text)
        || !item.obligation_ids.length
        || new Set(item.obligation_ids).size !== item.obligation_ids.length
        || item.obligation_ids.some((id) => !supportedIds.includes(id))
      ))
      || supportedIds.some((id) => !observationIds.has(id))
      || missingEvidence.length !== (Array.isArray(raw?.missing_evidence) ? raw.missing_evidence.length : -1)
      || missingEvidence.length > (sourceChecked ? 9 : 8)
      || missingEvidence.some((item) => (
        !item.text
        || item.text.length > 240
        || PRIVATE_LEDGER_RE.test(item.text)
        || !item.obligation_ids.length
        || new Set(item.obligation_ids).size !== item.obligation_ids.length
        || item.obligation_ids.some((id) => !targetIds.includes(id))
      ))
      || unresolvedIds.some((id) => !missingIds.has(id))
    ) {
      return null;
    }
    byId.set(evidenceId, {
      source_id: sourceId,
      evidence_id: evidenceId,
      status,
      target_obligation_ids: [...targetIds],
      supported_obligation_ids: [...supportedIds],
      unresolved_obligation_ids: [...unresolvedIds],
      observations,
      missing_evidence: missingEvidence,
      ...(sourceChecked && raw.source_audit_rejections !== undefined
        ? {source_audit_rejections: structuredClone(raw.source_audit_rejections)} : {}),
      attestation: {
        role: "visual_scout",
        generation: Number.isInteger(result?.generation) ? result.generation : 0,
        duration_ms: Number.isInteger(result?.duration_ms) ? Math.max(0, result.duration_ms) : 0,
      },
    });
  }
  return [...targetById.keys()].map((evidenceId) => byId.get(evidenceId));
}

function visualCertificateHasSupport(value) {
  return ["resolved", "partial"].includes(value?.status)
    && Array.isArray(value?.supported_obligation_ids)
    && value.supported_obligation_ids.length > 0;
}

function mergeVisualCertificateItems(previousItems, currentItems, allowedIds, maxItems) {
  const merged = [];
  for (const item of [...previousItems, ...currentItems]) {
    const obligationIds = item.obligation_ids.filter((id) => allowedIds.has(id));
    if (!obligationIds.length) continue;
    const existing = merged.find((candidate) => candidate.text === item.text);
    if (existing) {
      existing.obligation_ids = [...new Set([...existing.obligation_ids, ...obligationIds])];
    } else {
      merged.push({ text: item.text, obligation_ids: [...new Set(obligationIds)] });
    }
  }
  if (merged.length > maxItems) return null;
  return merged;
}

function mergeVisualCertificates(previous, current) {
  if (!previous) return current;
  if (
    previous.source_id !== current.source_id
    || previous.evidence_id !== current.evidence_id
  ) return null;
  const targetIds = [...new Set([
    ...previous.target_obligation_ids,
    ...current.target_obligation_ids,
  ])];
  const supportedIds = [...new Set([
    ...previous.supported_obligation_ids,
    ...current.supported_obligation_ids,
  ])];
  const supported = new Set(supportedIds);
  const unresolvedIds = targetIds.filter((id) => !supported.has(id));
  const observations = mergeVisualCertificateItems(
    previous.observations,
    current.observations,
    supported,
    12,
  );
  const missingEvidence = mergeVisualCertificateItems(
    previous.missing_evidence,
    current.missing_evidence,
    new Set(targetIds),
    9,
  );
  const rejections = new Map();
  for (const item of [...(previous.source_audit_rejections || []), ...(current.source_audit_rejections || [])]) {
    if (rejections.has(item.id) && JSON.stringify(rejections.get(item.id)) !== JSON.stringify(item)) return null;
    rejections.set(item.id, structuredClone(item));
  }
  if (
    !observations
    || !missingEvidence
    || rejections.size > 24
    || supportedIds.some((id) => !observations.some((item) => item.obligation_ids.includes(id)))
    || unresolvedIds.some((id) => !missingEvidence.some((item) => item.obligation_ids.includes(id)))
  ) return null;
  const merged = {
    ...current,
    status: !supportedIds.length ? "unresolved"
      : unresolvedIds.length || missingEvidence.length ? "partial" : "resolved",
    target_obligation_ids: targetIds,
    supported_obligation_ids: supportedIds,
    unresolved_obligation_ids: unresolvedIds,
    observations,
    missing_evidence: missingEvidence,
    ...(rejections.size ? {source_audit_rejections: [...rejections.values()]} : {}),
  };
  return visualCertificateSizeValid(merged)
    && validateVisualScoutSubmission({items: [merged]}, [{evidence_id: merged.evidence_id, obligation_ids: targetIds}])
    ? merged : null;
}

function visualCertificateCovers(value, obligationIds) {
  const targetIds = new Set(Array.isArray(value?.target_obligation_ids) ? value.target_obligation_ids : []);
  return Array.isArray(obligationIds)
    && obligationIds.every((id) => targetIds.has(id));
}

function reviewIssues(answer, audit, ledger, requestTexts, boundaryTexts) {
  const review = audit?.semantic_review;
  const requestAudit = audit?.request_fulfillment;
  const requestItems = Array.isArray(requestAudit?.items) ? requestAudit.items : [];
  const claimAudit = audit?.claim_evidence;
  const claims = Array.isArray(claimAudit?.claims) ? claimAudit.claims : [];
  const scopeAudit = audit?.scope_audit;
  const scopeItems = Array.isArray(scopeAudit?.items) ? scopeAudit.items : [];
  const externalSupport = scopeAudit?.external_support;
  const externalSourceAudit = audit?.external_source_audit;
  const externalSources = Array.isArray(externalSourceAudit?.sources) ? externalSourceAudit.sources : [];
  const issues = [];
  const qualityIssues = [];
  if (!review || !["request_fulfilled", "requested_evidence_available", "evidence_supported", "scope_proportionate", "explanation_complete"].every((key) => typeof review[key] === "boolean")) {
    issues.push("semantic_review_invalid");
  } else {
    const failureCode = review.failure_code;
    if (
      !["none", "missing_document_evidence", "missing_external_evidence", "unsupported_requested_detail", "invalid_scope_plan"].includes(failureCode)
      || (review.request_fulfilled === true && review.requested_evidence_available === true
        && review.explanation_complete === true && failureCode !== "none")
      || ((review.request_fulfilled === false || review.requested_evidence_available === false) && failureCode === "none")
    ) issues.push("request_fulfillment_failure_invalid");
    if (!review.evidence_supported) issues.push("evidence_unsupported");
    if (!review.scope_proportionate) qualityIssues.push("scope_disproportionate");
    if (!review.explanation_complete) qualityIssues.push("explanation_incomplete");
  }
  if (!requestAudit || typeof requestAudit.complete !== "boolean" || requestItems.length < 1 || requestItems.length > MAX_REQUEST_MAPPINGS) {
    issues.push("request_fulfillment_invalid");
  }
  if (boundaryTexts.size && review?.requested_evidence_available !== false) issues.push("boundary_reported_as_supported");
  issues.push(...requestItems.map((item) => requestItemIssue(item, answer, boundaryTexts)).filter(Boolean));
  if (!claimAudit || claimAudit.complete !== true || claims.length < 1 || claims.length > MAX_CLAIM_ITEMS) {
    issues.push("claim_evidence_invalid");
  }
  issues.push(...claims.map((claim) => claimIssue(claim, answer, boundaryTexts)).filter(Boolean));
  if (!scopeAudit || scopeAudit.complete !== true || scopeItems.length < 1 || scopeItems.length > MAX_CLAIM_ITEMS) {
    issues.push("scope_audit_invalid");
  }
  issues.push(...scopeItems.map((item) => scopeItemIssue(item, answer, requestTexts, boundaryTexts)).filter(Boolean));
  const auditedDocumentIds = claims.flatMap((claim) => Array.isArray(claim?.document_ids) ? claim.document_ids : []);
  const auditedExternalIds = claims.flatMap((claim) => Array.isArray(claim?.external_ids) ? claim.external_ids : []);
  if (!sameIdSet(orderedStructureIds(answer), auditedDocumentIds) || !sameIdSet(orderedExternalIds(answer), auditedExternalIds)) {
    issues.push("claim_coverage_mismatch");
  }
  if (claims.some((claim) => !scopeItems.some((item) => item.answer_text.includes(claim.text) || claim.text.includes(item.answer_text)))) {
    issues.push("scope_coverage_mismatch");
  }
  const citedIds = [...orderedStructureIds(answer), ...orderedExternalIds(answer)];
  if (orderedStructureIds(answer).length < 1 && !(claims.length > 0
    && claims.every((claim) => boundaryTexts.has(claim?.text)
      && Array.isArray(claim.document_ids) && claim.document_ids.length === 0
      && Array.isArray(claim.external_ids) && claim.external_ids.length === 0)
    && answer === claims.map((claim) => claim.text).join("\n\n"))) issues.push("answer_document_unanchored");
  if (citedIds.some((id) => !ledger.has(id))) issues.push("citation_not_in_request_ledger");
  if (
    !externalSupport
    || typeof externalSupport.requested !== "boolean"
    || !["not_requested", "satisfied", "unavailable"].includes(externalSupport.status)
    || typeof externalSupport.failure !== "string"
    || externalSupport.failure.length > 320
  ) {
    issues.push("external_support_audit_invalid");
  } else if (
    (externalSupport.requested === false && externalSupport.status !== "not_requested")
    || (externalSupport.status === "unavailable" && (
      !externalSupport.failure.trim()
      || review?.requested_evidence_available !== false
    ))
  ) {
    issues.push("external_support_audit_inconsistent");
  } else if (externalSupport.status === "satisfied" && orderedExternalIds(answer).length === 0) {
    qualityIssues.push("external_answer_coverage_incomplete");
  }
  const citedExternalIds = orderedExternalIds(answer);
  if (
    !externalSourceAudit
    || externalSourceAudit.complete !== true
    || externalSources.length !== citedExternalIds.length
    || !sameIdSet(externalSources.map((item) => item?.source_id), citedExternalIds)
  ) {
    issues.push("external_source_audit_invalid");
  } else if (externalSources.some((item) => (
    item?.acceptable !== true
    || (
      item?.support_scope === "orientation"
        ? !["primary", "official", "secondary"].includes(item?.authority)
        : !["primary", "official"].includes(item?.authority)
    )
  ))) {
    issues.push("external_source_authority_insufficient");
  }
  return { issues: [...new Set([...issues, ...qualityIssues])], blockingIssues: [...new Set(issues)] };
}

function requiredExternalRecovery(snapshot) {
  if (snapshot?.terminal_reason === "external_search_anchor_missing") return null;
  const candidateId = typeof snapshot?.next_candidate_id === "string" ? snapshot.next_candidate_id : "";
  const searchInvocations = Math.max(0, Number(snapshot?.search_invocations) || 0);
  const searchAttempts = Math.max(0, Number(snapshot?.search_attempts) || 0);
  const searchesRemaining = Math.max(0, MAX_EXTERNAL_SEARCHES - Math.max(searchInvocations, searchAttempts));
  const obligationIds = Array.isArray(snapshot?.recovery_obligation_ids)
    ? snapshot.recovery_obligation_ids.filter((id) => typeof id === "string").slice(0, 24)
    : [];
  const withObligations = (value) => obligationIds.length ? { ...value, obligation_ids: obligationIds } : value;
  if ((Number(snapshot?.fetch_attempts) || 0) >= MAX_EXTERNAL_FETCH_ATTEMPTS) return null;
  if (snapshot?.candidate_selection_required === true) {
    return withObligations({
      required: true,
      action: "select_candidates",
      searches_remaining: searchesRemaining,
      fetches_remaining: Math.max(0, MAX_EXTERNAL_FETCH_ATTEMPTS - (Number(snapshot.fetch_attempts) || 0)),
    });
  }
  if (snapshot?.authority_retry_required === true) {
    if (snapshot.candidate_fetch_ready === true && candidateId && snapshot.fetch_attempts < MAX_EXTERNAL_FETCH_ATTEMPTS) {
      return withObligations({
        required: true,
        action: "fetch",
        candidate_id: candidateId,
        searches_remaining: 0,
        fetches_remaining: MAX_EXTERNAL_FETCH_ATTEMPTS - snapshot.fetch_attempts,
      });
    }
    if (searchesRemaining > 0) {
      return withObligations({
        required: true,
        action: "search",
        searches_remaining: searchesRemaining,
        fetches_remaining: Math.max(0, MAX_EXTERNAL_FETCH_ATTEMPTS - snapshot.fetch_attempts),
      });
    }
  }
  if (!snapshot || snapshot.successful_fetches > 0) return null;
  if (snapshot.candidate_fetch_ready === true && candidateId) {
    return withObligations({
      required: true,
      action: "fetch",
      candidate_id: candidateId,
      searches_remaining: searchesRemaining,
      fetches_remaining: Math.max(0, MAX_EXTERNAL_FETCH_ATTEMPTS - snapshot.fetch_attempts),
    });
  }
  if (searchesRemaining > 0) {
    return withObligations({
      required: true,
      action: "search",
      searches_remaining: searchesRemaining,
      fetches_remaining: Math.max(0, MAX_EXTERNAL_FETCH_ATTEMPTS - snapshot.fetch_attempts),
    });
  }
  return null;
}

export function externalRecoveryState(snapshot, failures = [], pendingObligationIds = []) {
  const searches = Math.min(MAX_EXTERNAL_SEARCHES, Math.max(0, Number(snapshot?.search_attempts) || 0));
  const fetches = Math.min(MAX_EXTERNAL_FETCH_ATTEMPTS, Math.max(0, Number(snapshot?.fetch_attempts) || 0));
  const successfulFetches = Math.min(MAX_EXTERNAL_CITATIONS, Math.max(0, Number(snapshot?.successful_fetches) || 0));
  const recovery = requiredExternalRecovery(snapshot);
  const semanticRetryAvailable = snapshot?.authority_retry_available === true;
  const obligationIds = [...new Set([
    ...(Array.isArray(snapshot?.recovery_obligation_ids) ? snapshot.recovery_obligation_ids : []),
    ...(Array.isArray(pendingObligationIds) ? pendingObligationIds : []),
  ].filter((id) => typeof id === "string" && /^unit-\d+-obligation-\d+$/.test(id)))].slice(0, 24);
  const terminalReason = snapshot?.terminal_reason === "external_search_anchor_missing"
    ? snapshot.terminal_reason
    : "";
  let status = terminalReason ? "exhausted" : "not_started";
  if (recovery) status = "available";
  else if (obligationIds.length && semanticRetryAvailable) status = "available";
  else if (obligationIds.length) status = "exhausted";
  else if (successfulFetches > 0) status = "satisfied";
  else if (searches > 0 || fetches > 0) status = recovery ? "available" : "exhausted";
  const rawFailure = status === "exhausted" ? terminalReason || (Array.isArray(failures) ? failures.at(-1) : "") : "";
  const failure = typeof rawFailure === "string" && /^[a-z][a-z0-9_]{0,119}$/.test(rawFailure)
    ? rawFailure
    : status === "exhausted" ? "external_sources_exhausted" : "";
  return {
    status,
    search_attempts: searches,
    fetch_attempts: fetches,
    successful_fetches: successfulFetches,
    recovery_available: Boolean(recovery) || semanticRetryAvailable,
    obligation_ids: obligationIds,
    failure,
  };
}

export function firstUncoveredExplicitExternalObligationIds(scopePlan, authority) {
  const certificates = Array.isArray(authority) ? authority : [];
  for (const unit of scopedExternalEvidenceFocus(scopePlan, [])) {
    if (unit?.external_requirement !== "explicit_source_required") continue;
    const obligationIds = Array.isArray(unit?.obligations)
      ? unit.obligations.map((item) => item?.id).filter((id) => typeof id === "string")
      : [];
    const obligations = new Set(obligationIds);
    if (Array.isArray(unit.external_obligation_ids)) {
      const coveredIds = new Set(certificates.flatMap(certificate => certificate?.supported_obligation_ids || []));
      const missingIds = obligationIds.filter(id => !coveredIds.has(id));
      if (missingIds.length) return missingIds;
      continue;
    }
    const covered = certificates.some((certificate) => (
      Array.isArray(certificate?.supported_obligation_ids)
        ? certificate.supported_obligation_ids.some((id) => obligations.has(id))
        : true
    ));
    if (!covered) return obligationIds;
  }
  return [];
}

export function closureBudgetTerminalRecoveryState(
  recoveryState,
  closureAttempts,
  closureLimit = MAX_CLOSURE_REVIEW_ATTEMPTS,
) {
  if (
    !recoveryState
    || typeof recoveryState !== "object"
    || Array.isArray(recoveryState)
    || !Number.isInteger(closureAttempts)
    || !Number.isInteger(closureLimit)
    || closureLimit < 1
    || closureAttempts < closureLimit
    || recoveryState.recovery_available !== true
  ) return recoveryState;
  return {
    ...recoveryState,
    status: "exhausted",
    recovery_available: false,
    failure: "closure_recovery_budget_exhausted",
  };
}

export function externalRecoveryAdvanced(current, previous) {
  if (!current || !previous) return false;
  return ["search_invocations", "search_attempts", "fetch_attempts", "successful_fetches"].some((key) => (
    Math.max(0, Number(current[key]) || 0) > Math.max(0, Number(previous[key]) || 0)
  ));
}

export function preDraftExternalRecovery(snapshot) {
  if (!snapshot || Number(snapshot.search_invocations) < 1 || Number(snapshot.successful_fetches) > 0) return null;
  return requiredExternalRecovery(snapshot);
}

export function authorityForCitations(authority, externalIds) {
  if (!Array.isArray(authority) || !Array.isArray(externalIds)) return [];
  const citedIds = new Set(externalIds.filter((id) => typeof id === "string" && EXTERNAL_ID_RE.test(id)));
  return authority.filter((item) => citedIds.has(item?.source_id));
}

function revisionTargetKey(value) {
  if (value?.target_type === "claim" && typeof value.claim_id === "string") return `claim:${value.claim_id}`;
  if (value?.target_type === "request_unit" && Number.isInteger(value.request_unit)) return `request_unit:${value.request_unit}`;
  return "";
}

function validatedRevisionTargets(rawTargets, draft, scopePlan, rawAudit) {
  const issues = [];
  const targets = [];
  const seen = new Set();
  const claimIds = new Set(draft.claims.map((claim) => claim.id));
  const source = Array.isArray(rawTargets) ? rawTargets : [];
  if (!Array.isArray(rawTargets) || source.length > MAX_CLAIM_ITEMS) issues.push("revision_targets_invalid");
  for (const item of source.slice(0, MAX_CLAIM_ITEMS)) {
    const targetType = item?.target_type;
    const action = item?.action;
    const reason = item?.reason;
    const key = revisionTargetKey(item);
    const commonValid = (
      key
      && !seen.has(key)
      && ["remove", "replace", "resupport", "add"].includes(action)
      && ["unsupported", "optional", "incomplete", "missing_external_support", "scope", "presentation"].includes(reason)
    );
    let target;
    if (
      commonValid
      && targetType === "claim"
      && claimIds.has(item.claim_id)
      && item.request_unit === undefined
      && ["remove", "replace", "resupport"].includes(action)
      && ["unsupported", "optional", "scope", "presentation"].includes(reason)
      && (reason !== "presentation" || action === "replace")
    ) {
      target = { target_type: "claim", claim_id: item.claim_id, action, reason };
    } else if (
      commonValid
      && targetType === "request_unit"
      && Number.isInteger(item.request_unit)
      && item.request_unit >= 0
      && item.request_unit < scopePlan.length
      && item.claim_id === undefined
      && action === "add"
      && ["incomplete", "missing_external_support", "scope"].includes(reason)
    ) {
      target = { target_type: "request_unit", request_unit: item.request_unit, action, reason };
    }
    if (!target) {
      issues.push("revision_targets_invalid");
      continue;
    }
    seen.add(key);
    targets.push(target);
  }
  const semantic = rawAudit?.semantic_review;
  const needsRevision = (
    semantic?.request_fulfilled !== true
    || semantic?.evidence_supported !== true
    || semantic?.scope_proportionate !== true
    || semantic?.explanation_complete !== true
    || semantic?.scope_plan_valid !== true
  );
  if (needsRevision && targets.length === 0) issues.push("revision_targets_required");
  if (!needsRevision && targets.length > 0) issues.push("revision_targets_unexpected");
  return { targets, issues };
}

function materializeClosureAudit(rawAudit, closure) {
  if (!closure) return { audit: null, issues: [] };
  const expected = Array.isArray(closure.units) ? closure.units : [];
  const raw = rawAudit?.closure_audit;
  const items = Array.isArray(raw?.units) ? raw.units : [];
  const issues = [];
  const seen = new Set();
  const units = [];
  if (items.length !== expected.length || typeof raw?.complete !== "boolean") {
    issues.push("evidence_closure_audit_invalid");
  }
  for (const item of items) {
    const requestUnit = item?.request_unit;
    const expectedUnit = Number.isInteger(requestUnit) ? expected.find((unit) => unit.request_unit === requestUnit) : null;
    const state = item?.declared_state;
    const valid = item?.valid;
    const issue = item?.issue;
    if (
      !expectedUnit
      || seen.has(requestUnit)
      || state !== expectedUnit.state
      || typeof valid !== "boolean"
      || !["none", "closed_support_incomplete", "open_gap_unjustified", "contested_gap_unjustified", "state_inconsistent"].includes(issue)
      || (valid === true) !== (issue === "none")
    ) {
      issues.push("evidence_closure_audit_invalid");
      continue;
    }
    seen.add(requestUnit);
    units.push({ request_unit: requestUnit, declared_state: state, valid, issue });
    if (!valid) issues.push("evidence_closure_semantically_invalid");
  }
  const allValid = units.length === expected.length && units.every((unit) => unit.valid && unit.issue === "none");
  if (raw?.complete !== allValid) issues.push("evidence_closure_audit_invalid");
  if (!allValid) issues.push("evidence_closure_semantically_invalid");
  return {
    audit: { complete: raw?.complete === true && allValid, units: units.sort((left, right) => left.request_unit - right.request_unit) },
    issues: [...new Set(issues)],
  };
}

function validatedClosureReview(rawAudit, closure, options = {}) {
  const raw = rawAudit && typeof rawAudit === "object" && !Array.isArray(rawAudit) ? rawAudit : {};
  const expected = Array.isArray(closure?.units) ? closure.units : [];
  const items = Array.isArray(raw.units) ? raw.units : [];
  const allowedIssues = new Set([
    "none",
    "closed_support_incomplete",
    "open_gap_unjustified",
    "contested_gap_unjustified",
    "state_inconsistent",
    "paper_evidence_missing",
    "external_prerequisite_missing",
    "visual_support_missing",
  ]);
  const allowedRecoveries = new Set(["none", "revise_closure", "continue_document", "inspect_visual", "search_external"]);
  if (items.length !== expected.length || typeof raw.accepted !== "boolean") return null;
  const terminalDiagnosticsValid = !items.some(item => item?.valid === true
    && Object.keys(item.repair_evidence_ids || {}).length)
    || closureReviewValidationIssue(raw, expected,
      [...new Set(expected.flatMap(unit => unit.external_ids || []))], options) === null;
  const units = [];
  for (const [index, item] of items.entries()) {
    const supportBoundary = typeof item?.support_boundary === "string" ? item.support_boundary.trim() : "";
    const closureObligationIds = [
      ...(expected[index]?.support_joins || []).map((join) => join.obligation_id),
      ...(expected[index]?.unresolved_obligation_ids || []),
    ];
    const gapObligationIds = Array.isArray(item?.gap_obligation_ids) ? item.gap_obligation_ids : [];
    const evidenceRecovery = ["continue_document", "inspect_visual", "search_external"].includes(item?.recovery_action);
    if (
      item?.request_unit !== index
      || item?.declared_state !== expected[index]?.state
      || typeof item?.valid !== "boolean"
      || !allowedIssues.has(item?.issue)
      || !allowedRecoveries.has(item?.recovery_action)
      || !closureRecoveryMatchesIssue(item?.issue, item?.recovery_action)
      || !supportBoundary
      || supportBoundary.length > MAX_CLOSURE_SUPPORT_BOUNDARY_CHARS
      || containsUnsafeJson(supportBoundary)
      || new Set(gapObligationIds).size !== gapObligationIds.length
      || gapObligationIds.some((id) => !closureObligationIds.includes(id))
      || !validateClosureRepairEvidenceIds(item?.repair_evidence_ids, closureObligationIds)
      || (item.valid === true && Object.keys(item.repair_evidence_ids || {}).length && !terminalDiagnosticsValid)
      || (evidenceRecovery && gapObligationIds.length < 1)
      || (item.valid === false && item.recovery_action === "none")
      || ((item.valid === true) !== (item.issue === "none" && item.recovery_action === "none"))
    ) return null;
    units.push({
      request_unit: index,
      declared_state: item.declared_state,
      valid: item.valid,
      issue: item.issue,
      recovery_action: item.recovery_action,
      gap_obligation_ids: [...gapObligationIds],
      support_boundary: supportBoundary,
      ...(item.repair_evidence_ids ? {repair_evidence_ids: structuredClone(item.repair_evidence_ids)} : {}),
    });
  }
  const externalSupport = raw.external_support;
  const externalValid = externalSupport
    && typeof externalSupport.requested === "boolean"
    && ["not_requested", "satisfied", "unavailable"].includes(externalSupport.status)
    && typeof externalSupport.failure === "string"
    && externalSupport.failure.length <= 320
    && !containsUnsafeJson(externalSupport.failure)
    && ((externalSupport.requested === false && externalSupport.status === "not_requested" && !externalSupport.failure)
      || (externalSupport.requested === true && externalSupport.status === "satisfied" && !externalSupport.failure)
      || (externalSupport.requested === true && externalSupport.status === "unavailable" && Boolean(externalSupport.failure.trim())));
  const accepted = units.every((unit) => unit.valid) && externalValid;
  if (!externalValid || raw.accepted !== accepted) return null;
  return {
    accepted,
    units,
    external_support: {
      requested: externalSupport.requested,
      status: externalSupport.status,
      failure: externalSupport.failure,
    },
  };
}

function materializeVisualCertificateAudit(rawAudit, certificates) {
  const expected = Array.isArray(certificates) ? certificates : [];
  if (!expected.length) return { audit: null, issues: [] };
  const raw = rawAudit?.visual_certificate_audit;
  const items = Array.isArray(raw?.items) ? raw.items : [];
  const expectedIds = expected.map((item) => item.evidence_id);
  const seen = new Set();
  const materialized = [];
  const issues = [];
  if (items.length !== expectedIds.length || typeof raw?.complete !== "boolean") {
    issues.push("visual_certificate_audit_invalid");
  }
  for (const item of items) {
    const evidenceId = typeof item?.evidence_id === "string" ? item.evidence_id : "";
    const valid = item?.valid;
    const issue = item?.issue;
    if (
      !expectedIds.includes(evidenceId)
      || seen.has(evidenceId)
      || typeof valid !== "boolean"
      || !["none", "observation_support_incomplete", "scope_not_material", "certificate_inconsistent"].includes(issue)
      || (valid === true) !== (issue === "none")
    ) {
      issues.push("visual_certificate_audit_invalid");
      continue;
    }
    seen.add(evidenceId);
    materialized.push({ evidence_id: evidenceId, valid, issue });
    if (!valid) issues.push("visual_certificate_semantically_invalid");
  }
  const allValid = sameIdSet([...seen], expectedIds) && materialized.every((item) => item.valid && item.issue === "none");
  if (raw?.complete !== allValid) issues.push("visual_certificate_audit_invalid");
  return {
    audit: { complete: raw?.complete === true && allValid, items: materialized },
    issues: [...new Set(issues)],
  };
}

function materializeReviewAudit(rawAudit, draft, requestUnits, scopePlan) {
  const raw = rawAudit && typeof rawAudit === "object" ? rawAudit : {};
  const requestById = new Map(requestUnits.map((item) => [item.id, item]));
  const currentRequest = requestUnits.find((item) => item.current === true) || requestUnits.at(-1);
  const issues = [];
  const qualityIssues = [];

  const requestItems = [];
  const semanticUnits = Array.isArray(scopePlan) ? scopePlan.map(() => null) : [];
  if (semanticUnits.length < 1 || semanticUnits.length > MAX_REQUEST_UNITS) issues.push("scope_plan_invalid");
  for (const [unitIndex, item] of (Array.isArray(scopePlan) ? scopePlan : []).entries()) {
    const request = requestById.get(item?.request_id);
    const requestSpan = typeof item?.request_span === "string" ? item.request_span : "";
    const objective = typeof item?.objective === "string" ? item.objective : "";
    const completionCondition = typeof item?.completion_condition === "string" ? item.completion_condition : "";
    const resolutionMode = item?.resolution_mode;
    const obligations = Array.isArray(item?.obligations) ? item.obligations : [];
    const derivations = normalizedDerivations(item, unitIndex);
    const externalRequirement = item?.external_requirement;
    const capabilities = item?.capabilities;
    if (
      !request
      || request !== currentRequest
      || !requestSpan.trim()
      || requestSpan.length > MAX_REQUEST_TEXT_CHARS
      || !request.text.includes(requestSpan)
      || !objective.trim()
      || objective.length > MAX_SCOPE_OBJECTIVE_CHARS
      || !completionCondition.trim()
      || completionCondition.length > MAX_COMPLETION_CONDITION_CHARS
      || !RESOLUTION_MODES.has(resolutionMode)
      || obligations.length < 1
      || obligations.length > MAX_REQUEST_OBLIGATIONS
      || obligations.some((obligation, obligationIndex) => (
        obligation?.id !== `unit-${unitIndex}-obligation-${obligationIndex}`
        || typeof obligation?.description !== "string"
        || !obligation.description.trim()
        || obligation.description.length > MAX_COMPLETION_CONDITION_CHARS
      ))
      || !derivations
      || !capabilities
      || typeof capabilities.visual !== "boolean"
      || typeof capabilities.external !== "boolean"
      || !EXTERNAL_REQUIREMENTS.has(externalRequirement)
      || capabilities.external !== (externalRequirement !== "none")
    ) {
      issues.push("scope_plan_invalid");
      continue;
    }
    semanticUnits[unitIndex] = {
      request,
      requestSpan,
      objective,
      completionCondition,
      resolutionMode,
      obligations,
      derivations,
      externalRequirement,
      capabilities,
    };
  }
  if (currentRequest && !semanticUnits.some((unit) => unit?.request === currentRequest)) {
    issues.push("current_request_unmapped");
  }
  const rawSemantic = raw.semantic_review && typeof raw.semantic_review === "object" ? raw.semantic_review : {};
  if (rawSemantic.scope_plan_valid !== true) qualityIssues.push("scope_plan_semantically_invalid");
  const revision = validatedRevisionTargets(raw.revision_targets, draft, scopePlan, raw);
  issues.push(...revision.issues);
  if (revision.targets.length > 0) qualityIssues.push("semantic_revision_required");
  const closure = draft.closureReview
    ? {
        audit: {
          complete: true,
          units: draft.closureReview.units.map((item) => ({
            request_unit: item.request_unit,
            declared_state: item.declared_state,
            valid: item.valid,
            issue: item.issue,
          })),
        },
        issues: [],
      }
    : materializeClosureAudit(raw, draft.closure);
  issues.push(...closure.issues);
  const boundaries = draft.claims.filter((claim) => claim.documentIds.length + claim.externalIds.length === 0);
  if (boundaries.length && closure.audit) {
    closure.audit.boundaries = boundaries.map((claim) => ({
      text: claim.text,
      request_unit: claim.requestUnit,
      obligation_ids: claim.obligationIds,
    }));
    for (const unit of closure.audit.units) {
      unit.unresolved_obligation_ids = draft.closure.units[unit.request_unit].unresolved_obligation_ids;
    }
  }
  const visualCertificates = materializeVisualCertificateAudit(raw, draft.visualCertificates);
  issues.push(...visualCertificates.issues);

  const rawClaimAudit = raw.claim_audit && typeof raw.claim_audit === "object" && !Array.isArray(raw.claim_audit)
    ? raw.claim_audit
    : {};
  const claims = [];
  const scopeItems = [];
  const mappedUnitIndexes = new Set();
  const expectedClaimIds = draft.claims.map((claim) => claim.id);
  if (!sameIdSet(Object.keys(rawClaimAudit), expectedClaimIds)) issues.push("claim_id_audit_invalid");
  for (const claim of draft.claims) {
    const item = rawClaimAudit[claim.id];
    const mappings = Array.isArray(item?.mappings) ? item.mappings : [];
    if (!item || typeof item.supported !== "boolean" || mappings.length < 1 || mappings.length > MAX_REQUEST_UNITS) {
      issues.push("claim_id_audit_invalid");
      continue;
    }
    if (!item.supported) issues.push("claim_span_unsupported");
    claims.push({ text: claim.text, document_ids: claim.documentIds, external_ids: claim.externalIds });
    const seenMappings = new Set();
    const materializedMappings = [];
    for (const mapping of mappings) {
      const unit = Number.isInteger(mapping?.request_unit) ? semanticUnits[mapping.request_unit] : null;
      const relation = mapping?.relation;
      const mappingKey = `${mapping?.request_unit}:${relation}`;
      if (!unit || !["requested", "required_prerequisite", "optional"].includes(relation) || seenMappings.has(mappingKey)) {
        issues.push("scope_id_audit_invalid");
        continue;
      }
      seenMappings.add(mappingKey);
      materializedMappings.push({ unit, relation });
      if (relation === "optional") continue;
      mappedUnitIndexes.add(mapping.request_unit);
    }
    const inScopeMappings = materializedMappings.filter((mapping) => mapping.relation !== "optional");
    if (!inScopeMappings.length) qualityIssues.push("scope_optional_claim");
    const primaryMapping = inScopeMappings.find((mapping) => mapping.relation === "requested")
      || inScopeMappings[0] || materializedMappings[0];
    if (primaryMapping) {
      requestItems.push({
        request_text: primaryMapping.unit.requestSpan,
        answer_text: claim.text,
        document_ids: claim.documentIds,
        external_ids: claim.externalIds,
      });
      scopeItems.push({
        answer_text: claim.text,
        relation: primaryMapping.relation,
        request_text: primaryMapping.unit.requestSpan,
        document_ids: claim.documentIds,
        external_ids: claim.externalIds,
      });
    }
  }
  if (requestItems.length > MAX_REQUEST_MAPPINGS) issues.push("request_claim_mapping_invalid");
  if (mappedUnitIndexes.size !== semanticUnits.length) qualityIssues.push("scope_plan_coverage_mismatch");
  if (claims.length !== draft.claims.length) issues.push("claim_span_coverage_mismatch");
  if (scopeItems.length < draft.claims.length) issues.push("scope_claim_coverage_mismatch");

  const rawExternalSourceAudit = raw.external_source_audit;
  const externalSources = [];
  const auditedExternalIds = [];
  const rawExternalSources = Array.isArray(rawExternalSourceAudit?.sources) ? rawExternalSourceAudit.sources : [];
  if (rawExternalSources.length !== draft.externalIds.length) issues.push("external_source_id_audit_invalid");
  for (const item of rawExternalSources) {
    const sourceId = typeof item?.source_id === "string" ? item.source_id : "";
    if (
      !draft.externalIds.includes(sourceId)
      || auditedExternalIds.includes(sourceId)
      || !["primary", "official", "secondary", "unclear"].includes(item?.authority)
      || typeof item?.acceptable !== "boolean"
    ) {
      issues.push("external_source_id_audit_invalid");
      continue;
    }
    auditedExternalIds.push(sourceId);
    externalSources.push({
      source_id: sourceId,
      authority: item.authority,
      acceptable: item.acceptable,
      ...(item.support_scope === "orientation" || item.support_scope === "direct"
        ? { support_scope: item.support_scope }
        : {}),
    });
  }
  if (!sameIdSet(auditedExternalIds, draft.externalIds)) issues.push("external_source_id_audit_invalid");

  const audit = {
    semantic_review: {
      request_fulfilled: rawSemantic.request_fulfilled,
      requested_evidence_available: rawSemantic.requested_evidence_available,
      evidence_supported: rawSemantic.evidence_supported,
      scope_proportionate: rawSemantic.scope_proportionate,
      explanation_complete: rawSemantic.explanation_complete,
      failure_code: rawSemantic.failure_code,
    },
    request_fulfillment: {
      complete: semanticUnits.every(Boolean) && mappedUnitIndexes.size === semanticUnits.length && requestItems.length > 0,
      items: requestItems,
    },
    claim_evidence: { complete: claims.length === draft.claims.length, claims },
    scope_audit: {
      complete: scopeItems.length >= draft.claims.length,
      items: scopeItems,
      external_support: raw.external_support,
    },
    external_source_audit: {
      complete: rawExternalSourceAudit?.complete,
      sources: externalSources,
    },
    ...(closure.audit ? { evidence_closure: closure.audit } : {}),
    ...(visualCertificates.audit ? { visual_certificate_audit: visualCertificates.audit } : {}),
  };
  if (draft.closureReview) {
    const expectedExternal = draft.closureReview.external_support;
    const actualExternal = raw.external_support;
    if (
      !actualExternal
      || actualExternal.requested !== expectedExternal.requested
      || actualExternal.status !== expectedExternal.status
      || actualExternal.failure !== expectedExternal.failure
    ) issues.push("external_support_audit_inconsistent");
  }
  return { audit, revisionTargets: revision.targets,
    issues: [...new Set([...issues, ...qualityIssues])], blockingIssues: [...new Set(issues)] };
}

export function applyReviewedCitations(draft, bindings) {
  if (!Array.isArray(bindings) || bindings.length !== draft.claims.length
    || !sameIdSet(bindings.map((item) => item.claim_id), draft.claims.map((claim) => claim.id))) {
    throw new Error("review_certificate_invalid");
  }
  const blocks = draft.blocks.map((block) => {
    if (block.claims.length !== 1 || typeof block.sourceText !== "string") throw new Error("review_certificate_invalid");
    const binding = bindings.find((item) => item.claim_id === block.claims[0].id);
    const documentIds = binding.document_ids;
    const externalIds = binding.external_ids;
    const unit = draft.closure?.units?.find((item) => item.request_unit === block.requestUnit);
    const obligationIds = binding.obligation_ids ?? block.obligationIds;
    const eligible = claimSupportObligationIds(unit, block.obligationIds, block.derivationIds);
    if (!Array.isArray(documentIds) || !validReviewedObligationBinding(unit, eligible, obligationIds, documentIds)
      || (block.derivationIds || []).some(id => !unit?.derived_obligations?.some(item => item.obligation_id === id))) {
      throw new Error("review_certificate_invalid");
    }
    const allowed = new Set(reviewedClaimSupportJoins(unit, block.obligationIds, block.derivationIds, obligationIds)
      .flatMap((join) => [...join.document_ids, ...join.external_ids]));
    if (!validIdLists(documentIds, externalIds, true)
      || [...documentIds, ...externalIds].some((id) => !allowed.has(id) || !Object.hasOwn(draft.reviewLedger, id))
      || (!documentIds.length && !externalIds.length && (block.documentIds.length || block.externalIds.length))) {
      throw new Error("review_certificate_invalid");
    }
    const text = renderCitedBlockText(block.sourceText, documentIds, externalIds);
    return { ...block, text, obligationIds, documentIds, externalIds,
      claims: [{ ...block.claims[0], text, obligationIds, documentIds, externalIds }] };
  });
  const documentIds = [...new Set(blocks.flatMap((block) => block.documentIds))];
  const externalIds = [...new Set(blocks.flatMap((block) => block.externalIds))];
  const derivedBindings = items => items.filter(block => block.derivationIds?.length).map(block => ({
    request_unit: block.requestUnit, obligation_ids: block.obligationIds, derivation_ids: block.derivationIds,
  }));
  if (!preservesAnswerBindings(derivedBindings(draft.blocks), derivedBindings(blocks))) {
    throw new Error("review_certificate_invalid");
  }
  if (draftCitationBudgetIssue(blocks)) throw new Error("review_certificate_invalid");
  return { ...draft, blocks, claims: blocks.flatMap((block) => block.claims), documentIds, externalIds,
    answer: blocks.map((block) => block.text).join("\n\n"),
    reviewLedger: draft.reviewLedger,
    visualCertificates: (draft.reviewVisualCertificates || draft.visualCertificates)
      .filter((item) => documentIds.includes(item.evidence_id)),
  };
}

export function pruneTerminalRejectedClaims(draft, rawAudit) {
  const semantic = rawAudit?.semantic_review;
  const targets = Array.isArray(rawAudit?.revision_targets) ? rawAudit.revision_targets : [];
  const claimAudit = rawAudit?.claim_audit;
  if (
    !draft
    || !semantic
    || !claimAudit
    || !targets.length
    || targets.some((target) => (
      target?.target_type !== "request_unit" && (target?.target_type !== "claim"
      || !(
        (target.action === "remove" && target.reason === "optional")
        || (["remove", "replace", "resupport"].includes(target.action) && target.reason === "unsupported")
      ))
    ))
  ) return null;
  const claimTargets = targets.filter(target => target.target_type === "claim");
  const removedIds = new Set(claimTargets.map((target) => target.claim_id));
  if (
    !removedIds.size
    || removedIds.size !== claimTargets.length
    || [...removedIds].some((claimId) => {
      const audited = claimAudit[claimId];
      const target = targets.find((item) => item.claim_id === claimId);
      return !target || !audited
        || !Array.isArray(audited.mappings)
        || !audited.mappings.length
        || (target.reason === "optional"
          ? typeof audited.supported !== "boolean" || audited.mappings.some((mapping) => mapping?.relation !== "optional")
          : audited.supported !== false);
    })
  ) return null;
  const keptBlocks = draft.blocks.filter((block) => !block.claims.some((claim) => removedIds.has(claim.id)));
  if (!keptBlocks.length || keptBlocks.length === draft.blocks.length) return null;
  if (keptBlocks.some((block) => block.claims.some((claim) => {
    const audited = claimAudit[claim.id];
    return audited?.supported !== true
      || !Array.isArray(audited.mappings)
      || !audited.mappings.some((mapping) => mapping?.relation !== "optional");
  }))) return null;
  for (const requestUnit of new Set(draft.blocks.map((block) => block.requestUnit))) {
    const before = draft.blocks.filter((block) => block.requestUnit === requestUnit);
    const after = keptBlocks.filter((block) => block.requestUnit === requestUnit);
    // Shared premises may live in another block of the same request unit.
    const retainedObligations = new Set(after.flatMap(block => block.obligationIds));
    for (const id of new Set(after.flatMap(block => block.derivationIds))) {
      const dependencies = before.filter(block => block.derivationIds.includes(id))
        .flatMap(block => block.obligationIds);
      if (dependencies.some(obligationId => !retainedObligations.has(obligationId))) return null;
    }
  }
  const claims = keptBlocks.flatMap((block) => block.claims);
  const documentIds = [...new Set(keptBlocks.flatMap((block) => block.documentIds))];
  const externalIds = [...new Set(keptBlocks.flatMap((block) => block.externalIds))];
  if (!documentIds.length) return null;
  const citedIds = new Set([...documentIds, ...externalIds]);
  const reviewedIds = new Set((draft.closure?.units || []).flatMap(unit => [...(unit.document_ids || []), ...(unit.external_ids || [])]));
  const reviewLedger = Object.fromEntries(
    Object.entries(draft.reviewLedger).filter(([evidenceId]) => citedIds.has(evidenceId) || reviewedIds.has(evidenceId)),
  );
  const visualCertificates = draft.visualCertificates.filter((item) => documentIds.includes(item.evidence_id));
  const keptClaimIds = new Set(claims.map(claim => claim.id));
  const keptDerivationIds = new Set(keptBlocks.flatMap(block => block.derivationIds));
  const derivationAudit = (rawAudit.derivation_audit || [])
    .filter(item => keptDerivationIds.has(item.derivation_id));
  const lostRequiredUnits = [...new Set(draft.claims.filter(claim => removedIds.has(claim.id)
    && claimAudit[claim.id].mappings.some(mapping => mapping.relation !== "optional"))
    .map(claim => claim.requestUnit))];
  const revisionTargets = targets.filter(target => target.target_type === "request_unit").map(target => ({
    ...target,
    ...(target.defects ? { defects: target.defects.map(defect => ({ ...defect,
      claim_ids: defect.claim_ids.filter(id => keptClaimIds.has(id)),
    })) } : {}),
  }));
  for (const requestUnit of lostRequiredUnits) {
    if (!revisionTargets.some(target => target.request_unit === requestUnit)) {
      revisionTargets.push({ target_type: "request_unit", request_unit: requestUnit, action: "add", reason: "incomplete" });
    }
  }
  const filteredAudit = {
    ...rawAudit,
    semantic_review: { ...semantic, evidence_supported: derivationAudit.every(item => item.no_unsupported_premise === true),
      ...(lostRequiredUnits.length ? { request_fulfilled: false, explanation_complete: false,
        failure_code: semantic.failure_code === "none" ? "unsupported_requested_detail" : semantic.failure_code } : {}),
    },
    derivation_audit: derivationAudit,
    claim_audit: Object.fromEntries(claims.map((claim) => [claim.id, claimAudit[claim.id]])),
    revision_targets: revisionTargets,
    citation_feedback: (rawAudit.citation_feedback || []).filter(item => keptClaimIds.has(item.claim_id)),
    claim_feedback: (rawAudit.claim_feedback || []).filter(item => keptClaimIds.has(item.claim_id)),
    external_source_audit: {
      complete: rawAudit.external_source_audit?.complete === true,
      sources: (rawAudit.external_source_audit?.sources || []).filter((item) => externalIds.includes(item?.source_id)),
    },
  };
  if (rawAudit.mathematical_presentation?.claims) {
    filteredAudit.mathematical_presentation = {
      ...rawAudit.mathematical_presentation,
      claims: rawAudit.mathematical_presentation.claims.filter((item) => claims.some((claim) => claim.id === item?.claim_id)),
    };
  }
  if (rawAudit.visual_certificate_audit?.items) {
    filteredAudit.visual_certificate_audit = {
      complete: rawAudit.visual_certificate_audit.complete === true,
      items: rawAudit.visual_certificate_audit.items.filter((item) => visualCertificates.some((certificate) => certificate.evidence_id === item?.evidence_id)),
    };
  }
  return {
    draft: {
      ...draft,
      answer: keptBlocks.map((block) => block.text).join("\n\n"),
      blocks: keptBlocks,
      claims,
      documentIds,
      externalIds,
      reviewLedger,
      visualCertificates,
      reviewVisualCertificates: (draft.reviewVisualCertificates || draft.visualCertificates)
        .filter(item => Object.hasOwn(reviewLedger, item.evidence_id)),
    },
    audit: filteredAudit,
  };
}

export function reviewedLimitedDelivery(rawAudit, draft, assessment) {
  const { issues, blockingIssues } = assessment || {};
  if (!Array.isArray(issues) || !issues.length || !Array.isArray(blockingIssues) || blockingIssues.length
    || rawAudit?.semantic_review?.evidence_supported !== true
    || !draft?.claims?.length
    || !sameIdSet(Object.keys(rawAudit.claim_audit || {}), draft.claims.map(claim => claim.id))
    || draft.claims.some(claim => rawAudit.claim_audit[claim.id]?.supported !== true)
    || (rawAudit.citation_feedback || []).some(item => item.missing_support_groups?.length
      || item.unsupported_citation_ids?.length)
    || rawAudit.external_source_audit?.complete !== true
    || (rawAudit.visual_certificate_audit && rawAudit.visual_certificate_audit.complete !== true)) return null;
  return { delivery_status: "reviewed_limited", quality_notes: [...new Set(issues)].slice(0, 8) };
}

function canonicalJsonValue(value) {
  if (Array.isArray(value)) return value.map(canonicalJsonValue);
  if (!value || typeof value !== "object") return value;
  return Object.fromEntries(
    Object.keys(value).sort().map((key) => [key, canonicalJsonValue(value[key])]),
  );
}

function contentReceipt(value) {
  return createHash("sha256").update(JSON.stringify(canonicalJsonValue(value)), "utf8").digest("hex");
}

function answerReceipt(answer) {
  return createHash("sha256").update(answer, "utf8").digest("hex");
}

function reviewArtifactReceipt(rawAudit, materializedAudit) {
  return contentReceipt({ raw_audit: rawAudit, materialized_audit: materializedAudit });
}

export function optionalTaskSignal(parentSignal, timeoutMs = MAX_KNOWLEDGE_COMPILE_MS) {
  const timeoutSignal = AbortSignal.timeout(timeoutMs);
  return parentSignal ? AbortSignal.any([parentSignal, timeoutSignal]) : timeoutSignal;
}

function ephemeralId(prefix) {
  return `${prefix}-${randomBytes(8).toString("hex")}`;
}

function signedPayloadFromEnvelope(value, errorCode) {
  const key = process.env.DOCPIN_CONTEXT_KEY || "";
  const separator = typeof value === "string" ? value.lastIndexOf(".") : -1;
  if (key.length < 32 || separator <= 0 || value.length > MAX_TRUSTED_CONTEXT_ENVELOPE_CHARS) {
    throw new Error(errorCode);
  }
  const encoded = value.slice(0, separator);
  const signature = value.slice(separator + 1);
  if (!/^[A-Za-z0-9_-]+$/.test(encoded) || !/^[0-9a-f]{64}$/i.test(signature)) {
    throw new Error(errorCode);
  }
  const expected = createHmac("sha256", key).update(encoded, "utf8").digest();
  const supplied = Buffer.from(signature, "hex");
  if (supplied.length !== expected.length || !timingSafeEqual(supplied, expected)) {
    throw new Error(errorCode);
  }
  try {
    return JSON.parse(Buffer.from(encoded, "base64url").toString("utf8"));
  } catch {
    throw new Error(errorCode);
  }
}

function trustedContextFromEnvelope(value) {
  const payload = signedPayloadFromEnvelope(value, "docpin_context_invalid");
  const version = payload?.version;
  const texts = [1, 2, 3, 4, 5, 6].includes(version) && Array.isArray(payload.texts) ? payload.texts : [];
  const allowedKeys = version === 1
    ? ["version", "texts"]
    : version === 2
      ? ["version", "texts", "public_source_metadata"]
      : version === 3
        ? ["version", "texts", "public_source_metadata", "handoff_nonce"]
        : ["version", "texts", "public_source_metadata", "handoff_nonce", "completion_context", ...([5, 6].includes(version) ? ["document_contexts"] : []), ...(version === 6 ? ["reference_explanations"] : [])];
  if (
    !payload
    || typeof payload !== "object"
    || Array.isArray(payload)
    || Object.keys(payload).some((key) => !allowedKeys.includes(key))
    || texts.length < 1
    || texts.length > MAX_TRUSTED_CONTEXT_ITEMS
    || texts.some((item) => typeof item !== "string" || !item.trim() || item.length > MAX_TRUSTED_CONTEXT_ITEM_CHARS)
  ) {
    throw new Error("docpin_context_invalid");
  }
  const documents = [5, 6].includes(version) ? payload.document_contexts : [];
  if ([5, 6].includes(version) && (
    !Array.isArray(documents) || documents.length !== texts.length
    || documents.some((item) => typeof item !== "string" || !/^(?:current|unknown|other-[1-9][0-9]{0,3})$/.test(item))
    || !["current", "unknown"].includes(documents.at(-1))
  )) throw new Error("docpin_context_invalid");
  const handoffNonce = [3, 4, 5, 6].includes(version) && HANDOFF_NONCE_RE.test(payload.handoff_nonce || "")
    ? payload.handoff_nonce.toLowerCase()
    : "";
  if (([3, 4].includes(version) || payload.handoff_nonce !== undefined) && !handoffNonce) throw new Error("docpin_context_invalid");
  let publicSourceMetadata = null;
  if ([2, 3, 4, 5, 6].includes(version) && payload.public_source_metadata !== undefined) {
    const raw = payload.public_source_metadata;
    const allowed = ["title", "source_name", "origin_host"];
    if (
      !raw
      || typeof raw !== "object"
      || Array.isArray(raw)
      || Object.keys(raw).some((key) => !allowed.includes(key))
      || Object.values(raw).some((item) => typeof item !== "string" || !item.trim() || item.length > MAX_PUBLIC_METADATA_ITEM_CHARS || PRIVATE_LEDGER_RE.test(item))
    ) {
      throw new Error("docpin_context_invalid");
    }
    publicSourceMetadata = Object.fromEntries(allowed.filter((key) => typeof raw[key] === "string").map((key) => [key, raw[key].trim()]));
  }
  const completionContext = [4, 5, 6].includes(version) ? normalizedCompletionContext(payload.completion_context) : null;
  if ((version === 4 || payload.completion_context !== undefined) && (!completionContext || !handoffNonce)) throw new Error("docpin_context_invalid");
  return { texts: texts.map((item) => item.trim()), documents, publicSourceMetadata, handoffNonce, completionContext,
    referenceExplanations: version === 6 ? contextReferences(payload.reference_explanations) : [] };
}

function normalizedCompletionContext(value) {
  if (
    !value
    || typeof value !== "object"
    || Array.isArray(value)
    || Object.keys(value).some((key) => !["request_id", "claim_id", "source_id"].includes(key))
    || !/^[A-Za-z0-9._-]{1,160}$/.test(value.request_id || "")
    || !/^[A-Za-z0-9._-]{1,160}$/.test(value.claim_id || "")
    || (value.source_id !== undefined && !/^[A-Za-z0-9._-]{1,160}$/.test(value.source_id || ""))
  ) return null;
  return { request_id: value.request_id, claim_id: value.claim_id,
    ...(value.source_id ? { source_id: value.source_id } : {}) };
}

function compositionNonceFromEnvelope(value) {
  const payload = signedPayloadFromEnvelope(value, "docpin_composition_claim_invalid");
  if (
    !payload
    || typeof payload !== "object"
    || Array.isArray(payload)
    || payload.version !== 1
    || payload.purpose !== "composition"
    || !HANDOFF_NONCE_RE.test(payload.handoff_nonce || "")
    || Object.keys(payload).some((key) => !["version", "purpose", "handoff_nonce"].includes(key))
  ) {
    throw new Error("docpin_composition_claim_invalid");
  }
  return payload.handoff_nonce.toLowerCase();
}

export function rememberEvidenceIds(value, observedIds) {
  if (Array.isArray(value)) {
    for (const item of value) {
      rememberEvidenceIds(item, observedIds);
    }
    return;
  }
  if (!value || typeof value !== "object") {
    return;
  }
  if (typeof value.id === "string" && value.id) {
    observedIds.add(value.id);
  }
  for (const [key, child] of Object.entries(value)) {
    if ((key === "refs" || key === "node_ids") && Array.isArray(child)) {
      for (const id of child) {
        if (typeof id === "string" && id) {
          observedIds.add(id);
        }
      }
    }
    rememberEvidenceIds(child, observedIds);
  }
}

function boundedInventoryItem(value) {
  if (!value || typeof value !== "object" || typeof value.id !== "string" || !value.id) return null;
  const item = { id: value.id };
  for (const key of ["kind", "label", "title", "section_id", "parent_id"]) {
    if (typeof value[key] === "string" && value[key].trim()) item[key] = value[key].trim().slice(0, 240);
  }
  for (const key of ["preview", "expression", "caption", "text"]) {
    if (typeof value[key] === "string" && value[key].trim()) {
      item[key] = value[key].replace(/\s+/g, " ").trim().slice(0, MAX_INVENTORY_PREVIEW_CHARS);
    }
  }
  if (Number.isInteger(value.page) && value.page > 0) item.page = value.page;
  if (Array.isArray(value.pages)) item.pages = value.pages.filter((page) => Number.isInteger(page) && page > 0).slice(0, 8);
  if (typeof value.visual_available === "boolean") item.visual_available = value.visual_available;
  const bbox = boundedScoutBbox(value.bbox);
  if (bbox) item.bbox = bbox;
  return item;
}

function boundedNavigation(value) {
  if (!value || typeof value !== "object" || !Array.isArray(value.items)) return null;
  const navigation = {
    items: value.items.map((item) => boundedInventoryItem(item)).filter(Boolean).slice(0, MAX_NAVIGATION_LIMIT),
    next_cursor: typeof value.next_cursor === "string" && value.next_cursor ? value.next_cursor.slice(0, 4096) : null,
    has_more: value.has_more === true,
    limit: Number.isInteger(value.limit) ? Math.max(1, Math.min(MAX_NAVIGATION_LIMIT, value.limit)) : MAX_NAVIGATION_LIMIT,
    scope: ["document", "kind", "page", "section"].includes(value.scope) ? value.scope : "document",
  };
  if (Number.isInteger(value.total_count) && value.total_count >= 0) navigation.total_count = value.total_count;
  const filter = value.filter && typeof value.filter === "object" ? value.filter : null;
  if (filter) {
    navigation.filter = {
      kind: typeof filter.kind === "string" ? filter.kind.slice(0, 32) : "",
      page: Number.isInteger(filter.page) && filter.page > 0 ? filter.page : 0,
      section_id: typeof filter.section_id === "string" ? filter.section_id.slice(0, 80) : "",
      ...(typeof filter.text_query === "string" && filter.text_query ? { text_query: filter.text_query.slice(0, 160) } : {}),
    };
  }
  return navigation;
}

function rememberCoverageReceipt(receiptsBySource, sourceId, navigation, origin) {
  if (
    typeof sourceId !== "string"
    || !sourceId
    || !navigation
    || typeof navigation !== "object"
    || !Array.isArray(navigation.items)
    || !["inventory", "structure_scout", "semantic_spine", "program_executor"].includes(origin)
  ) return;
  let receipts = receiptsBySource.get(sourceId);
  if (!receipts) {
    receipts = new Map();
    receiptsBySource.set(sourceId, receipts);
  }
  const filter = {
    kind: typeof navigation.filter?.kind === "string" ? navigation.filter.kind.slice(0, 32) : "",
    page: Number.isInteger(navigation.filter?.page) && navigation.filter.page > 0 ? navigation.filter.page : 0,
    section_id: typeof navigation.filter?.section_id === "string" ? navigation.filter.section_id.slice(0, 80) : "",
    ...(navigation.filter?.text_query ? { text_query: navigation.filter.text_query.slice(0, 160) } : {}),
  };
  const scope = ["document", "kind", "page", "section"].includes(navigation.scope) ? navigation.scope : "document";
  const key = JSON.stringify([origin, scope, filter.kind, filter.page, filter.section_id, filter.text_query || ""]);
  let state = receipts.get(key);
  if (!state) {
    if (receipts.size >= MAX_COVERAGE_RECEIPTS) receipts.delete(receipts.keys().next().value);
    state = { seenIds: new Set(), receipt: null };
  }
  for (const item of navigation.items) {
    if (typeof item?.id === "string" && STRUCTURE_ID_RE.test(item.id)) state.seenIds.add(item.id);
  }
  const prior = state.receipt;
  state.terminalSeen ||= navigation.has_more !== true;
  const totalCount = Number.isInteger(navigation.total_count)
    ? Math.min(1_000_000, Math.max(prior?.total_count || 0, navigation.total_count))
    : prior?.total_count;
  const receipt = {
    scope,
    filter,
    exhausted: state.terminalSeen && (!Number.isInteger(totalCount) || state.seenIds.size >= totalCount),
    passes: Math.min(MAX_COVERAGE_PASSES, (prior?.passes || 0) + 1),
    observed_items: Math.min(1_000_000, state.seenIds.size),
    origin,
  };
  if (Number.isInteger(navigation.total_count) && navigation.total_count >= 0) {
    receipt.total_count = Math.min(1_000_000, Math.max(prior?.total_count || 0, navigation.total_count));
  } else if (Number.isInteger(prior?.total_count)) {
    receipt.total_count = prior.total_count;
  }
  state.receipt = receipt;
  receipts.set(key, state);
}

function coverageReceiptsForSource(receiptsBySource, sourceId) {
  const receipts = receiptsBySource.get(sourceId);
  if (!receipts) return [];
  return [...receipts.values()].map((state) => ({
    ...state.receipt,
    filter: { ...state.receipt.filter },
  })).slice(0, MAX_COVERAGE_RECEIPTS);
}

function documentRecoveryStateForSource(receiptsBySource, sourceId, ledger, recoveryAttempts) {
  const receipts = receiptsBySource.get(sourceId);
  const attempts = Math.min(1, Math.max(0, Number.isInteger(recoveryAttempts) ? recoveryAttempts : 0));
  const states = [...(receipts?.values() || [])].filter((state) => (
    state?.receipt?.scope === "document"
  ));
  if (!states.length && attempts < 1) return null;
  const observedIds = new Set(states.flatMap((state) => [...state.seenIds]));
  const fetchedItems = [...observedIds].filter((id) => ledger.has(id)).length;
  const wholeDocument = states.filter(({ receipt }) => receipt.origin !== "semantic_spine"
    && !receipt.filter.text_query && !receipt.filter.kind && !receipt.filter.page && !receipt.filter.section_id);
  const traversalExhausted = wholeDocument.length > 0 && wholeDocument.every((state) => state.receipt.exhausted === true);
  const remainingItems = Math.max(0, observedIds.size - fetchedItems);
  const boundaryExhausted = traversalExhausted && remainingItems === 0;
  const recoveryAvailable = attempts < 1 && (!traversalExhausted || remainingItems > 0);
  return {
    status: recoveryAvailable ? "available" : boundaryExhausted ? "exhausted" : "budget_limited",
    recovery_available: recoveryAvailable,
    observed_items: observedIds.size,
    fetched_items: fetchedItems,
    remaining_observed_items: remainingItems,
    traversal_exhausted: traversalExhausted,
    recovery_attempts: attempts,
    max_recovery_attempts: 1,
    failure: recoveryAvailable
      ? ""
      : boundaryExhausted ? "document_boundary_exhausted" : "document_recovery_budget_reached",
  };
}

function coverageReceiptKey(receipt) {
  const filter = receipt?.filter || {};
  return JSON.stringify([
    receipt?.origin || "",
    receipt?.scope || "",
    filter.kind || "",
    filter.page || 0,
    filter.section_id || "",
    filter.text_query || "",
  ]);
}

function coverageInspectionCompleted(currentStates, priorReceipts, ledger) {
  const priorByKey = new Map((Array.isArray(priorReceipts) ? priorReceipts : []).map((receipt) => [coverageReceiptKey(receipt), receipt]));
  return [...currentStates].some(({ receipt, seenIds }) => {
    // Discovery is not evidence recovery; an empty exhausted scope is still a valid boundary.
    if (!receipt.exhausted || [...seenIds].some(id => !ledger.has(id))) return false;
    const prior = priorByKey.get(coverageReceiptKey(receipt));
    return (!prior && (receipt.observed_items > 0 || receipt.exhausted === true))
      || (prior && receipt.observed_items > prior.observed_items)
      || (prior && receipt.exhausted === true && prior.exhausted !== true);
  });
}

export function boundedNeighborhoodResult(data, sourceId) {
  const raw = data && typeof data === "object" && data.neighborhood && typeof data.neighborhood === "object"
    ? data.neighborhood
    : {};
  const items = Array.isArray(raw.items)
    ? raw.items.map((item) => boundedInventoryItem(item)).filter(Boolean).slice(0, MAX_NAVIGATION_LIMIT)
    : [];
  const relations = Array.isArray(raw.relations)
    ? raw.relations
      .filter((relation) => relation && typeof relation === "object")
      .map((relation) => ({
        from: typeof relation.from === "string" ? relation.from.slice(0, 80) : "",
        to: typeof relation.to === "string" ? relation.to.slice(0, 80) : "",
        type: ["caption", "contains"].includes(relation.type) ? relation.type : "",
      }))
      .filter((relation) => relation.from && relation.to && relation.type)
      .slice(0, MAX_NAVIGATION_LIMIT * 2)
    : [];
  return {
    ok: true,
    source_id: sourceId,
    neighborhood: {
      seed_ids: Array.isArray(raw.seed_ids) ? raw.seed_ids.filter((id) => typeof id === "string").slice(0, 16) : [],
      direction: ["incoming", "outgoing", "both"].includes(raw.direction) ? raw.direction : "both",
      relation_types: Array.isArray(raw.relation_types) ? raw.relation_types.filter((type) => ["caption", "contains"].includes(type)).slice(0, 2) : [],
      items,
      relations,
      truncated: raw.truncated === true,
      limit: Number.isInteger(raw.limit) ? Math.max(1, Math.min(MAX_NAVIGATION_LIMIT, raw.limit)) : MAX_NAVIGATION_LIMIT,
    },
  };
}

function boundedStructureIndex(value) {
  if (!value || typeof value !== "object") return null;
  const project = (items, limit) => {
    if (!Array.isArray(items)) return [];
    return items.slice(0, limit).map((entry) => {
      if (!entry || typeof entry !== "object" || typeof entry.id !== "string" || !entry.id) return null;
      const item = { id: entry.id };
      for (const key of ["title", "caption", "expression", "text"]) {
        if (typeof entry[key] === "string" && entry[key].trim()) {
          item[key] = entry[key].replace(/\s+/g, " ").trim().slice(0, MAX_STRUCTURE_INDEX_TEXT_CHARS);
          break;
        }
      }
      if (Number.isInteger(entry.page) && entry.page > 0) item.page = entry.page;
      if (Array.isArray(entry.pages)) item.pages = entry.pages.filter((page) => Number.isInteger(page) && page > 0).slice(0, 8);
      if (typeof entry.visual_available === "boolean") item.visual_available = entry.visual_available;
      return item;
    }).filter(Boolean);
  };
  const groups = {
    outline: project(value.outline || value.sections, MAX_STRUCTURE_OUTLINE_ITEMS),
    tables: project(value.tables, MAX_STRUCTURE_KIND_ITEMS),
    figures: project(value.figures, MAX_STRUCTURE_KIND_ITEMS),
    captions: project(value.captions, MAX_STRUCTURE_KIND_ITEMS),
    equations: project(value.equations, MAX_STRUCTURE_KIND_ITEMS),
  };
  if (!Object.values(groups).some((items) => items.length > 0)) return null;
  groups.truncated = {
    outline: Array.isArray(value.outline || value.sections) && (value.outline || value.sections).length > MAX_STRUCTURE_OUTLINE_ITEMS,
    tables: Array.isArray(value.tables) && value.tables.length > MAX_STRUCTURE_KIND_ITEMS,
    figures: Array.isArray(value.figures) && value.figures.length > MAX_STRUCTURE_KIND_ITEMS,
    captions: Array.isArray(value.captions) && value.captions.length > MAX_STRUCTURE_KIND_ITEMS,
    equations: Array.isArray(value.equations) && value.equations.length > MAX_STRUCTURE_KIND_ITEMS,
  };
  return groups;
}

export function boundedSemanticSpine(data, sourceId, requestedKeys = []) {
  const status = ["pending", "claimed", "ready", "failed"].includes(data?.spine_status)
    ? data.spine_status
    : "pending";
  const semanticSpine = data?.semantic_spine && typeof data.semantic_spine === "object"
    ? data.semantic_spine
    : null;
  const base = {
    ok: data?.ok !== false,
    source_id: sourceId,
    spine_status: status,
    untrusted_document_content: true,
    citable: false,
  };
  if (status !== "ready" || !semanticSpine || !Array.isArray(semanticSpine.cards)) {
    return { ...base, mode: "unavailable", cards: [] };
  }
  const generation = typeof semanticSpine.artifact_generation === "string"
    ? semanticSpine.artifact_generation.slice(0, 128)
    : "";
  const cards = semanticSpine.cards.filter((card) => (
    card
    && typeof card === "object"
    && typeof card.key === "string"
    && card.key
    && typeof card.summary === "string"
    && card.summary.trim()
  ));
  if (!requestedKeys.length) {
    return {
      ...base,
      mode: "index",
      artifact_generation: generation,
      cards: cards.slice(0, MAX_SPINE_INDEX_CARDS).map((card) => ({
        key: card.key.slice(0, 64),
        summary: card.summary.replace(/\s+/g, " ").trim().slice(0, MAX_SPINE_INDEX_SUMMARY_CHARS),
        evidence_count: Array.isArray(card.evidence_ids) ? Math.min(16, card.evidence_ids.length) : 0,
        artifact_count: Array.isArray(card.artifact_ids) ? Math.min(8, card.artifact_ids.length) : 0,
        unresolved_count: Array.isArray(card.unresolved) ? Math.min(8, card.unresolved.length) : 0,
        links: Array.isArray(card.links)
          ? card.links.slice(0, 8).map((link) => ({
              target: typeof link?.target === "string" ? link.target.slice(0, 64) : "",
              relation: typeof link?.relation === "string" ? link.relation.slice(0, 120) : "",
            })).filter((link) => link.target && link.relation)
          : [],
      })),
      truncated: cards.length > MAX_SPINE_INDEX_CARDS,
    };
  }
  const selectedKeys = new Set(requestedKeys);
  const selectedIds = new Set(cards.filter((card) => selectedKeys.has(card.key)).flatMap((card) => [
    ...(Array.isArray(card.evidence_ids) ? card.evidence_ids.slice(0, 16) : []),
    ...(Array.isArray(card.artifact_ids) ? card.artifact_ids.slice(0, 8) : []),
  ]).filter((id) => typeof id === "string" && STRUCTURE_ID_RE.test(id)));
  return {
    ...base,
    mode: "cards",
    artifact_generation: generation,
    evidence_previews: (Array.isArray(data?.evidence_previews) ? data.evidence_previews : [])
      .filter((item) => selectedIds.has(item?.id)).slice(0, MAX_SPINE_CARD_KEYS * 24)
      .map(boundedInventoryItem).filter(Boolean),
    cards: cards.filter((card) => selectedKeys.has(card.key)).map((card) => ({
      key: card.key.slice(0, 64),
      summary: card.summary.replace(/\s+/g, " ").trim().slice(0, MAX_SPINE_CARD_SUMMARY_CHARS),
      refs: Array.isArray(card.evidence_ids)
        ? card.evidence_ids.filter((id) => typeof id === "string" && STRUCTURE_ID_RE.test(id)).slice(0, 16)
        : [],
      artifact_ids: Array.isArray(card.artifact_ids)
        ? card.artifact_ids.filter((id) => typeof id === "string" && STRUCTURE_ID_RE.test(id)).slice(0, 8)
        : [],
      unresolved: Array.isArray(card.unresolved)
        ? card.unresolved.filter((item) => typeof item === "string").map((item) => item.slice(0, 240)).slice(0, 8)
        : [],
      links: Array.isArray(card.links)
        ? card.links.slice(0, 8).map((link) => ({
            target: typeof link?.target === "string" ? link.target.slice(0, 64) : "",
            relation: typeof link?.relation === "string" ? link.relation.slice(0, 120) : "",
          })).filter((link) => link.target && link.relation)
        : [],
    })),
  };
}

function boundedInventoryToolResult(data, sourceId) {
  const navigation = boundedNavigation(data?.navigation);
  if (!navigation) return data;
  const structureIndex = boundedStructureIndex(data?.inventory);
  const artifactGeneration = typeof data?.paper_agent?.artifact_generation === "string"
    ? data.paper_agent.artifact_generation.slice(0, 160)
    : "";
  return {
    ok: data?.ok !== false,
    source_id: sourceId,
    ...(artifactGeneration ? { artifact_generation: artifactGeneration } : {}),
    spine_status: ["pending", "claimed", "ready", "failed"].includes(data?.spine_status) ? data.spine_status : "pending",
    ...(structureIndex ? { structure_index: structureIndex } : {}),
    navigation,
  };
}

function artifactGenerationFrom(value) {
  for (const candidate of [
    value?.artifact_generation,
    value?.paper_agent?.artifact_generation,
    value?.semantic_spine?.artifact_generation,
  ]) {
    if (typeof candidate === "string" && candidate && candidate.length <= 160) return candidate;
  }
  return "";
}

export function requiredExternalCandidateFetch(snapshot) {
  if (!snapshot || typeof snapshot !== "object") return null;
  const candidateId = typeof snapshot.next_candidate_id === "string" ? snapshot.next_candidate_id : "";
  if (
    Number(snapshot.search_attempts) > 0
    && Number(snapshot.candidate_count) > 0
    && snapshot.candidate_fetch_ready === true
    && candidateId
    && (Number(snapshot.successful_fetches) < 1 || snapshot.authority_retry_required === true)
  ) {
    return {
      action: "fetch_candidate",
      candidate_id: candidateId,
    };
  }
  return null;
}

function observedIdsForSource(observedBySource, sourceId) {
  let ids = observedBySource.get(sourceId);
  if (!ids) {
    ids = new Set();
    observedBySource.set(sourceId, ids);
  }
  return ids;
}

function delegatedTraversalResult(sourceId) {
  return {
    ok: true,
    source_id: sourceId,
    structure_scout_delegated: true,
    next_action: "Fetch the evidence_ids returned by docpin_structure_scout in one docpin_evidence call. Further Parent inventory, candidate, and retrieval exploration is closed for this request.",
  };
}

function structureScoutRequiredResult(sourceId) {
  return errorResult(
    "structure_scout_required",
    "The Parent selected the bounded Structure Scout strategy. Complete one no-id docpin_structure_scout handoff before further traversal or evidence fetch.",
    { source_id: sourceId },
  );
}

async function sourceIdForObservedRun(params, signal, observedBySource) {
  if (typeof params.source_id === "string" && params.source_id) {
    return params.source_id;
  }
  if (observedBySource.size === 1) {
    return observedBySource.keys().next().value;
  }
  return activeSourceId(params, signal);
}

function registerSourceGet(pi, name, label, description, path, register = registerTool) {
  register(pi, {
    name,
    label,
    description,
    parameters: sourceParameters(),
    async run(params, signal) {
      const sourceId = await activeSourceId(params, signal);
      const result = await requestJson(`${path}${query({ source_id: sourceId })}`, { signal });
      if (result.ok && result.data?.paper_agent && typeof result.data.paper_agent === "object"
        && !Array.isArray(result.data.paper_agent)) {
        const { chunks: ignored, ...metadata } = result.data.paper_agent;
        return textResult({ ...result.data, paper_agent: metadata });
      }
      return textResult(result.data);
    },
  });
}

export function registerPaperResearchCompanion(pi, options = {}) {
  const visualPageRecords = new Map();
  const visualPageImages = new Map();
  const visualPageInflight = new Map();
  const visualAnchorInflight = new Map();
  const observedEvidenceIdsBySource = new Map();
  const inventoryInspectedSources = new Set();
  const structurallyInspectedSources = new Set();
  const spineStatusBySource = new Map();
  const spineInspectedSources = new Set();
  const structureScoutDelegatedSources = new Set();
  const structureScoutEvidenceIdsBySource = new Map();
  const structureScoutEvidenceFetchedSources = new Set();
  const structureScoutRelationIdsBySource = new Map();
  const structureScoutRelationPassesBySource = new Map();
  const structureScoutSupplementFetchedSources = new Set();
  const researchStrategyBySource = new Map();
  const inventoryCoverageBySource = new Map();
  const inventoryCursorsBySource = new Map();
  const rememberInventoryCursor = (sourceId, navigation) => {
    if (!navigation?.next_cursor) return;
    let cursors = inventoryCursorsBySource.get(sourceId);
    if (!cursors) inventoryCursorsBySource.set(sourceId, cursors = new Set());
    cursors.add(navigation.next_cursor);
    if (cursors.size > 16) cursors.delete(cursors.values().next().value);
  };
  const inventoryCursorError = (sourceId, cursor) => {
    if (!cursor || inventoryCursorsBySource.get(sourceId)?.has(cursor)) return null;
    const cursors = inventoryCursorsBySource.get(sourceId);
    return errorResult("inventory_cursor_unobserved",
      "Use an exact next_cursor returned in this request, or start a new scoped inventory call without cursor.",
      { next_cursor: cursors ? [...cursors].at(-1) : null });
  };
  const evidenceLedger = new Map();
  const scoutCandidateLedger = new Map();
  const visualPendingEvidence = new Map();
  const visualCertificates = new Map();
  const visualCertificateGenerations = new Map();
  const drafts = new Map();
  const reviews = new Map();
  const experienceContexts = new Map();
  const artifactGenerationsBySource = new Map();
  const invalidArtifactSources = new Set();
  const externalFailures = [];
  let trustedRequestContext = [];
  let referenceExplanations = [];
  let trustedRequestDocuments = [];
  let trustedPublicSourceMetadata = null;
  let trustedCompletionContext = null;
  function register(pi, spec) {
    const compositionTool = COMPOSITION_TOOL_NAMES.includes(spec.name);
    const sourceScoped = Boolean(spec.parameters?.properties?.source_id);
    if (!sourceScoped && !compositionTool) return registerTool(pi, spec);
    registerTool(pi, { ...spec, run(params, signal, ctx, report) {
      if (compositionTool && (compositionSourceCurrent?.() === false
        || [...structurallyInspectedSources].some(id => invalidArtifactSources.has(id)))) {
        return errorResult("source_generation_changed", "The accepted evidence belongs to an invalidated source generation; this request cannot release an answer.");
      }
      const sourceId = sourceScoped ? trustedCompletionContext?.source_id : null;
      if (sourceId && params.source_id && params.source_id !== sourceId) {
        return errorResult("request_source_mismatch",
          "This call was not executed. Use the current request source_id or omit source_id; do not reopen a previous document.",
          { source_id: sourceId });
      }
      return spec.run(sourceId ? { ...params, source_id: sourceId } : params, signal, ctx, report);
    } });
  }
  let requestUnits = [];
  let scopePlan = [];
  let evidenceProgram = null;
  let evidenceProgramRuntime = null;
  let evidenceProgramPlanner = null;
  let evidenceProgramPlanning = null;
  let evidenceProgramPlanningAbort = null;
  let evidenceProgramCertification = null;
  let evidenceProgramCertificationAbort = null;
  let plannedResearchStrategy = "";
  let evidenceProgramCertified = false;
  let programExecutionComplete = false;
  let activeEvidenceResolverIdentity = "";
  let activeEvidenceResolverResult = null;
  let activeEvidenceResolverLedger = null;
  let backgroundProviderRetryAt = 0;

  function bindArtifactGeneration(sourceId, value) {
    const generation = artifactGenerationFrom(value);
    if (!generation) return "";
    const current = artifactGenerationsBySource.get(sourceId);
    if (current && current !== generation) {
      invalidArtifactSources.add(sourceId);
      throw new Error("source_generation_changed");
    }
    artifactGenerationsBySource.set(sourceId, generation);
    return generation;
  }
  let evidenceClosure = null;
  let evidenceClosureReview = null;
  let closureReviewAttempts = 0;
  let closureCorrectionUsed = false;
  let closureReviewerFailures = 0;
  let closureReviewTerminal = false;
  let closureReviewInFlight = null;
  let pendingClosureRecovery = null;
  let trustedContextConfigured = false;
  let externalRecoveryPending = false;
  let visualRecoveryPending = false;
  const visualRecoveryRequests = new Map();
  const visualCertificateReservations = new Map();
  let visualRecoverySelectionFailures = 0;
  let visualRecoverySelectionsPending = 0;
  let resolverVisualRecoveryUsed = false;
  let visualPolicyRecheckUsed = false;
  let visualRecoveryFailure = "";
  let documentRecoveryAttempts = 0;
  let draftSubmissions = 0;
  let reviewAttempts = 0;
  let publicProgressSubmissions = 0;
  let pendingPublicProgressTools = [];
  let acceptedReviewId = "";
  let latestRevisionContract = null;
  let compositionHandoffArmed = false;
  let compositionSourceCurrent = null;
  let compositionHandoffNonce = "";
  let compositionSessionReady = false;
  let compositionPacketIssued = false;
  let compositionPacket = null;
  let compositionContinuation = null;
  let hydratedExternalSnapshot = null;
  let hydratedExternalAuthority = [];
  let hydratedAcceptedExternalIds = new Set();
  const reviewedDraftIds = new Set();
  const enforceLifecycleGuards = options.__testDisableLifecycleGuards !== true;
  const enforceEvidenceProgram = options.__testDisableEvidenceProgram !== true && options.__testDisableLifecycleGuards !== true;
  const evidenceDagV2Enabled = options.__testEvidenceDagV2 === true
    || (options.__testEvidenceDagV2 !== false && EVIDENCE_DAG_V2_ENABLED);
  const backgroundPlanEnabled = options.__testBackgroundPlan === true
    || (options.__testBackgroundPlan !== false && BACKGROUND_PLAN_ENABLED);
  const lateProgramCommitEnabled = options.__testLateProgramCommit === true
    || (options.__testLateProgramCommit !== false && LATE_PROGRAM_COMMIT_ENABLED);
  const backgroundProgramCertificationEnabled = options.__testBackgroundProgramCertification === true
    || (
      options.__testBackgroundProgramCertification !== false
      && BACKGROUND_PROGRAM_CERTIFICATION_ENABLED
    );
  const programExecutorEnabled = options.__testProgramExecutor === true
    || (options.__testProgramExecutor !== false && PROGRAM_EXECUTOR_ENABLED);
  const sameSessionResolverEnabled = options.__testSameSessionResolver === true
    || (options.__testSameSessionResolver !== false && SAME_SESSION_RESOLVER_ENABLED);
  const singleWriterClosureEnabled = options.__testSingleWriterClosure === true
    || (options.__testSingleWriterClosure !== false && SINGLE_WRITER_CLOSURE_ENABLED);
  const resolverClosureEnabled = sameSessionResolverEnabled && !singleWriterClosureEnabled;
  const allowManualClosure = options.__testAllowManualClosure === true
    || (options.__testAllowManualClosure !== false && PARENT_CLOSURE_ENABLED);
  const relationCheckpointRunner = createHistoryRelationCheckpointRunner({
    directRunner: runStructuredChild,
    requestCheckpoint: async (body, signal) => {
      const result = await requestJson("/api/history/enrichment-checkpoint", {
        method: "POST",
        body,
        signal,
      });
      if (!result.ok) throw new Error("history_checkpoint_request_failed");
      return result.data;
    },
  });
  const externalTargetContext = new AsyncLocalStorage();
  const allExternalEvidenceFocus = () => scopedExternalEvidenceFocus(
      scopePlan.map((unit, request_unit) => ({...unit, request_unit})), [])
      .map((unit) => ({
        request_unit: unit.request_unit,
        request_span: unit.request_span,
        objective: unit.objective,
        completion_condition: unit.completion_condition,
        obligations: unit.obligations,
        derivations: (unit.derivations || []).map(item => ({
          id: item.id, description: item.description, depends_on: [...item.depends_on],
        })),
        external_requirement: unit.external_requirement,
        external_source_strategy: unit.external_source_strategy,
        external_obligation_ids: unit.external_obligation_ids,
      }))
      .filter((unit) => unit.external_requirement !== "none");
  const externalEvidenceFocus = () => scopedExternalEvidenceFocus(
    allExternalEvidenceFocus(),
    externalTargetContext.getStore(),
  );
  const externalTrustedRequestTexts = () => trustedRequestContext;
  const orchestrator = options.orchestrator || createAgentOrchestrator({
    trustedRequestTexts: externalTrustedRequestTexts,
    trustedRequestDocuments: () => trustedRequestDocuments,
    historyReferenceContext: () => referenceExplanations,
    externalEvidenceFocus,
    externalReviewEvidence: () => Object.fromEntries([...evidenceLedger].filter(([id]) => STRUCTURE_ID_RE.test(id))),
  });
  const targetedExternalCall = (method, ctx, signal, input = {}) => externalTargetContext.run(
    Array.isArray(input?.target_obligation_ids) ? input.target_obligation_ids : [],
    () => method(ctx, signal, input),
  );
  const sourceReviewCall = (method, ctx, signal, input) => targetedExternalCall(method, ctx, signal, {
    ...input,
    target_obligation_ids: sourceReviewObligationIds(
      allExternalEvidenceFocus(), input.target_obligation_ids, input.search_lane,
    ),
  });

  function clearActiveEvidenceResolver() {
    orchestrator.releaseEvidenceResolver?.();
    activeEvidenceResolverIdentity = "";
    activeEvidenceResolverResult = null;
    activeEvidenceResolverLedger = null;
  }

  function activeDocumentRecoveryState(sourceId) {
    return documentRecoveryStateForSource(
      inventoryCoverageBySource,
      sourceId,
      evidenceLedger,
      documentRecoveryAttempts,
    );
  }
  const externalSources = registerExternalSources(pi, {
    orchestrator,
    searchScout: (ctx, signal, input) => orchestrator.searchScout(ctx, signal, input),
    candidateScout: (ctx, signal, input) => targetedExternalCall(orchestrator.selectExternalCandidates, ctx, signal, input),
    fragmentScout: (ctx, signal, input) => sourceReviewCall(orchestrator.selectExternalFragments, ctx, signal, input),
    authorityReviewer: (ctx, signal, input) => sourceReviewCall(orchestrator.reviewExternalSource, ctx, signal, input),
    searchProvider: options.__testExternalSearchProvider,
    fetchHelper: options.__testExternalFetchHelper,
    candidateScoutEnabled: options.__testSearchCandidateScout === true
      || (options.__testSearchCandidateScout !== false && SEARCH_CANDIDATE_SCOUT_ENABLED),
    authorityReviewRequired: enforceEvidenceProgram,
    programReady: (ctx, signal) => ensureProgramCertified(ctx, signal),
    programGate: (operation) => programStepError(operation),
    programComplete: (operation) => completeProgramStep(operation),
    publicSourceMetadata: () => trustedPublicSourceMetadata,
    trustedRequestTexts: () => trustedRequestContext,
    externalEvidenceFocus,
    externalRequestAuthorizationSpan: () => {
      return scopePlan.find((unit) => unit.external_requirement === "explicit_source_required")?.request_span || "";
    },
    onFetched(value) {
      const id = typeof value?.source_id === "string" ? value.source_id : "";
      const safe = EXTERNAL_ID_RE.test(id) ? safeLedgerItem(value) : null;
      if (safe) evidenceLedger.set(id, safe);
    },
    onFailure(code) {
      if (typeof code === "string" && code && !externalFailures.includes(code) && externalFailures.length < MAX_EXTERNAL_FAILURES) {
        externalFailures.push(code.slice(0, 120));
      }
    },
  });

  function activateToolPhase(ctx, names) {
    if (!evidenceDagV2Enabled || typeof pi.setActiveTools !== "function") return;
    pendingPublicProgressTools = [];
    pi.setActiveTools(names.length ? [...new Set(names)] : []);
  }

  function requirePublicProgress(ctx, names) {
    if (!evidenceDagV2Enabled || typeof pi.setActiveTools !== "function") return;
    pendingPublicProgressTools = [...new Set(names)];
    pi.setActiveTools(
      pendingPublicProgressTools.length && publicProgressSubmissions < MAX_PUBLIC_PROGRESS_NOTES
        ? [PUBLIC_PROGRESS_TOOL]
        : [...pendingPublicProgressTools],
    );
  }

  function bootstrapToolNames() {
    return lateProgramCommitEnabled
      ? [...BOOTSTRAP_TOOL_NAMES, "docpin_begin_evidence"]
      : [...BOOTSTRAP_TOOL_NAMES];
  }

  function visualAnchorPage(evidenceId) {
    const item = {
      ...evidenceLedger.get(evidenceId),
      ...scoutCandidateLedger.get(evidenceId),
    };
    const pages = Array.isArray(item?.pages) ? item.pages : [];
    if (pages.length === 1 && Number.isInteger(pages[0]) && pages[0] > 0) return pages[0];
    if (Number.isInteger(item?.page) && item.page > 0) return item.page;
    return 0;
  }

  function visualPageKey(sourceId, page) {
    return `${sourceId}:${page}`;
  }

  async function serializeVisualAnchor(sourceId, evidenceId, operation) {
    const key = visualCertificateKey(sourceId, evidenceId);
    const current = visualAnchorInflight.get(key);
    if (current) await current;
    let settle;
    const completion = new Promise((resolve) => {
      settle = resolve;
    });
    visualAnchorInflight.set(key, completion);
    try {
      return await operation();
    } finally {
      settle();
      if (visualAnchorInflight.get(key) === completion) visualAnchorInflight.delete(key);
    }
  }

  function visualTargetObligations(requestedIds = []) {
    const recoveredUnits = pendingClosureRecovery?.visualRequestUnits;
    const recoveredObligations = pendingClosureRecovery?.visualObligationIds;
    const requestUnitIndexes = visualRecoveryPending && recoveredUnits instanceof Set
      ? [...recoveredUnits]
      : scopePlan
          .map((unit, requestUnit) => (
            unit?.visual_policy?.required_obligation_ids?.length
            || unit?.visual_policy?.conditional_obligation_ids?.length
              ? requestUnit
              : -1
          ))
          .filter((requestUnit) => requestUnit >= 0);
    const requested = new Set(requestedIds);
    const obligations = [];
    const seen = new Set();
    for (const requestUnit of requestUnitIndexes) {
      const policy = scopePlan[requestUnit]?.visual_policy;
      const permitted = new Set([
        ...(policy?.required_obligation_ids || []), ...(policy?.conditional_obligation_ids || []),
      ]);
      const authorizedIds = visualRecoveryPending && recoveredObligations instanceof Set
        ? new Set(relatedObligationIds(scopePlan[requestUnit], [...recoveredObligations])
          .filter(id => permitted.has(id))) : permitted;
      for (const obligation of scopePlan[requestUnit]?.obligations || []) {
        if (authorizedIds.has(obligation.id) && (!requested.size || requested.has(obligation.id)) && !seen.has(obligation.id)) {
          seen.add(obligation.id);
          obligations.push({ id: obligation.id, description: obligation.description });
        }
      }
    }
    return obligations;
  }

  function visualAnchorContext(record, evidenceId, requestedObligationIds = []) {
    const anchor = boundedScoutCandidate({
      ...evidenceLedger.get(evidenceId),
      ...scoutCandidateLedger.get(evidenceId),
    }) || { id: evidenceId };
    const requested = visualTargetObligations(requestedObligationIds);
    const units = scopePlan.filter(unit => unit.obligations.some(item => requested.some(target => target.id === item.id)));
    // Reuse the same page for authorized sibling needs, never another unit or a denied capability.
    const obligations = units.length === 1
      ? visualTargetObligations().filter(item => units[0].obligations.some(target => target.id === item.id))
      : requested;
    const kind = typeof anchor.kind === "string" && anchor.kind ? anchor.kind : record.kind;
    return {
      evidence_id: evidenceId,
      page: record.page,
      kind,
      bbox: kind === "page" ? "full-page" : boundedScoutBbox(anchor.bbox) || boundedScoutBbox(record.bbox),
      ...(record.pixel_scale >= 0.5 && record.pixel_scale <= 2 ? {pixel_scale: record.pixel_scale} : {}),
      anchor,
      obligation_ids: obligations.map((item) => item.id),
    };
  }

  async function reusedVisualPageResult(record, evidenceId, requestedObligationIds = []) {
    if (record.status !== "ready") {
      const key = visualPageKey(record.source_id, record.page);
      const inFlight = visualPageInflight.get(key);
      if (!inFlight) {
        return errorResult("visual_page_cache_unavailable", "The canonical page image is no longer available in this request-scoped visual ledger.");
      }
      await inFlight;
      record = visualPageRecords.get(key);
      if (record?.status !== "ready") {
        return errorResult("visual_page_cache_unavailable", "The canonical page image could not be reused after its bounded inspection completed.");
      }
    }
    const image = visualPageImages.get(visualPageKey(record.source_id, record.page));
    if (!image) {
      return errorResult("visual_page_cache_unavailable", "The canonical page image is no longer available in this request-scoped visual ledger.");
    }
    const imageKey = visualCertificateKey(record.source_id, evidenceId);
    const existingCertificate = visualCertificates.get(imageKey);
    const context = visualAnchorContext(record, evidenceId, requestedObligationIds);
    if (!context.bbox || !context.obligation_ids.length) {
      return errorResult("visual_anchor_context_invalid", "The requested source anchor does not expose a bounded page location and immutable visual obligation set.");
    }
    if (!visualCertificateCovers(existingCertificate, context.obligation_ids)) {
      visualPendingEvidence.set(imageKey, {
        image,
        context,
      });
    }
    return textResult({
      ok: true,
      source_id: record.source_id,
      evidence_id: evidenceId,
      page: record.page,
      kind: context.kind,
      bbox: context.bbox,
      bytes: record.bytes,
      visual_evidence: true,
      reused: true,
      certified: visualCertificateCovers(existingCertificate, context.obligation_ids),
      status: record.status,
    });
  }

  function researchToolNames() {
    if (programExecutorEnabled && !programExecutionComplete) {
      return [
        "docpin_state",
        "docpin_status",
        "docpin_prepare",
        "docpin_execute_program",
      ];
    }
    const names = [
      "docpin_state",
      "docpin_status",
      "docpin_prepare",
      "docpin_experience",
      "docpin_spine",
      "docpin_inventory",
      "docpin_evidence_candidates",
      "docpin_neighbors",
      "docpin_evidence",
      "docpin_close_evidence",
    ];
    if (STRUCTURE_SCOUT_ENABLED && plannedResearchStrategy === "structure_scout") {
      names.push("docpin_structure_scout");
    }
    if (
      remainingVisualRecoveryRequests() > 0
      && (
        (
          (!lateProgramCommitEnabled || evidenceProgramCertified)
          && scopePlan.some((unit) => unit.capabilities.visual === true)
        )
        || visualRecoveryPending
        || pendingClosureRecovery?.actions.has("inspect_visual") === true
      )
    ) {
      names.push("docpin_visual_evidence");
    }
    if (
      (!lateProgramCommitEnabled || evidenceProgramCertified)
      && scopePlan.some((unit) => unit.external_requirement !== "none")
    ) {
      names.push("docpin_external_research");
    }
    return names;
  }
  const activeExternalSnapshot = () => hydratedExternalSnapshot || externalSources.snapshot();
  const rawExternalAuthority = () => (
    compositionSessionReady ? hydratedExternalAuthority.map((item) => ({ ...item })) : externalSources.acceptedAuthorityAudits()
  );
  const rawAcceptedExternalIds = () => (
    compositionSessionReady ? new Set(hydratedAcceptedExternalIds) : externalSources.acceptedSourceIds()
  );
  const activeExternalAuthority = () => {
    const acceptedIds = rawAcceptedExternalIds();
    return rawExternalAuthority().filter((item) => (
      validAcceptedExternalAuthorityCertificate(item)
      && acceptedIds.has(item.source_id)
      && evidenceLedger.has(item.source_id)
    ));
  };
  const activeAcceptedExternalIds = () => new Set(
    activeExternalAuthority().map((item) => item.source_id),
  );

  function executorExternalSources() {
    const acceptedIds = activeAcceptedExternalIds();
    const sources = [];
    for (const audit of activeExternalAuthority()) {
      const sourceId = typeof audit?.source_id === "string" ? audit.source_id : "";
      const authority = typeof audit?.authority === "string" ? audit.authority : "";
      const item = evidenceLedger.get(sourceId);
      if (
        sources.length >= MAX_EXTERNAL_CITATIONS
        || !acceptedIds.has(sourceId)
        || !EXTERNAL_ID_RE.test(sourceId)
      || !validAcceptedExternalAuthorityCertificate(audit)
        || !item
      ) continue;
      const title = typeof item.title === "string"
        ? item.title.replace(/[\u0000-\u001f\u007f]+/g, " ").replace(/\s+/g, " ").trim().slice(0, 240)
        : "";
      let url = "";
      try {
        const parsed = new URL(String(item.display_url || ""));
        if (["http:", "https:"].includes(parsed.protocol) && !parsed.username && !parsed.password) {
          parsed.search = "";
          parsed.hash = "";
          url = parsed.toString();
        }
      } catch {}
      if (!title || !url) continue;
      sources.push({
        id: sourceId,
        title,
        url,
        authority,
        ...(audit.support_scope ? { support_scope: audit.support_scope } : {}),
      });
    }
    return sources;
  }

  function mergeExternalResearchReceipts(current, next) {
    if (!next || typeof next !== "object" || Array.isArray(next)) return current;
    if (!current || typeof current !== "object" || Array.isArray(current)) return next;
    const sum = (key) => Math.max(0, Number(current[key]) || 0) + Math.max(0, Number(next[key]) || 0);
    return {
      ...next,
      search_attempts: Math.min(MAX_EXTERNAL_SEARCH_TRACE, sum("search_attempts")),
      fetch_attempts: Math.min(6, sum("fetch_attempts")),
      rejected_fetches: Math.min(6, sum("rejected_fetches")),
      metadata_used: current.metadata_used === true || next.metadata_used === true,
      search_duration_ms: sum("search_duration_ms"),
      fetch_duration_ms: sum("fetch_duration_ms"),
      searches: [
        ...(Array.isArray(current.searches) ? current.searches : []),
        ...(Array.isArray(next.searches) ? next.searches : []),
      ].slice(0, MAX_EXTERNAL_SEARCH_TRACE),
      fetches: [
        ...(Array.isArray(current.fetches) ? current.fetches : []),
        ...(Array.isArray(next.fetches) ? next.fetches : []),
      ].slice(0, 6),
      authority_reviews: [
        ...(Array.isArray(current.authority_reviews) ? current.authority_reviews : []),
        ...(Array.isArray(next.authority_reviews) ? next.authority_reviews : []),
      ].slice(0, 6),
    };
  }

  const explicitExternalUnitIndexes = () => scopePlan
    .map((unit, requestUnit) => unit.external_requirement === "explicit_source_required" ? requestUnit : -1)
    .filter((requestUnit) => requestUnit >= 0);

  function activeExternalRequirementState() {
    if (explicitExternalUnitIndexes().length === 0) {
      return { required: false, status: "not_required", failure: "" };
    }
    const authority = activeExternalAuthority().filter(item => validAcceptedExternalAuthorityCertificate(item));
    if (firstUncoveredExplicitExternalObligationIds(scopePlan, authority).length === 0) {
      return { required: true, status: "satisfied", failure: "" };
    }
    const snapshot = activeExternalSnapshot();
    if (requiredExternalRecovery(snapshot)) {
      return { required: true, status: "pending", failure: "" };
    }
    const failure = externalFailures.at(-1) || "external_sources_exhausted";
    return { required: true, status: "unavailable", failure };
  }

  function activeExternalRecoveryState() {
    return externalRecoveryState(activeExternalSnapshot(), externalFailures);
  }

  function supportedVisualObligationIds(sourceId) {
    return new Set(
      [...visualCertificates.values()]
        .filter((item) => item.source_id === sourceId && visualCertificateHasSupport(item))
        .flatMap((item) => item.supported_obligation_ids),
    );
  }

  function requiredVisualGaps(sourceId) {
    const supported = supportedVisualObligationIds(sourceId);
    return scopePlan.flatMap((unit, requestUnit) => {
      const obligationIds = unit.visual_policy.required_obligation_ids.filter((id) => !supported.has(id));
      return obligationIds.length ? [{ request_unit: requestUnit, obligation_ids: obligationIds }] : [];
    });
  }

  function requiredVisualInspectionGaps(sourceId) {
    const generation = artifactGenerationsBySource.get(sourceId);
    const inspected = new Set();
    if (generation && !invalidArtifactSources.has(sourceId)) {
      for (const certificate of visualCertificates.values()) {
        if (certificate.source_id !== sourceId
          || visualCertificateGenerations.get(visualCertificateKey(sourceId, certificate.evidence_id)) !== generation
          || !evidenceLedger.has(certificate.evidence_id)
          || !observedEvidenceIdsBySource.get(sourceId)?.has(certificate.evidence_id)) continue;
        for (const id of certificate.target_obligation_ids) inspected.add(id);
      }
    }
    // A completed negative inspection unlocks the audit, never evidential support.
    return scopePlan.flatMap((unit, requestUnit) => {
      const obligationIds = unit.visual_policy.required_obligation_ids.filter((id) => !inspected.has(id));
      return obligationIds.length ? [{ request_unit: requestUnit, obligation_ids: obligationIds }] : [];
    });
  }

  function visualRecoveryBindingKey(sourceId, evidenceId, obligationId) {
    return `${sourceId}\u0000${artifactGenerationsBySource.get(sourceId) || ""}\u0000${evidenceId}\u0000${obligationId}`;
  }

  function remainingVisualRecoveryRequests() {
    return Math.max(0, MAX_VISUAL_RECOVERY_REQUESTS - visualRecoveryRequests.size
      - visualRecoverySelectionFailures - visualRecoverySelectionsPending);
  }

  async function selectRemainingVisualRecovery(select, ctx, signal, input) {
    const maxRequests = remainingVisualRecoveryRequests();
    if (!maxRequests) throw new Error("visual_recovery_request_limit");
    visualRecoverySelectionsPending += 1;
    try {
      const result = await select.call(orchestrator, ctx, signal, {...input, maxRequests});
      const requests = result?.visual_requests;
      if (!Array.isArray(requests) || !requests.length
        || requests.length > Math.min(maxRequests, remainingVisualRecoveryRequests() + 1)
        || new Set(requests.map(request => request.evidence_id)).size !== requests.length
        || requests.some(request => !Array.isArray(request.obligation_ids) || !request.obligation_ids.length
          || new Set(request.obligation_ids).size !== request.obligation_ids.length
          || request.obligation_ids.some(id => !input.allowedObligationsByEvidence[request.evidence_id]?.includes(id)))) {
        throw new Error("visual_recovery_selection_invalid");
      }
      return result;
    } catch (error) {
      visualRecoverySelectionFailures += 1;
      throw error;
    } finally {
      visualRecoverySelectionsPending -= 1;
    }
  }

  function visualRecoveryProgress(sourceId, targets = pendingClosureRecovery?.visualObligationIds) {
    if (invalidArtifactSources.has(sourceId)) return new Set();
    return new Set([...visualRecoveryRequests.values()].filter(item => item.source_id === sourceId && item.completed
      && item.generation === artifactGenerationsBySource.get(sourceId))
      .flatMap(item => item.bindings.filter((_, index) => !targets || targets.has(item.obligation_ids[index])))
      .concat([...visualCertificates.values()].filter(item => item.source_id === sourceId
        && visualCertificateGenerations.get(visualCertificateKey(sourceId, item.evidence_id)) === artifactGenerationsBySource.get(sourceId))
      .flatMap(item => (item.target_obligation_ids || []).filter(id => !targets || targets.has(id))
        .map(id => visualRecoveryBindingKey(sourceId, item.evidence_id, id)))));
  }

  function visualRecoveryCandidates(sourceId, obligationIds = null) {
    if (invalidArtifactSources.has(sourceId)) return new Map();
    const targets = obligationIds || (pendingClosureRecovery?.visualObligationIds
      ? [...pendingClosureRecovery.visualObligationIds] : scopePlan.flatMap(unit => unit.obligations.map(item => item.id)));
    const attempted = new Set([...visualRecoveryRequests.values()].flatMap(item => item.bindings));
    const candidates = new Map();
    for (const evidenceId of observedEvidenceIdsBySource.get(sourceId) || []) {
      if (!evidenceLedger.has(evidenceId)) continue;
      const anchor = {...evidenceLedger.get(evidenceId), ...scoutCandidateLedger.get(evidenceId)};
      if (!visualizableEvidenceIds({[evidenceId]: anchor}).has(evidenceId)) continue;
      const certificateKey = visualCertificateKey(sourceId, evidenceId);
      const certificate = visualCertificateGenerations.get(certificateKey) === artifactGenerationsBySource.get(sourceId)
        ? visualCertificates.get(certificateKey) : null;
      const missing = targets.filter(id => !visualCertificateCovers(certificate, [id])
        && !attempted.has(visualRecoveryBindingKey(sourceId, evidenceId, id)));
      const pages = [...new Set([...(Array.isArray(anchor.pages) ? anchor.pages : []), anchor.page, anchor.page_no]
        .filter(page => Number.isInteger(page) && page > 0 && page <= 1_000_000))];
      if (!missing.length || !pages.length) continue;
      candidates.set(evidenceId, {anchor, obligation_ids: missing, pages});
    }
    return candidates;
  }

  function availableVisualRecoveryCandidates(sourceId, obligationIds = null) {
    const occupied = new Set([...visualCertificates.keys(), ...visualPendingEvidence.keys(), ...visualCertificateReservations.keys()]);
    return new Map([...visualRecoveryCandidates(sourceId, obligationIds)].filter(([id, item]) => {
      const cached = item.pages.some(page => visualPageRecords.get(visualPageKey(sourceId, page))?.status === "ready"
        && visualPageImages.has(visualPageKey(sourceId, page)));
      return (cached || visualPageRecords.size < MAX_VISUAL_PAGE_FETCHES)
        && (occupied.has(visualCertificateKey(sourceId, id)) || occupied.size < MAX_VISUAL_CERTIFICATES);
    }));
  }

  function visualRecoverySelectorLedger(sourceId, obligationIds) {
    const allowed = new Set(visualTargetObligations().map(item => item.id));
    return Object.fromEntries([...availableVisualRecoveryCandidates(sourceId, obligationIds.filter(id => allowed.has(id)))]
      .map(([id, item]) => [id, safeLedgerItem(item.anchor)]).filter(([, item]) => item));
  }

  function visualRecoverySelectorBindings(sourceId, obligationIds) {
    const ledger = visualRecoverySelectorLedger(sourceId, obligationIds);
    const allowed = new Set(visualTargetObligations().map(item => item.id));
    return Object.fromEntries([...availableVisualRecoveryCandidates(sourceId, obligationIds.filter(id => allowed.has(id)))]
      .filter(([id]) => Object.hasOwn(ledger, id)).map(([id, item]) => [id, item.obligation_ids]));
  }

  function activeVisualRecoveryState(sourceId, ctx, obligationIds = null) {
    const candidatePages = new Set();
    const candidates = visualRecoveryCandidates(sourceId, obligationIds);
    const available = availableVisualRecoveryCandidates(sourceId, obligationIds);
    const observedAnchors = [...(observedEvidenceIdsBySource.get(sourceId) || [])].filter(id => evidenceLedger.has(id)
      && visualizableEvidenceIds({[id]: {...evidenceLedger.get(id), ...scoutCandidateLedger.get(id)}}).has(id));
    for (const item of candidates.values()) {
      for (const page of item.pages) if (candidatePages.size < 60) candidatePages.add(page);
    }
    const sourceRecords = [...visualPageRecords.values()].filter((record) => record.source_id === sourceId);
    const inspectedPages = new Set(
      sourceRecords
        .filter((record) => record.status === "ready" && Number.isInteger(record.page) && record.page > 0)
        .map((record) => record.page),
    );
    const resolverRecoveryExhausted = resolverClosureEnabled && activeEvidenceResolverIdentity && resolverVisualRecoveryUsed;
    if (invalidArtifactSources.has(sourceId) || !remainingVisualRecoveryRequests() || resolverRecoveryExhausted) {
      return {
        status: "exhausted",
        recovery_available: false,
        candidate_pages: candidatePages.size,
        inspected_pages: inspectedPages.size,
        remaining_pages: 0,
        failure: invalidArtifactSources.has(sourceId) ? "source_generation_changed"
          : visualRecoveryFailure || "visual_recovery_requests_exhausted",
      };
    }
    const modelInputs = Array.isArray(ctx?.model?.input) ? ctx.model.input : [];
    if (!modelInputs.includes("image")) {
      return {
        status: "unavailable",
        recovery_available: false,
        candidate_pages: candidatePages.size,
        inspected_pages: inspectedPages.size,
        remaining_pages: 0,
        failure: "visual_model_unsupported",
      };
    }
    if (!candidatePages.size || !available.size) {
      const occupied = new Set([...visualCertificates.keys(), ...visualPendingEvidence.keys(), ...visualCertificateReservations.keys()]);
      return {
        status: candidatePages.size ? "exhausted" : observedAnchors.length ? "satisfied" : "unavailable",
        recovery_available: false,
        candidate_pages: candidatePages.size,
        inspected_pages: inspectedPages.size,
        remaining_pages: 0,
        failure: candidatePages.size ? occupied.size >= MAX_VISUAL_CERTIFICATES
          ? "visual_certificates_exhausted" : "visual_pages_exhausted"
          : observedAnchors.length ? "" : "visual_candidates_unavailable",
      };
    }
    if (available.size > 0) {
      const pages = [...new Set([...available.values()].flatMap(item => item.pages))];
      const cachedPages = pages.filter(page => inspectedPages.has(page)).length;
      return {
        status: "available",
        recovery_available: true,
        candidate_pages: candidatePages.size,
        inspected_pages: inspectedPages.size,
        // Remaining inspection work may reuse a cached page without another fetch.
        remaining_pages: Math.min(pages.length, remainingVisualRecoveryRequests(),
          cachedPages + Math.max(0, MAX_VISUAL_PAGE_FETCHES - visualPageRecords.size)),
        candidate_page_numbers: pages.sort((a, b) => a - b).slice(0, MAX_VISUAL_PAGE_FETCHES),
        failure: "",
      };
    }
  }

  function hydrateCompositionCapsule(capsule) {
    const sourceId = typeof capsule?.source_id === "string" ? capsule.source_id : "";
    const capsuleArtifactGeneration = artifactGenerationFrom(capsule);
    const capsuleRequestUnits = Array.isArray(capsule?.request_units) ? capsule.request_units : [];
    const capsuleScopePlan = Array.isArray(capsule?.scope_plan) ? capsule.scope_plan : [];
    const rawLedger = capsule?.evidence_ledger;
    const rawVisualCertificates = Array.isArray(capsule?.visual_certificates) ? capsule.visual_certificates : [];
    const rawExternalAuthority = Array.isArray(capsule?.external_authority) ? capsule.external_authority : [];
    const rawAcceptedExternalIds = Array.isArray(capsule?.accepted_external_ids) ? capsule.accepted_external_ids : [];
    const rawExternalFailures = Array.isArray(capsule?.external_failures) ? capsule.external_failures : [];
    const currentRequest = capsuleRequestUnits.find((item) => item?.current === true) || capsuleRequestUnits.at(-1);
    if (
      capsule?.version !== 1
      || !/^[A-Za-z0-9._-]{1,160}$/.test(sourceId)
      || !capsuleArtifactGeneration
      || capsuleRequestUnits.length < 1
      || capsuleRequestUnits.length > MAX_TRUSTED_CONTEXT_ITEMS
      || capsuleRequestUnits.some((item) => (
        !item
        || typeof item.id !== "string"
        || typeof item.text !== "string"
        || !item.text.trim()
        || item.text.length > MAX_TRUSTED_CONTEXT_ITEM_CHARS
        || typeof item.current !== "boolean"
        || (item.document_context !== undefined && (typeof item.document_context !== "string" || !/^(?:current|unknown|other-[1-9][0-9]{0,3})$/.test(item.document_context)))
      ))
      || !currentRequest
      || capsuleScopePlan.length < 1
      || capsuleScopePlan.length > MAX_REQUEST_UNITS
      || capsuleScopePlan.some((item, unitIndex) => (
        !item
        || item.request_id !== currentRequest.id
        || typeof item.request_span !== "string"
        || !item.request_span
        || !currentRequest.text.includes(item.request_span)
        || typeof item.objective !== "string"
        || !item.objective
        || item.objective.length > MAX_SCOPE_OBJECTIVE_CHARS
        || typeof item.completion_condition !== "string"
        || !item.completion_condition
        || item.completion_condition.length > MAX_COMPLETION_CONDITION_CHARS
        || !RESOLUTION_MODES.has(item.resolution_mode)
        || !Array.isArray(item.obligations)
        || item.obligations.length < 1
        || item.obligations.length > MAX_REQUEST_OBLIGATIONS
        || item.obligations.some((obligation, obligationIndex) => (
          obligation?.id !== `unit-${unitIndex}-obligation-${obligationIndex}`
          || typeof obligation?.description !== "string"
          || !obligation.description
          || obligation.description.length > MAX_COMPLETION_CONDITION_CHARS
        ))
        || !normalizedDerivations(item, unitIndex)
        || !item.capabilities
        || typeof item.capabilities !== "object"
        || Array.isArray(item.capabilities)
        || typeof item.capabilities.visual !== "boolean"
        || typeof item.capabilities.external !== "boolean"
        || !EXTERNAL_REQUIREMENTS.has(item.external_requirement)
        || item.capabilities.external !== (item.external_requirement !== "none")
        || !normalizedVisualPolicy(item)
      ))
      || !rawLedger
      || typeof rawLedger !== "object"
      || Array.isArray(rawLedger)
      || (Object.hasOwn(capsule, "visual_recovery_state")
        && !validateVisualRecoveryReceipt(capsule.visual_recovery_state))
      || rawExternalFailures.length > MAX_EXTERNAL_FAILURES
      || rawExternalFailures.some((item) => typeof item !== "string" || !item || item.length > 120)
    ) {
      throw new Error("docpin_composition_capsule_invalid");
    }

    const restoredLedger = new Map();
    for (const [id, value] of Object.entries(rawLedger)) {
      const safe = (STRUCTURE_ID_RE.test(id) || EXTERNAL_ID_RE.test(id)) ? safeLedgerItem(value) : null;
      if (!safe) throw new Error("docpin_composition_capsule_invalid");
      restoredLedger.set(id, safe);
    }
    const restoredVisualCertificates = rawVisualCertificates.map((item) => (
      visualCertificateSizeValid(item) && !containsUnsafeJson(item) && !PRIVATE_LEDGER_RE.test(JSON.stringify(item))
        ? structuredClone(item) : null
    ));
    const restoredVisualTargets = restoredVisualCertificates.map((item) => ({
      evidence_id: item?.evidence_id,
      obligation_ids: Array.isArray(item?.target_obligation_ids) ? item.target_obligation_ids : [],
    }));
    if (restoredVisualCertificates.some((item) => (
      !item
      || item.source_id !== sourceId
      || !STRUCTURE_ID_RE.test(item.evidence_id || "")
      || !restoredLedger.has(item.evidence_id)
    )) || (
      restoredVisualCertificates.length > 0
      && !validateVisualScoutSubmission({ items: restoredVisualCertificates }, restoredVisualTargets)
    )) {
      throw new Error("docpin_composition_capsule_invalid");
    }
    const restoredExternalAuthority = rawExternalAuthority.map((item) => safeLedgerItem(item));
    if (restoredExternalAuthority.some((item) => !item)) throw new Error("docpin_composition_capsule_invalid");
    const acceptedExternalIds = new Set(rawAcceptedExternalIds);
    if (
      acceptedExternalIds.size !== rawAcceptedExternalIds.length
      || rawAcceptedExternalIds.some((id) => !EXTERNAL_ID_RE.test(id) || !restoredLedger.has(id))
    ) {
      throw new Error("docpin_composition_capsule_invalid");
    }

    let restoredClosure;
    let restoredReview;
    let restoredProgram;
    let restoredRuntime;
    try {
      const supportedCertificates = restoredVisualCertificates.filter(visualCertificateHasSupport);
      const visualIds = new Set(supportedCertificates.map((item) => item.evidence_id));
      restoredClosure = validateEvidenceClosure(
        { units: capsule.closure?.units?.map((unit) => ({
          state: unit.state,
          support_joins: unit.support_joins,
          unresolved_obligation_ids: unit.unresolved_obligation_ids,
          gap: unit.gap,
        })) },
        capsuleScopePlan,
        restoredLedger,
        visualIds,
        acceptedExternalIds,
      );
      if (!validateClosureExternalObligationBindings(restoredClosure, restoredExternalAuthority, acceptedExternalIds)) {
        throw new Error("docpin_composition_capsule_invalid");
      }
      if (!validateClosureVisualObligationBindings(restoredClosure, supportedCertificates, visualIds, capsuleScopePlan)) {
        throw new Error("docpin_composition_capsule_invalid");
      }
      if (JSON.stringify(restoredClosure) !== JSON.stringify(capsule.closure)) {
        throw new Error("docpin_composition_capsule_invalid");
      }
      restoredReview = validatedClosureReview(capsule.closure_review, restoredClosure,
        Object.hasOwn(capsule, "visual_recovery_state") ? {
          scopePlan: capsuleScopePlan, evidenceLedger: Object.fromEntries(restoredLedger),
          visualCertificates: restoredVisualCertificates, visualRecoveryState: capsule.visual_recovery_state,
        } : {});
      if (!restoredReview?.accepted) throw new Error("docpin_composition_capsule_invalid");
      restoredProgram = compileEvidenceProgram(capsuleScopePlan);
      restoredRuntime = createEvidenceProgramRuntime(restoredProgram);
      for (const operation of ["inspect_structure", "fetch_evidence"]) {
        if (!restoredRuntime.start(operation).ok) throw new Error("docpin_composition_capsule_invalid");
      }
      const visualUsed = restoredClosure.units.some((unit) => unit.visual_ids.length > 0);
      const externalUsed = restoredClosure.units.some((unit) => unit.external_ids.length > 0);
      const proactiveVisualUnits = new Set(
        restoredProgram.steps.find((step) => step.operation === "inspect_visual")?.request_units || [],
      );
      const recoveredVisualUnits = restoredClosure.units
        .filter((unit) => unit.visual_ids.length > 0 && !proactiveVisualUnits.has(unit.request_unit))
        .map((unit) => unit.request_unit);
      if (recoveredVisualUnits.length) {
        const recovery = restoredRuntime.authorizeRecovery("inspect_visual", recoveredVisualUnits);
        if (!recovery.ok) throw new Error("docpin_composition_capsule_invalid");
      }
      if (visualUsed && !restoredRuntime.start("inspect_visual").ok) throw new Error("docpin_composition_capsule_invalid");
      if (externalUsed && !restoredRuntime.start("search_external").ok) throw new Error("docpin_composition_capsule_invalid");
      const requiredVisualUnavailable = !visualUsed && capsuleScopePlan.some((unit) => (
        normalizedVisualPolicy(unit)?.required_obligation_ids.length > 0
      ));
      if (!restoredRuntime.prepareClose({
        visualUsed,
        externalUsed,
        ...(requiredVisualUnavailable ? { visualDisposition: "unavailable" } : {}),
      }).ok) throw new Error("docpin_composition_capsule_invalid");
    } catch {
      throw new Error("docpin_composition_capsule_invalid");
    }

    trustedRequestContext = capsuleRequestUnits.map((item) => item.text);
    trustedRequestDocuments = capsuleRequestUnits.map((item) => item.document_context || "unknown");
    trustedPublicSourceMetadata = null;
    trustedCompletionContext = normalizedCompletionContext(capsule.completion_context);
    requestUnits = capsuleRequestUnits.map((item) => ({ ...item }));
    scopePlan = capsuleScopePlan.map((item) => ({
      ...item,
      visual_policy: normalizedVisualPolicy(item),
    }));
    evidenceProgram = restoredProgram;
    evidenceProgramRuntime = restoredRuntime;
    evidenceClosure = restoredClosure;
    evidenceClosureReview = restoredReview;
    inventoryInspectedSources.add(sourceId);
    structurallyInspectedSources.add(sourceId);
    bindArtifactGeneration(sourceId, capsule);
    for (const [id, item] of restoredLedger) evidenceLedger.set(id, item);
    for (const certificate of restoredVisualCertificates) {
      visualCertificates.set(visualCertificateKey(sourceId, certificate.evidence_id), certificate);
      visualCertificateGenerations.set(visualCertificateKey(sourceId, certificate.evidence_id), capsuleArtifactGeneration);
    }
    externalFailures.push(...rawExternalFailures);
    hydratedExternalSnapshot = safeLedgerItem(capsule.external_snapshot) || null;
    hydratedExternalAuthority = restoredExternalAuthority;
    hydratedAcceptedExternalIds = acceptedExternalIds;
    const experience = capsule.experience_context;
    if (
      experience?.source_id === sourceId
      && typeof experience.artifact_generation === "string"
      && experience.artifact_generation
      && experience.artifact_generation.length <= 160
    ) {
      experienceContexts.set(sourceId, { ...experience });
    }
    closureReviewAttempts = 1;
    trustedContextConfigured = true;
    compositionHandoffArmed = false;
    compositionHandoffNonce = "";
    compositionSessionReady = true;
    compositionPacketIssued = false;
    compositionPacket = null;
  }
  function ensureRequestUnits() {
    if (!requestUnits.length) {
      const texts = trustedRequestContext.length ? trustedRequestContext : trustedRequestTexts();
      requestUnits = texts.map((text, index) => ({
        id: ephemeralId("request"), text, current: index === texts.length - 1,
        ...(trustedRequestDocuments[index] ? { document_context: trustedRequestDocuments[index] } : {}),
        ...(index === texts.length - 1 && referenceExplanations.length ? { reference_explanations: referenceExplanations } : {}),
      }));
    }
    return requestUnits;
  }

  function startSemanticProgramPlanning(ctx, signal = null) {
    if (scopePlan.length || evidenceProgramPlanning || typeof orchestrator.planEvidence !== "function") return;
    const controller = signal ? null : new AbortController();
    evidenceProgramPlanningAbort = controller;
    const planningSignal = signal || controller.signal;
    evidenceProgramPlanning = Promise.resolve(orchestrator.planEvidence(ctx, planningSignal, {
      requests: ensureRequestUnits(),
    }));
    evidenceProgramPlanning.catch(() => {});
  }

  function startProvisionalProgramCertification(ctx) {
    if (
      !lateProgramCommitEnabled
      || !backgroundProgramCertificationEnabled
      || evidenceProgramCertified
      || evidenceProgramCertification
      || !scopePlan.length
      || typeof orchestrator.certifyProgram !== "function"
    ) return;
    const requests = ensureRequestUnits();
    const proposedPlan = currentEvidencePlanSubmission();
    if (!validateEvidencePlanSubmission(proposedPlan, requests)) return;
    const controller = new AbortController();
    evidenceProgramCertificationAbort = controller;
    evidenceProgramCertification = Promise.resolve(orchestrator.certifyProgram(ctx, controller.signal, {
      requests,
      proposedPlan,
    }));
    evidenceProgramCertification.catch(() => {});
  }

  async function ensureProgramCertified(ctx) {
    if (!lateProgramCommitEnabled || evidenceProgramCertified) return null;
    if (!backgroundProgramCertificationEnabled) {
      return errorResult(
        "evidence_program_certification_required",
        "Independent semantic certification must complete before capability-sensitive evidence work.",
      );
    }
    startProvisionalProgramCertification(ctx);
    if (!evidenceProgramCertification) {
      return errorResult(
        "evidence_program_certifier_unavailable",
        "The independent semantic program certifier could not start.",
      );
    }
    let result;
    try {
      result = await evidenceProgramCertification;
    } catch {
      return errorResult(
        "evidence_program_certifier_failed",
        "The independent semantic program certifier could not validate this request program.",
      );
    }
    if (evidenceProgramCertified) return null;
    const applied = applyProgramCertificate(result, ctx);
    if (!applied.ok) {
      return errorResult(applied.error, "The independently certified request program could not be committed.");
    }
    evidenceProgramCertificationAbort = null;
    return null;
  }

  async function prepareStructureScout(
    sourceId,
    signal,
    ctx,
    candidateMap,
    closeTraversal,
    scoutCandidates = null,
    navigationSource = "inventory",
    obligations = null,
    commitMetadata = {},
  ) {
    const candidates = Array.isArray(scoutCandidates) ? scoutCandidates : [...candidateMap.values()];
    if (!candidates.length) {
      return errorResult("structure_scout_candidates_unavailable", "No bounded structure candidates were available for the scout.");
    }
    let result;
    const boundedObligations = Array.isArray(obligations)
      ? obligations
      : scopePlan.flatMap((unit) => unit.obligations).map((item) => ({
          id: item.id,
          description: item.description,
        }));
    try {
      result = await orchestrator.structureScout(ctx, signal, {
        candidates,
        allowedEvidenceIds: [...candidateMap.keys()],
        obligations: boundedObligations,
      });
    } catch {
      return errorResult("structure_scout_failed", "The bounded structure scout could not inspect these candidates.");
    }
    const bounded = boundedScoutOutput(
      result?.result,
      new Set(candidateMap.keys()),
      new Set(boundedObligations.map((item) => item.id)),
    );
    if (!bounded) return errorResult("structure_scout_result_invalid", "The structure scout returned an invalid bounded result.");
    return {
      ok: true,
      sourceId,
      closeTraversal,
      navigationSource,
      candidateMap,
      bounded,
      commitMetadata,
      scout: {
        role: "structure_scout",
        generation: Number.isInteger(result?.generation) ? result.generation : 0,
        duration_ms: Number.isInteger(result?.duration_ms) ? Math.max(0, result.duration_ms) : 0,
        events: Array.isArray(result?.events) ? result.events.slice(0, 12) : [],
        usage: result?.usage && typeof result.usage === "object" ? result.usage : {},
      },
    };
  }

  function commitStructureScoutPreparation(prepared) {
    if (prepared?.ok !== true) return prepared;
    const {
      sourceId,
      closeTraversal,
      navigationSource,
      candidateMap,
      bounded,
      scout,
      commitMetadata,
    } = prepared;
    if (commitMetadata?.spineAvailable === true) {
      spineStatusBySource.set(sourceId, "ready");
      spineInspectedSources.add(sourceId);
    }
    for (const receipt of Array.isArray(commitMetadata?.coverageReceipts) ? commitMetadata.coverageReceipts : []) {
      rememberCoverageReceipt(inventoryCoverageBySource, sourceId, receipt.value, receipt.origin);
    }
    if (commitMetadata?.inventoryInspected === true) inventoryInspectedSources.add(sourceId);
    if (commitMetadata?.structurallyInspected === true) structurallyInspectedSources.add(sourceId);
    const sourceObservedIds = observedIdsForSource(observedEvidenceIdsBySource, sourceId);
    for (const id of bounded.evidence_ids) {
      sourceObservedIds.add(id);
      scoutCandidateLedger.set(id, candidateMap.get(id));
    }
    if (closeTraversal) {
      structureScoutDelegatedSources.add(sourceId);
      structureScoutEvidenceIdsBySource.set(sourceId, new Set(bounded.evidence_ids));
    }
    return textResult({
      ok: true,
      source_id: sourceId,
      ...(closeTraversal ? { structure_scout_delegated: true } : {}),
      navigation_source: navigationSource,
      ...bounded,
      scout,
    });
  }

  async function runStructureScout(sourceId, signal, ctx, candidateMap, closeTraversal, scoutCandidates = null, navigationSource = "inventory") {
    const prepared = await prepareStructureScout(
      sourceId,
      signal,
      ctx,
      candidateMap,
      closeTraversal,
      scoutCandidates,
      navigationSource,
    );
    return commitStructureScoutPreparation(prepared);
  }

  async function runExpandedStructureScout(sourceId, signal, ctx, allowUninspected = false) {
    if (structureScoutDelegatedSources.has(sourceId)) return textResult(delegatedTraversalResult(sourceId));
    if (!allowUninspected && !inventoryInspectedSources.has(sourceId)) {
      return errorResult("structure_scout_inventory_required", "Inspect one bounded inventory page before delegating continuation traversal.");
    }
    const spineResult = await requestJson(`/api/paper-agent/spine${query({ source_id: sourceId })}`, { signal });
    if (spineResult.ok) {
      const spineBundle = semanticSpineScoutBundle(spineResult.data, sourceId);
      if (spineBundle) {
        spineStatusBySource.set(sourceId, "ready");
        spineInspectedSources.add(sourceId);
        rememberCoverageReceipt(inventoryCoverageBySource, sourceId, {
          items: [...spineBundle.candidateMap.values()],
          has_more: true,
          scope: "document",
          filter: {},
          total_count: spineBundle.candidateMap.size,
        }, "semantic_spine");
        return runStructureScout(
          sourceId,
          signal,
          ctx,
          spineBundle.candidateMap,
          true,
          spineBundle.candidates,
          "semantic_spine",
        );
      }
    }
    let traversal;
    try {
      traversal = await expandedStructureScoutCandidates(sourceId, signal, documentNavigationQueries(scopePlan));
    } catch {
      return errorResult("structure_scout_traversal_failed", "The bounded structure continuation could not be inspected.");
    }
    for (const navigation of traversal.navigations) {
      rememberCoverageReceipt(inventoryCoverageBySource, sourceId, navigation, "structure_scout");
    }
    return runStructureScout(sourceId, signal, ctx, traversal.candidates, true, null, "inventory");
  }

  async function runProgramExecutorStructureScout(sourceId, signal, ctx, obligations, report) {
    report?.("structure", liveScopeTargets("Locating document support"));
    const candidateMap = new Map();
    const scoutCandidates = [];
    const coverageReceipts = [];
    let spineAvailable = false;
    const spineResult = await requestJson(`/api/paper-agent/spine${query({ source_id: sourceId })}`, { signal });
    if (spineResult.ok) {
      const spineBundle = semanticSpineScoutBundle(spineResult.data, sourceId);
      if (spineBundle) {
        spineAvailable = true;
        for (const [id, item] of spineBundle.candidateMap) candidateMap.set(id, item);
        scoutCandidates.push(...spineBundle.candidates);
        coverageReceipts.push({ value: {
          items: [...spineBundle.candidateMap.values()],
          has_more: true,
          scope: "document",
          filter: {},
          total_count: spineBundle.candidateMap.size,
        }, origin: "semantic_spine" });
      }
    }
    let traversal;
    try {
      traversal = await expandedStructureScoutCandidates(sourceId, signal, documentNavigationQueries(scopePlan));
    } catch {
      return errorResult(
        "evidence_program_structure_manifest_failed",
        "The source-order structure manifest could not be inspected; the Program Executor will not treat a bounded orientation index as complete document coverage.",
      );
    }
    for (const navigation of traversal.navigations) coverageReceipts.push({ value: navigation, origin: "program_executor" });
    for (const [id, item] of traversal.candidates) candidateMap.set(id, item);
    scoutCandidates.push(...traversal.candidates.values());
    report?.("selecting", liveScopeTargets("Request focus"));
    if (sameSessionResolverEnabled) {
      const resolverIdentity = `${sourceId}:${currentProgramFingerprint()}`;
      let result;
      try {
        result = await orchestrator.selectEvidenceWithResolver(ctx, signal, {
          identity: resolverIdentity,
          requests: ensureRequestUnits(),
          scopePlan,
          candidates: scoutCandidates,
          allowedEvidenceIds: [...candidateMap.keys()],
          obligations,
        });
      } catch {
        clearActiveEvidenceResolver();
        return errorResult(
          "evidence_resolver_selection_failed",
          "The request-scoped Evidence Resolver could not select a bounded exact evidence batch.",
        );
      }
      const bounded = boundedScoutOutput(
        result?.result,
        new Set(candidateMap.keys()),
        new Set(obligations.map((item) => item.id)),
      );
      if (!bounded) {
        clearActiveEvidenceResolver();
        return errorResult(
          "evidence_resolver_selection_invalid",
          "The request-scoped Evidence Resolver returned an invalid bounded selection.",
        );
      }
      return {
        ok: true,
        sourceId,
        closeTraversal: true,
        navigationSource: spineAvailable ? "semantic_spine_plus_inventory" : "inventory",
        candidateMap,
        bounded,
        resolverIdentity,
        commitMetadata: {
          spineAvailable,
          coverageReceipts,
          inventoryInspected: true,
          structurallyInspected: true,
        },
        scout: {
          role: "evidence_resolver",
          generation: Number.isInteger(result?.generation) ? result.generation : 0,
          duration_ms: Number.isInteger(result?.duration_ms) ? Math.max(0, result.duration_ms) : 0,
          events: Array.isArray(result?.events) ? result.events.slice(0, 12) : [],
          usage: result?.usage && typeof result.usage === "object" ? result.usage : {},
        },
      };
    }
    return prepareStructureScout(
      sourceId,
      signal,
      ctx,
      candidateMap,
      true,
      scoutCandidates,
      spineAvailable ? "semantic_spine_plus_inventory" : "inventory",
      obligations,
      {
        spineAvailable,
        coverageReceipts,
        inventoryInspected: true,
        structurallyInspected: true,
      },
    );
  }

  function armProgramExecutorVisualRecovery(sourceId, visualRequests) {
    const obligationIds = new Set(visualRequests.flatMap((item) => item.obligation_ids));
    const requestUnits = scopePlan
      .map((unit, requestUnit) => unit.obligations.some((item) => obligationIds.has(item.id)) ? requestUnit : -1)
      .filter((requestUnit) => requestUnit >= 0);
    if (!obligationIds.size || !requestUnits.length) {
      return errorResult("evidence_program_visual_requests_invalid", "The Structure Scout did not bind visual anchors to immutable request obligations.");
    }
    const authorization = evidenceProgramRuntime.authorizeRecovery("inspect_visual", requestUnits);
    if (!authorization.ok) {
      return errorResult(
        authorization.error,
        "The Evidence Program could not activate the Structure Scout's exact visual branch.",
        { operation: "inspect_visual" },
      );
    }
    if (pendingClosureRecovery?.actions.has("inspect_visual")) return null;
    pendingClosureRecovery = {
      actions: new Set(["inspect_visual"]),
      rejectedClosure: "",
      documentIds: new Set([...evidenceLedger.keys()].filter((id) => STRUCTURE_ID_RE.test(id))),
      visualIds: new Set(
        [...visualCertificates.values()]
          .filter((item) => visualCertificateHasSupport(item))
          .map((item) => item.evidence_id),
      ),
      visualRequestUnits: new Set(requestUnits),
      visualObligationIds: obligationIds,
      visualProgress: visualRecoveryProgress(sourceId, obligationIds),
      externalIds: externalSources.acceptedSourceIds(),
      externalSnapshot: activeExternalSnapshot(),
      externalFailureCount: externalFailures.length,
      coverageReceipts: coverageReceiptsForSource(inventoryCoverageBySource, sourceId),
    };
    visualRecoveryPending = true;
    return null;
  }

  async function executeProgramVisualRequests(sourceId, visualRequests, signal, ctx, { recovery = true, report, onInspection } = {}) {
    if (!visualRequests.length) return { ok: true, evidence_ids: [], certificates: [], scout: null };
    const visualRecords = Object.fromEntries(visualRequests.map((request) => [request.evidence_id, {
      ...evidenceLedger.get(request.evidence_id),
      ...scoutCandidateLedger.get(request.evidence_id),
    }]));
    const visualizableIds = visualizableEvidenceIds(visualRecords);
    const unavailableIds = visualRequests
      .map((request) => request.evidence_id)
      .filter((evidenceId) => !evidenceLedger.has(evidenceId) || !visualizableIds.has(evidenceId));
    if (unavailableIds.length) {
      return errorResult(
        "evidence_program_visual_anchor_unavailable",
        "Use only fetched evidence ids with server-certified visual availability, a source page, and a bounded anchor.",
        { evidence_ids: unavailableIds.slice(0, 3) },
      );
    }
    const recovering = recovery || pendingClosureRecovery?.actions.has("inspect_visual") === true;
    const reservations = [];
    if (invalidArtifactSources.has(sourceId)) return errorResult("source_generation_changed", "The source parser generation changed; this request's cached images and certificates cannot be reused.");
    if (recovering) {
      if (visualRequests.some(request => !Array.isArray(request.obligation_ids) || !request.obligation_ids.length)) {
        return errorResult("visual_obligation_ids_required", "Bind this visual anchor to exact authorized recovery obligations.");
      }
      if (visualRequests.length > remainingVisualRecoveryRequests()) {
        return errorResult("visual_recovery_request_limit", "At most three exact anchor requests may be attempted in the bounded visual recovery.");
      }
      const allowed = new Set(visualTargetObligations().map(item => item.id));
      const candidates = visualRecoveryCandidates(sourceId, [...allowed]);
      if (visualRequests.some(request => !Array.isArray(request.obligation_ids) || !request.obligation_ids.length
        || request.obligation_ids.length > MAX_REQUEST_OBLIGATIONS
        || new Set(request.obligation_ids).size !== request.obligation_ids.length
        || request.obligation_ids.some(id => !allowed.has(id)))) {
        return errorResult("visual_obligation_ids_invalid", "Use only the exact obligations authorized for this bounded visual recovery.",
          {allowed_obligation_ids: [...allowed].slice(0, MAX_REQUEST_OBLIGATIONS)});
      }
      if (new Set(visualRequests.map(item => item.evidence_id)).size !== visualRequests.length
        || visualRequests.some(request => request.obligation_ids.some(id =>
          !candidates.get(request.evidence_id)?.obligation_ids.includes(id)))) {
        return errorResult("visual_recovery_binding_repeated", "This exact anchor and obligation binding has already been inspected or attempted; choose distinct remaining authorized work.");
      }
    }
    const certificateKeys = visualRequests.map(request => visualCertificateKey(sourceId, request.evidence_id));
    if (new Set([...visualCertificates.keys(), ...visualPendingEvidence.keys(), ...visualCertificateReservations.keys(),
      ...certificateKeys]).size > MAX_VISUAL_CERTIFICATES) {
      return errorResult("visual_scout_certificate_limit", "The request-scoped visual-anchor certificate limit has been reached.");
    }
    const recoveryError = recovery ? armProgramExecutorVisualRecovery(sourceId, visualRequests) : null;
    if (recoveryError) return recoveryError;
    // Reserve synchronously before page/scout awaits; failures retain their recovery slot.
    for (const request of visualRequests) {
      const certificateKey = visualCertificateKey(sourceId, request.evidence_id);
      visualCertificateReservations.set(certificateKey, (visualCertificateReservations.get(certificateKey) || 0) + 1);
      if (recovering) {
        const obligationIds = visualAnchorContext({page: visualAnchorPage(request.evidence_id)},
          request.evidence_id, request.obligation_ids).obligation_ids;
        const bindings = obligationIds.map(id => visualRecoveryBindingKey(sourceId, request.evidence_id, id));
        const key = [...bindings].sort().join("\u0001");
        const reservation = {key, source_id: sourceId, generation: artifactGenerationsBySource.get(sourceId),
          obligation_ids: obligationIds, bindings, issued: false, completed: false};
        visualRecoveryRequests.set(key, reservation);
        reservations.push(reservation);
      }
    }
    try {
      const inspectedIds = [];
      for (const [index, request] of visualRequests.entries()) {
        if (reservations[index]) reservations[index].issued = true;
        const result = await visualEvidenceSpec.run({
          source_id: sourceId,
          evidence_id: request.evidence_id,
          obligation_ids: request.obligation_ids,
        }, signal, ctx, report);
        if (result?.details?.ok !== true) {
          if (recovery) {
            pendingClosureRecovery = null;
            visualRecoveryPending = false;
          }
          return result;
        }
        onInspection?.(result);
        inspectedIds.push(request.evidence_id);
      }
      const scoutResult = await visualScoutSpec.run({ source_id: sourceId, evidence_ids: inspectedIds }, signal, ctx, report);
      if (scoutResult?.details?.ok !== true) {
        if (recovery) {
          pendingClosureRecovery = null;
          visualRecoveryPending = false;
        }
        return scoutResult;
      }
      return {
        ok: true,
        evidence_ids: inspectedIds,
        certificates: Array.isArray(scoutResult.details.certificates)
          ? scoutResult.details.certificates.map((item) => ({
              evidence_id: item.evidence_id,
              status: item.status,
              supported_obligation_ids: [...item.supported_obligation_ids],
              unresolved_obligation_ids: [...item.unresolved_obligation_ids],
            }))
          : [],
        scout: scoutResult.details.scout && typeof scoutResult.details.scout === "object"
          ? scoutResult.details.scout
          : null,
      };
    } finally {
      for (const key of certificateKeys) {
        const count = visualCertificateReservations.get(key) - 1;
        if (count > 0) visualCertificateReservations.set(key, count);
        else visualCertificateReservations.delete(key);
      }
      for (const reservation of reservations) {
        if (reservation.issued) reservation.completed = true;
        else visualRecoveryRequests.delete(reservation.key);
      }
    }
  }

  function requiredVisualRecoveryAudit(visualGaps) {
    return {
      accepted: false,
      units: visualGaps.map((gap) => ({
        request_unit: gap.request_unit,
        declared_state: "open",
        valid: false,
        issue: "visual_support_missing",
        recovery_action: "inspect_visual",
        gap_obligation_ids: [...gap.obligation_ids],
        support_boundary: "The independently certified Evidence Program requires exact visual verification for these obligations.",
      })),
      external_support: { requested: false, status: "not_requested", failure: "" },
    };
  }

  async function recoverRequiredProgramVisuals(sourceId, signal, ctx) {
    const visualGaps = requiredVisualInspectionGaps(sourceId);
    if (!visualGaps.length) {
      return { ok: true, evidence_ids: [], certificates: [], scout: null, duration_ms: 0 };
    }
    const started = performance.now();
    const targets = visualGaps.flatMap(item => item.obligation_ids);
    const recoveryState = activeVisualRecoveryState(sourceId, ctx, targets);
    if (
      recoveryState.recovery_available !== true
      || typeof orchestrator.selectVisualRecovery !== "function"
    ) {
      visualRecoveryFailure = recoveryState.failure || "required_visual_recovery_unavailable";
      pendingClosureRecovery = null;
      visualRecoveryPending = false;
      return {
        ok: true,
        evidence_ids: [],
        certificates: [],
        scout: null,
        duration_ms: Math.max(0, Math.round(performance.now() - started)),
      };
    }
    const visualSelectorLedger = visualRecoverySelectorLedger(sourceId, targets);
    let selection;
    try {
      selection = await selectRemainingVisualRecovery(orchestrator.selectVisualRecovery, ctx, signal, {
        evidenceLedger: visualSelectorLedger,
        audit: requiredVisualRecoveryAudit(visualGaps),
        allowedObligationsByEvidence: visualRecoverySelectorBindings(sourceId, targets),
      });
    } catch (error) {
      visualRecoveryFailure = error instanceof Error && /^[a-z][a-z0-9_]{0,79}$/.test(error.message)
        ? error.message
        : "required_visual_recovery_selection_failed";
      pendingClosureRecovery = null;
      visualRecoveryPending = false;
      return {
        ok: true,
        evidence_ids: [],
        certificates: [],
        scout: null,
        duration_ms: Math.max(0, Math.round(performance.now() - started)),
      };
    }
    const requests = Array.isArray(selection?.visual_requests) ? selection.visual_requests : [];
    if (!requests.length) {
      visualRecoveryFailure = "required_visual_recovery_selection_invalid";
      pendingClosureRecovery = null;
      visualRecoveryPending = false;
      return {
        ok: true,
        evidence_ids: [],
        certificates: [],
        scout: null,
        duration_ms: Math.max(0, Math.round(performance.now() - started)),
      };
    }
    const result = await executeProgramVisualRequests(sourceId, requests, signal, ctx);
    if (result?.ok !== true) {
      visualRecoveryFailure = typeof result?.details?.error === "string"
        && /^[a-z][a-z0-9_]{0,79}$/.test(result.details.error)
        ? result.details.error
        : "required_visual_recovery_execution_failed";
      pendingClosureRecovery = null;
      visualRecoveryPending = false;
      return {
        ok: true,
        evidence_ids: [],
        certificates: [],
        scout: null,
        duration_ms: Math.max(0, Math.round(performance.now() - started)),
      };
    }
    visualRecoveryFailure = requiredVisualGaps(sourceId).length
      ? "required_visual_support_unresolved"
      : "";
    return {
      ...result,
      duration_ms: Math.max(0, Math.round(performance.now() - started)),
    };
  }

  function resolverLedgerWithAcceptedExternal() {
    if (
      !activeEvidenceResolverLedger
      || typeof activeEvidenceResolverLedger !== "object"
      || Array.isArray(activeEvidenceResolverLedger)
    ) return null;
    const merged = { ...activeEvidenceResolverLedger };
    for (const sourceId of activeAcceptedExternalIds()) {
      const item = evidenceLedger.get(sourceId);
      if (!item) return null;
      merged[sourceId] = item;
    }
    return merged;
  }

  function resolverLedgerWithDocumentRecovery() {
    const merged = {};
    for (const [evidenceId, item] of evidenceLedger) {
      if (STRUCTURE_ID_RE.test(evidenceId)) merged[evidenceId] = item;
    }
    for (const sourceId of activeAcceptedExternalIds()) {
      const item = evidenceLedger.get(sourceId);
      if (!item) return null;
      merged[sourceId] = item;
    }
    return Object.keys(merged).some((id) => STRUCTURE_ID_RE.test(id)) ? merged : null;
  }

  async function resolveProgramExecutorLedger(sourceId, signal, ctx) {
    const resolverLedger = resolverLedgerWithAcceptedExternal();
    if (!activeEvidenceResolverIdentity || !resolverLedger) {
      clearActiveEvidenceResolver();
      return errorResult(
        "evidence_resolver_exact_ledger_invalid",
        "The request-scoped document and accepted external evidence could not be bound to one exact resolver ledger.",
      );
    }
    const authority = activeExternalAuthority();
    const acceptedExternalIds = activeAcceptedExternalIds();
    let initialResolution;
    const resolverStages = [];
    let resolverDuration = 0;
    try {
      initialResolution = await orchestrator.resolveEvidenceWithResolver(ctx, signal, {
        identity: activeEvidenceResolverIdentity,
        scopePlan,
        evidenceLedger: resolverLedger,
        visualCertificates: [],
        externalAuthority: authority,
        acceptedExternalIds,
      });
      resolverStages.push(initialResolution);
      resolverDuration += Number.isInteger(initialResolution?.duration_ms)
        ? Math.max(0, initialResolution.duration_ms)
        : 0;
    } catch (error) {
      const failureStage = error instanceof Error && /^[a-z][a-z0-9_]{0,79}$/.test(error.message)
        ? error.message
        : "evidence_resolver_exact_resolution_failed";
      clearActiveEvidenceResolver();
      return errorResult(
        "evidence_resolver_exact_resolution_failed",
        "The request-scoped Evidence Resolver could not resolve the exact fetched ledger.",
        { failure_stage: failureStage },
      );
    }
    if (!initialResolution?.closure && initialResolution?.phase !== "visual_request") {
      clearActiveEvidenceResolver();
      return errorResult(
        "evidence_resolver_exact_resolution_invalid",
        "The request-scoped Evidence Resolver returned neither a bounded visual request nor a closure.",
      );
    }
    let visualResult = { ok: true, evidence_ids: [], certificates: [], scout: null };
    let visualDuration = 0;
    let finalResolution = initialResolution;
    if (initialResolution.phase === "visual_request") {
      const visualRequests = Array.isArray(initialResolution.visual_requests)
        ? initialResolution.visual_requests
        : [];
      const visualStarted = performance.now();
      visualResult = await executeProgramVisualRequests(sourceId, visualRequests, signal, ctx);
      visualDuration = Math.max(0, Math.round(performance.now() - visualStarted));
      if (visualResult?.ok !== true) {
        clearActiveEvidenceResolver();
        return visualResult;
      }
      try {
        finalResolution = await orchestrator.closeEvidenceWithResolver(ctx, signal, {
          identity: activeEvidenceResolverIdentity,
          scopePlan,
          evidenceLedger: resolverLedger,
          visualCertificates: visualResult.certificates,
          externalAuthority: authority,
          acceptedExternalIds,
        });
        resolverStages.push(finalResolution);
        resolverDuration += Number.isInteger(finalResolution?.duration_ms)
          ? Math.max(0, finalResolution.duration_ms)
          : 0;
      } catch (error) {
        const failureStage = error instanceof Error && /^[a-z][a-z0-9_]{0,79}$/.test(error.message)
          ? error.message
          : "evidence_resolver_visual_resolution_failed";
        clearActiveEvidenceResolver();
        return errorResult(
          "evidence_resolver_visual_resolution_failed",
          "The request-scoped Evidence Resolver could not close the exact ledger after bounded visual inspection.",
          { failure_stage: failureStage },
        );
      }
      pendingClosureRecovery = null;
      visualRecoveryPending = false;
    }
    if (!finalResolution?.closure || !Array.isArray(finalResolution?.evidence_dispositions)) {
      clearActiveEvidenceResolver();
      return errorResult(
        "evidence_resolver_closure_missing",
        "The request-scoped Evidence Resolver did not produce a complete exact-ledger closure.",
      );
    }
    activeEvidenceResolverLedger = resolverLedger;
    activeEvidenceResolverResult = {
      ...finalResolution,
      events: resolverStages.flatMap((item) => (
        Array.isArray(item?.events) ? item.events.slice(0, 6) : []
      )).slice(0, 12),
      usage: resolverStages.length > 1
        ? {
            exact_resolution: initialResolution?.usage && typeof initialResolution.usage === "object"
              ? initialResolution.usage
              : {},
            visual_resolution: finalResolution?.usage && typeof finalResolution.usage === "object"
              ? finalResolution.usage
              : {},
          }
        : initialResolution?.usage && typeof initialResolution.usage === "object"
          ? initialResolution.usage
          : {},
      duration_ms: resolverDuration,
    };
    return {
      ok: true,
      resolver_duration_ms: resolverDuration,
      visual_duration_ms: visualDuration,
      visual_result: visualResult,
    };
  }

  function configureScopePlan(value) {
    if (scopePlan.length) {
      return enforceEvidenceProgram && (!evidenceProgram || !evidenceProgramRuntime)
        ? errorResult("evidence_program_required", "The Evidence Program must be fixed before inventory is returned.")
        : null;
    }
    const requests = ensureRequestUnits();
    const currentRequest = requests.find((item) => item.current === true) || requests.at(-1);
    if (!currentRequest || !Array.isArray(value) || value.length < 1 || value.length > MAX_REQUEST_UNITS) {
      return errorResult("scope_plan_required", "The first inventory call must include a bounded semantic scope plan for the current user request.");
    }
    const seen = new Set();
    const planned = [];
    for (const item of value) {
      const requestSpan = typeof item?.request_span === "string" ? item.request_span.trim() : "";
      const objective = typeof item?.objective === "string" ? item.objective.trim() : "";
      const completionCondition = typeof item?.completion_condition === "string" ? item.completion_condition.trim() : "";
      const resolutionMode = item?.resolution_mode;
      const obligations = Array.isArray(item?.obligations) ? item.obligations : [];
      const derivations = normalizedDerivations(item, planned.length);
      const presentationRequirements = Array.isArray(item?.presentation_requirements)
        ? item.presentation_requirements
        : [];
      const externalRequirement = item?.external_requirement;
      const externalObligationIds = item?.external_obligation_ids
        ?? (externalRequirement === "none" ? [] : obligations.map(obligation => obligation.id));
      const externalSourceStrategy = item?.external_source_strategy
        ?? (externalRequirement === "none" ? "none" : null);
      const capabilities = item?.capabilities;
      const visualPolicy = normalizedVisualPolicy(item);
      const key = `${requestSpan}\n${objective}\n${completionCondition}`;
      if (
        !requestSpan
        || requestSpan.length > MAX_REQUEST_TEXT_CHARS
        || !currentRequest.text.includes(requestSpan)
        || !objective
        || objective.length > MAX_SCOPE_OBJECTIVE_CHARS
        || !completionCondition
        || completionCondition.length > MAX_COMPLETION_CONDITION_CHARS
        || !RESOLUTION_MODES.has(resolutionMode)
        || obligations.length < 1
        || obligations.length > MAX_REQUEST_OBLIGATIONS
        || obligations.some((obligation, obligationIndex) => (
          obligation?.id !== `unit-${planned.length}-obligation-${obligationIndex}`
          || typeof obligation?.description !== "string"
          || !obligation.description.trim()
          || obligation.description.length > MAX_COMPLETION_CONDITION_CHARS
        ))
        || !derivations
        || presentationRequirements.length > PRESENTATION_REQUIREMENTS.size
        || new Set(presentationRequirements).size !== presentationRequirements.length
        || presentationRequirements.some((requirement) => !PRESENTATION_REQUIREMENTS.has(requirement))
        || !capabilities
        || typeof capabilities !== "object"
        || Array.isArray(capabilities)
        || Object.keys(capabilities).some((name) => !["visual", "external"].includes(name))
        || typeof capabilities.visual !== "boolean"
        || typeof capabilities.external !== "boolean"
        || !EXTERNAL_REQUIREMENTS.has(externalRequirement)
        || !EXTERNAL_SOURCE_STRATEGIES.has(externalSourceStrategy)
        || (externalRequirement === "none") !== (externalSourceStrategy === "none")
        || capabilities.external !== (externalRequirement !== "none")
        || !Array.isArray(externalObligationIds)
        || (externalRequirement === "none") !== (externalObligationIds.length === 0)
        || new Set(externalObligationIds).size !== externalObligationIds.length
        || externalObligationIds.some(id => !obligations.some(obligation => obligation.id === id))
        || !visualPolicy
        || seen.has(key)
      ) {
        return errorResult("scope_plan_invalid", "Each scope unit must use an exact current-request span, bounded semantic obligations, explicit tool capabilities, and a completion condition fixed before evidence inspection.");
      }
      seen.add(key);
      planned.push({
        request_id: currentRequest.id,
        request_span: requestSpan,
        objective,
        completion_condition: completionCondition,
        resolution_mode: resolutionMode,
        ...(item.navigation_queries?.length ? { navigation_queries: [...item.navigation_queries] } : {}),
        obligations: obligations.map((obligation) => ({ id: obligation.id, description: obligation.description.trim() })),
        derivations,
        presentation_requirements: [...presentationRequirements],
        external_requirement: externalRequirement,
        external_source_strategy: externalSourceStrategy,
        ...(item.external_obligation_ids ? { external_obligation_ids: [...externalObligationIds] } : {}),
        capabilities: { visual: capabilities.visual, external: capabilities.external },
        visual_policy: visualPolicy,
      });
    }
    let compiledProgram = null;
    let compiledRuntime = null;
    if (enforceEvidenceProgram) {
      try {
        compiledProgram = compileEvidenceProgram(planned);
        compiledRuntime = createEvidenceProgramRuntime(compiledProgram);
      } catch (error) {
        const code = error instanceof EvidenceProgramError ? error.code : "evidence_program_invalid";
        return errorResult(
          code,
          "The canonical Evidence transaction could not be created from the bounded semantic scope plan.",
        );
      }
    }
    scopePlan = planned;
    evidenceProgram = compiledProgram;
    evidenceProgramRuntime = compiledRuntime;
    return null;
  }

  async function ensureSemanticProgram(signal, ctx) {
    if (scopePlan.length) {
      activateToolPhase(ctx, researchToolNames());
      return null;
    }
    if (typeof orchestrator.planEvidence !== "function") {
      return errorResult("evidence_program_planner_unavailable", "The fresh semantic Evidence Program planner is unavailable.");
    }
    if (lateProgramCommitEnabled) {
      return errorResult(
        "evidence_program_proposal_required",
        "Submit one bounded provisional Evidence Program from the trusted request before inspecting document structure.",
      );
    }
    let result;
    try {
      startSemanticProgramPlanning(ctx, signal);
      result = await evidenceProgramPlanning;
    } catch (error) {
      return errorResult(
        "evidence_program_planner_failed",
        "The fresh semantic Evidence Program planner could not compile this request.",
        {
          failure_stage: safeEvidenceProgramFailureStage(error),
          ...(typeof error?.validationIssue?.path === "string"
            && error.validationIssue.path.length <= 120
            && /^[a-z_][a-z_0-9]*(?:(?:\.[a-z_][a-z_0-9]*)|(?:\[\d{1,2}\]))*$/.test(error.validationIssue.path)
            ? { validation_issue: { path: error.validationIssue.path } } : {}),
        },
      );
    }
    const plan = result?.plan;
    if (!plan || !["parent", "structure_scout"].includes(plan.research_strategy) || !Array.isArray(plan.units)) {
      return errorResult("evidence_program_planner_invalid", "The fresh semantic Evidence Program planner returned an invalid bounded plan.");
    }
    plannedResearchStrategy = effectiveResearchStrategy(plan.research_strategy);
    const scopeError = configureScopePlan(plan.units);
    if (scopeError) return scopeError;
    evidenceProgramPlanner = {
      role: "evidence_program_planner",
      generation: Number.isInteger(result.generation) ? result.generation : 0,
      duration_ms: Number.isInteger(result.duration_ms) ? Math.max(0, result.duration_ms) : 0,
      events: Array.isArray(result.events) ? result.events.slice(0, 12) : [],
      usage: result.usage && typeof result.usage === "object" ? result.usage : {},
    };
    activateToolPhase(ctx, researchToolNames());
    return null;
  }

  function publicScopePlan() {
    return scopePlan.map((unit) => ({
      request_span: unit.request_span,
      objective: unit.objective,
      completion_condition: unit.completion_condition,
      resolution_mode: unit.resolution_mode,
      presentation_requirements: [...unit.presentation_requirements],
      external_requirement: unit.external_requirement,
      external_source_strategy: unit.external_source_strategy,
      ...(unit.external_obligation_ids ? { external_obligation_ids: [...unit.external_obligation_ids] } : {}),
      obligations: unit.obligations.map((obligation) => ({
        id: obligation.id,
        description: obligation.description,
      })),
      derivations: unit.derivations.map((item) => ({
        id: item.id,
        description: item.description,
        depends_on: [...item.depends_on],
      })),
      capabilities: {
        visual: unit.capabilities.visual,
        external: unit.capabilities.external,
      },
      visual_policy: {
        required_obligation_ids: [...unit.visual_policy.required_obligation_ids],
        conditional_obligation_ids: [...unit.visual_policy.conditional_obligation_ids],
      },
    }));
  }

  function liveScopeTargets(detail, work = {}) {
    return () => evidenceWorkTargets(scopePlan, { detail, ...work });
  }

  function currentEvidencePlanSubmission() {
    return {
      research_strategy: plannedResearchStrategy || "parent",
      units: scopePlan.map((unit) => {
        const required = new Set(unit.visual_policy.required_obligation_ids);
        const conditional = new Set(unit.visual_policy.conditional_obligation_ids);
        return {
          request_span: unit.request_span,
          objective: unit.objective,
          completion_condition: unit.completion_condition,
          resolution_mode: unit.resolution_mode,
          ...(unit.navigation_queries?.length ? { navigation_queries: [...unit.navigation_queries] } : {}),
          obligations: unit.obligations.map((item) => item.description),
          derivations: unit.derivations.map((item) => ({
            description: item.description,
            depends_on_obligation_indexes: item.depends_on.map((id) => (
              unit.obligations.findIndex((obligation) => obligation.id === id)
            )),
          })),
          presentation_requirements: [...unit.presentation_requirements],
          visual_requirements: unit.obligations.flatMap((item, obligationIndex) => {
            if (required.has(item.id)) return [{ obligation_index: obligationIndex, requirement: "required" }];
            if (conditional.has(item.id)) return [{ obligation_index: obligationIndex, requirement: "conditional" }];
            return [];
          }),
          external_requirement: unit.external_requirement,
          source_strategy: unit.external_source_strategy,
          capabilities: {
            visual: unit.capabilities.visual,
            external: unit.capabilities.external,
          },
        };
      }),
    };
  }

  function currentProgramFingerprint() {
    return JSON.stringify(currentEvidencePlanSubmission());
  }

  function currentProgramObligations() {
    return scopePlan.flatMap((unit) => unit.obligations).map((item) => ({
      id: item.id,
      description: item.description,
    }));
  }

  function applyProgramCertificate(result, ctx) {
    const requests = ensureRequestUnits();
    const proposedPlan = validateEvidencePlanSubmission(currentEvidencePlanSubmission(), requests);
    const certifiedPlan = proposedPlan
      ? validateEvidenceProgramCommitSubmission(result?.program_certificate, requests, proposedPlan)
      : null;
    if (!certifiedPlan) {
      return { ok: false, error: "evidence_program_certificate_invalid" };
    }
    if (result.external_obligation_ids !== undefined) {
      if (!Array.isArray(result.external_obligation_ids)
        || result.external_obligation_ids.length !== certifiedPlan.units.length) {
        return { ok: false, error: "evidence_program_certificate_invalid" };
      }
      certifiedPlan.units.forEach((unit, index) => {
        unit.external_obligation_ids = result.external_obligation_ids[index];
      });
    }
    const corrected = JSON.stringify(certifiedPlan) !== JSON.stringify(proposedPlan);
    if (corrected) {
      const previous = {
        scopePlan,
        evidenceProgram,
        evidenceProgramRuntime,
        plannedResearchStrategy,
      };
      scopePlan = [];
      evidenceProgram = null;
      evidenceProgramRuntime = null;
      plannedResearchStrategy = effectiveResearchStrategy(certifiedPlan.research_strategy);
      const scopeError = configureScopePlan(certifiedPlan.units);
      if (scopeError) {
        scopePlan = previous.scopePlan;
        evidenceProgram = previous.evidenceProgram;
        evidenceProgramRuntime = previous.evidenceProgramRuntime;
        plannedResearchStrategy = previous.plannedResearchStrategy;
        return { ok: false, error: "evidence_program_certificate_apply_failed" };
      }
      if (structurallyInspectedSources.size > 0) {
        evidenceProgramRuntime?.start("inspect_structure");
        for (const sourceId of structurallyInspectedSources) {
          researchStrategyBySource.set(sourceId, plannedResearchStrategy);
        }
      }
      if ([...evidenceLedger.keys()].some((id) => STRUCTURE_ID_RE.test(id))) {
        evidenceProgramRuntime?.start("fetch_evidence");
      }
    }
    evidenceProgramCertified = true;
    evidenceProgramPlanner = {
      role: "late_program_certifier",
      generation: Number.isInteger(result?.generation) ? result.generation : 0,
      duration_ms: Number.isInteger(result?.duration_ms) ? Math.max(0, result.duration_ms) : 0,
      events: Array.isArray(result?.events) ? result.events.slice(0, 12) : [],
      usage: result?.usage && typeof result.usage === "object" ? result.usage : {},
    };
    activateToolPhase(ctx, researchToolNames());
    return { ok: true, corrected };
  }

  function programStepError(operation) {
    if (!enforceEvidenceProgram) return null;
    if (!evidenceProgramRuntime) {
      return errorResult("evidence_program_required", "Fix the request-scoped Evidence Program before using document evidence tools.");
    }
    if (
      lateProgramCommitEnabled
      && !evidenceProgramCertified
      && ["inspect_visual", "search_external"].includes(operation)
    ) {
      return errorResult(
        "evidence_program_certification_required",
        "Independent semantic certification must authorize this recovery operation first.",
        { operation },
      );
    }
    if (!evidenceProgramRuntime.isAuthorized(operation)) {
      return errorResult("evidence_program_operation_not_authorized", "The fresh semantic Evidence Program did not authorize this operation for any request unit.", { operation });
    }
    if (
      operation === "search_external"
      && !externalRecoveryPending
      && !scopePlan.some((unit) => unit.external_requirement === "explicit_source_required")
    ) {
      return errorResult(
        "external_search_closure_required",
        "Inspect and close the bounded paper ledger first. External search is unlocked only by a specific outside-evidence recovery from the independent closure certificate.",
      );
    }
    if (
      operation === "search_external"
      && scopePlan.some((unit) => unit.external_requirement === "explicit_source_required")
      && ![...evidenceLedger.keys()].some((id) => STRUCTURE_ID_RE.test(id))
    ) {
      return errorResult(
        "external_search_paper_anchor_required",
        "Fetch at least one exact paper evidence item before searching for the explicitly requested outside source.",
      );
    }
    if (!evidenceProgramRuntime.canStart(operation)) {
      return errorResult("evidence_program_step_not_ready", "The canonical Evidence transaction has not reached this operation.", { operation });
    }
    return null;
  }

  function completeProgramStep(operation) {
    if (!enforceEvidenceProgram) return true;
    return evidenceProgramRuntime?.start(operation).ok === true;
  }

  async function experienceContext(sourceId, signal) {
    const current = experienceContexts.get(sourceId);
    if (current) return current;
    const result = await requestJson(`/api/paper-agent/experience${query({ source_id: sourceId })}`, { signal });
    const artifactGeneration = result.ok && typeof result.data?.artifact_generation === "string"
      ? result.data.artifact_generation
      : "";
    if (!artifactGeneration || (typeof result.data?.source_id === "string" && result.data.source_id !== sourceId)) return null;
    const context = { source_id: sourceId, artifact_generation: artifactGeneration };
    experienceContexts.set(sourceId, context);
    return context;
  }

  async function persistSuccessfulExperience(signal) {
    if (!enforceEvidenceProgram || !evidenceProgram || !evidenceProgramRuntime || !evidenceClosure) return false;
    if (!evidenceClosure.units.length || evidenceClosure.units.some((unit) => unit.state !== "closed")) return false;
    const sourceIds = [...structurallyInspectedSources];
    if (sourceIds.length !== 1) return false;
    const sourceId = sourceIds[0];
    const context = await experienceContext(sourceId, signal);
    if (!context) return false;
    const statuses = new Map(evidenceProgramRuntime.snapshot().map((step) => [step.id, step.status]));
    const programSteps = evidenceProgram.steps.map((step) => ({
      id: step.id,
      operation: step.operation,
      request_units: step.request_units,
      depends_on: step.depends_on,
      when: step.when,
      status: statuses.get(step.id),
    }));
    if (programSteps.some((step) => !["complete", "skipped"].includes(step.status))) return false;
    const anchorUnits = new Map();
    const visualIds = new Set();
    let externalUsed = false;
    for (const unit of evidenceClosure.units) {
      for (const evidenceId of unit.document_ids) {
        const units = anchorUnits.get(evidenceId) || new Set();
        units.add(unit.request_unit);
        anchorUnits.set(evidenceId, units);
      }
      for (const evidenceId of unit.visual_ids) visualIds.add(evidenceId);
      if (unit.external_ids.length) externalUsed = true;
    }
    const result = await requestJson("/api/paper-agent/experience", {
      method: "POST",
      signal,
      body: {
        source_id: sourceId,
        artifact_generation: context.artifact_generation,
        unit_count: scopePlan.length,
        program_steps: programSteps,
        anchors: [...anchorUnits].map(([evidenceId, units]) => ({
          evidence_id: evidenceId,
          request_units: [...units].sort((left, right) => left - right),
        })),
        visual_ids: [...visualIds],
        external_used: externalUsed,
      },
    });
    return result.ok;
  }

  async function fetchHistoryJobLedger(sourceId, ids, signal, jobId, claimId) {
    const ledger = new Map();
    for (let offset = 0; offset < ids.length; offset += 32) {
      const result = await requestJson("/api/paper-agent/evidence", {
        method: "POST",
        signal,
        body: {
          source_id: sourceId,
          ids: ids.slice(offset, offset + 32),
          history_job_id: jobId,
          history_claim_id: claimId,
        },
      });
      if (!result.ok) throw new Error("history_evidence_fetch_failed");
      rememberEvidenceLedger(result.data, ledger);
    }
    if (ids.some((id) => !ledger.has(id))) throw new Error("history_evidence_incomplete");
    return Object.fromEntries(ids.map((id) => [id, ledger.get(id)]));
  }

  async function fetchHistoryReconciliationLedgers(refs, signal, jobId, claimId, cache) {
    for (const ref of refs) {
      const sourceId = typeof ref?.source_id === "string" ? ref.source_id : "";
      const ids = Array.isArray(ref?.evidence_ids)
        ? [...new Set(ref.evidence_ids.filter((id) => typeof id === "string" && STRUCTURE_ID_RE.test(id)))]
        : [];
      if (!sourceId || !ids.length) throw new Error("history_reconciliation_ref_invalid");
      const current = cache[sourceId] || {};
      const missing = ids.filter((id) => !Object.hasOwn(current, id));
      if (missing.length) {
        const fetched = await fetchHistoryJobLedger(sourceId, missing, signal, jobId, claimId);
        cache[sourceId] = {
          ...(cache[sourceId] || {}),
          ...fetched,
        };
      }
    }
    return cache;
  }

  async function fetchHistoryRelationRecoveryCandidates(sourceIds, signal, cache) {
    const result = {};
    for (const sourceId of sourceIds) {
      if (!cache.has(sourceId)) {
        try {
          const traversal = await expandedStructureScoutCandidates(sourceId, signal);
          cache.set(sourceId, [...traversal.candidates.values()]);
        } catch (_error) {
          cache.set(sourceId, []);
        }
      }
      result[sourceId] = cache.get(sourceId);
    }
    return result;
  }

function historyJobBlocks(claim, ledger) {
    const cards = Array.isArray(claim?.cards) ? claim.cards : [];
    if (cards.length) {
      return cards.map((card, index) => ({
        text: card.summary,
        request_unit: index,
        obligation_ids: [`history-card-${index + 1}`],
        document_ids: card.evidence_ids,
      }));
  }
  const ids = Array.isArray(claim?.evidence_ids) ? claim.evidence_ids : [];
  if (claim?.kind === "source_coverage") {
    return ids.map((id, index) => ({
      text: JSON.stringify(ledger[id]).slice(0, 8_000),
      request_unit: index,
      obligation_ids: [`history-coverage-${index + 1}`],
      document_ids: [id],
    }));
  }
    const width = Math.max(1, Math.ceil(ids.length / 12));
    const blocks = [];
    for (let offset = 0; offset < ids.length; offset += width) {
      const documentIds = ids.slice(offset, offset + width);
      const text = JSON.stringify(documentIds.map((id) => ledger[id])).slice(0, 8_000);
      blocks.push({
        text,
        request_unit: blocks.length,
        obligation_ids: [`history-evidence-${blocks.length + 1}`],
        document_ids: documentIds,
      });
    }
  return blocks;
}

function historySourceFingerprintMap(data) {
  const result = new Map();
  const library = Array.isArray(data?.library) ? data.library : [];
  for (const entry of library) {
    const fingerprint = typeof entry?.source_fingerprint === "string" ? entry.source_fingerprint : "";
    if (!SOURCE_FINGERPRINT_RE.test(fingerprint)) continue;
    const sourceIds = [entry?.source_id, ...(Array.isArray(entry?.source_ids) ? entry.source_ids : [])];
    for (const sourceId of sourceIds) {
      if (typeof sourceId !== "string" || !/^[A-Za-z0-9._:-]{1,160}$/.test(sourceId)) continue;
      const existing = result.get(sourceId);
      if (existing && existing !== fingerprint) throw new Error("history_source_identity_conflict");
      result.set(sourceId, fingerprint);
    }
  }
  return result;
}

function normalizedResearchContextClaim(value) {
  const turns = Array.isArray(value?.turns) ? value.turns : [];
  const cards = Array.isArray(value?.cards) ? value.cards : [];
  const turnIds = turns.map((turn) => turn?.request_id);
  const turnOrders = turns.map((turn) => turn?.turn_order);
  if (
    !isRecord(value)
    || typeof value.claim_id !== "string"
    || !/^[0-9a-f]{32}$/.test(value.claim_id)
    || typeof value.research_scope_id !== "string"
    || !/^[0-9a-f]{32}$/.test(value.research_scope_id)
    || turns.length < 1
    || turns.length > 4
    || cards.length > 64
    || new Set(turnIds).size !== turns.length
    || new Set(turnOrders).size !== turns.length
    || turns.some((turn) => (
      !isRecord(turn)
      || !RESEARCH_CONTEXT_REQUEST_ID_RE.test(turn.request_id || "")
      || !Number.isSafeInteger(turn.turn_order)
      || turn.turn_order < 1
      || !["quick", "evidence", "history"].includes(turn.chat_mode)
      || typeof turn.request_text !== "string"
      || !turn.request_text.trim()
      || turn.request_text.length > 2_000
      || PRIVATE_LEDGER_RE.test(turn.request_text)
    ))
    || cards.some((card) => (
      !isRecord(card)
      || !RESEARCH_CONTEXT_CARD_ID_RE.test(card.card_id || "")
      || !RESEARCH_CONTEXT_TYPES.includes(card.type)
      || !["user_explicit", "agent_reviewed"].includes(card.authority)
      || typeof card.content !== "string"
      || !card.content.trim()
      || card.content.length > 480
      || card.status !== "active"
      || !Number.isSafeInteger(card.version)
      || card.version < 1
      || PRIVATE_LEDGER_RE.test(card.content)
    ))
    || containsUnsafeJson(value)
  ) return null;
  return {
    claim_id: value.claim_id,
    research_scope_id: value.research_scope_id,
    turns: turns.map((turn) => ({
      request_id: turn.request_id,
      turn_order: turn.turn_order,
      chat_mode: turn.chat_mode,
      request_text: turn.request_text.trim(),
    })),
    cards: cards.map((card) => ({
      card_id: card.card_id,
      type: card.type,
      authority: card.authority,
      content: card.content.trim(),
      version: card.version,
    })),
  };
}

function researchContextActionParameters(requestIds, cardIds) {
  return {
    type: "object",
    properties: {
      actions: {
        type: "array",
        maxItems: MAX_RESEARCH_CONTEXT_ACTIONS,
        items: {
          type: "object",
          properties: {
            action: { type: "string", enum: RESEARCH_CONTEXT_ACTIONS },
            target_card_id: { type: "string", enum: ["", ...cardIds] },
            type: { type: "string", enum: RESEARCH_CONTEXT_TYPES },
            content: { type: "string", minLength: 1, maxLength: 480 },
            basis_request_ids: {
              type: "array",
              minItems: 1,
              maxItems: requestIds.length,
              uniqueItems: true,
              items: { type: "string", enum: requestIds },
            },
          },
          required: ["action", "target_card_id", "type", "content", "basis_request_ids"],
          additionalProperties: false,
        },
      },
    },
    required: ["actions"],
    additionalProperties: false,
  };
}

function researchContextActionIssue(submission, claim) {
  const actions = Array.isArray(submission?.actions) ? submission.actions : [];
  const requestIds = new Set(claim.turns.map((turn) => turn.request_id));
  const cards = new Map(claim.cards.map((card) => [card.card_id, card]));
  const touchedTargets = new Set();
  const newCards = new Set();
  if (
    !isRecord(submission)
    || Object.keys(submission).length !== 1
    || !Object.hasOwn(submission, "actions")
    || !Array.isArray(submission.actions)
    || actions.length > MAX_RESEARCH_CONTEXT_ACTIONS
    || containsUnsafeJson(submission)
    || JSON.stringify(submission).length > 12_000
  ) return "research_context_actions_invalid";
  for (const action of actions) {
    const basis = Array.isArray(action?.basis_request_ids) ? action.basis_request_ids : [];
    const target = typeof action?.target_card_id === "string" ? action.target_card_id : "";
    const content = typeof action?.content === "string" ? action.content : "";
    if (
      !isRecord(action)
      || Object.keys(action).length !== 5
      || !RESEARCH_CONTEXT_ACTIONS.includes(action.action)
      || !RESEARCH_CONTEXT_TYPES.includes(action.type)
      || !content.trim()
      || content !== content.trim()
      || content.length > 480
      || PRIVATE_LEDGER_RE.test(content)
      || basis.length < 1
      || basis.length > claim.turns.length
      || new Set(basis).size !== basis.length
      || basis.some((requestId) => !requestIds.has(requestId))
      || (target !== "" && !cards.has(target))
      || (action.action !== "upsert" && !target)
      || (target && touchedTargets.has(target))
    ) return "research_context_action_invalid";
    if (target) touchedTargets.add(target);
    if (action.action !== "upsert") {
      const card = cards.get(target);
      if (action.type !== card.type || content !== card.content) return "research_context_action_invalid";
    } else if (!target) {
      const key = `${action.type}\u0000${content}`;
      if (newCards.has(key)) return "research_context_action_invalid";
      newCards.add(key);
    }
  }
  return null;
}

function researchContextReviewParameters(candidateIds) {
  return {
    type: "object",
    properties: {
      decisions: {
        type: "array",
        minItems: candidateIds.length,
        maxItems: candidateIds.length,
        items: {
          type: "object",
          properties: {
            candidate_id: { type: "string", enum: candidateIds },
            accepted: { type: "boolean" },
            issue: {
              type: "string",
              enum: [
                "accepted",
                "not_stable",
                "document_fact",
                "one_off_request",
                "unsupported_inference",
                "private_content",
                "conflict",
              ],
            },
          },
          required: ["candidate_id", "accepted", "issue"],
          additionalProperties: false,
        },
      },
    },
    required: ["decisions"],
    additionalProperties: false,
  };
}

function researchContextReviewIssue(submission, candidateIds) {
  const decisions = Array.isArray(submission?.decisions) ? submission.decisions : [];
  return (
    !isRecord(submission)
    || Object.keys(submission).length !== 1
    || decisions.length !== candidateIds.length
    || decisions.some((decision, index) => (
      !isRecord(decision)
      || Object.keys(decision).length !== 3
      || decision.candidate_id !== candidateIds[index]
      || typeof decision.accepted !== "boolean"
      || ![
        "accepted",
        "not_stable",
        "document_fact",
        "one_off_request",
        "unsupported_inference",
        "private_content",
        "conflict",
      ].includes(decision.issue)
      || decision.accepted !== (decision.issue === "accepted")
    ))
    || containsUnsafeJson(submission)
  ) ? "research_context_review_invalid" : null;
}

function precompiledHistoryPatch(claim, evidenceIds) {
  const patch = claim?.precompiled_knowledge_patch;
  if (patch === undefined) return null;
  const nodes = Array.isArray(patch?.nodes) ? patch.nodes : [];
  const edges = Array.isArray(patch?.edges) ? patch.edges : [];
  const allowedIds = new Set(evidenceIds);
  const keys = nodes.map((node) => node?.key);
  const keySet = new Set(keys);
  const validItemIds = (item) => (
    Array.isArray(item?.evidence_ids)
    && item.evidence_ids.length > 0
    && item.evidence_ids.length <= 24
    && new Set(item.evidence_ids).size === item.evidence_ids.length
    && item.evidence_ids.every((id) => STRUCTURE_ID_RE.test(id) && allowedIds.has(id))
  );
  if (
    claim?.kind !== "source_baseline"
    || claim?.baseline_complete !== true
    || !patch
    || typeof patch !== "object"
    || Array.isArray(patch)
    || Object.keys(patch).some((key) => !["version", "source_id", "artifact_generation", "nodes", "edges"].includes(key))
    || patch.version !== 1
    || patch.source_id !== claim.source_id
    || patch.artifact_generation !== claim.artifact_generation
    || nodes.length < 1
    || nodes.length > 24
    || edges.length > 48
    || keys.some((key) => typeof key !== "string" || !/^[A-Za-z0-9._:-]{1,64}$/.test(key))
    || keySet.size !== keys.length
    || nodes.some((node) => !validItemIds(node))
    || edges.some((edge) => (
      !keySet.has(edge?.source)
      || !keySet.has(edge?.target)
      || edge.source === edge.target
      || !validItemIds(edge)
    ))
    || containsUnsafeJson(patch)
    || JSON.stringify(patch).length > 128 * 1024
  ) throw new Error("history_precompiled_patch_invalid");
  return patch;
}

  async function processOwnedResearchContext(ctx) {
    if (Date.now() < backgroundProviderRetryAt) return false;
    const claimed = await requestJson("/api/research-context/claim", {
      method: "POST",
      body: { worker: `pi-context-${process.pid}` },
    });
    const rawClaim = claimed.ok && isRecord(claimed.data?.claim) ? claimed.data.claim : null;
    if (!rawClaim) return false;
    const claim = normalizedResearchContextClaim(rawClaim);
    const rawClaimId = typeof rawClaim.claim_id === "string" ? rawClaim.claim_id : "";
    if (!claim) {
      if (/^[0-9a-f]{32}$/.test(rawClaimId)) {
        await requestJson("/api/research-context/result", {
          method: "POST",
          body: {
            claim_id: rawClaimId,
            status: "failed",
            error_code: "research_context_claim_invalid",
          },
        });
      }
      return true;
    }
    const controller = new AbortController();
    let yielding = false;
    let heartbeatActive = false;
    const timeout = setTimeout(
      () => controller.abort(new Error("research_context_timeout")),
      MAX_RESEARCH_CONTEXT_COMPILE_MS,
    );
    const heartbeat = setInterval(async () => {
      if (heartbeatActive || controller.signal.aborted) return;
      heartbeatActive = true;
      try {
        const result = await requestJson("/api/research-context/heartbeat", {
          method: "POST",
          body: { claim_id: claim.claim_id },
        });
        if (!result.ok || result.data?.continue !== true) {
          yielding = true;
          controller.abort(new Error("foreground_request_pending"));
        }
      } catch (_error) {
        yielding = true;
        controller.abort(new Error("research_context_heartbeat_failed"));
      } finally {
        heartbeatActive = false;
      }
    }, HISTORY_HEARTBEAT_MS);
    try {
      const requestIds = claim.turns.map((turn) => turn.request_id);
      const cardIds = claim.cards.map((card) => card.card_id);
      const extracted = await runStructuredChild({
        ctx,
        signal: controller.signal,
        role: "research_context_extractor",
        generation: 1,
        thinkingLevel: "medium",
        systemPrompt: "You are a long-term research-state curator in a fresh in-memory Pi session. You cannot browse, inspect documents, answer the user, or delegate. Extract only durable user-originated research state from the trusted requests. Existing cards are non-factual conversational state, not evidence.",
        prompt: [
          `Trusted successful user requests in chronological order; these contain no assistant answer or document body:\n${JSON.stringify(claim.turns)}`,
          `Current active research-state cards:\n${JSON.stringify(claim.cards)}`,
          "Keep only stable goals, explicit constraints, settled decisions, explicitly ongoing open questions, and user-framed hypotheses that are useful beyond one answer. Do not store a paper claim, quoted document fact, citation, answer text, one-off command, transient UI instruction, path, credential, URL query, or an inference merely because it sounds useful.",
          "The newest explicit user request overrides older state. Use upsert with an existing target only to replace that exact state; use resolve or dismiss only when a trusted request explicitly settles it. Every action must cite the exact basis_request_ids that justify it. Return no prose and call docpin_submit_research_context once; an empty action list is correct when nothing durable changed.",
        ].join("\n\n"),
        submitName: "docpin_submit_research_context",
        parameters: researchContextActionParameters(requestIds, cardIds),
        validateSubmission: (submission) => researchContextActionIssue(submission, claim) || true,
      });
      const candidates = extracted.submission.actions.map((action, index) => ({
        candidate_id: `rca-${index + 1}`,
        action,
      }));
      let acceptedActions = [];
      if (candidates.length) {
        const candidateIds = candidates.map((candidate) => candidate.candidate_id);
        const reviewed = await runStructuredChild({
          ctx,
          signal: controller.signal,
          role: "research_context_reviewer",
          generation: 2,
          thinkingLevel: "medium",
          systemPrompt: "You are an independent long-term research-state reviewer in a fresh in-memory Pi session. You cannot browse, inspect documents, answer the user, edit candidates, or delegate. Reject any candidate that is not directly and durably grounded in the trusted user's own requests.",
          prompt: [
            `Trusted successful user requests in chronological order:\n${JSON.stringify(claim.turns)}`,
            `Current active research-state cards:\n${JSON.stringify(claim.cards)}`,
            `Opaque candidate actions to audit without rewriting:\n${JSON.stringify(candidates)}`,
            "Accept only durable goals, explicit constraints, settled decisions, explicitly ongoing open questions, or user-framed hypotheses. Reject document facts, answer-derived claims, one-off requests, unsupported inferences, private content, and changes that conflict with a newer request. Return every candidate exactly once in order with docpin_submit_research_context_review and no prose.",
          ].join("\n\n"),
          submitName: "docpin_submit_research_context_review",
          parameters: researchContextReviewParameters(candidateIds),
          validateSubmission: (submission) => researchContextReviewIssue(submission, candidateIds) || true,
        });
        acceptedActions = candidates
          .filter((_candidate, index) => reviewed.submission.decisions[index].accepted === true)
          .map((candidate) => candidate.action);
      }
      const result = await requestJson("/api/research-context/result", {
        method: "POST",
        body: {
          claim_id: claim.claim_id,
          status: "complete",
          actions: acceptedActions,
        },
      });
      if (!result.ok) throw new Error("research_context_commit_failed");
      return true;
    } catch (error) {
      const providerUnavailable = error instanceof Error && CHILD_PROVIDER_FAILURE_CODES.includes(error.message);
      if (providerUnavailable) backgroundProviderRetryAt = Date.now() + BACKGROUND_PROVIDER_COOLDOWN_MS;
      const deferred = yielding || providerUnavailable;
      const code = yielding
        ? "foreground_request_pending"
        : error instanceof Error && /^[a-z][a-z0-9_]{0,79}$/.test(error.message)
          ? error.message
          : "research_context_compile_failed";
      await requestJson("/api/research-context/result", {
        method: "POST",
        body: {
          claim_id: claim.claim_id,
          status: deferred ? "deferred" : "failed",
          ...(deferred ? {} : { error_code: code }),
        },
      });
      return true;
    } finally {
      clearTimeout(timeout);
      clearInterval(heartbeat);
    }
  }

  async function processOwnedHistoryEnrichment(ctx) {
    if (Date.now() < backgroundProviderRetryAt) return false;
    const claimed = await requestJson("/api/history/enrichment-claim", {
      method: "POST",
      body: { worker: `pi-history-${process.pid}`, provider_protocol: 1 },
    });
    const claim = claimed.ok && claimed.data?.claim && typeof claimed.data.claim === "object"
      ? claimed.data.claim
      : null;
    if (!claim) return false;
    const jobId = typeof claim.job_id === "string" ? claim.job_id : "";
    const claimId = typeof claim.claim_id === "string" ? claim.claim_id : "";
    const sourceId = typeof claim.source_id === "string" ? claim.source_id : "";
    const sourceFingerprint = typeof claim.source_fingerprint === "string" ? claim.source_fingerprint : "";
    const artifactGeneration = typeof claim.artifact_generation === "string" ? claim.artifact_generation : "";
    const kind = typeof claim.kind === "string" ? claim.kind : "";
    const coverageMode = kind === "source_coverage";
    const coveragePlanDigest = coverageMode && typeof claim.coverage_plan_digest === "string"
      ? claim.coverage_plan_digest
      : "";
    const coverageTotalUnits = coverageMode ? claim.coverage_total_units : 0;
    const evidenceIds = Array.isArray(claim.evidence_ids)
      ? [...new Set(claim.evidence_ids.filter((id) => typeof id === "string" && STRUCTURE_ID_RE.test(id)))]
      : [];
    const relationRequestId = kind === "relation_reconcile" && typeof claim.request_id === "string"
      ? claim.request_id
      : "";
    const relationRequest = kind === "relation_reconcile" && typeof claim.discovery_context === "string"
      ? claim.discovery_context.trim()
      : "";
    const relationNodeIds = kind === "relation_reconcile" && Array.isArray(claim.node_ids)
      ? [...new Set(claim.node_ids.filter((id) => typeof id === "string" && HISTORY_NODE_ID_RE.test(id)))]
      : [];
    const proposalMode = relationRequestId !== "";
    const relationPeerSourceId = kind === "relation_reconcile" && typeof claim.peer_source_id === "string"
      ? claim.peer_source_id
      : "";
    const relationScoutCursor = kind === "relation_reconcile" && typeof claim.scout_cursor === "string"
      ? claim.scout_cursor
      : "";
    const relationPhase = kind === "relation_reconcile" && typeof claim.reconciliation_phase === "string"
      ? claim.reconciliation_phase
      : "";
    const relationFrontierScan = kind === "relation_reconcile" && claim.reconciliation_frontier_scan === true;
    const relationComplete = kind === "relation_reconcile" && claim.reconciliation_complete === true;
    const relationTransport = kind === "relation_reconcile" && typeof claim.relation_transport === "string"
      ? claim.relation_transport
      : "legacy_full";
    const exactRelationFieldCount = ["relation_input_epoch", "relation_universe_digest", "relation_peer_count"]
      .filter((key) => Object.hasOwn(claim, key)).length;
    const exactRelation = exactRelationFieldCount === 3;
    const relationInputEpoch = exactRelation ? claim.relation_input_epoch : 0;
    const relationUniverseDigest = exactRelation ? claim.relation_universe_digest : "";
    const relationPeerCount = exactRelation ? claim.relation_peer_count : 0;
    const relationPeerSourceIds = exactRelation && Array.isArray(claim.relation_peer_source_ids)
      ? claim.relation_peer_source_ids.filter((id) => typeof id === "string")
      : [];
    if (
      !jobId
      || !claimId
      || !sourceId
      || !SOURCE_FINGERPRINT_RE.test(sourceFingerprint)
      || !artifactGeneration
      || !["source_baseline", "evidence_interaction", "source_coverage", "relation_reconcile"].includes(kind)
      || (kind === "relation_reconcile" ? evidenceIds.length !== 0 : evidenceIds.length === 0)
      || (coverageMode && (
        !SOURCE_FINGERPRINT_RE.test(coveragePlanDigest)
        || !Number.isSafeInteger(coverageTotalUnits)
        || coverageTotalUnits < 1
        || coverageTotalUnits > 4_096
        || !Number.isSafeInteger(claim.shard)
        || claim.shard < 0
        || claim.shard >= coverageTotalUnits
        || evidenceIds.length > 24
        || !isRecord(claim.staged_graph)
        || !Array.isArray(claim.staged_graph.nodes)
        || !Array.isArray(claim.staged_graph.edges)
      ))
      || (!coverageMode && (
        claim.coverage_plan_digest !== undefined
        || claim.coverage_total_units !== undefined
        || claim.staged_graph !== undefined
      ))
      || (proposalMode && (
        !HISTORY_RELATION_PROPOSAL_ID_RE.test(relationRequestId)
        || !relationRequest
        || relationRequest.length > 2_000
        || PRIVATE_LEDGER_RE.test(relationRequest)
        || relationNodeIds.length < 2
        || relationNodeIds.length > 8
        || relationNodeIds.length !== claim.node_ids.length
      ))
      || (kind === "relation_reconcile" && !proposalMode && (relationRequest || relationNodeIds.length))
      || (proposalMode && (relationPeerSourceId || relationScoutCursor || relationPhase || relationFrontierScan || relationComplete))
      || (relationPeerSourceId && (!HISTORY_SOURCE_ID_RE.test(relationPeerSourceId) || relationPeerSourceId === sourceId))
      || (relationScoutCursor && (!relationPeerSourceId || !HISTORY_SCOUT_CURSOR_RE.test(relationScoutCursor)))
      || (relationPeerSourceId && !["frontier", "residual"].includes(relationPhase))
      || (!relationPeerSourceId && relationPhase)
      || (relationFrontierScan && (proposalMode || relationPeerSourceId || relationScoutCursor || relationPhase || relationComplete))
      || (relationComplete && (proposalMode || relationPeerSourceId || relationScoutCursor || relationPhase || relationFrontierScan))
      || (kind === "relation_reconcile" && !proposalMode && (
        Number(relationFrontierScan) + Number(Boolean(relationPeerSourceId)) + Number(relationComplete) !== 1
      ))
      || (exactRelationFieldCount !== 0 && exactRelationFieldCount !== 3)
      || (exactRelation && (
        proposalMode
        || !Number.isSafeInteger(relationInputEpoch) || relationInputEpoch < 0
        || !SOURCE_FINGERPRINT_RE.test(relationUniverseDigest)
        || !Number.isSafeInteger(relationPeerCount) || relationPeerCount < 0
        || relationPeerSourceIds.length !== relationPeerCount
        || relationPeerSourceIds.length !== claim.relation_peer_source_ids.length
        || new Set(relationPeerSourceIds).size !== relationPeerSourceIds.length
        || relationPeerSourceIds.some((id) => !HISTORY_SOURCE_ID_RE.test(id) || id === sourceId)
      ))
      || (!exactRelation && claim.relation_peer_source_ids !== undefined)
      || (kind === "relation_reconcile" && !["legacy_full", "sqlite_exact"].includes(relationTransport))
    ) {
      throw new Error("history_job_claim_invalid");
    }
    const precompiledPatch = precompiledHistoryPatch(claim, evidenceIds);
    const controller = new AbortController();
    const startedAt = Date.now();
    let yielding = false;
    let heartbeatActive = false;
    let relationCheckpointRun = null;
    let waitingForDispatchOrCommit = false;
    const timeout = setTimeout(() => {
      if (waitingForDispatchOrCommit) yielding = true;
      controller.abort(new Error("history_enrichment_timeout"));
    }, MAX_KNOWLEDGE_COMPILE_MS);
    const heartbeat = setInterval(async () => {
      if (heartbeatActive || controller.signal.aborted) return;
      heartbeatActive = true;
      try {
        const result = await requestJson("/api/history/enrichment-heartbeat", {
          method: "POST",
          body: { job_id: jobId, claim_id: claimId },
        });
        if (!result.ok || result.data?.continue !== true) {
          yielding = true;
          controller.abort(new Error("foreground_request_pending"));
        }
      } catch (_error) {
        yielding = true;
        controller.abort(new Error("history_heartbeat_failed"));
      } finally {
        heartbeatActive = false;
      }
    }, HISTORY_HEARTBEAT_MS);
    try {
      let compiled;
      let resultBody;
      if (precompiledPatch) {
        resultBody = {
          knowledge_patch: precompiledPatch,
          receipt: {
            duration_ms: Math.max(0, Date.now() - startedAt),
            node_count: precompiledPatch.nodes.length,
            edge_count: precompiledPatch.edges.length,
            compile_mode: "semantic_spine",
          },
        };
      } else {
        const enrichmentOrchestrator = options.orchestrator || createAgentOrchestrator({
          serialEnrichmentDispatch: true,
          structuredChildRunner: exactRelation ? relationCheckpointRunner.runner : createHistoryEnrichmentProviderRunner({
            directRunner: runStructuredChild,
            onWaiting: value => { waitingForDispatchOrCommit = value; },
            requestSlot: async (provider, callId, signal, stream) => {
              const response = await requestJson("/api/history/enrichment-heartbeat", {
                method: "POST", body: {job_id: jobId, claim_id: claimId, provider, call_id: callId,
                  ...(stream === undefined ? {} : {stream})}, signal,
              });
              if (!response.ok) throw new Error("history_provider_heartbeat_failed");
              return response.data;
            },
          }),
        });
        if (exactRelation) {
          const authorityDigest = createHash("sha256").update(JSON.stringify([
            "docpin-history-relation-authority", 1, jobId, sourceId, sourceFingerprint,
            artifactGeneration, relationInputEpoch, relationUniverseDigest, relationPeerCount,
          ])).digest("hex");
          const peerIdentity = createHash("sha256").update(JSON.stringify([
            "docpin-history-relation-peer", 1, sourceId, artifactGeneration, relationPeerSourceId,
          ])).digest("hex");
          relationCheckpointRun = relationCheckpointRunner.begin({
            jobId,
            claimId,
            phase: relationFrontierScan ? "frontier" : relationPhase || "residual",
            peerIdentity,
            cursorIdentity: relationScoutCursor,
            relationInputEpoch,
            relationUniverseDigest,
            authorityDigest,
            onWaiting: value => { waitingForDispatchOrCommit = value; },
          });
        }
        const historyResult = kind === "relation_reconcile"
          ? await loadRelationHistoryGraph(controller.signal, relationTransport)
          : coverageMode
            ? { ok: true, data: { graph: claim.staged_graph } }
            : await loadHistoryGraph(controller.signal);
        if (!historyResult.ok) {
          const errorCode = historyResult.data?.error;
          throw new Error(
            typeof errorCode === "string" && /^[a-z][a-z0-9_]{0,79}$/.test(errorCode)
              ? errorCode
              : "history_graph_unavailable",
          );
        }
        const graph = historyResult.data?.graph;
        if (kind === "relation_reconcile") {
        if (!Number.isInteger(claim.graph_revision) || graph?.revision !== claim.graph_revision) {
          throw new Error("history_reconciliation_graph_stale");
        }
        const cache = {};
        const relationRecoveryCandidates = new Map();
        let sourceFingerprints = historySourceFingerprintMap(historyResult.data);
        if (exactRelation) {
          sourceFingerprints = new Map([sourceId, ...relationPeerSourceIds].map((id) => {
            const fingerprint = sourceFingerprints.get(id);
            if (!SOURCE_FINGERPRINT_RE.test(fingerprint || "")) {
              throw new Error("history_reconciliation_source_identity_invalid");
            }
            return [id, fingerprint];
          }));
        }
        if (sourceFingerprints.get(sourceId) !== sourceFingerprint) {
          throw new Error("history_reconciliation_source_identity_invalid");
        }
        compiled = relationComplete ? {
          candidate_count: 0,
          next_scout_cursor: null,
          patch: {
            version: 1,
            graph_revision: graph.revision,
            trigger_source_id: sourceId,
            trigger_generation: artifactGeneration,
            merges: [],
            edges: [],
          },
        } : await enrichmentOrchestrator.reconcileKnowledgeRelations(ctx, controller.signal, {
          sourceId,
          sourceFingerprint,
          sourceFingerprints,
          artifactGeneration,
          graph,
          focusNodeIds: proposalMode ? relationNodeIds : null,
          trustedRequest: proposalMode ? relationRequest : "",
          proposalMode,
          frontierMode: relationFrontierScan,
          exhaustiveFrontier: exactRelation && relationFrontierScan,
          peerSourceId: relationPeerSourceId,
          scoutCursor: relationScoutCursor,
          fetchEvidence: (refs, fetchSignal) => fetchHistoryReconciliationLedgers(
            refs,
            fetchSignal,
            jobId,
            claimId,
            cache,
          ),
          fetchRecoveryCandidates: (sourceIds, fetchSignal) => (
            fetchHistoryRelationRecoveryCandidates(sourceIds, fetchSignal, relationRecoveryCandidates)
          ),
        });
        resultBody = {
          reconciliation_patch: compiled.patch,
          ...(proposalMode ? { relation_outcome: compiled.outcome } : {}),
          ...(relationFrontierScan ? {
            reconciliation_frontier: {
              peer_source_ids: compiled.frontier_peer_source_ids,
              ...(exactRelation ? {
                exhaustive: true,
                scanned_peer_count: relationPeerCount,
              } : {}),
            },
          } : !proposalMode && (relationPeerSourceId || relationComplete) ? {
            reconciliation_progress: {
              peer_source_id: relationPeerSourceId,
              next_scout_cursor: compiled.next_scout_cursor,
            },
          } : {}),
          receipt: {
            duration_ms: Math.max(0, Date.now() - startedAt),
            candidate_count: compiled.candidate_count,
            merge_count: compiled.patch.merges.length,
            edge_count: compiled.patch.edges.length,
          },
        };
        } else {
          const ledger = await fetchHistoryJobLedger(sourceId, evidenceIds, controller.signal, jobId, claimId);
          compiled = await enrichmentOrchestrator.compileKnowledgePatch(ctx, controller.signal, {
            sourceId,
            artifactGeneration,
            blocks: historyJobBlocks(claim, ledger),
            evidenceLedger: ledger,
            graph,
            coverageMode,
          });
          const coverageCounts = coverageMode
            ? Object.fromEntries(["represented", "redundant", "irrelevant", "unresolved"].map((state) => [
                `${state}_count`,
                compiled.coverage.dispositions.filter((item) => item.state === state).length,
              ]))
            : {};
          resultBody = {
            knowledge_patch: compiled.patch,
            ...(coverageMode ? {
              coverage: {
                dispositions: compiled.coverage.dispositions.map((item, index) => ({
                  evidence_id: evidenceIds[index],
                  state: item.state,
                  review_issue: item.review_issue,
                })),
              },
            } : {}),
            receipt: {
              duration_ms: Math.max(0, Date.now() - startedAt),
              node_count: compiled.patch?.nodes?.length || 0,
              edge_count: compiled.patch?.edges?.length || 0,
              compile_mode: coverageMode ? "coverage" : "legacy",
              ...coverageCounts,
            },
          };
        }
      }
      const relationCheckpoints = relationCheckpointRun
        ? relationCheckpointRunner.snapshot(relationCheckpointRun)
        : null;
      const completion = {
        job_id: jobId, claim_id: claimId, status: "complete", ...resultBody,
        ...(relationCheckpoints ? { relation_checkpoints: relationCheckpoints } : {}),
      };
      let result;
      while (true) {
        controller.signal.throwIfAborted();
        result = await requestJson("/api/history/enrichment-result", {
          method: "POST", body: completion, signal: controller.signal,
        });
        if (!result.ok || result.data?.status !== "wait_for_foreground") break;
        waitingForDispatchOrCommit = true;
        await delay(1000, undefined, {signal: controller.signal});
      }
      if (!result.ok) {
        const errorCode = result.data?.error;
        throw new Error(
          typeof errorCode === "string" && /^[a-z][a-z0-9_]{0,79}$/.test(errorCode)
            ? errorCode
            : "history_enrichment_commit_failed",
        );
      }
      return true;
    } catch (error) {
      if (error instanceof HistoryRelationDispatchYield) yielding = true;
      const providerUnavailable = error instanceof Error && CHILD_PROVIDER_FAILURE_CODES.includes(error.message);
      if (providerUnavailable) backgroundProviderRetryAt = Date.now() + BACKGROUND_PROVIDER_COOLDOWN_MS;
      const deferred = yielding || providerUnavailable;
      const code = yielding
        ? "foreground_request_pending"
        : error instanceof Error && /^[a-z][a-z0-9_]{0,79}$/.test(error.message)
          ? error.message
          : "history_enrichment_failed";
      await requestJson("/api/history/enrichment-result", {
        method: "POST",
        body: {
          job_id: jobId,
          claim_id: claimId,
          status: deferred ? "deferred" : "failed",
          ...(deferred ? {} : { error_code: code }),
        },
      });
      return false;
    } finally {
      relationCheckpointRunner.end(relationCheckpointRun);
      clearTimeout(timeout);
      clearInterval(heartbeat);
    }
  }

  pi.on("session_start", () => {
    compositionContinuation?.dispose();
    compositionContinuation = null;
    evidenceProgramPlanningAbort?.abort();
    evidenceProgramPlanningAbort = null;
    evidenceProgramPlanning = null;
    evidenceProgramCertificationAbort?.abort();
    evidenceProgramCertificationAbort = null;
    evidenceProgramCertification = null;
    if (compositionHandoffArmed && evidenceClosure && evidenceClosureReview?.accepted === true) {
      orchestrator.releaseClosureController?.();
      clearActiveEvidenceResolver();
      visualPageRecords.clear();
      visualPageImages.clear();
      visualPageInflight.clear();
      visualAnchorInflight.clear();
      visualPendingEvidence.clear();
      compositionHandoffArmed = false;
      compositionHandoffNonce = "";
      compositionSessionReady = true;
      compositionPacketIssued = false;
      compositionPacket = null;
      drafts.clear();
      reviews.clear();
      draftSubmissions = 0;
      reviewAttempts = 0;
      acceptedReviewId = "";
      latestRevisionContract = null;
      reviewedDraftIds.clear();
      return;
    }
    orchestrator.releaseClosureController?.();
    clearActiveEvidenceResolver();
    visualPageRecords.clear();
    visualPageImages.clear();
    visualPageInflight.clear();
    visualAnchorInflight.clear();
    observedEvidenceIdsBySource.clear();
    inventoryInspectedSources.clear();
    structurallyInspectedSources.clear();
    spineStatusBySource.clear();
    spineInspectedSources.clear();
    structureScoutDelegatedSources.clear();
    structureScoutEvidenceIdsBySource.clear();
    structureScoutEvidenceFetchedSources.clear();
    structureScoutRelationIdsBySource.clear();
    structureScoutRelationPassesBySource.clear();
    structureScoutSupplementFetchedSources.clear();
    researchStrategyBySource.clear();
    inventoryCoverageBySource.clear();
    inventoryCursorsBySource.clear();
    evidenceLedger.clear();
    scoutCandidateLedger.clear();
    visualPendingEvidence.clear();
    visualCertificates.clear();
    visualCertificateGenerations.clear();
    drafts.clear();
    reviews.clear();
    experienceContexts.clear();
    artifactGenerationsBySource.clear();
    invalidArtifactSources.clear();
    externalFailures.length = 0;
    trustedRequestContext = [];
    referenceExplanations = [];
    trustedRequestDocuments = [];
    trustedPublicSourceMetadata = null;
    trustedCompletionContext = null;
    requestUnits = [];
    scopePlan = [];
    evidenceProgram = null;
    evidenceProgramRuntime = null;
    evidenceProgramPlanner = null;
    plannedResearchStrategy = "";
    evidenceProgramCertified = false;
    programExecutionComplete = false;
    activeEvidenceResolverIdentity = "";
    activeEvidenceResolverResult = null;
    activeEvidenceResolverLedger = null;
    evidenceClosure = null;
    evidenceClosureReview = null;
    closureReviewAttempts = 0;
    closureCorrectionUsed = false;
    closureReviewerFailures = 0;
    closureReviewTerminal = false;
    closureReviewInFlight = null;
    pendingClosureRecovery = null;
    trustedContextConfigured = false;
    externalRecoveryPending = false;
    visualRecoveryPending = false;
    visualRecoveryRequests.clear();
    visualCertificateReservations.clear();
    visualRecoverySelectionFailures = 0;
    visualRecoverySelectionsPending = 0;
    resolverVisualRecoveryUsed = false;
    visualPolicyRecheckUsed = false;
    visualRecoveryFailure = "";
    documentRecoveryAttempts = 0;
    draftSubmissions = 0;
    reviewAttempts = 0;
    publicProgressSubmissions = 0;
    pendingPublicProgressTools = [];
    acceptedReviewId = "";
    latestRevisionContract = null;
    compositionHandoffArmed = false;
    compositionHandoffNonce = "";
    compositionSessionReady = false;
    compositionSourceCurrent = null;
    compositionPacketIssued = false;
    compositionPacket = null;
    hydratedExternalSnapshot = null;
    hydratedExternalAuthority = [];
    hydratedAcceptedExternalIds = new Set();
    reviewedDraftIds.clear();
    externalSources.reset();
  });
  if (typeof pi.registerCommand === "function") {
    pi.registerCommand("docpin-enrichment", {
      description: "Claim and compile one server-owned restart-safe History enrichment job.",
      handler: async (_args, ctx) => {
        if (!await processOwnedResearchContext(ctx)) {
          await processOwnedHistoryEnrichment(ctx);
        }
      },
    });
    pi.registerCommand("docpin-context", {
      description: "Initialize one signed request-scoped DocPin context.",
      handler: async (args, ctx) => {
        if (trustedContextConfigured) throw new Error("docpin_context_already_configured");
        const context = trustedContextFromEnvelope(args);
        trustedRequestContext = context.texts;
        referenceExplanations = context.referenceExplanations;
        trustedRequestDocuments = context.documents;
        trustedPublicSourceMetadata = context.publicSourceMetadata;
        trustedCompletionContext = context.completionContext;
        compositionHandoffNonce = context.handoffNonce;
        requestUnits = [];
        scopePlan = [];
        evidenceProgram = null;
        evidenceProgramRuntime = null;
        evidenceProgramPlanner = null;
        evidenceProgramCertificationAbort?.abort();
        evidenceProgramCertificationAbort = null;
        evidenceProgramCertification = null;
        plannedResearchStrategy = "";
        evidenceProgramCertified = false;
        clearActiveEvidenceResolver();
        evidenceClosure = null;
        trustedContextConfigured = true;
        const activeTools = pi.getActiveTools?.() || [];
        if (activeTools.includes("docpin_history_graph") && !activeTools.includes("docpin_inventory")) return;
        requirePublicProgress(ctx, bootstrapToolNames());
        if (backgroundPlanEnabled && !lateProgramCommitEnabled) startSemanticProgramPlanning(ctx);
      },
    });
    pi.registerCommand("docpin-composition", {
      description: "Consume one signed, request-scoped composition handoff after a fresh Pi session starts.",
      handler: async (args, ctx) => {
        if (trustedContextConfigured || compositionSessionReady) {
          throw new Error("docpin_composition_session_not_fresh");
        }
        const nonce = compositionNonceFromEnvelope(args);
        const handoff = consumeCompositionCapsule(nonce);
        if (!handoff) throw new Error("docpin_composition_capsule_unavailable");
        try {
          hydrateCompositionCapsule(handoff.capsule);
          compositionContinuation = handoff.composer;
          compositionSourceCurrent = handoff.sourceCurrent || null;
        } catch (error) {
          handoff.composer?.dispose();
          throw error;
        }
        requirePublicProgress(ctx, COMPOSITION_TOOL_NAMES);
      },
    });
  }
  register(pi, {
    name: PUBLIC_PROGRESS_TOOL,
    label: "Share current work focus",
    description: "Unlock the current work phase by queuing one brief public, result-level work note in printable ASCII English. Initially only this tool is exposed; a successful call makes the current phase's document or composition tools available on the next model turn. Their initial absence is expected. The note is shown only if the declared next DocPin tool actually starts. Describe the operation, not document content. Never include private reasoning, math notation, document quotations, evidence ids, URLs, paths, credentials, or raw tool data.",
    parameters: {
      type: "object",
      additionalProperties: false,
      properties: {
        next_tool: { type: "string", enum: PUBLIC_PROGRESS_TARGETS },
        headline: {
          type: "string",
          minLength: 1,
          maxLength: 80,
          description: "Printable ASCII English operation-level status; no math or source content.",
        },
        detail: {
          type: "string",
          minLength: 1,
          maxLength: 200,
          description: "Printable ASCII English explanation of the operation; no math or source content.",
        },
      },
      required: ["next_tool", "headline", "detail"],
    },
    async run(params, _signal, ctx) {
      const nextTool = typeof params.next_tool === "string" ? params.next_tool : "";
      const headline = typeof params.headline === "string" ? params.headline.trim() : "";
      const detail = typeof params.detail === "string" ? params.detail.trim() : "";
      const combined = `${headline}\n${detail}`;
      if (!PUBLIC_PROGRESS_TARGET_SET.has(nextTool)
        || !headline || headline.length > 80
        || !detail || detail.length > 200
        || !PUBLIC_PROGRESS_TEXT_RE.test(headline)
        || !PUBLIC_PROGRESS_TEXT_RE.test(detail)
        || PUBLIC_PROGRESS_PRIVATE_RE.test(combined)) {
        return errorResult("public_progress_invalid", "Submit printable ASCII English operation-level status without math, private, or document-derived data.");
      }
      if (publicProgressSubmissions >= MAX_PUBLIC_PROGRESS_NOTES) {
        return errorResult("public_progress_limit_reached", "The request already has enough public progress notes.");
      }
      if (pendingPublicProgressTools.length && !pendingPublicProgressTools.includes(nextTool)) {
        return errorResult("public_progress_target_unavailable", "Declare the exact next tool available in the current work phase.");
      }
      publicProgressSubmissions += 1;
      if (pendingPublicProgressTools.length && typeof pi.setActiveTools === "function") {
        const unlockedTools = pendingPublicProgressTools;
        pendingPublicProgressTools = [];
        pi.setActiveTools([...unlockedTools]);
      }
      return textResult({ ok: true, queued: true, next_tool: nextTool });
    },
  });
  if (lateProgramCommitEnabled) {
    register(pi, {
      name: "docpin_begin_evidence",
      label: "DocPin begin evidence",
      description: "Submit one bounded Parent-proposed Evidence Program. It permits only document structure and text-evidence inspection until an independent closure session certifies it.",
      parameters: evidencePlanParameters(),
      async run(params, _signal, ctx) {
        if (scopePlan.length) {
          return errorResult("evidence_program_already_proposed", "The request-scoped Evidence Program has already been proposed.");
        }
        const plan = validateEvidencePlanSubmission(params, ensureRequestUnits());
        if (!plan) {
          return errorResult("evidence_program_proposal_invalid", "Submit exact trusted-request spans and bounded semantic obligations only.");
        }
        plannedResearchStrategy = effectiveResearchStrategy(plan.research_strategy);
        const scopeError = configureScopePlan(plan.units);
        if (scopeError) return scopeError;
        evidenceProgramCertified = false;
        evidenceProgramPlanner = {
          role: "parent_provisional_program",
          generation: 0,
          duration_ms: 0,
          events: [],
          usage: {},
        };
        activateToolPhase(ctx, researchToolNames());
        startProvisionalProgramCertification(ctx);
        return textResult({
          ok: true,
          provisional: true,
          certified: false,
          certification_started: evidenceProgramCertification !== null,
          research_strategy: plannedResearchStrategy,
          scope_plan: { unit_count: scopePlan.length, units: publicScopePlan() },
        });
      },
    });
  }

  const programExecutorSpec = {
    name: "docpin_execute_program",
    label: "DocPin execute evidence program",
    description: "Execute one certified document-evidence transaction. A fresh Structure Scout selects observed opaque ids and optional exact visual anchors, the host fetches only that batch, independent visual and closure children certify it, and Parent receives only a bounded closure receipt.",
    parameters: sourceParameters(),
    async run(params, signal, ctx, report) {
      report?.("planning", liveScopeTargets("Clarifying required support"));
      const transactionStarted = performance.now();
      if (!scopePlan.length || !evidenceProgramRuntime) {
        const programError = await ensureSemanticProgram(signal, ctx);
        if (programError) return programError;
      }
      if (programExecutionComplete || structureScoutEvidenceFetchedSources.size > 0) {
        return errorResult("evidence_program_execution_already_complete", "The request-scoped structure selection and exact evidence fetch are already complete.");
      }
      const provisionalFingerprint = currentProgramFingerprint();
      const provisionalObligations = currentProgramObligations();
      const certificationStarted = performance.now();
      const certificationRun = ensureProgramCertified(ctx, signal).then((error) => ({
        error,
        duration: Math.max(0, Math.round(performance.now() - certificationStarted)),
      }));
      const structureStarted = performance.now();
      const sourceId = await sourceIdForObservedRun(params, signal, observedEvidenceIdsBySource);
      const structureSelectionDurations = [];
      let scoutPreparation = await runProgramExecutorStructureScout(
        sourceId,
        signal,
        ctx,
        provisionalObligations,
        report,
      );
      if (scoutPreparation?.scout?.role === "evidence_resolver" && Number.isInteger(scoutPreparation.scout.duration_ms)) {
        structureSelectionDurations.push(Math.max(0, scoutPreparation.scout.duration_ms));
      }
      const certification = await certificationRun;
      if (certification.error) {
        clearActiveEvidenceResolver();
        return certification.error;
      }
      const certificationDuration = certification.duration;
      if (scoutPreparation?.ok !== true) {
        return scoutPreparation?.content
          ? scoutPreparation
          : errorResult("evidence_program_structure_execution_failed", "The bounded Structure Scout could not prepare an exact evidence batch.");
      }
      if (currentProgramFingerprint() !== provisionalFingerprint) {
        clearActiveEvidenceResolver();
        scoutPreparation = await runProgramExecutorStructureScout(
          sourceId,
          signal,
          ctx,
          currentProgramObligations(),
          report,
        );
        if (scoutPreparation?.scout?.role === "evidence_resolver" && Number.isInteger(scoutPreparation.scout.duration_ms)) {
          structureSelectionDurations.push(Math.max(0, scoutPreparation.scout.duration_ms));
        }
        if (scoutPreparation?.ok !== true) {
          return scoutPreparation?.content
            ? scoutPreparation
            : errorResult("evidence_program_structure_revalidation_failed", "The independently corrected program required a fresh Structure Scout selection, but no valid batch was produced.");
        }
      }
      activeEvidenceResolverIdentity = sameSessionResolverEnabled
        ? typeof scoutPreparation.resolverIdentity === "string" ? scoutPreparation.resolverIdentity : ""
        : "";
      if (sameSessionResolverEnabled && !activeEvidenceResolverIdentity) {
        clearActiveEvidenceResolver();
        return errorResult(
          "evidence_resolver_identity_missing",
          "The request-scoped Evidence Resolver selection could not be bound to the certified program.",
        );
      }
      const structureError = programStepError("inspect_structure");
      if (structureError) return structureError;
      researchStrategyBySource.set(sourceId, "structure_scout");
      const scoutResult = commitStructureScoutPreparation(scoutPreparation);
      const scout = scoutResult?.details;
      if (scout?.ok !== true || !Array.isArray(scout.evidence_ids) || scout.evidence_ids.length < 1) {
        return scoutResult?.content ? scoutResult : errorResult("evidence_program_structure_execution_failed", "The bounded Structure Scout did not return an exact evidence batch.");
      }
      structurallyInspectedSources.add(sourceId);
      inventoryInspectedSources.add(sourceId);
      if (!completeProgramStep("inspect_structure")) {
        return errorResult("evidence_program_step_not_ready", "The delegated structure stage could not be committed to the request-scoped Evidence Program.");
      }
      const structureDuration = Math.max(0, Math.round(performance.now() - structureStarted));
      const evidenceError = programStepError("fetch_evidence");
      if (evidenceError) return evidenceError;
      const evidenceIds = [...new Set(scout.evidence_ids.filter((id) => STRUCTURE_ID_RE.test(id)))];
      if (!evidenceIds.length || evidenceIds.length !== scout.evidence_ids.length) {
        return errorResult("evidence_program_structure_ids_invalid", "The Structure Scout returned an invalid exact evidence batch.");
      }
      const programEvidenceIds = new Set(evidenceIds);
      const liveTargets = liveDocumentTargets(evidenceIds, scoutPreparation.candidateMap);
      report?.("reading", liveTargets);
      const evidenceFetchStarted = performance.now();
      const fetched = await requestJson("/api/paper-agent/evidence", {
        method: "POST",
        body: { source_id: sourceId, ids: evidenceIds },
        signal,
      });
      if (!fetched.ok) return textResult(fetched.data);
      const artifactGeneration = bindArtifactGeneration(sourceId, fetched.data);
      if (!artifactGeneration) {
        return errorResult("artifact_generation_missing", "The exact evidence batch was not bound to a parser generation.");
      }
      rememberEvidenceLedger(fetched.data, evidenceLedger);
      if (evidenceIds.some((id) => !evidenceLedger.has(id))) {
        return errorResult("evidence_program_structure_fetch_incomplete", "The server did not return every exact Structure Scout evidence id.");
      }
      structureScoutEvidenceFetchedSources.add(sourceId);
      if (!completeProgramStep("fetch_evidence")) {
        return errorResult("evidence_program_step_not_ready", "The exact Structure Scout evidence batch could not be committed to the request-scoped Evidence Program.");
      }
      const evidenceFetchDuration = Math.max(0, Math.round(performance.now() - evidenceFetchStarted));
      programExecutionComplete = true;
      const resolverEvidenceLedger = {};
      for (const evidenceId of evidenceIds) resolverEvidenceLedger[evidenceId] = evidenceLedger.get(evidenceId);
      activeEvidenceResolverLedger = resolverClosureEnabled ? resolverEvidenceLedger : null;
      let externalDuration = 0;
      let externalFetchComplete = false;
      let externalResearchReceipt = null;
      let explicitExternalPending = explicitExternalUnitIndexes().length > 0
        && activeExternalRequirementState().status === "pending";
      for (
        let externalStep = 0;
        externalStep < MAX_EXTERNAL_CITATIONS && explicitExternalPending;
        externalStep += 1
      ) {
        const externalStarted = performance.now();
        const externalResult = await externalSources.research(signal, ctx, report);
        externalDuration += Math.max(0, Math.round(performance.now() - externalStarted));
        const initialExternalReceipt = externalResult?.details?.external_research
          && typeof externalResult.details.external_research === "object"
          && !Array.isArray(externalResult.details.external_research)
          ? externalResult.details.external_research
          : null;
        externalResearchReceipt = mergeExternalResearchReceipts(externalResearchReceipt, initialExternalReceipt);
        externalFetchComplete = externalResult?.details?.ok === true
          && executorExternalSources().length > 0;
        explicitExternalPending = externalResult?.details?.ok === true
          && externalResult.details.additional_external_support_required === true;
        if (!externalFetchComplete && activeExternalRequirementState().status === "pending") {
          activateToolPhase(ctx, []);
          return errorResult(
            "external_research_transaction_incomplete",
            "The host-owned external research transaction did not reach either a fetched authority source or a terminal evidence boundary.",
            {
              source_id: sourceId,
              structure_scout_delegated: true,
              evidence_fetch_complete: true,
              evidence_ids: evidenceIds,
              selected_count: evidenceIds.length,
              transaction_timings_ms: {
                certification: certificationDuration,
                structure: structureDuration,
                evidence_fetch: evidenceFetchDuration,
                external: externalDuration,
                visual: 0,
                visual_recovery: 0,
                closure: 0,
                total: Math.max(0, Math.round(performance.now() - transactionStarted)),
              },
            },
          );
        }
      }
      let resolverDuration = 0;
      let visualDuration = 0;
      let programVisualRecoveryDuration = 0;
      let visualResult;
      if (resolverClosureEnabled) {
        const resolved = await resolveProgramExecutorLedger(sourceId, signal, ctx);
        if (resolved?.ok !== true) {
          activateToolPhase(ctx, researchToolNames());
          return resolved;
        }
        resolverDuration = resolved.resolver_duration_ms;
        visualDuration = resolved.visual_duration_ms;
        visualResult = resolved.visual_result;
      } else {
        const visualStarted = performance.now();
        report?.("visual");
        visualResult = await executeProgramVisualRequests(
          sourceId,
          Array.isArray(scout.visual_requests) ? scout.visual_requests : [],
          signal,
          ctx,
        );
        if (visualResult?.ok !== true) {
          activateToolPhase(ctx, researchToolNames());
          return visualResult;
        }
        visualDuration = Math.max(0, Math.round(performance.now() - visualStarted));
      }
      const requiredVisualRecovery = await recoverRequiredProgramVisuals(sourceId, signal, ctx);
      programVisualRecoveryDuration += requiredVisualRecovery.duration_ms;
      if (requiredVisualRecovery.evidence_ids.length) {
        const combinedCertificates = new Map();
        for (const certificate of [
          ...(Array.isArray(visualResult.certificates) ? visualResult.certificates : []),
          ...requiredVisualRecovery.certificates,
        ]) {
          if (typeof certificate?.evidence_id === "string") {
            combinedCertificates.set(certificate.evidence_id, certificate);
          }
        }
        visualResult = {
          ok: true,
          evidence_ids: [...new Set([
            ...(Array.isArray(visualResult.evidence_ids) ? visualResult.evidence_ids : []),
            ...requiredVisualRecovery.evidence_ids,
          ])],
          certificates: [...combinedCertificates.values()],
          scout: requiredVisualRecovery.scout || visualResult.scout || null,
        };
      }
      let closureExecutionDuration = 0;
      const closeWithInfrastructureRetry = async () => {
        report?.("closing", liveTargets.map((target) => ({ ...target, state: "checking" })));
        const closeStarted = performance.now();
        const result = await closeEvidenceWithRecovery({}, signal, ctx);
        const payload = result?.details && typeof result.details === "object" ? result.details : null;
        closureExecutionDuration += Math.max(0, Math.round(performance.now() - closeStarted));
        return { result, payload };
      };
      let closureAttempt = await closeWithInfrastructureRetry();
      let closurePayload = closureAttempt.payload;
      while (closurePayload?.retry_available === true) {
        if (
          closurePayload?.ok === false
          && closurePayload.error === "evidence_closure_semantic_rejected"
          && closurePayload.retry_available === true
          && closurePayload.document_recovery?.recovery_available === true
          && sameSessionResolverEnabled
          && activeEvidenceResolverIdentity
          && (
            typeof orchestrator.selectDocumentRecoveryOnlyWithResolver === "function"
            || typeof orchestrator.selectDocumentRecoveryWithResolver === "function"
          )
        ) {
          const remainingCandidates = [...scoutPreparation.candidateMap.entries()]
            .filter(([id]) => STRUCTURE_ID_RE.test(id) && !evidenceLedger.has(id))
            .map(([, item]) => item);
          const remainingIds = remainingCandidates.map((item) => item.id);
          if (!remainingIds.length) {
            return errorResult(
              "evidence_resolver_document_recovery_candidates_unavailable",
              "The bounded source-order manifest has no unfetched candidate for the certified document gap.",
            );
          }
          let recoverySelection;
          try {
            const selectDocumentRecovery = resolverClosureEnabled
              ? orchestrator.selectDocumentRecoveryWithResolver
              : orchestrator.selectDocumentRecoveryOnlyWithResolver;
            if (typeof selectDocumentRecovery !== "function") {
              throw new Error("evidence_resolver_document_recovery_selection_unavailable");
            }
            recoverySelection = await selectDocumentRecovery.call(orchestrator, ctx, signal, {
              identity: activeEvidenceResolverIdentity,
              candidates: remainingCandidates,
              allowedEvidenceIds: remainingIds,
              audit: closurePayload.closure_review,
            });
          } catch (error) {
            const failureStage = error instanceof Error && /^[a-z][a-z0-9_]{0,79}$/.test(error.message)
              ? error.message
              : "evidence_resolver_document_recovery_selection_invalid";
            return errorResult(
              "evidence_resolver_document_recovery_selection_failed",
              "The same request-scoped Evidence Resolver could not select a bounded document-recovery delta.",
              { failure_stage: failureStage },
            );
          }
          const selectedRecoveryIds = Array.isArray(recoverySelection?.result?.evidence_ids)
            ? [...new Set(recoverySelection.result.evidence_ids)]
            : [];
          const allowedRecoveryIds = new Set(remainingIds);
          if (
            selectedRecoveryIds.length < 1
            || selectedRecoveryIds.length > 16
            || selectedRecoveryIds.some((id) => !allowedRecoveryIds.has(id) || evidenceLedger.has(id))
          ) {
            return errorResult(
              "evidence_resolver_document_recovery_selection_invalid",
              "The same request-scoped Evidence Resolver returned an invalid document-recovery selection.",
            );
          }
          const recoveredEvidence = await requestJson("/api/paper-agent/evidence", {
            method: "POST",
            body: { source_id: sourceId, ids: selectedRecoveryIds },
            signal,
          });
          if (!recoveredEvidence.ok) return textResult(recoveredEvidence.data);
          if (!bindArtifactGeneration(sourceId, recoveredEvidence.data)) {
            return errorResult("artifact_generation_missing", "The document-recovery batch was not bound to the request's parser generation.");
          }
          rememberEvidenceLedger(recoveredEvidence.data, evidenceLedger);
          if (selectedRecoveryIds.some((id) => !evidenceLedger.has(id))) {
            return errorResult(
              "evidence_resolver_document_recovery_fetch_incomplete",
              "The server did not return every exact document-recovery evidence id selected by the request-scoped resolver.",
            );
          }
          documentRecoveryAttempts = Math.min(1, documentRecoveryAttempts + 1);
          const sourceObservedIds = observedIdsForSource(observedEvidenceIdsBySource, sourceId);
          for (const evidenceId of selectedRecoveryIds) {
            programEvidenceIds.add(evidenceId);
            sourceObservedIds.add(evidenceId);
            const candidate = scoutPreparation.candidateMap.get(evidenceId);
            if (candidate) scoutCandidateLedger.set(evidenceId, candidate);
          }
          closureAttempt = await closeWithInfrastructureRetry();
          closurePayload = closureAttempt.payload;
          continue;
        }
        if (
          closurePayload?.ok === false
          && closurePayload.error === "evidence_closure_semantic_rejected"
          && closurePayload.retry_available === true
          && closurePayload.visual_recovery?.recovery_available === true
          && singleWriterClosureEnabled
          && typeof orchestrator.selectVisualRecovery === "function"
        ) {
          const recoveryStarted = performance.now();
          const targets = closurePayload.closure_review.units.filter(unit => unit.valid === false
            && unit.recovery_action === "inspect_visual").flatMap(unit => unit.gap_obligation_ids);
          const visualSelectorLedger = visualRecoverySelectorLedger(sourceId, targets);
          let recoverySelection = null;
          try {
            recoverySelection = await selectRemainingVisualRecovery(orchestrator.selectVisualRecovery, ctx, signal, {
              evidenceLedger: visualSelectorLedger,
              audit: closurePayload.closure_review,
              allowedObligationsByEvidence: visualRecoverySelectorBindings(sourceId, targets),
            });
          } catch (error) {
            visualRecoveryFailure = error instanceof Error && /^[a-z][a-z0-9_]{0,79}$/.test(error.message)
              ? error.message
              : "visual_recovery_selection_failed";
            pendingClosureRecovery = null;
            visualRecoveryPending = false;
            return errorResult("visual_recovery_selection_failed", "The bounded visual selector could not select remaining exact work.",
              {failure_stage: visualRecoveryFailure});
          }
          const recoveryRequests = Array.isArray(recoverySelection?.visual_requests)
            ? recoverySelection.visual_requests
            : [];
          if (recoverySelection && recoveryRequests.length) {
            const reservedBefore = visualRecoveryRequests.size;
            const recoveredVisual = await executeProgramVisualRequests(
              sourceId,
              recoveryRequests,
              signal,
              ctx,
            );
            if (recoveredVisual?.ok === true) {
              visualRecoveryFailure = "";
              visualResult = {
                ok: true,
                evidence_ids: [...new Set([
                  ...(Array.isArray(visualResult?.evidence_ids) ? visualResult.evidence_ids : []),
                  ...recoveredVisual.evidence_ids,
                ])],
                certificates: [
                  ...(Array.isArray(visualResult?.certificates) ? visualResult.certificates : []),
                  ...recoveredVisual.certificates,
                ],
                scout: recoveredVisual.scout || visualResult?.scout || null,
              };
            } else {
              if (visualRecoveryRequests.size === reservedBefore) return recoveredVisual;
              visualRecoveryFailure = typeof recoveredVisual?.details?.error === "string"
                && /^[a-z][a-z0-9_]{0,79}$/.test(recoveredVisual.details.error)
                ? recoveredVisual.details.error
                : "visual_recovery_execution_failed";
              pendingClosureRecovery = null;
              visualRecoveryPending = false;
            }
          } else if (!visualRecoveryFailure) {
            visualRecoveryFailure = "visual_recovery_selection_invalid";
            pendingClosureRecovery = null;
            visualRecoveryPending = false;
            return errorResult("visual_recovery_selection_invalid", "The bounded visual selector returned no exact recovery requests.");
          }
          programVisualRecoveryDuration += Math.max(0, Math.round(performance.now() - recoveryStarted));
          closureAttempt = await closeWithInfrastructureRetry();
          closurePayload = closureAttempt.payload;
          continue;
        }
        if (
          closurePayload?.ok === false
          && closurePayload.error === "evidence_closure_semantic_rejected"
          && closurePayload.retry_available === true
          && closurePayload.external_recovery
          && sameSessionResolverEnabled
          && activeEvidenceResolverIdentity
        ) {
          const acceptedBeforeRecovery = activeAcceptedExternalIds();
          const recoveryStarted = performance.now();
          const recoveryResult = await externalSources.research(signal, ctx, report);
          externalDuration += Math.max(0, Math.round(performance.now() - recoveryStarted));
          const recoveryReceipt = recoveryResult?.details?.external_research
            && typeof recoveryResult.details.external_research === "object"
            && !Array.isArray(recoveryResult.details.external_research)
            ? recoveryResult.details.external_research
            : null;
          externalResearchReceipt = mergeExternalResearchReceipts(externalResearchReceipt, recoveryReceipt);
          const acceptedAfterRecovery = activeAcceptedExternalIds();
          const newExternalIds = [...acceptedAfterRecovery].filter((id) => !acceptedBeforeRecovery.has(id));
          if (
            resolverClosureEnabled
            && newExternalIds.length
            && typeof orchestrator.recoverExternalEvidenceWithResolver === "function"
          ) {
            const recoveryLedger = resolverLedgerWithAcceptedExternal();
            if (!recoveryLedger) {
              return errorResult(
                "evidence_resolver_external_recovery_ledger_invalid",
                "The accepted outside-source recovery could not be bound to the immutable request ledger.",
              );
            }
            let recoveredResolution;
            try {
              recoveredResolution = await orchestrator.recoverExternalEvidenceWithResolver(ctx, signal, {
                identity: activeEvidenceResolverIdentity,
                scopePlan,
                evidenceLedger: recoveryLedger,
                visualCertificates: [...visualCertificates.values()]
                  .filter((item) => item.source_id === sourceId && Object.hasOwn(recoveryLedger, item.evidence_id))
                  .map((item) => ({
                    evidence_id: item.evidence_id,
                    status: item.status,
                    supported_obligation_ids: [...item.supported_obligation_ids],
                    unresolved_obligation_ids: [...item.unresolved_obligation_ids],
                  })),
                externalAuthority: activeExternalAuthority(),
                acceptedExternalIds: acceptedAfterRecovery,
                audit: closurePayload.closure_review,
              });
            } catch {
              return errorResult(
                "evidence_resolver_external_recovery_failed",
                "The same request-scoped Evidence Resolver could not apply the bounded accepted outside-source delta.",
              );
            }
            activeEvidenceResolverLedger = recoveryLedger;
            activeEvidenceResolverResult = recoveredResolution;
            resolverDuration += Number.isInteger(recoveredResolution?.duration_ms)
              ? Math.max(0, recoveredResolution.duration_ms)
              : 0;
          }
          externalFetchComplete = executorExternalSources().length > 0;
          closureAttempt = await closeWithInfrastructureRetry();
          closurePayload = closureAttempt.payload;
          continue;
        }
        const closureRevisionRequested = (
          closurePayload?.ok === false
          && closurePayload.error === "evidence_closure_semantic_rejected"
          && closurePayload.retry_available === true
          && Array.isArray(closurePayload.closure_review?.units)
          && closurePayload.closure_review.units.some((unit) => (
            unit?.valid === false && unit?.recovery_action === "revise_closure"
          ))
          && closurePayload.closure_review.units.every((unit) => (
            unit?.valid === true || unit?.recovery_action === "revise_closure"
          ))
        );
        if (singleWriterClosureEnabled && closureRevisionRequested) {
          closureAttempt = await closeWithInfrastructureRetry();
          closurePayload = closureAttempt.payload;
          continue;
        }
        break;
      }
      const closureDuration = resolverDuration + closureExecutionDuration;
      const closure = closurePayload
        ? closurePayload
        : { ok: false, error: "evidence_program_closure_result_invalid" };
      const recoveredVisual = closure.automatic_visual_recovery
        && typeof closure.automatic_visual_recovery === "object"
        ? closure.automatic_visual_recovery
        : { evidence_ids: [], certificates: [], duration_ms: 0 };
      const mergedVisualCertificates = new Map();
      for (const certificate of [
        ...visualResult.certificates,
        ...(Array.isArray(recoveredVisual.certificates) ? recoveredVisual.certificates : []),
      ]) {
        if (typeof certificate?.evidence_id === "string") {
          mergedVisualCertificates.set(certificate.evidence_id, certificate);
        }
      }
      activateToolPhase(ctx, closure.accepted === true ? [] : researchToolNames());
      return textResult({
        ...closure,
        source_id: sourceId,
        artifact_generation: artifactGeneration,
        structure_scout_delegated: true,
        evidence_fetch_complete: true,
        external_fetch_complete: externalFetchComplete,
        external_sources: executorExternalSources(),
        ...(externalResearchReceipt ? { external_research: externalResearchReceipt } : {}),
        evidence_ids: [...programEvidenceIds],
        selected_count: programEvidenceIds.size,
        missing_evidence_count: Array.isArray(scout.missing_evidence) ? scout.missing_evidence.length : 0,
        scout: scout.scout && typeof scout.scout === "object"
          ? {
              ...scout.scout,
              ...(scout.scout.role === "evidence_resolver" && structureSelectionDurations.length > 0
                ? {
                    selection_runs: structureSelectionDurations.length,
                    selection_duration_ms: structureSelectionDurations.reduce((total, duration) => total + duration, 0),
                  }
                : {}),
            }
          : {},
        visual_evidence_ids: [...new Set([
          ...visualResult.evidence_ids,
          ...(Array.isArray(recoveredVisual.evidence_ids) ? recoveredVisual.evidence_ids : []),
        ])],
        visual_certificates: [...mergedVisualCertificates.values()],
        ...(visualResult.scout ? { visual_scout: visualResult.scout } : {}),
        ...(structureSelectionDurations.length > 0
          ? {
              transaction_diagnostics: {
                resolver_selection_runs: structureSelectionDurations.length,
                resolver_selection_duration_ms: structureSelectionDurations.reduce(
                  (total, duration) => total + duration,
                  0,
                ),
              },
            }
          : {}),
        transaction_timings_ms: {
          certification: certificationDuration,
          structure: structureDuration,
          evidence_fetch: evidenceFetchDuration,
          external: externalDuration,
          visual: visualDuration,
          visual_recovery: Number.isInteger(recoveredVisual.duration_ms)
            ? Math.max(0, recoveredVisual.duration_ms) + programVisualRecoveryDuration
            : programVisualRecoveryDuration,
          closure: closureDuration,
          total: Math.max(0, Math.round(performance.now() - transactionStarted)),
        },
        next_action: closure.accepted === true
          ? "Start the fresh Parent composition session from the accepted request-scoped ledger."
          : "Perform only the exact bounded recovery certified by the returned closure receipt.",
      });
    },
  };
  if (programExecutorEnabled) register(pi, {
    ...programExecutorSpec,
    async run(params, signal, ctx, report) {
      const result = await programExecutorSpec.run(params, signal, ctx, report);
      const payload = result?.details;
      if (payload?.ok !== false || !programExecutionComplete || payload.evidence_fetch_complete === true) return result;
      const sourceId = [...structureScoutEvidenceFetchedSources][0];
      if (!sourceId) return result;
      const ids = [...evidenceLedger.keys()].filter((id) => STRUCTURE_ID_RE.test(id));
      const certificates = [...visualCertificates.values()]
        .filter((item) => item.source_id === sourceId && visualCertificateHasSupport(item));
      const externalSources = executorExternalSources();
      // A later failure must not erase successfully fetched, generation-bound evidence.
      return textResult({
        ...payload,
        source_id: sourceId,
        artifact_generation: artifactGenerationsBySource.get(sourceId) || "",
        structure_scout_delegated: true,
        evidence_fetch_complete: true,
        evidence_ids: ids,
        selected_count: ids.length,
        visual_evidence_ids: certificates.map((item) => item.evidence_id),
        visual_certificates: certificates,
        external_fetch_complete: externalSources.length > 0,
        external_sources: externalSources,
      });
    },
  });

  register(pi, {
    name: "docpin_connect",
    label: "DocPin connect",
    description: "Verify the launcher-configured DocPin server API used by Paper Research Companion.",
    parameters: { type: "object", properties: {}, additionalProperties: false },
    async run(_params, signal) {
      const result = await config(signal);
      if (!result.ok) {
        return textResult(result.data);
      }
      return textResult({ ok: true, auth_required: result.data.auth_required === true, paper_agent_docling_enabled: result.data.paper_agent_docling_enabled === true });
    },
  });

  const closeEvidenceSpec = {
    name: "docpin_close_evidence",
    label: "DocPin evidence closure",
    description: "Join every immutable semantic obligation to exact fetched document and optional external evidence, then declare each request unit closed, open, or contested. Resolved visual certificates are attached deterministically to their fetched document ids.",
    parameters: allowManualClosure ? {
      type: "object",
      properties: {
        units: {
          type: "array",
          minItems: 1,
          maxItems: MAX_REQUEST_UNITS,
          items: {
            type: "object",
            properties: {
              state: { type: "string", enum: ["closed", "open", "contested"] },
              support_joins: {
                type: "array",
                maxItems: MAX_REQUEST_OBLIGATIONS,
                items: {
                  type: "object",
                  properties: {
                    obligation_id: { type: "string", maxLength: 64 },
                    document_ids: { type: "array", minItems: 0, items: { type: "string" } },
                    external_ids: { type: "array", maxItems: MAX_EXTERNAL_CITATIONS, items: { type: "string" } },
                  },
                  required: ["obligation_id", "document_ids", "external_ids"],
                  additionalProperties: false,
                },
              },
              unresolved_obligation_ids: { type: "array", maxItems: MAX_REQUEST_OBLIGATIONS, items: { type: "string", maxLength: 64 } },
              gap: { type: "string", maxLength: 640 },
            },
            required: ["state", "support_joins", "unresolved_obligation_ids", "gap"],
            additionalProperties: false,
          },
        },
      },
      required: ["units"],
      additionalProperties: false,
    } : { type: "object", properties: {}, additionalProperties: false },
    async run(params, signal, ctx, report) {
      if (!enforceEvidenceProgram) {
        return textResult({ ok: true, accepted: true, closed_unit_indexes: scopePlan.map((_item, index) => index) });
      }
      if (backgroundProgramCertificationEnabled) {
        const certificationError = await ensureProgramCertified(ctx, signal);
        if (certificationError) return certificationError;
      }
      if (evidenceClosure) return errorResult("evidence_closure_already_fixed", "The request-scoped Evidence Closure is immutable after acceptance.");
      if (visualCertificateReservations.size || visualRecoverySelectionsPending) {
        return errorResult("evidence_visual_work_pending", "Wait for the dispatched visual work before closing evidence. Reserved slots are not completed inspections.");
      }
      if (closureReviewTerminal || (allowManualClosure && closureReviewAttempts >= MAX_CLOSURE_REVIEW_ATTEMPTS)) {
        return errorResult("evidence_closure_review_limit", "The bounded pre-draft closure review did not accept the submitted closure sequence.");
      }
      if (closureReviewerFailures >= MAX_CLOSURE_REVIEWER_FAILURES) {
        return errorResult("closure_reviewer_failure_limit", "The independent closure reviewer could not produce a valid bounded audit after correction.");
      }
      if (!scopePlan.length || !evidenceProgramRuntime) {
        return errorResult("evidence_program_required", "Fix the Evidence Program before closing evidence.");
      }
      if (!allowManualClosure && ![...evidenceLedger.keys()].some((id) => STRUCTURE_ID_RE.test(id))) {
        return errorResult(
          "evidence_fetch_required",
          "Inventory, Spine and candidate previews are navigation only. Call docpin_evidence with exact ids already observed in this request, then close evidence. No closure review has been attempted.",
          { next_tool: "docpin_evidence", retry_available: true },
        );
      }
      report?.("closing", liveScopeTargets("Checking required support"));
      let closure = null;
      let sourceId = "";
      let supportedVisualIds = new Set();
      let automaticVisualRecovery = { evidence_ids: [], certificates: [], scout: null, duration_ms: 0 };
      let completedClosureRecovery = null;
      try {
        const sourceIds = [...structurallyInspectedSources];
        if (sourceIds.length !== 1) throw new EvidenceProgramError("evidence_closure_invalid");
        sourceId = sourceIds[0];
        if (invalidArtifactSources.has(sourceId)) {
          return errorResult("source_generation_changed", "The source parser generation changed; this request's evidence cannot enter closure.");
        }
        supportedVisualIds = new Set(
          [...visualCertificates.values()]
            .filter((item) => item.source_id === sourceId && visualCertificateHasSupport(item))
            .map((item) => item.evidence_id),
        );
        if (allowManualClosure) {
          closure = validateEvidenceClosure(
            params,
            scopePlan,
            evidenceLedger,
            supportedVisualIds,
            activeAcceptedExternalIds(),
          );
          const supportedVisualCertificates = [...visualCertificates.values()].filter((item) => (
            item.source_id === sourceId
            && visualCertificateHasSupport(item)
            && supportedVisualIds.has(item.evidence_id)
          ));
          if (!validateClosureVisualObligationBindings(
            closure,
            supportedVisualCertificates,
            supportedVisualIds,
            scopePlan,
          )) {
            return errorResult(
              "evidence_closure_visual_obligation_mismatch",
              "Use visual evidence only for obligations explicitly supported by its resolved Visual Scout certificate; keep every other obligation on structured text evidence or unresolved.",
            );
          }
          if (!validateClosureExternalObligationBindings(
            closure,
            activeExternalAuthority(),
            activeAcceptedExternalIds(),
          )) {
            return errorResult(
              "evidence_closure_external_obligation_mismatch",
              "Use an external source only when its accepted authority certificate supports the exact obligation. An external-capable semantic unit may stand on that accepted source, but paper-specific units and the complete answer must retain exact paper anchors.",
            );
          }
        }
      } catch (error) {
        const code = error instanceof EvidenceProgramError ? error.code : "evidence_closure_invalid";
        const details = error instanceof EvidenceProgramError && error.details && typeof error.details === "object"
          ? error.details
          : {};
        return errorResult(
          code,
          "Correct the indicated closure unit using only exact evidence fetched in this request; resolved visual provenance is attached automatically.",
          details,
        );
      }
      let visualRequirementState = activeVisualRecoveryState(sourceId, ctx);
      let visualGaps = requiredVisualGaps(sourceId);
      let externalRequirementState = activeExternalRequirementState();
      const requiredRecoveryGate = () => {
        visualRequirementState = activeVisualRecoveryState(sourceId, ctx);
        visualGaps = requiredVisualGaps(sourceId);
        const visualInspectionGaps = requiredVisualInspectionGaps(sourceId);
        externalRequirementState = activeExternalRequirementState();
        if (visualInspectionGaps.length && visualRequirementState.recovery_available === true) {
          const visualRequestUnits = visualInspectionGaps.map((item) => item.request_unit);
          const authorization = evidenceProgramRuntime.authorizeRecovery("inspect_visual", visualRequestUnits);
          if (!authorization.ok) {
            return errorResult(
              authorization.error,
              "The Evidence Program could not activate its exact required-visual branch.",
              { operation: "inspect_visual" },
            );
          }
          pendingClosureRecovery = {
            actions: new Set(["inspect_visual"]),
            rejectedClosure: "",
            documentIds: new Set([...evidenceLedger.keys()].filter((id) => STRUCTURE_ID_RE.test(id))),
            visualIds: new Set(supportedVisualIds),
            visualRequestUnits: new Set(visualRequestUnits),
            visualObligationIds: new Set(visualInspectionGaps.flatMap((item) => item.obligation_ids)),
            visualProgress: visualRecoveryProgress(sourceId, new Set(visualInspectionGaps.flatMap(item => item.obligation_ids))),
            externalIds: externalSources.acceptedSourceIds(),
            externalSnapshot: activeExternalSnapshot(),
            externalFailureCount: externalFailures.length,
            coverageReceipts: coverageReceiptsForSource(inventoryCoverageBySource, sourceId),
          };
          visualRecoveryPending = true;
          activateToolPhase(ctx, researchToolNames());
          return errorResult(
            "required_visual_evidence_pending",
            "Inspect the bounded page evidence required by the immutable obligation certificate before closing evidence.",
            {
              request_units: visualRequestUnits,
              obligation_count: visualInspectionGaps.reduce((total, item) => total + item.obligation_ids.length, 0),
              visual_recovery: visualRequirementState,
            },
          );
        }
        if (externalRequirementState.required && externalRequirementState.status === "unavailable") {
          const obligationIds = firstUncoveredExplicitExternalObligationIds(
            scopePlan,
            activeExternalAuthority().filter(item => validAcceptedExternalAuthorityCertificate(item)),
          );
          if (obligationIds.length && externalSources.requestRecovery(obligationIds)) {
            externalRequirementState = activeExternalRequirementState();
          }
        }
        if (externalRequirementState.required && externalRequirementState.status === "pending") {
          return errorResult(
            "explicit_external_support_required",
            "Complete the bounded external search and fetch path requested by the immutable Evidence Program before closing evidence.",
            { recovery: requiredExternalRecovery(activeExternalSnapshot()) },
          );
        }
        return null;
      };
      if (!lateProgramCommitEnabled || evidenceProgramCertified) {
        const requiredRecovery = requiredRecoveryGate();
        if (requiredRecovery) return requiredRecovery;
      }
      if (pendingClosureRecovery) {
        const currentDocumentIds = new Set([...evidenceLedger.keys()].filter((id) => STRUCTURE_ID_RE.test(id)));
        const currentVisualIds = new Set(
          [...visualCertificates.values()]
            .filter((item) => visualCertificateHasSupport(item))
            .map((item) => item.evidence_id),
        );
        const currentExternalIds = externalSources.acceptedSourceIds();
        const currentExternalSnapshot = activeExternalSnapshot();
        const missing = [];
        if (
          pendingClosureRecovery.actions.has("continue_document")
          && ![...currentDocumentIds].some((id) => !pendingClosureRecovery.documentIds.has(id))
          && ![...currentVisualIds].some((id) => !pendingClosureRecovery.visualIds.has(id))
          && !coverageInspectionCompleted(
            inventoryCoverageBySource.get(sourceId)?.values() || [],
            pendingClosureRecovery.coverageReceipts,
            evidenceLedger,
          )
        ) {
          missing.push("continue_document");
        }
        if (
          pendingClosureRecovery.actions.has("search_external")
          && ![...currentExternalIds].some((id) => !pendingClosureRecovery.externalIds.has(id))
          && !externalRecoveryAdvanced(currentExternalSnapshot, pendingClosureRecovery.externalSnapshot)
          && externalFailures.length <= pendingClosureRecovery.externalFailureCount
        ) {
          missing.push("search_external");
        }
        if (
          pendingClosureRecovery.actions.has("inspect_visual")
          && ![...visualRecoveryProgress(sourceId)].some(binding => !pendingClosureRecovery.visualProgress.has(binding))
        ) {
          missing.push("inspect_visual");
        }
        if (
          pendingClosureRecovery.actions.has("revise_closure")
          && allowManualClosure
          && JSON.stringify(closure?.units || []) === pendingClosureRecovery.rejectedClosure
        ) {
          missing.push("revise_closure");
        }
        if (missing.length) {
          return errorResult(
            "evidence_closure_recovery_required",
            "Complete the exact bounded recovery requested by the independent closure audit before using the final review attempt. Inventory previews alone do not complete document recovery; fetch the relevant observed evidence ids first.",
            { recovery_actions: missing,
              ...(missing.includes("inspect_visual") ? { visual_recovery: activeVisualRecoveryState(sourceId, ctx) } : {}) },
          );
        }
        completedClosureRecovery = pendingClosureRecovery;
        if (completedClosureRecovery.actions.has("continue_document")) {
          documentRecoveryAttempts = Math.min(1, documentRecoveryAttempts + 1);
        }
        if (completedClosureRecovery.actions.has("revise_closure")) closureCorrectionUsed = true;
        else if (["continue_document", "inspect_visual", "search_external"]
          .some(action => completedClosureRecovery.actions.has(action))) {
          // Verified recovery changes the review input; only unchanged-input repair is one-shot.
          closureCorrectionUsed = false;
        }
        pendingClosureRecovery = null;
        visualRecoveryPending = false;
      }
      if (
        !allowManualClosure
        && resolverClosureEnabled
        && activeEvidenceResolverIdentity
        && !activeEvidenceResolverResult
      ) {
        const resolved = await resolveProgramExecutorLedger(sourceId, signal, ctx);
        if (resolved?.ok !== true) {
          activateToolPhase(ctx, researchToolNames());
          return resolved;
        }
      }
      const closureIds = allowManualClosure
        ? [...new Set(closure.units.flatMap((unit) => [...unit.document_ids, ...unit.external_ids]))]
        : [...evidenceLedger.keys()].filter((id) => STRUCTURE_ID_RE.test(id) || EXTERNAL_ID_RE.test(id));
      let closureVisualCertificates = [];
      let closureReviewLedger = {};
      const refreshClosureProjection = () => {
        supportedVisualIds = new Set(
          [...visualCertificates.values()]
            .filter((item) => item.source_id === sourceId && visualCertificateHasSupport(item))
            .map((item) => item.evidence_id),
        );
        const closureVisualIds = allowManualClosure
          ? new Set(closure.units.flatMap((unit) => unit.visual_ids))
          : supportedVisualIds;
        const nextCertificates = [...visualCertificates.values()].filter((item) => (
          item.source_id === sourceId
          && ((visualCertificateHasSupport(item) && closureVisualIds.has(item.evidence_id))
            || item.source_audit_rejections?.length > 0)
          && evidenceLedger.has(item.evidence_id)
        ));
        const nextLedger = {};
        for (const evidenceId of new Set([...closureIds, ...nextCertificates.map(item => item.evidence_id)])) {
          const certificate = visualCertificates.get(visualCertificateKey(sourceId, evidenceId)) || null;
          const projected = projectedReviewLedgerItem(evidenceId, evidenceLedger.get(evidenceId), certificate);
          if (!projected) return evidenceId;
          nextLedger[evidenceId] = projected;
        }
        closureVisualCertificates = nextCertificates;
        closureReviewLedger = nextLedger;
        return "";
      };
      const closureVisualEvidence = () => closureVisualCertificates.map(certificate => {
        const page = visualAnchorPage(certificate.evidence_id);
        const record = page > 0 ? visualPageRecords.get(visualPageKey(sourceId, page))
          : [...visualPageRecords.values()].find(item => item.source_id === sourceId
            && item.evidence_id === certificate.evidence_id);
        const image = record?.status === "ready" ? visualPageImages.get(visualPageKey(sourceId, record.page)) : null;
        if (!image) throw new Error("visual_source_image_unavailable");
        const targets = [...certificate.supported_obligation_ids, ...certificate.unresolved_obligation_ids];
        const context = visualAnchorContext(record, certificate.evidence_id, targets);
        // Audit the certificate's original bindings, not the permissions for a new visual call.
        return {source_id: sourceId, evidence_id: certificate.evidence_id, image,
          context: {...context, obligation_ids: targets}};
      });
      const projectionFailureId = refreshClosureProjection();
      if (projectionFailureId) {
        return errorResult(
          "closure_review_evidence_item_too_large",
          "Select a smaller atomic child evidence id or resolve explicit visual evidence before closing the request ledger.",
          { evidence_ids: [projectionFailureId] },
        );
      }
      let closureInput;
      let closureReviewResult;
      const closureReviewContext = (result, input = closureInput) => ({
        scopePlan, evidenceLedger: input.evidenceLedger,
        visualCertificates: result?.visualCertificates
          ?? (input.visualCertificates?.length === 0 ? [] : undefined),
        visualRecoveryState: input.visualRecoveryState,
      });
      try {
        const programCertificationRequired = lateProgramCommitEnabled && !evidenceProgramCertified;
        const programCertificationOnly = programCertificationRequired;
        // Preserve the consumed recovery's diagnostic, not its prior verdict or authority.
        const recoveryDiagnosticUnits = !allowManualClosure && completedClosureRecovery?.closureReview
          && ["continue_document", "inspect_visual", "search_external"]
            .some((action) => completedClosureRecovery.actions.has(action))
          ? completedClosureRecovery.closureReview.units
            .filter((unit) => unit.valid === false && unit.gap_obligation_ids.length > 0)
            .map((unit) => ({
              request_unit: unit.request_unit,
              gap_obligation_ids: [...unit.gap_obligation_ids],
              support_boundary: unit.support_boundary,
              ...(unit.repair_evidence_ids ? {repair_evidence_ids: structuredClone(unit.repair_evidence_ids)} : {}),
            }))
          : [];
        closureInput = {
          requests: ensureRequestUnits(),
          scopePlan,
          evidenceLedger: closureReviewLedger,
          externalAuthority: activeExternalAuthority(),
          visualCertificates: closureVisualCertificates,
          visualEvidence: closureVisualEvidence(),
          coverageReceipts: coverageReceiptsForSource(inventoryCoverageBySource, sourceId),
          externalRequirementState,
          externalRecoveryState: activeExternalRecoveryState(),
          visualRecoveryState: activeVisualRecoveryState(sourceId, ctx),
          documentRecoveryState: activeDocumentRecoveryState(sourceId),
          recoveryDiagnostic: recoveryDiagnosticUnits.length ? { units: recoveryDiagnosticUnits } : null,
          priorClosureReview: !allowManualClosure && completedClosureRecovery?.actions?.has("revise_closure")
            ? completedClosureRecovery.closureReview : null,
          priorClosure: !allowManualClosure && completedClosureRecovery?.actions?.has("revise_closure")
            ? completedClosureRecovery.priorClosure : null,
          researchStrategy: plannedResearchStrategy || "parent",
          programCertificationRequired,
          programCertificationOnly,
          visualPolicyRecheckAllowed: !visualPolicyRecheckUsed && !allowManualClosure
            && !programCertificationRequired && !activeEvidenceResolverIdentity,
        };
        if (!allowManualClosure && resolverClosureEnabled && activeEvidenceResolverIdentity) {
          {
            let initialResolverResult = activeEvidenceResolverResult;
            let resolverLedger = activeEvidenceResolverLedger;
            if (
              completedClosureRecovery?.actions?.has("continue_document")
              && typeof orchestrator.recoverDocumentEvidenceWithResolver === "function"
            ) {
              const recoveryLedger = resolverLedgerWithDocumentRecovery();
              if (!recoveryLedger || !completedClosureRecovery.closureReview) {
                throw new Error("evidence_resolver_document_recovery_ledger_invalid");
              }
              const recoveredResolution = await orchestrator.recoverDocumentEvidenceWithResolver(ctx, signal, {
                identity: activeEvidenceResolverIdentity,
                scopePlan,
                evidenceLedger: recoveryLedger,
                visualCertificates: [...visualCertificates.values()]
                  .filter((item) => item.source_id === sourceId && Object.hasOwn(recoveryLedger, item.evidence_id))
                  .map((item) => ({
                    evidence_id: item.evidence_id,
                    status: item.status,
                    supported_obligation_ids: [...item.supported_obligation_ids],
                    unresolved_obligation_ids: [...item.unresolved_obligation_ids],
                  })),
                externalAuthority: activeExternalAuthority(),
                acceptedExternalIds: activeAcceptedExternalIds(),
                audit: completedClosureRecovery.closureReview,
              });
              initialResolverResult = recoveredResolution;
              resolverLedger = recoveryLedger;
              activeEvidenceResolverResult = recoveredResolution;
              activeEvidenceResolverLedger = recoveryLedger;
              closureInput = {
                ...closureInput,
                documentRecoveryState: activeDocumentRecoveryState(sourceId),
              };
            }
            let resolverResult = initialResolverResult;
            if (
              !initialResolverResult?.closure
              || !Array.isArray(initialResolverResult?.evidence_dispositions)
              || !resolverLedger
              || typeof resolverLedger !== "object"
              || Array.isArray(resolverLedger)
            ) {
              throw new Error("evidence_resolver_closure_missing");
            }
            const resolverVisualCertificates = () => [...visualCertificates.values()]
              .filter((item) => item.source_id === sourceId && Object.hasOwn(resolverLedger, item.evidence_id))
              .map((item) => ({
                evidence_id: item.evidence_id,
                status: item.status,
                supported_obligation_ids: [...item.supported_obligation_ids],
                unresolved_obligation_ids: [...item.unresolved_obligation_ids],
              }));
            const resolverStages = [initialResolverResult];
            const auditStages = [];
            closure = validateEvidenceClosure(
              resolverResult?.closure,
              scopePlan,
              evidenceLedger,
              supportedVisualIds,
              activeAcceptedExternalIds(),
            );
            const auditResult = await orchestrator.reviewClosure(ctx, signal, {
              ...closureInput,
              closure,
              evidenceDispositions: resolverResult.evidence_dispositions,
            });
            auditStages.push(auditResult);
            let finalAuditResult = auditResult;
            let reviewedResolverClosure = validatedClosureReview(auditResult?.audit, closure, closureReviewContext(auditResult));
            const visualRecoveryRequired = (
              reviewedResolverClosure?.accepted === false
              && reviewedResolverClosure.units.some((unit) => unit.valid === false)
              && reviewedResolverClosure.units.every((unit) => (
                unit.valid === true || unit.recovery_action === "inspect_visual"
              ))
              && closureInput.visualRecoveryState?.recovery_available === true
              && typeof orchestrator.requestVisualRecoveryWithResolver === "function"
            );
            if (visualRecoveryRequired) {
              const recoveryStarted = performance.now();
              resolverVisualRecoveryUsed = true;
              let recoverySelection;
              try {
                recoverySelection = await selectRemainingVisualRecovery(orchestrator.requestVisualRecoveryWithResolver, ctx, signal, {
                  identity: activeEvidenceResolverIdentity,
                  evidenceLedger: resolverLedger,
                  visualCertificates: resolverVisualCertificates(),
                  externalAuthority: activeExternalAuthority(),
                  audit: finalAuditResult.audit,
                  allowedObligationsByEvidence: Object.fromEntries(Object.entries(visualRecoverySelectorBindings(sourceId,
                    finalAuditResult.audit.units.filter(unit => unit.valid === false && unit.recovery_action === "inspect_visual")
                      .flatMap(unit => unit.gap_obligation_ids))).filter(([id]) => Object.hasOwn(resolverLedger, id))),
                });
              } catch (error) {
                visualRecoveryFailure = error instanceof Error && /^[a-z][a-z0-9_]{0,79}$/.test(error.message)
                  ? error.message
                  : "evidence_resolver_visual_recovery_failed";
                if (visualRecoveryFailure !== "evidence_resolver_visual_recovery_invalid") throw error;
                recoverySelection = null;
              }
              if (!recoverySelection) {
                closureInput = {
                  ...closureInput,
                  visualRecoveryState: activeVisualRecoveryState(sourceId, ctx),
                };
                finalAuditResult = await orchestrator.reviewClosure(ctx, signal, {
                  ...closureInput,
                  closure,
                  evidenceDispositions: resolverResult.evidence_dispositions,
                });
                auditStages.push(finalAuditResult);
                reviewedResolverClosure = validatedClosureReview(finalAuditResult?.audit, closure, closureReviewContext(finalAuditResult));
              } else {
                resolverStages.push(recoverySelection);
                const recoveryRequests = Array.isArray(recoverySelection?.visual_requests)
                  ? recoverySelection.visual_requests
                  : [];
                if (!recoveryRequests.length) throw new Error("evidence_resolver_visual_recovery_invalid");
                const visualRecoveryResult = await executeProgramVisualRequests(
                  sourceId,
                  recoveryRequests,
                  signal,
                  ctx,
                );
                if (visualRecoveryResult?.ok !== true) {
                  const failure = typeof visualRecoveryResult?.details?.error === "string"
                    && /^[a-z][a-z0-9_]{0,79}$/.test(visualRecoveryResult.details.error)
                    ? visualRecoveryResult.details.error
                    : "evidence_resolver_visual_recovery_failed";
                  visualRecoveryFailure = failure;
                  throw new Error(failure);
                }
                visualRecoveryFailure = "";
                automaticVisualRecovery = {
                  evidence_ids: [...visualRecoveryResult.evidence_ids],
                  certificates: [...visualRecoveryResult.certificates],
                  scout: visualRecoveryResult.scout,
                  duration_ms: Math.max(0, Math.round(performance.now() - recoveryStarted)),
                };
                const recoveryProjectionFailureId = refreshClosureProjection();
                if (recoveryProjectionFailureId) throw new Error("closure_review_evidence_item_too_large");
                closureInput = {
                  ...closureInput,
                  evidenceLedger: closureReviewLedger,
                  visualCertificates: closureVisualCertificates,
                  visualEvidence: closureVisualEvidence(),
                  visualRecoveryState: activeVisualRecoveryState(sourceId, ctx),
                };
                const recoveredResolution = await orchestrator.closeEvidenceWithResolver(ctx, signal, {
                  identity: activeEvidenceResolverIdentity,
                  scopePlan,
                  evidenceLedger: resolverLedger,
                  visualCertificates: resolverVisualCertificates(),
                  externalAuthority: activeExternalAuthority(),
                  acceptedExternalIds: activeAcceptedExternalIds(),
                });
                resolverStages.push(recoveredResolution);
                resolverResult = recoveredResolution;
                closure = validateEvidenceClosure(
                  resolverResult?.closure,
                  scopePlan,
                  evidenceLedger,
                  supportedVisualIds,
                  activeAcceptedExternalIds(),
                );
                finalAuditResult = await orchestrator.reviewClosure(ctx, signal, {
                  ...closureInput,
                  closure,
                  evidenceDispositions: resolverResult.evidence_dispositions,
                });
                auditStages.push(finalAuditResult);
                reviewedResolverClosure = validatedClosureReview(finalAuditResult?.audit, closure, closureReviewContext(finalAuditResult));
              }
            }
            const dispositionRevisionRequired = (
              reviewedResolverClosure?.accepted === false
              && reviewedResolverClosure.units.some((unit) => unit.valid === false)
              && reviewedResolverClosure.units.every((unit) => (
                unit.valid === true || unit.recovery_action === "revise_closure"
              ))
              && typeof orchestrator.reviseEvidenceClosureWithResolver === "function"
            );
            let revisionResult = null;
            if (dispositionRevisionRequired) {
              revisionResult = await orchestrator.reviseEvidenceClosureWithResolver(ctx, signal, {
                identity: activeEvidenceResolverIdentity,
                scopePlan,
                evidenceLedger: resolverLedger,
                visualCertificates: resolverVisualCertificates(),
                externalAuthority: activeExternalAuthority(),
                acceptedExternalIds: activeAcceptedExternalIds(),
                audit: finalAuditResult.audit,
              });
              resolverStages.push(revisionResult);
              resolverResult = revisionResult;
              closure = validateEvidenceClosure(
                revisionResult?.closure,
                scopePlan,
                evidenceLedger,
                supportedVisualIds,
                activeAcceptedExternalIds(),
              );
              finalAuditResult = await orchestrator.reviewClosure(ctx, signal, {
                ...closureInput,
                closure,
                evidenceDispositions: revisionResult.evidence_dispositions,
              });
              auditStages.push(finalAuditResult);
            }
            closureReviewResult = {
              closure,
              audit: finalAuditResult?.audit,
              ...(finalAuditResult?.visualCertificates ? {visualCertificates: finalAuditResult.visualCertificates} : {}),
              generation: Number.isInteger(finalAuditResult?.generation) ? finalAuditResult.generation : 0,
              events: [...resolverStages, ...auditStages]
                .flatMap((item) => Array.isArray(item?.events) ? item.events.slice(0, 4) : [])
                .slice(0, 24),
              usage: {
                resolver: initialResolverResult?.usage && typeof initialResolverResult.usage === "object"
                  ? initialResolverResult.usage
                  : {},
                initial_audit: auditResult?.usage && typeof auditResult.usage === "object"
                  ? auditResult.usage
                  : {},
                ...(automaticVisualRecovery.evidence_ids.length ? {
                  visual_recovery: {
                    evidence_ids: [...automaticVisualRecovery.evidence_ids],
                    duration_ms: automaticVisualRecovery.duration_ms,
                  },
                } : {}),
                ...(revisionResult?.usage && typeof revisionResult.usage === "object"
                  ? { revision: revisionResult.usage }
                  : {}),
                audit: finalAuditResult?.usage && typeof finalAuditResult.usage === "object"
                  ? finalAuditResult.usage
                  : {},
              },
              duration_ms: (
                resolverStages.reduce((total, item) => (
                  total + (Number.isInteger(item?.duration_ms) ? Math.max(0, item.duration_ms) : 0)
                ), 0)
                + auditStages.reduce((total, item) => (
                  total + (Number.isInteger(item?.duration_ms) ? Math.max(0, item.duration_ms) : 0)
                ), 0)
                + automaticVisualRecovery.duration_ms
              ),
            };
          }
        } else {
          closureReviewResult = allowManualClosure
            ? await orchestrator.reviewClosure(ctx, signal, { ...closureInput, closure })
            : await orchestrator.certifyClosure(ctx, signal, closureInput);
        }
        if (!allowManualClosure && programCertificationRequired) {
          if (closureReviewResult?.program_only !== true) throw new Error("evidence_program_certificate_invalid");
          const certificate = applyProgramCertificate(closureReviewResult, ctx);
          if (!certificate.ok) throw new Error(certificate.error);
          const requiredRecovery = requiredRecoveryGate();
          if (requiredRecovery) return requiredRecovery;
          closureInput = {
            ...closureInput,
            scopePlan,
            externalRequirementState,
            externalRecoveryState: activeExternalRecoveryState(),
            visualRecoveryState: activeVisualRecoveryState(sourceId, ctx),
            programCertificationRequired: false,
            programCertificationOnly: false,
            visualPolicyRecheckAllowed: !visualPolicyRecheckUsed && !activeEvidenceResolverIdentity,
          };
          closureReviewResult = await orchestrator.certifyClosure(ctx, signal, closureInput);
        }
        let permissionTargets = closureReviewResult?.visual_permission_request || [];
        const terminalPermissionCheck = !permissionTargets.length
          && closureInput.visualPolicyRecheckAllowed
          && closureReviewResult?.audit?.accepted === true
          && closureInput.documentRecoveryState?.recovery_available !== true
          && closureInput.visualRecoveryState?.recovery_available === true;
        if (terminalPermissionCheck) {
          const externalIds = new Set(allExternalEvidenceFocus().flatMap(unit => unit.obligations.map(item => item.id)));
          permissionTargets = (closureReviewResult.closure?.units || []).flatMap((unit, index) => {
            const plan = scopePlan[index];
            const authorized = [...plan.visual_policy.required_obligation_ids,
              ...plan.visual_policy.conditional_obligation_ids];
            return unit.state !== "closed"
              ? (unit.unresolved_obligation_ids || []).filter(id => !authorized.includes(id) && !externalIds.has(id)) : [];
          });
        }
        if (permissionTargets.length) {
          if (!closureInput.visualPolicyRecheckAllowed || evidenceClosure
            || closureInput.visualRecoveryState?.recovery_available !== true) {
            throw new Error("visual_permission_recheck_not_available");
          }
          // The closure can propose recovery; only the fresh capability certifier grants it.
          // Recheck shared derivation premises together before any page is inspected.
          // Otherwise one exact formula can be authorized for a step but not its definition.
          const generation = artifactGenerationsBySource.get(sourceId);
          const imageEligibleIds = visualizableEvidenceIds(evidenceLedger);
          const recoveryContext = {
            gap_obligation_ids: [...permissionTargets],
            anchors: [...evidenceLedger].filter(([id, item]) => (
              observedEvidenceIdsBySource.get(sourceId)?.has(id)
              && item.text_available === false && imageEligibleIds.has(id)
            )).map(([id, item]) => ({
              evidence_id: id,
              source_id: sourceId,
              ...(generation ? { generation } : {}),
              pages: [...new Set([...(Array.isArray(item.pages) ? item.pages : []), item.page, item.page_no]
                .filter(page => Number.isInteger(page) && page > 0 && page <= 1_000_000))]
                .slice(0, MAX_VISUAL_PAGE_FETCHES),
              text_available: false,
              visual_available: true,
            })).filter(item => item.pages.length > 0).slice(0, MAX_VISUAL_CERTIFICATES),
            recovery_available: closureInput.visualRecoveryState?.recovery_available === true,
          };
          permissionTargets = scopePlan.flatMap(unit => relatedObligationIds(unit, permissionTargets)
            .filter(id => !unit.visual_policy.required_obligation_ids.includes(id)
              && !unit.visual_policy.conditional_obligation_ids.includes(id)));
          visualPolicyRecheckUsed = true;
          closureInput.visualPolicyRecheckAllowed = false;
          const permission = await orchestrator.certifyVisualRecovery(ctx, signal, {
            requests: ensureRequestUnits(), scopePlan, obligationIds: permissionTargets, recoveryContext,
          });
          const approved = new Set(permission.approved_obligation_ids);
          const nextScope = scopePlan.map(unit => {
            const additions = unit.obligations.map(item => item.id).filter(id => approved.has(id));
            return additions.length ? {
              ...unit, capabilities: { ...unit.capabilities, visual: true },
              visual_policy: { ...unit.visual_policy,
                conditional_obligation_ids: [...new Set([...unit.visual_policy.conditional_obligation_ids, ...additions])],
              },
            } : unit;
          });
          if (approved.size) {
            const nextProgram = compileEvidenceProgram(nextScope);
            const adopted = evidenceProgramRuntime.adoptVisualAuthorization(nextProgram);
            if (!adopted.ok) throw new Error(adopted.error);
            scopePlan = nextScope;
            evidenceProgram = nextProgram;
            closureInput.scopePlan = scopePlan;
          }
          const proposal = closureReviewResult;
          const recertify = !terminalPermissionCheck && permission.denied_obligation_ids
            .some(id => recoveryContext.gap_obligation_ids.includes(id));
          if (recertify) {
            closureReviewResult = await orchestrator.certifyClosure(ctx, signal, closureInput);
          }
          closureReviewResult = {
            ...closureReviewResult, visual_permission_request: [],
            duration_ms: (proposal.duration_ms || 0) + (permission.duration_ms || 0)
              + (recertify ? closureReviewResult.duration_ms || 0 : 0),
            usage: { ...closureReviewResult.usage, visual_permission: permission.usage },
          };
          if (terminalPermissionCheck && approved.size) {
            closureReviewResult.audit = {
              ...closureReviewResult.audit, accepted: false,
              units: closureReviewResult.audit.units.map(unit => {
                const gaps = scopePlan[unit.request_unit].obligations.map(item => item.id).filter(id => approved.has(id));
                return gaps.length ? { ...unit, valid: false, issue: "visual_support_missing",
                  recovery_action: "inspect_visual", gap_obligation_ids: gaps } : unit;
              }),
            };
          }
        }
        if (terminalPermissionCheck && !permissionTargets.length) {
          const supported = supportedVisualObligationIds(sourceId);
          const gaps = (closureReviewResult.closure?.units || []).map((unit, index) => (
            unit.state === "closed" ? [] : (unit.unresolved_obligation_ids || []).filter((id) => (
              scopePlan[index].visual_policy.conditional_obligation_ids.includes(id) && !supported.has(id)
            ))
          ));
          if (gaps.some((ids) => ids.length)) {
            closureReviewResult.audit = {
              ...closureReviewResult.audit, accepted: false,
              units: closureReviewResult.audit.units.map((unit) => (
                gaps[unit.request_unit]?.length ? { ...unit, valid: false, issue: "visual_support_missing",
                  recovery_action: "inspect_visual", gap_obligation_ids: gaps[unit.request_unit] } : unit
              )),
            };
          }
        }
        if (!allowManualClosure) {
          closure = validateEvidenceClosure(
            closureReviewResult?.closure,
            scopePlan,
            evidenceLedger,
            supportedVisualIds,
            activeAcceptedExternalIds(),
          );
        }
      } catch (error) {
        closureReviewerFailures += 1;
        const failureStage = error instanceof Error && /^[a-z][a-z0-9_]{0,79}$/.test(error.message)
          ? error.message
          : "closure_certifier_runtime_failed";
        if (signal?.aborted || failureStage !== "pi_child_provider_unavailable") {
          closureReviewerFailures = MAX_CLOSURE_REVIEWER_FAILURES;
        }
        return errorResult(
          allowManualClosure ? "closure_reviewer_failed" : "closure_certifier_failed",
          allowManualClosure
            ? "The independent pre-draft closure reviewer could not complete its audit."
            : "The independent pre-draft closure certifier could not construct and audit the bounded request ledger.",
          {
            retry_available: closureReviewerFailures < MAX_CLOSURE_REVIEWER_FAILURES,
            failure_stage: failureStage,
            ...(error?.schemaIssue ? { schema_issue: {
              ...error.schemaIssue,
              field: error.schemaIssue.path?.join(".") || "root",
            } } : {}),
            ...(error?.validationIssue ? { validation_issue: error.validationIssue } : {}),
          },
        );
      }
      let reviewedClosure = validatedClosureReview(closureReviewResult?.audit, closure, closureReviewContext(closureReviewResult));
      if (!reviewedClosure) {
        closureReviewerFailures += 1;
        return errorResult(
          "closure_review_result_invalid",
          "The independent closure reviewer returned an invalid bounded audit.",
          { retry_available: closureReviewerFailures < MAX_CLOSURE_REVIEWER_FAILURES },
        );
      }
      let checkedVisualCertificates = null;
      if (closureVisualCertificates.length && Array.isArray(closureReviewResult.visualCertificates)) {
        if (invalidArtifactSources.has(sourceId)) {
          return errorResult("source_generation_changed", "The source parser generation changed during the audit; this request's evidence cannot enter closure.");
        }
        const targets = closureVisualCertificates.map(item => ({evidence_id: item.evidence_id,
          obligation_ids: [...item.supported_obligation_ids, ...item.unresolved_obligation_ids]}));
        const checked = closureReviewResult.visualCertificates;
        checkedVisualCertificates = checked.every(item => item.source_id === sourceId)
          ? boundedVisualScoutCertificates({items: checked}, sourceId, targets, closureReviewResult, true) : null;
        if (!checkedVisualCertificates) {
          return errorResult("visual_source_audit_invalid", "The closure is missing exact original-source verification.");
        }
        // A rejected closure cannot erase observed source negatives before recovery.
        for (const certificate of checkedVisualCertificates) {
          const key = visualCertificateKey(sourceId, certificate.evidence_id);
          certificate.attestation = {...visualCertificates.get(key).attestation,
            source_review_role: "closure", source_review_generation: closureReviewResult.generation};
          visualCertificates.set(key, certificate);
        }
        const projectionError = refreshClosureProjection();
        if (projectionError) return errorResult("closure_review_evidence_item_too_large", "The checked evidence exceeds its bounded projection.");
      }
      reviewedClosure = requireRecoverableDirectClosureWork(
        reviewedClosure,
        closure,
        scopePlan,
        {
          documentRecoveryState: closureInput.documentRecoveryState,
          visualRecoveryState: closureInput.visualRecoveryState,
          externalRecoveryState: closureInput.externalRecoveryState,
        },
      );
      closureReviewAttempts += 1;
      closureReviewerFailures = 0;
      let reviewer = {
        role: allowManualClosure ? "closure_reviewer" : "closure_certifier",
        generation: Number.isInteger(closureReviewResult?.generation) ? closureReviewResult.generation : 0,
        duration_ms: Number.isInteger(closureReviewResult?.duration_ms) ? Math.max(0, closureReviewResult.duration_ms) : 0,
        events: Array.isArray(closureReviewResult?.events) ? closureReviewResult.events.slice(0, 12) : [],
        usage: closureReviewResult?.usage && typeof closureReviewResult.usage === "object" ? closureReviewResult.usage : {},
      };
      if (!reviewedClosure.accepted) {
        const nextRecovery = nextClosureRecoveryAction(reviewedClosure);
        const recoveryActions = new Set(nextRecovery ? [nextRecovery] : []);
        const stateOnlyFinalCorrection = (
          allowManualClosure
          &&
          closureReviewAttempts === 2
          && recoveryActions.size === 1
          && recoveryActions.has("revise_closure")
        );
        const retryAvailable = allowManualClosure
          ? closureReviewAttempts < 2 || stateOnlyFinalCorrection
          : true;
        const correctionAvailable = allowManualClosure || !closureCorrectionUsed;
        const externalRecoveryObligationIds = new Set(
          reviewedClosure.units
            .filter((unit) => unit.recovery_action === "search_external")
            .flatMap((unit) => unit.gap_obligation_ids || []),
        );
        const externalRetryArmed = retryAvailable && recoveryActions.has("search_external")
          ? externalSources.requestRecovery([...externalRecoveryObligationIds])
          : false;
        const exhaustedRecoveryState = activeExternalRecoveryState();
        const terminalExternalRecoveryState = allowManualClosure
          ? closureBudgetTerminalRecoveryState(exhaustedRecoveryState, closureReviewAttempts)
          : exhaustedRecoveryState;
        const visualRecoveryUnits = (recoveryActions.has("inspect_visual") ? reviewedClosure.units : [])
          .filter((unit) => unit.recovery_action === "inspect_visual")
          .map((unit) => unit.request_unit);
        const visualRecoveryObligationIds = new Set(
          reviewedClosure.units
            .filter((unit) => unit.recovery_action === "inspect_visual")
            .flatMap((unit) => unit.gap_obligation_ids || []),
        );
        let visualRetryArmed = false;
        if (
          retryAvailable
          && visualRecoveryUnits.length
          && closureInput.visualRecoveryState?.recovery_available === true
        ) {
          const authorization = evidenceProgramRuntime.authorizeRecovery("inspect_visual", visualRecoveryUnits);
          if (!authorization.ok) {
            return errorResult(
              authorization.error,
              "The bounded Evidence Program could not authorize the exact visual-recovery request units certified by closure review.",
              { operation: "inspect_visual" },
            );
          }
          visualRetryArmed = true;
        }
        const unavailableExternalRecovery = (
          recoveryActions.has("search_external")
          && !externalRetryArmed
          && terminalExternalRecoveryState.recovery_available === false
        );
        const unavailableVisualRecovery = (
          recoveryActions.has("inspect_visual")
          && !visualRetryArmed
          && closureInput.visualRecoveryState?.recovery_available === false
        );
        const documentRetryArmed = (
          retryAvailable
          && recoveryActions.has("continue_document")
          && (
            closureInput.documentRecoveryState === null
            || closureInput.documentRecoveryState?.recovery_available === true
          )
        );
        const unavailableDocumentRecovery = (
          recoveryActions.has("continue_document")
          && !documentRetryArmed
          && closureInput.documentRecoveryState?.recovery_available === false
        );
        const otherRecoveryAvailable = retryAvailable && [...recoveryActions].some((action) => (
          (action === "continue_document" && documentRetryArmed)
          || (action === "revise_closure" && correctionAvailable)
          || (action === "search_external" && externalRetryArmed)
          || (action === "inspect_visual" && visualRetryArmed)
        ));
        if (
          !allowManualClosure
          && (unavailableExternalRecovery || unavailableVisualRecovery || unavailableDocumentRecovery)
          && !otherRecoveryAvailable
        ) {
          let exhaustedReviewResult;
          try {
            exhaustedReviewResult = await orchestrator.certifyClosure(ctx, signal, {
              ...closureInput,
              externalRequirementState: activeExternalRequirementState(),
              externalRecoveryState: terminalExternalRecoveryState,
              visualRecoveryState: closureInput.visualRecoveryState,
              documentRecoveryState: closureInput.documentRecoveryState,
            });
            closure = validateEvidenceClosure(
              exhaustedReviewResult?.closure,
              scopePlan,
              evidenceLedger,
              supportedVisualIds,
              activeAcceptedExternalIds(),
            );
          } catch (error) {
            closureReviewerFailures += 1;
            const failureStage = error instanceof Error && /^[a-z][a-z0-9_]{0,79}$/.test(error.message)
              ? error.message
              : "closure_exhaustion_certifier_failed";
            return errorResult(
              "closure_certifier_failed",
              "The independent closure certifier could not audit the final exhausted evidence boundary.",
              {
                retry_available: false,
                failure_stage: failureStage,
              },
            );
          }
          let exhaustedReview = validatedClosureReview(exhaustedReviewResult?.audit, closure,
            closureReviewContext(exhaustedReviewResult));
          if (!exhaustedReview) {
            closureReviewerFailures += 1;
            return errorResult(
              "closure_review_result_invalid",
              "The independent closure certifier returned an invalid exhausted-boundary audit.",
              { retry_available: false },
            );
          }
          exhaustedReview = requireRecoverableDirectClosureWork(
            exhaustedReview,
            closure,
            scopePlan,
            {
              documentRecoveryState: closureInput.documentRecoveryState,
              visualRecoveryState: closureInput.visualRecoveryState,
              externalRecoveryState: terminalExternalRecoveryState,
            },
          );
          closureReviewAttempts += 1;
          closureReviewerFailures = 0;
          closureReviewResult = exhaustedReviewResult;
          reviewedClosure = exhaustedReview;
          reviewer = {
            role: "closure_certifier",
            generation: Number.isInteger(exhaustedReviewResult?.generation) ? exhaustedReviewResult.generation : 0,
            duration_ms: Number.isInteger(exhaustedReviewResult?.duration_ms) ? Math.max(0, exhaustedReviewResult.duration_ms) : 0,
            events: Array.isArray(exhaustedReviewResult?.events) ? exhaustedReviewResult.events.slice(0, 12) : [],
            usage: exhaustedReviewResult?.usage && typeof exhaustedReviewResult.usage === "object"
              ? exhaustedReviewResult.usage
              : {},
          };
          pendingClosureRecovery = null;
          externalRecoveryPending = false;
          visualRecoveryPending = false;
        }
        if (!reviewedClosure.accepted) {
          if (recoveryActions.has("search_external") && !externalRetryArmed) {
            closureReviewTerminal = true;
            orchestrator.releaseClosureController?.();
            return errorResult(
              "external_support_recovery_exhausted",
              "The bounded outside-source path cannot perform the semantic recovery requested by the closure audit.",
              { closure_review: reviewedClosure, retry_available: false },
            );
          }
          if (recoveryActions.has("inspect_visual") && !visualRetryArmed) {
            closureReviewTerminal = true;
            orchestrator.releaseClosureController?.();
            return errorResult(
              "visual_support_recovery_exhausted",
              "The bounded page-evidence path cannot perform the exact visual recovery requested by the closure audit.",
              {
                closure_review: reviewedClosure,
                retry_available: false,
                visual_recovery: closureInput.visualRecoveryState,
              },
            );
          }
          if (recoveryActions.has("continue_document") && !documentRetryArmed) {
            closureReviewTerminal = true;
            orchestrator.releaseClosureController?.();
            return errorResult(
              "document_support_recovery_exhausted",
              "The bounded source-order document path cannot perform another recovery requested by the closure audit.",
              {
                closure_review: reviewedClosure,
                retry_available: false,
                document_recovery: closureInput.documentRecoveryState,
              },
            );
          }
          const pendingRecoveryActions = new Set([...recoveryActions].filter((action) => (
            (action === "continue_document" && documentRetryArmed)
            || (action === "revise_closure" && correctionAvailable)
            || (action === "search_external" && externalRetryArmed)
            || (action === "inspect_visual" && visualRetryArmed)
          )));
          if (retryAvailable && pendingRecoveryActions.size) {
            pendingClosureRecovery = {
              actions: pendingRecoveryActions,
              closureReview: reviewedClosure,
              priorClosure: structuredClone(closure),
              rejectedClosure: allowManualClosure ? JSON.stringify(closure.units) : "",
              documentIds: new Set([...evidenceLedger.keys()].filter((id) => STRUCTURE_ID_RE.test(id))),
              visualIds: new Set(
                [...visualCertificates.values()]
                  .filter((item) => visualCertificateHasSupport(item))
                  .map((item) => item.evidence_id),
              ),
              visualRequestUnits: new Set(visualRecoveryUnits),
              visualObligationIds: visualRecoveryObligationIds,
              visualProgress: visualRecoveryProgress(sourceId, visualRecoveryObligationIds),
              externalIds: externalSources.acceptedSourceIds(),
              externalObligationIds: externalRecoveryObligationIds,
              externalSnapshot: activeExternalSnapshot(),
              externalFailureCount: externalFailures.length,
              coverageReceipts: coverageReceiptsForSource(inventoryCoverageBySource, sourceId),
            };
            externalRecoveryPending = externalRetryArmed;
            visualRecoveryPending = visualRetryArmed;
            activateToolPhase(ctx, researchToolNames());
          } else {
            pendingClosureRecovery = null;
            externalRecoveryPending = false;
            visualRecoveryPending = false;
            closureReviewTerminal = true;
            orchestrator.releaseClosureController?.();
          }
          return errorResult(
            "evidence_closure_semantic_rejected",
            allowManualClosure
              ? "Revise the closure or perform only the bounded recovery named by its independent semantic audit before retrying."
              : "Perform only the bounded evidence recovery named by the independent closure certificate before retrying.",
            {
              closure: {
                units: closure.units.map((unit) => ({
                  request_unit: unit.request_unit,
                  state: unit.state,
                  unresolved_obligation_ids: unit.unresolved_obligation_ids,
                })),
              },
              closure_review: reviewedClosure,
              recovery_actions: [...pendingRecoveryActions],
              retry_available: retryAvailable && pendingRecoveryActions.size > 0,
              reviewer,
              ...(externalRetryArmed ? { external_recovery: requiredExternalRecovery(activeExternalSnapshot()) } : {}),
              ...(visualRetryArmed ? { visual_recovery: closureInput.visualRecoveryState } : {}),
              ...(documentRetryArmed ? { document_recovery: closureInput.documentRecoveryState } : {}),
            },
          );
        }
      }
      if (invalidArtifactSources.has(sourceId)) {
        return errorResult("source_generation_changed", "The source parser generation changed during the audit; this request's evidence cannot enter closure.");
      }
      if (closureVisualCertificates.length) {
        const replacements = checkedVisualCertificates;
        if (!replacements) {
          return errorResult("visual_source_audit_invalid", "The accepted closure is missing exact original-source verification.");
        }
        const checkedIds = new Set(replacements.filter(visualCertificateHasSupport).map(item => item.evidence_id));
        let checkedClosure;
        try {
          checkedClosure = validateEvidenceClosure(closure, scopePlan, evidenceLedger, checkedIds, activeAcceptedExternalIds());
        } catch {
          return errorResult("visual_source_closure_invalid", "The closure does not match its source-verified visual support.");
        }
        closure = checkedClosure;
      }
      externalSources.settleRecovery();
      const visualUsed = closure.units.some((unit) => unit.visual_ids.length > 0);
      const externalUsed = closure.units.some((unit) => unit.external_ids.length > 0);
      const closeResult = evidenceProgramRuntime.prepareClose({
        visualUsed,
        externalUsed,
        ...(visualGaps.length && visualRequirementState.recovery_available === false
          ? { visualDisposition: "unavailable" }
          : {}),
      });
      if (!closeResult.ok) {
        return errorResult(closeResult.error, "Use any evidence operation claimed by the closure before closing the canonical transaction.", { operation: closeResult.operation });
      }
      if (compositionHandoffNonce) {
        const composer = resolverClosureEnabled ? orchestrator.takeEvidenceComposer?.() : null;
        const closureGeneration = artifactGenerationsBySource.get(sourceId);
        const capsuleStored = storeCompositionCapsule(compositionHandoffNonce, {
          version: 1,
          source_id: sourceId,
          artifact_generation: artifactGenerationsBySource.get(sourceId) || "",
          request_units: ensureRequestUnits(),
          scope_plan: scopePlan,
          closure,
          closure_review: reviewedClosure,
          evidence_ledger: closureReviewLedger,
          visual_recovery_state: closureInput.visualRecoveryState,
          visual_certificates: closureVisualCertificates,
          external_authority: activeExternalAuthority(),
          accepted_external_ids: [...activeAcceptedExternalIds()],
          external_snapshot: activeExternalSnapshot(),
          external_failures: [...externalFailures],
          experience_context: experienceContexts.get(sourceId) || null,
          completion_context: trustedCompletionContext,
        }, composer, () => !invalidArtifactSources.has(sourceId)
          && artifactGenerationsBySource.get(sourceId) === closureGeneration);
        if (!capsuleStored) {
          composer?.dispose();
          return errorResult(
            "composition_handoff_unavailable",
            "The bounded accepted closure could not be armed for the fresh Parent composition session.",
          );
        }
      }
      evidenceClosure = closure;
      evidenceClosureReview = reviewedClosure;
      pendingClosureRecovery = null;
      externalRecoveryPending = false;
      visualRecoveryPending = false;
      compositionHandoffArmed = true;
      compositionSessionReady = false;
      compositionPacketIssued = false;
      compositionPacket = null;
      clearActiveEvidenceResolver();
      orchestrator.releaseClosureController?.();
      return textResult({
        ok: true,
        accepted: true,
        composition_handoff_required: true,
        states: closure.units.map((unit) => ({
          request_unit: unit.request_unit,
          state: unit.state,
          unresolved_obligation_ids: [...unit.unresolved_obligation_ids],
        })),
        closed_unit_indexes: closure.closed_unit_indexes,
        closure_review: reviewedClosure,
        reviewer,
        ...(automaticVisualRecovery.evidence_ids.length ? {
          automatic_visual_recovery: {
            evidence_ids: [...automaticVisualRecovery.evidence_ids],
            certificates: [...automaticVisualRecovery.certificates],
            duration_ms: automaticVisualRecovery.duration_ms,
          },
        } : {}),
      });
    },
  };
  async function closeEvidenceWithRecovery(params, signal, ctx, report) {
    signal?.throwIfAborted();
    if (closureReviewInFlight) {
      return errorResult("evidence_closure_in_progress", "Wait for the dispatched closure review before starting another evidence operation.");
    }
    const owner = Symbol();
    closureReviewInFlight = owner;
    try {
      const result = await closeEvidenceSpec.run(params, signal, ctx, report);
      const payload = result?.details;
      if (!signal?.aborted && payload?.ok === false && payload.retry_available === true
        && ["closure_certifier_failed", "closure_reviewer_failed", "closure_review_result_invalid"].includes(payload.error)) {
        // Both entry paths consume the same existing failure budget and retain the exact ledger.
        return await closeEvidenceSpec.run(params, signal, ctx, report);
      }
      return result;
    } finally {
      if (closureReviewInFlight === owner) closureReviewInFlight = null;
    }
  }
  register(pi, { ...closeEvidenceSpec, run: closeEvidenceWithRecovery });

  register(pi, {
    name: "docpin_composition_packet",
    label: "DocPin composition packet",
    description: "Read the immutable accepted closure as one bounded request-scoped ledger after the launcher starts a fresh Parent composition session.",
    parameters: { type: "object", properties: {}, additionalProperties: false },
    async run(_params, _signal, _ctx, report) {
      if (!enforceEvidenceProgram) {
        compositionPacketIssued = true;
        return textResult({ ok: true, phase: "composition", request_units: ensureRequestUnits(), evidence_ledger: {} });
      }
      if (!evidenceClosure || evidenceClosureReview?.accepted !== true) {
        return errorResult("evidence_closure_required", "Accept the independent Evidence Closure audit before composing an answer.");
      }
      if (!compositionSessionReady) {
        return errorResult("composition_handoff_required", "Wait for the launcher to start the fresh Parent composition session.");
      }
      if (compositionPacketIssued) {
        return errorResult("composition_packet_already_issued", "Use the immutable composition packet already returned in this Parent session.");
      }
      const sourceIds = [...structurallyInspectedSources];
      if (sourceIds.length !== 1) {
        return errorResult("composition_source_invalid", "The accepted closure is not bound to exactly one active source.");
      }
      const sourceId = sourceIds[0];
      report?.("drafting", liveScopeTargets("Preparing accepted evidence", { phase: "drafting", closure: evidenceClosure }));
      const packetIds = [...new Set(evidenceClosure.units.flatMap((unit) => [
        ...unit.document_ids,
        ...unit.external_ids,
      ]))];
      const visualIds = new Set(evidenceClosure.units.flatMap((unit) => unit.visual_ids));
      const packetVisualCertificates = [...visualCertificates.values()].filter((item) => (
        item.source_id === sourceId && visualCertificateHasSupport(item) && visualIds.has(item.evidence_id)
      ));
      const packetLedger = {};
      for (const evidenceId of packetIds) {
        const certificate = packetVisualCertificates.find((item) => item.evidence_id === evidenceId) || null;
        const projected = projectedReviewLedgerItem(evidenceId, evidenceLedger.get(evidenceId), certificate);
        if (!projected) {
          return errorResult(
            "composition_evidence_item_invalid",
            "The accepted closure contains an item that cannot enter the bounded composition ledger.",
            { evidence_ids: [evidenceId] },
          );
        }
        packetLedger[evidenceId] = projected;
      }
      const packet = {
        ok: true,
        phase: "composition",
        source_id: sourceId,
        request_units: ensureRequestUnits(),
        scope_plan: scopePlan,
        closure: evidenceClosure,
        closure_review: evidenceClosureReview,
        evidence_ledger: packetLedger,
        visual_certificates: packetVisualCertificates,
        external_authority: activeExternalAuthority(),
      };
      const encoded = JSON.stringify(packet);
      if (encoded.length > MAX_COMPOSITION_PACKET_CHARS || containsUnsafeJson(packet) || PRIVATE_LEDGER_RE.test(encoded)) {
        return errorResult(
          "composition_packet_too_large",
          "The closed ledger must use smaller atomic evidence items before answer composition.",
        );
      }
      compositionPacketIssued = true;
      compositionPacket = packet;
      const result = textResult(packet);
      // The delegated lifecycle Parent routes tools; only the Composer needs the ledger.
      if (evidenceDagV2Enabled) result.content = textResult({
        ok: true, phase: "composition", next_tool: "docpin_submit_draft", arguments: { compose: true },
      }).content;
      return result;
    },
  });

  register(pi, {
    name: "docpin_submit_draft",
    label: "DocPin submit draft",
    description: "Store one Parent-authored Evidence draft as uncited prose plus explicit fetched document/external ids. The extension renders adjacent citations deterministically before independent semantic review.",
    parameters: evidenceDagV2Enabled && enforceEvidenceProgram ? {
      type: "object",
      properties: {
        compose: {
          type: "boolean",
          enum: [true],
          description: "Request one minimal Pi Composer run over the already issued immutable packet.",
        },
      },
      required: ["compose"],
      additionalProperties: false,
    } : {
      type: "object",
      properties: {
        compose: {
          type: "boolean",
          enum: [true],
          description: "In Evidence DAG v2, request one minimal Pi Composer run over the already issued immutable packet. Do not send answer blocks from this session.",
        },
        blocks: {
          type: "array",
          description: "Each block is one independently auditable substantive claim: uncited prose in text plus explicit document_ids and external_ids from the immutable accepted closure ledger. Open or contested support remains insufficient; those ids may only ground the stated boundary or gap. Do not embed citation markers in text. A revision submits the complete replacement answer.",
          minItems: 0,
          maxItems: MAX_DRAFT_BLOCKS,
          items: {
            type: "object",
            properties: {
              text: { type: "string", minLength: 1, maxLength: MAX_CLAIM_TEXT_CHARS },
              request_unit: { type: "integer", minimum: 0, maximum: MAX_REQUEST_UNITS - 1 },
              obligation_ids: {
                type: "array",
                minItems: 1,
                maxItems: MAX_REQUEST_OBLIGATIONS,
                items: { type: "string", maxLength: 64 },
              },
              derivation_ids: {
                type: "array",
                maxItems: MAX_REQUEST_OBLIGATIONS,
                items: { type: "string", maxLength: 64 },
              },
              document_ids: { type: "array", minItems: 0, maxItems: MAX_DOCUMENT_CITATIONS, items: { type: "string" } },
              external_ids: { type: "array", maxItems: MAX_EXTERNAL_CITATIONS, items: { type: "string" } },
            },
            required: ["text", "request_unit", "obligation_ids", "derivation_ids", "document_ids", "external_ids"],
            additionalProperties: false,
          },
        },
        revision: {
          type: "object",
          description: "Required only for one complete replacement answer after a rejected semantic review.",
          properties: {
            review_id: { type: "string" },
          },
          required: ["review_id"],
          additionalProperties: false,
        },
      },
      required: ["blocks"],
      additionalProperties: false,
    },
    async run(params, signal, ctx, report) {
      if (enforceLifecycleGuards && acceptedReviewId) {
        return errorResult("finalization_required", "Finalize the already accepted draft before any replacement draft.");
      }
      if (enforceLifecycleGuards && draftSubmissions >= MAX_DRAFT_SUBMISSIONS) {
        return errorResult("draft_submission_limit", "Evidence allows one initial Parent draft and one revised draft per request.");
      }
      const composeRequested = params?.compose === true;
      let composerReceipt = null;
      let additionalContext = [];
      const rawRevision = composeRequested && latestRevisionContract
        ? { review_id: latestRevisionContract.review_id }
        : params?.revision;
      if (enforceLifecycleGuards && draftSubmissions === 0 && rawRevision !== undefined) {
        return errorResult("revision_manifest_unexpected", "The initial Parent draft cannot declare a revision manifest.");
      }
      if (enforceLifecycleGuards && draftSubmissions === 1 && !latestRevisionContract) {
        return errorResult("revision_contract_unavailable", "The rejected audit did not provide a valid bounded revision contract. Retry the Evidence request instead of rewriting the whole answer.");
      }
      if (enforceLifecycleGuards && draftSubmissions === 1 && latestRevisionContract) {
        if (rawRevision?.review_id !== latestRevisionContract.review_id) {
          return errorResult(
            "revision_manifest_required",
            "Bind the one complete replacement answer to the latest rejected semantic review.",
            { revision_contract: latestRevisionContract },
          );
        }
      }
      if (!scopePlan.length) {
        return errorResult("scope_plan_required", "Inspect inventory with a pre-research semantic scope plan before drafting an Evidence answer.");
      }
      if (enforceEvidenceProgram && !evidenceClosure) {
        return errorResult("evidence_closure_required", "Close every request unit against exact fetched evidence before drafting.");
      }
      if (enforceEvidenceProgram && !compositionSessionReady) {
        return errorResult("composition_handoff_required", "The research Parent must hand the accepted closure to a fresh Parent composition session before drafting.");
      }
      if (enforceEvidenceProgram && !compositionPacketIssued) {
        return errorResult("composition_packet_required", "Read the immutable accepted-closure composition packet before drafting.");
      }
      const isRevisionAttempt = enforceLifecycleGuards && draftSubmissions === 1 && latestRevisionContract;
      if (isRevisionAttempt) {
        if (enforceEvidenceProgram && !evidenceProgramRuntime?.isComplete("draft_answer")) {
          return errorResult(
            "evidence_program_step_not_ready",
            "A complete replacement revision must reuse the completed draft step from the immutable request-scoped Evidence Program.",
          );
        }
      } else {
        const draftProgramError = programStepError("draft_answer");
        if (draftProgramError) return draftProgramError;
      }
      const unfetchedCandidate = requiredExternalCandidateFetch(activeExternalSnapshot());
      if (unfetchedCandidate) {
        return errorResult(
          "external_candidate_fetch_required",
          "External search returned candidates. Fetch a viable observed candidate or exhaust the bounded fetch attempts before submitting the draft.",
          { recovery: unfetchedCandidate },
        );
      }
      const preDraftRecovery = preDraftExternalRecovery(activeExternalSnapshot());
      if (preDraftRecovery) {
        return errorResult(
          "external_support_recovery_required",
          "Complete the bounded external search/fetch step before submitting the draft.",
          { recovery: preDraftRecovery },
        );
      }
      if (externalRecoveryPending) {
        const recovery = requiredExternalRecovery(activeExternalSnapshot());
        if (recovery) {
          return errorResult(
            "external_support_recovery_required",
            "Complete the reviewer-required bounded external search/fetch step before submitting a replacement draft.",
            { recovery },
          );
        }
        externalRecoveryPending = false;
      }
      let revisionContext = null;
      if (enforceLifecycleGuards && draftSubmissions === 1 && latestRevisionContract) {
        const priorReview = reviews.get(latestRevisionContract.review_id);
        const priorDraft = priorReview ? drafts.get(priorReview.draftId) : null;
        if (!priorReview || !priorDraft) {
          return errorResult("revision_review_unknown", "The rejected draft is no longer available in this request.");
        }
        revisionContext = { priorReview, priorDraft };
      }
      let effectiveParams = params;
      if (evidenceDagV2Enabled && enforceEvidenceProgram) {
        if (
          !composeRequested
          || !params
          || typeof params !== "object"
          || Array.isArray(params)
          || Object.keys(params).some((key) => key !== "compose")
        ) {
          return errorResult(
            "minimal_composer_required",
            "Use the fresh minimal Pi Composer over the immutable composition packet; do not author answer blocks in the research or lifecycle session.",
          );
        }
        if (!compositionPacket) {
          return errorResult("composition_packet_required", "Read the immutable accepted-closure composition packet before invoking the minimal Pi Composer.");
        }
        if (typeof orchestrator.composeDraft !== "function") {
          return errorResult("minimal_composer_unavailable", "The minimal closed-ledger Pi Composer is unavailable.");
        }
        const revision = revisionContext ? {
          review_id: latestRevisionContract.review_id,
          targets: latestRevisionContract.targets,
          rejected_claims: latestRevisionContract.rejected_claims,
          citation_feedback: revisionContext.priorReview.rawAudit.citation_feedback || [],
          claim_feedback: revisionContext.priorReview.rawAudit.claim_feedback || [],
          explanation_feedback: revisionContext.priorReview.rawAudit.revision_targets
            .filter(target => target.defects?.length)
            .map(target => ({ request_unit: target.request_unit, defects: target.defects })),
          prior_blocks: revisionContext.priorDraft.blocks.map((block) => ({
            claim_id: block.claims[0].id,
            text: block.sourceText,
            request_unit: block.requestUnit,
            obligation_ids: block.obligationIds,
            derivation_ids: block.derivationIds,
            document_ids: block.documentIds,
            external_ids: block.externalIds,
          })),
        } : null;
        let composed;
        report?.("drafting", liveScopeTargets("", {
          phase: "drafting", closure: evidenceClosure, draft: revisionContext?.priorDraft, revision,
        }));
        try {
          composed = await orchestrator.composeDraft(ctx, signal, {
            packet: compositionPacket, revision, continuation: compositionContinuation,
            reviewerDisagreements: revisionContext?.priorReview.rawAudit.reviewer_disagreements || null,
          });
        } catch (error) {
          return errorResult(
            "minimal_composer_failed",
            "The minimal closed-ledger Pi Composer could not produce a valid bounded draft.",
            {
              failure_stage: safeComposerFailureStage(error),
              ...(error?.schemaIssue ? { failure_issue: error.schemaIssue } : {}),
              ...(error?.validationIssue?.invalid_block_indexes
                ? { failure_issue: { invalid_block_indexes: error.validationIssue.invalid_block_indexes } } : {}),
            },
          );
        }
        effectiveParams = {
          blocks: composed?.result?.blocks,
          ...(rawRevision ? { revision: rawRevision } : {}),
        };
        additionalContext = Array.isArray(composed?.additional_context) ? composed.additional_context : [];
        composerReceipt = {
          reused_resolver_session: Boolean(compositionContinuation),
          duration_ms: Number.isFinite(composed?.duration_ms) ? Math.max(0, Math.trunc(composed.duration_ms)) : 0,
        };
      } else if (composeRequested) {
        return errorResult("minimal_composer_disabled", "Submit explicit bounded answer blocks while Evidence DAG v2 is disabled.");
      }
      const rawBlocks = Array.isArray(effectiveParams?.blocks) ? effectiveParams.blocks : [];
      if (
        rawBlocks.length < 1
        || rawBlocks.length > MAX_DRAFT_BLOCKS
      ) {
        return errorResult("draft_invalid", "Submit a nonempty bounded answer draft for independent review.");
      }
      const submittedBlocks = [];
      for (const rawBlock of rawBlocks) {
        const text = typeof rawBlock?.text === "string" ? rawBlock.text.trim() : "";
        const mathStatus = renderedMathTextStatus(text);
        const requestUnit = rawBlock?.request_unit;
        const obligationIds = Array.isArray(rawBlock?.obligation_ids) ? rawBlock.obligation_ids : [];
        const derivationIds = Array.isArray(rawBlock?.derivation_ids) ? rawBlock.derivation_ids : [];
        const documentIds = Array.isArray(rawBlock?.document_ids) ? rawBlock.document_ids : [];
        const externalIds = Array.isArray(rawBlock?.external_ids) ? rawBlock.external_ids : [];
        if (
          !rawBlock
          || typeof rawBlock !== "object"
          || Array.isArray(rawBlock)
          || Object.keys(rawBlock).some((key) => !["text", "request_unit", "obligation_ids", "derivation_ids", "document_ids", "external_ids"].includes(key))
          || !text
          || text.length > MAX_CLAIM_TEXT_CHARS
          || !mathStatus.valid
          || orderedStructureIds(text).length > 0
          || orderedExternalIds(text).length > 0
          || !Array.isArray(documentIds)
          || (
            documentIds.length < 1
            && !(unitAllowsExternalOnlySupport(scopePlan[requestUnit]) && externalIds.length > 0)
            && !(enforceEvidenceProgram && externalIds.length === 0
              && isUnresolvedSupportBoundary(evidenceClosure?.units[requestUnit], obligationIds, derivationIds))
          )
          || documentIds.some((id) => typeof id !== "string" || !STRUCTURE_ID_RE.test(id))
          || new Set(documentIds).size !== documentIds.length
          || !Array.isArray(externalIds)
          || externalIds.some((id) => typeof id !== "string" || !EXTERNAL_ID_RE.test(id))
          || new Set(externalIds).size !== externalIds.length
          || submittedBlocks.some((block) => block.sourceText === text)
        ) {
          return errorResult(
            "draft_atomic_block_invalid",
            "Each unique answer block must separate one bounded substantive claim from its accepted-closure document_ids and external_ids.",
          );
        }
        const plannedObligations = Number.isInteger(requestUnit) && requestUnit >= 0 && requestUnit < scopePlan.length
          ? scopePlan[requestUnit].obligations.map((item) => item.id)
          : [];
        const plannedDerivations = Number.isInteger(requestUnit) && requestUnit >= 0 && requestUnit < scopePlan.length
          ? enforceEvidenceProgram
            ? resolvedDerivationIds(scopePlan[requestUnit], evidenceClosure.units[requestUnit])
            : scopePlan[requestUnit].derivations.map((item) => item.id)
          : [];
        if (
          !Number.isInteger(requestUnit)
          || requestUnit < 0
          || requestUnit >= scopePlan.length
          || obligationIds.length < 1
          || obligationIds.length > MAX_REQUEST_OBLIGATIONS
          || obligationIds.some((id) => typeof id !== "string" || !plannedObligations.includes(id))
          || new Set(obligationIds).size !== obligationIds.length
          || (enforceEvidenceProgram && (
            plannedDerivations === null
            || new Set(derivationIds).size !== derivationIds.length
            || derivationIds.some((id) => !plannedDerivations.includes(id))
          ))
        ) {
          return errorResult(
            "draft_binding_invalid",
            "Bind each answer block to one immutable request unit and the exact evidence obligations and resolved derivations used in that block.",
          );
        }
        if (
          enforceEvidenceProgram
          && selectedDerivedObligationBindingIssue(
            scopePlan[requestUnit],
            evidenceClosure.units[requestUnit],
            obligationIds,
            derivationIds,
            true,
          )
        ) {
          return errorResult(
            "draft_derivation_binding_invalid",
            "Bind every requested synthesis node to the exact closed source obligations it depends on.",
          );
        }
        const renderedText = renderCitedBlockText(text, documentIds, externalIds);
        const claim = {
          id: ephemeralId("claim"),
          text: renderedText,
          requestUnit,
          obligationIds,
          derivationIds,
          documentIds,
          externalIds,
        };
        submittedBlocks.push({
          id: ephemeralId("block"),
          sourceText: text,
          text: renderedText,
          requestUnit,
          obligationIds,
          derivationIds,
          documentIds,
          externalIds,
          claims: [claim],
        });
      }
      const submittedDocumentIds = [...new Set(submittedBlocks.flatMap((block) => block.documentIds))];
      const submittedExternalIds = [...new Set(submittedBlocks.flatMap((block) => block.externalIds))];
      if (submittedDocumentIds.length < 1 && !(enforceEvidenceProgram
        && submittedExternalIds.length === 0
        && submittedBlocks.every((block) => isUnresolvedSupportBoundary(
          evidenceClosure.units[block.requestUnit], block.obligationIds, block.derivationIds,
        )))) {
        return errorResult(
          "draft_document_unanchored",
          "The complete Evidence answer must retain at least one exact citation to the supplied document.",
        );
      }
      const submittedMissingIds = [...submittedDocumentIds, ...submittedExternalIds].filter((id) => !evidenceLedger.has(id));
      if (submittedMissingIds.length) {
        return errorResult("draft_citation_unobserved", "Every draft citation must refer to exact evidence fetched in this request.", { evidence_ids: submittedMissingIds.slice(0, 8) });
      }
      if (enforceEvidenceProgram) {
        for (const block of submittedBlocks) {
          const closureUnit = evidenceClosure.units[block.requestUnit];
          const eligible = claimSupportObligationIds(closureUnit, block.obligationIds, block.derivationIds);
          const selectedJoins = closureUnit.support_joins.filter((join) => eligible.includes(join.obligation_id));
          const allowedIds = new Set(selectedJoins.flatMap((join) => [...join.document_ids, ...join.external_ids]));
          if ([...block.documentIds, ...block.externalIds].some((id) => !allowedIds.has(id))) {
            return errorResult(
              "draft_outside_obligation_ledger",
              "Each answer block may cite only evidence joined to its declared obligations or resolved derivation dependencies.",
              { request_unit: block.requestUnit },
            );
          }
        }
      }
      const closureVisualIds = new Set(
        enforceEvidenceProgram
          ? evidenceClosure.units.flatMap((unit) => unit.visual_ids)
          : [...visualCertificates.values()]
              .filter((item) => visualCertificateHasSupport(item))
              .map((item) => item.evidence_id),
      );
      const evidenceSourceIds = [...structurallyInspectedSources];
      const evidenceSourceId = evidenceSourceIds.length === 1 ? evidenceSourceIds[0] : "";
      const certificateFor = (evidenceId) => {
        if (!evidenceSourceId || !closureVisualIds.has(evidenceId)) return null;
        const certificate = visualCertificates.get(visualCertificateKey(evidenceSourceId, evidenceId));
        return visualCertificateHasSupport(certificate) ? certificate : null;
      };
      const submittedReviewLedger = {};
      const submittedIdSet = new Set([...submittedDocumentIds, ...submittedExternalIds]);
      const reviewEvidenceIds = [...new Set([
        // Keep numeric review references independent of draft/reviewer citation order.
        ...(enforceEvidenceProgram ? evidenceClosure.units.flatMap((unit) => [...unit.document_ids, ...unit.external_ids]) : []),
        ...submittedDocumentIds,
        ...submittedExternalIds,
      ])];
      for (const evidenceId of reviewEvidenceIds) {
        if (!evidenceLedger.has(evidenceId) && !submittedIdSet.has(evidenceId)) continue;
        const projected = projectedReviewLedgerItem(
          evidenceId,
          evidenceLedger.get(evidenceId),
          certificateFor(evidenceId),
        );
        if (!projected) {
          if (!submittedIdSet.has(evidenceId)) continue;
          return errorResult(
            "draft_evidence_item_too_large",
            "Select a smaller atomic child evidence id or resolve explicit visual evidence before independent review.",
            { evidence_ids: [evidenceId] },
          );
        }
        submittedReviewLedger[evidenceId] = projected;
      }
      const blocks = submittedBlocks;
      const reviewLedger = submittedReviewLedger;
      const answer = blocks.map((block) => block.text).join("\n\n");
      if (!answer || answer.length > MAX_FINAL_ANSWER_CHARS) {
        return errorResult("draft_invalid", "The combined Parent-authored answer exceeds the bounded response limit or removes the entire answer.");
      }
      const documentIds = [...new Set(blocks.flatMap((block) => block.documentIds))];
      const externalIds = [...new Set(blocks.flatMap((block) => block.externalIds))];
      const draftVisualCertificates = documentIds.map((id) => certificateFor(id)).filter(Boolean);
      const reviewVisualCertificates = Object.keys(submittedReviewLedger).map((id) => certificateFor(id)).filter(Boolean);
      const citationBudgetIssue = draftCitationBudgetIssue(blocks);
      if (citationBudgetIssue) {
        return errorResult(
          citationBudgetIssue,
          "Each answer unit accepts at most sixteen document citations, and the complete answer accepts at most three fetched external citations.",
        );
      }
      const draftId = ephemeralId("draft");
      const claims = blocks.flatMap((block) => block.claims);
      drafts.set(draftId, {
        answer,
        additionalContext,
        blocks,
        claims,
        documentIds,
        externalIds,
        reviewLedger,
        closure: evidenceClosure,
        closureReview: evidenceClosureReview,
        visualCertificates: draftVisualCertificates,
        reviewVisualCertificates,
      });
      if (!revisionContext && !completeProgramStep("draft_answer")) {
        drafts.delete(draftId);
        return errorResult("evidence_program_step_not_ready", "The draft step could not be committed to the request-scoped Evidence Program.");
      }
      draftSubmissions += 1;
      return textResult({
        ok: true,
        draft_id: draftId,
        answer_receipt: answerReceipt(answer),
        block_ids: blocks.map((block) => block.id),
        claim_ids: claims.map((claim) => claim.id),
        ...(composerReceipt ? { composer: composerReceipt } : {}),
      });
    },
  });

  register(pi, {
    name: "docpin_review_draft",
    label: "DocPin review draft",
    description: "Run one fresh in-memory semantic reviewer over a stored draft and its exact request-scoped evidence ledger. The reviewer returns audit only.",
    parameters: {
      type: "object",
      properties: { draft_id: { type: "string" } },
      required: ["draft_id"],
      additionalProperties: false,
    },
    async run(params, signal, ctx, report) {
      const draftId = typeof params.draft_id === "string" ? params.draft_id : "";
      let draft = drafts.get(draftId);
      if (!draft) return errorResult("draft_unknown", "Submit a draft in this request before reviewing it.");
      const submittedAnswerReceipt = answerReceipt(draft.answer);
      if (enforceLifecycleGuards && acceptedReviewId) {
        return errorResult("finalization_required", "Finalize the already accepted review before requesting another audit.");
      }
      if (enforceLifecycleGuards && reviewAttempts >= MAX_REVIEW_ATTEMPTS) {
        return errorResult("review_attempt_limit", "Evidence allows one initial independent review and one review of a revised draft per request.");
      }
      if (enforceLifecycleGuards && reviewedDraftIds.has(draftId)) {
        return errorResult("draft_already_reviewed", "Revise the rejected draft before requesting another independent audit.");
      }
      ensureRequestUnits();
      if (!requestUnits.length) return errorResult("review_request_context_missing", "The trusted user request is unavailable for semantic review.");
      if (!scopePlan.length) return errorResult("scope_plan_required", "The pre-research semantic scope plan is unavailable for review.");
      reviewAttempts += 1;
      reviewedDraftIds.add(draftId);
      let result;
      let reviewerAudit;
      const reviewDraftOnce = (candidateDraft) => {
        report?.("reviewing", liveScopeTargets("", { phase: "reviewing", draft: candidateDraft }));
        return orchestrator.reviewDraft(ctx, signal, {
          blocks: candidateDraft.blocks.map((block) => ({
            id: block.id,
            text: block.text,
            claims: block.claims.map((claim) => ({
              id: claim.id,
              text: claim.text,
              source_text: block.sourceText,
              request_unit: claim.requestUnit,
              obligation_ids: claim.obligationIds,
              derivation_ids: claim.derivationIds,
              document_ids: claim.documentIds,
              external_ids: claim.externalIds,
            })),
          })),
          requests: requestUnits,
          scopePlan,
          evidenceLedger: candidateDraft.reviewLedger,
          externalFailures,
          externalAuthority: authorityForCitations(activeExternalAuthority(), Object.keys(candidateDraft.reviewLedger).filter(id => EXTERNAL_ID_RE.test(id))),
          visualCertificates: candidateDraft.reviewVisualCertificates || candidateDraft.visualCertificates,
          closure: candidateDraft.closure,
          closureReview: candidateDraft.closureReview,
          additionalContext: candidateDraft.additionalContext || [],
        });
      };
      try {
        result = await reviewDraftOnce(draft);
        reviewerAudit = result?.audit;
        if (result?.citation_bindings) {
          draft = applyReviewedCitations(draft, result.citation_bindings);
          drafts.set(draftId, draft);
        }
      } catch (error) {
        const failureStage = typeof error?.message === "string" && /^[a-z][a-z0-9_]{0,79}$/.test(error.message)
          ? error.message : "internal_review_error";
        const code = error instanceof Error && (
          SAFE_REVIEW_FAILURE_CODES.has(error.message)
          || isFinalReviewValidationCode(error.message)
        )
          ? error.message
          : "semantic_reviewer_failed";
        return errorResult(code, "The isolated semantic reviewer could not complete its audit.", {
          failure_stage: failureStage,
          ...(["review_defect_invalid", "review_claim_mapping_invalid", "review_mathematical_presentation_invalid"].includes(code) && error?.validationIssue
            ? { validation_issue: { field: error.validationIssue.path,
              keyword: error.validationIssue.keyword } } : {}),
        });
      }
      let materialized = materializeReviewAudit(reviewerAudit, draft, requestUnits, scopePlan);
      if (enforceLifecycleGuards && reviewAttempts === MAX_REVIEW_ATTEMPTS) {
        const pruned = pruneTerminalRejectedClaims(draft, reviewerAudit);
        if (pruned) {
          drafts.set(draftId, pruned.draft);
          draft = pruned.draft;
          try {
            result = await reviewDraftOnce(draft);
            reviewerAudit = result?.audit;
            if (result?.citation_bindings) {
              draft = applyReviewedCitations(draft, result.citation_bindings);
              drafts.set(draftId, draft);
            }
          } catch (error) {
            const failureStage = typeof error?.message === "string" && /^[a-z][a-z0-9_]{0,79}$/.test(error.message)
              ? error.message : "internal_review_error";
            const code = error instanceof Error && (
              SAFE_REVIEW_FAILURE_CODES.has(error.message)
              || isFinalReviewValidationCode(error.message)
            )
              ? error.message
              : "semantic_reviewer_failed";
            return errorResult(code, "The isolated semantic reviewer could not complete its audit of the revised answer.",
              { failure_stage: failureStage });
          }
          materialized = materializeReviewAudit(reviewerAudit, draft, requestUnits, scopePlan);
          const assessed = reviewIssues(draft.answer, materialized.audit, evidenceLedger,
            requestUnits.map(item => item.text),
            new Set(draft.claims.filter(claim => !claim.documentIds.length && !claim.externalIds.length).map(claim => claim.text)));
          // Only unchanged, independently supported claims may survive a terminal audit.
          if ([...materialized.blockingIssues, ...assessed.blockingIssues]
            .every(issue => ["claim_span_unsupported", "evidence_unsupported"].includes(issue))) {
            const projected = pruneTerminalRejectedClaims(draft, reviewerAudit);
            if (projected) {
              draft = projected.draft;
              reviewerAudit = projected.audit;
              drafts.set(draftId, draft);
              materialized = materializeReviewAudit(reviewerAudit, draft, requestUnits, scopePlan);
            }
          }
        }
      }
      const contentAudit = reviewIssues(draft.answer, materialized.audit, evidenceLedger,
        requestUnits.map((item) => item.text),
        new Set(draft.claims.filter((claim) => claim.documentIds.length + claim.externalIds.length === 0).map((claim) => claim.text)));
      const allIssues = [...new Set([...materialized.issues, ...contentAudit.issues])];
      const delivery = enforceLifecycleGuards && reviewAttempts === MAX_REVIEW_ATTEMPTS
        ? reviewedLimitedDelivery(reviewerAudit, draft, { issues: allIssues,
          blockingIssues: [...materialized.blockingIssues, ...contentAudit.blockingIssues] }) : null;
      if (delivery) {
        reviewerAudit = { ...reviewerAudit, ...delivery };
        materialized.audit = { ...materialized.audit, ...delivery };
      }
      const issues = allIssues.slice(0, 8);
      const reviewId = ephemeralId("review");
      const rejectedClaims = materialized.revisionTargets
        .filter((target) => target.target_type === "claim")
        .map((target) => ({ claim_id: target.claim_id, reason: target.reason }));
      const revisionContract = issues.length && !delivery && materialized.revisionTargets.length
        ? {
            review_id: reviewId,
            draft_id: draftId,
            targets: materialized.revisionTargets,
            rejected_claims: rejectedClaims,
          }
        : null;
      const draftAnswerReceipt = answerReceipt(draft.answer);
      const reviewAuditReceipt = reviewArtifactReceipt(reviewerAudit, materialized.audit);
      const approvedContext = issues.length && !delivery ? [] : (draft.additionalContext || []).filter((item) =>
        Array.isArray(result?.additional_context) && result.additional_context.some((accepted) =>
          contentReceipt(accepted) === contentReceipt(item)));
      const contextReceipt = approvedContext.length
        ? contentReceipt({ answer_receipt: draftAnswerReceipt, items: approvedContext }) : "";
      const reviewRecord = {
        draftId,
        rawAudit: reviewerAudit,
        audit: materialized.audit,
        auditReceipt: reviewAuditReceipt,
        answerReceipt: draftAnswerReceipt,
        additionalContext: approvedContext,
        contextReceipt,
        delivery,
        issues,
        revisionContract,
        knowledgePatch: null,
        knowledgeStatus: trustedCompletionContext ? "pending" : "not_recorded",
        knowledgeFailureCode: "",
      };
      reviews.set(reviewId, reviewRecord);
      if (enforceLifecycleGuards && (issues.length === 0 || delivery)) {
        acceptedReviewId = reviewId;
        latestRevisionContract = null;
        if (!delivery) void persistSuccessfulExperience(signal).catch(() => false);
      } else if (enforceLifecycleGuards) {
        latestRevisionContract = revisionContract;
      }
      return textResult({
        ok: true,
        review_id: reviewId,
        draft_id: draftId,
        accepted: issues.length === 0,
        ...(delivery || {}),
        issues,
        ...(revisionContract ? { revision_contract: revisionContract } : {}),
        audit: reviewerAudit,
        audit_receipt: reviewAuditReceipt,
        answer_receipt: draftAnswerReceipt,
        ...(contextReceipt ? { additional_context_receipt: contextReceipt } : {}),
        ...(submittedAnswerReceipt !== draftAnswerReceipt
          ? { submitted_answer_receipt: submittedAnswerReceipt }
          : {}),
        reviewer: {
          role: "semantic_reviewer",
          generation: Number.isInteger(result?.generation) ? result.generation : 0,
          duration_ms: Number.isInteger(result?.duration_ms) ? Math.max(0, result.duration_ms) : 0,
          events: Array.isArray(result?.events) ? result.events.slice(0, 12) : [],
          usage: result?.usage && typeof result.usage === "object" ? result.usage : {},
        },
      });
    },
  });

  register(pi, {
    name: "docpin_submit_answer",
    label: "DocPin submit answer",
    description: "Finalize one Parent draft only after the matching isolated semantic audit has been structurally verified.",
    parameters: {
      type: "object",
      properties: { draft_id: { type: "string" }, review_id: { type: "string" } },
      required: ["draft_id", "review_id"],
      additionalProperties: false,
    },
    async run(params, signal, ctx) {
      const draftId = typeof params.draft_id === "string" ? params.draft_id : "";
      const reviewId = typeof params.review_id === "string" ? params.review_id : "";
      const review = reviews.get(reviewId);
      const draft = drafts.get(draftId);
      if (!draft || !review || review.draftId !== draftId) {
        return errorResult("final_review_mismatch", "Finalize only the exact draft and review produced in this request.");
      }
      if (review.issues.length && !review.delivery) {
        return errorResult("final_answer_invalid", "Revise the Parent draft and request a fresh audit before finalizing.", { issues: review.issues });
      }
      const knowledgePatch = review.delivery ? null : review.knowledgePatch || null;
      compositionContinuation?.dispose();
      compositionContinuation = null;
      const knowledgeStatus = review.delivery ? "not_recorded" : review.knowledgeStatus || "not_recorded";
      const knowledgeFailureCode = review.knowledgeFailureCode || "";
      const result = {
        ok: true,
        accepted: !review.delivery,
        ...(review.delivery || {}),
        draft_id: draftId,
        review_id: reviewId,
        audit: review.audit,
        audit_receipt: review.auditReceipt,
        answer_receipt: review.answerReceipt,
        ...(review.contextReceipt ? { additional_context_receipt: review.contextReceipt } : {}),
        knowledge_status: knowledgeStatus,
        ...(knowledgePatch ? { knowledge_patch: knowledgePatch } : {}),
        ...(knowledgeFailureCode ? { knowledge_failure_code: knowledgeFailureCode } : {}),
      };
      return {
        ...textResult(result),
        details: safeJson({
          ...result,
          answer: draft.answer,
          ...(review.contextReceipt ? { additional_context: { version: 1, items: review.additionalContext, review_receipt: review.contextReceipt } } : {}),
          audit_receipt: review.auditReceipt,
          answer_receipt: review.answerReceipt,
          ...(knowledgePatch ? { knowledge_patch: knowledgePatch } : {}),
          ...(knowledgeFailureCode ? { knowledge_failure_code: knowledgeFailureCode } : {}),
        }),
      };
    },
  });

  const visualEvidenceSpec = {
    name: "docpin_visual_evidence",
    label: "DocPin visual evidence",
    description: "Inspect one agent-selected structural evidence id as a bounded page image when text structure is insufficient. Requires an image-capable model.",
    parameters: sourceParameters({
      evidence_id: { type: "string", description: "One explicit inventory evidence id whose page should be inspected visually." },
      obligation_ids: {
        type: "array",
        minItems: 1,
        maxItems: 8,
        items: { type: "string", pattern: "^unit-[0-9]+-obligation-[0-9]+$" },
        description: "Exact immutable request-obligation ids this visual anchor must verify.",
      },
    }, enforceEvidenceProgram ? ["evidence_id", "obligation_ids"] : ["evidence_id"]),
    async run(params, signal, ctx, report) {
      const certificationError = await ensureProgramCertified(ctx, signal);
      if (certificationError) return certificationError;
      const programError = programStepError("inspect_visual");
      if (programError) return programError;
      const modelInputs = ctx && ctx.model && Array.isArray(ctx.model.input) ? ctx.model.input : [];
      if (!modelInputs.includes("image")) {
        return errorResult("visual_model_unsupported", "The selected Pi model does not accept image evidence.");
      }
      const evidenceId = typeof params.evidence_id === "string" ? params.evidence_id.trim() : "";
      if (!evidenceId) {
        return errorResult("missing_evidence_id", "Pass one evidence id selected from DocPin inventory or evidence candidates.");
      }
      const rawObligationIds = Array.isArray(params.obligation_ids) ? params.obligation_ids : [];
      const obligationIds = [...new Set(rawObligationIds.filter((item) => typeof item === "string" && item.trim()).map((item) => item.trim()))];
      if (enforceEvidenceProgram && obligationIds.length < 1) {
        return errorResult("visual_obligation_ids_required", "Bind this visual anchor to one or more exact visual obligations from the active Evidence Program.");
      }
      const visualObligations = visualTargetObligations(obligationIds);
      if (
        obligationIds.length !== rawObligationIds.length
        || (obligationIds.length > 0 && (
          visualObligations.length !== obligationIds.length
          || !sameIdSet(visualObligations.map((item) => item.id), obligationIds)
        ))
      ) {
        return errorResult(
          "visual_obligation_ids_invalid",
          "Use distinct exact visual obligation ids authorized by the active Evidence Program.",
          { allowed_obligation_ids: visualTargetObligations().map((item) => item.id).slice(0, 8) },
        );
      }
      const sourceId = await sourceIdForObservedRun(params, signal, observedEvidenceIdsBySource);
      if (researchStrategyBySource.get(sourceId) === "structure_scout" && !structureScoutDelegatedSources.has(sourceId)) {
        return structureScoutRequiredResult(sourceId);
      }
      if (structureScoutDelegatedSources.has(sourceId)) {
        const selectedIds = structureScoutEvidenceIdsBySource.get(sourceId);
        if (!structureScoutEvidenceFetchedSources.has(sourceId) || !selectedIds?.has(evidenceId) || !evidenceLedger.has(evidenceId)) {
          return errorResult(
            "structure_scout_evidence_batch_required",
            "Fetch the delegated evidence batch before inspecting one of its exact ids visually.",
          );
        }
      }
      const observedIds = observedEvidenceIdsBySource.get(sourceId);
      if (!observedIds || !observedIds.has(evidenceId)) {
        return errorResult(
          "evidence_id_unobserved",
          "Use the exact evidence id returned by docpin_inventory or docpin_evidence_candidates for this source; never reconstruct an id or reuse one from another source.",
          { evidence_ids: [evidenceId] },
        );
      }
      report?.("visual", liveDocumentTargets([evidenceId], scoutCandidateLedger));
      return serializeVisualAnchor(sourceId, evidenceId, async () => {
        const hintedPage = visualAnchorPage(evidenceId);
        const hintedKey = hintedPage > 0 ? visualPageKey(sourceId, hintedPage) : "";
        const existingHintedPage = hintedKey
          ? visualPageRecords.get(hintedKey)
          : [...visualPageRecords.values()].find((item) => (
              item?.source_id === sourceId
              && item?.evidence_id === evidenceId
              && item?.status === "ready"
            ));
        if (existingHintedPage) {
          return reusedVisualPageResult(existingHintedPage, evidenceId, obligationIds);
        }
        if (visualPageRecords.size >= MAX_VISUAL_PAGE_FETCHES) {
          return errorResult("visual_evidence_limit", "At most twelve canonical visual evidence pages may be inspected per Evidence turn.");
        }
        const reservationKey = hintedKey || `${sourceId}:pending:${evidenceId}`;
        let settlePage;
        const pageCompletion = new Promise((resolve) => {
          settlePage = resolve;
        });
        visualPageInflight.set(reservationKey, pageCompletion);
        visualPageRecords.set(reservationKey, {
          source_id: sourceId,
          evidence_id: evidenceId,
          page: hintedPage,
          status: "pending",
        });
        try {
          const result = await requestImage(`/api/paper-agent/visual-evidence${query({ source_id: sourceId, evidence_id: evidenceId })}`, { signal });
          if (!result.ok) {
            visualPageRecords.delete(reservationKey);
            return textResult(result.data);
          }
          const resolvedPage = Number.isInteger(result.metadata.page) ? result.metadata.page : 0;
          const resolvedKey = resolvedPage > 0 ? visualPageKey(sourceId, resolvedPage) : reservationKey;
          const existingResolvedPage = resolvedKey !== reservationKey ? visualPageRecords.get(resolvedKey) : null;
          if (existingResolvedPage) {
            visualPageRecords.delete(reservationKey);
            return reusedVisualPageResult(existingResolvedPage, evidenceId, obligationIds);
          }
          if (resolvedKey !== reservationKey) visualPageRecords.delete(reservationKey);
          const resolvedRecord = {
            source_id: sourceId,
            evidence_id: evidenceId,
            page: resolvedPage,
            kind: result.metadata.kind,
            bbox: result.metadata.bbox,
            pixel_scale: result.metadata.pixel_scale,
            bytes: result.metadata.bytes,
            status: "ready",
          };
          const context = visualAnchorContext(resolvedRecord, evidenceId, obligationIds);
          if (!context.bbox || !context.obligation_ids.length) {
            visualPageRecords.delete(reservationKey);
            return errorResult("visual_anchor_context_invalid", "The requested source anchor does not expose a bounded page location and immutable visual obligation set.");
          }
          const details = {
            ok: true,
            source_id: sourceId,
            evidence_id: evidenceId,
            page: context.page,
            kind: context.kind,
            bbox: context.bbox,
            bytes: result.metadata.bytes,
            visual_evidence: true,
          };
          const image = { type: "image", data: result.data, mimeType: result.mimeType };
          visualPageImages.set(resolvedKey, image);
          const imageKey = visualCertificateKey(sourceId, evidenceId);
          visualPendingEvidence.set(imageKey, {
            image,
            context,
          });
          visualCertificates.delete(imageKey);
          if (!completeProgramStep("inspect_visual")) {
            visualPendingEvidence.delete(imageKey);
            visualPageRecords.delete(resolvedKey);
            visualPageImages.delete(resolvedKey);
            return errorResult("evidence_program_step_not_ready", "The visual inspection step could not be committed to the request-scoped Evidence Program.");
          }
          visualPageRecords.set(resolvedKey, resolvedRecord);
          return {
            content: [
              { type: "text", text: JSON.stringify(details, null, 2) },
              { type: "image", data: result.data, mimeType: result.mimeType },
            ],
            details,
          };
        } finally {
          settlePage();
          if (visualPageInflight.get(reservationKey) === pageCompletion) visualPageInflight.delete(reservationKey);
        }
      });
    },
  };
  register(pi, {
    ...visualEvidenceSpec,
    description: "Inspect one exact fetched evidence anchor bound to authorized obligations. The host fetches its page, runs the independent visual scout and binds its certificate in this call; no separate scout call is needed. Requires an image-capable model.",
    async run(params, signal, ctx, report) {
      if (!enforceEvidenceProgram) return visualEvidenceSpec.run(params, signal, ctx, report);
      const certificationError = await ensureProgramCertified(ctx, signal);
      if (certificationError) return certificationError;
      const sourceId = await sourceIdForObservedRun(params, signal, observedEvidenceIdsBySource);
      if (closureReviewInFlight) {
        return errorResult("evidence_closure_in_progress", "Wait for the dispatched closure review before starting another evidence operation.");
      }
      const programError = programStepError("inspect_visual");
      if (programError) return programError;
      const researchRuntime = evidenceProgramRuntime;
      const stillResearch = () => !signal?.aborted && evidenceProgramRuntime === researchRuntime && !evidenceClosure
        && !compositionHandoffArmed && !compositionSessionReady && !closureReviewTerminal && !closureReviewInFlight;
      const recoveryDetails = () => {
        const receipt = activeVisualRecoveryState(sourceId, ctx);
        const pending = Boolean(visualCertificateReservations.size || visualRecoverySelectionsPending);
        return { visual_recovery: receipt, ...(pending ? { visual_work_pending: true } : {}),
          ...(receipt.status === "exhausted" && !pending && stillResearch() ? { next_action: "docpin_close_evidence" } : {}) };
      };
      try {
        let inspection;
        const result = await executeProgramVisualRequests(sourceId, [{
          evidence_id: params.evidence_id, obligation_ids: params.obligation_ids,
        }], signal, ctx, { recovery: false, report, onInspection: value => { inspection = value; } });
        if (result?.ok !== true) return { ...result, ...textResult({ ...result.details, ...recoveryDetails() }) };
        const certificate = visualCertificates.get(visualCertificateKey(sourceId, params.evidence_id));
        const details = { ...inspection.details, certificates: [certificate], scout: result.scout, ...recoveryDetails() };
        return { ...inspection, content: [
          { type: "text", text: JSON.stringify(details) },
          ...inspection.content.filter(item => item.type === "image"),
        ], details };
      } catch (error) {
        const failure = parseToolError(error);
        return textResult(isRecord(failure) ? { ...failure, ...recoveryDetails() } : failure);
      } finally {
        if (stillResearch()) {
          if (pendingPublicProgressTools.length) requirePublicProgress(ctx, researchToolNames());
          else activateToolPhase(ctx, researchToolNames());
        }
      }
    },
  });

  register(pi, {
    name: "docpin_state",
    label: "DocPin state",
    description: "Read the current active source without exposing local paths or auth data.",
    parameters: sourceParameters(),
    async run(_params, signal) {
      if (trustedCompletionContext?.source_id) {
        return textResult({ ok: true, source: { source_id: trustedCompletionContext.source_id } });
      }
      const configResult = await config(signal);
      if (!configResult.ok) {
        return textResult(configResult.data);
      }
      const result = await requestJson("/api/state", { signal });
      return textResult(result.data);
    },
  });

  registerSourceGet(pi, "docpin_status", "DocPin status", "Read source readiness and parser-generation metadata only. Discover citable evidence ids through docpin_inventory, never through status.", "/api/paper-agent/status", register);
  register(pi, {
    name: "docpin_experience",
    label: "DocPin research experience",
    description: "Read recent source-versioned successful structural paths before compiling the current Evidence Program. These paths are unranked navigation hints, never answers or authority.",
    parameters: sourceParameters(),
    async run(params, signal) {
      const sourceId = await activeSourceId(params, signal);
      const result = await requestJson(`/api/paper-agent/experience${query({ source_id: sourceId })}`, { signal });
      if (result.ok && typeof result.data?.artifact_generation === "string") {
        experienceContexts.set(sourceId, { source_id: sourceId, artifact_generation: result.data.artifact_generation });
      }
      return textResult(result.data);
    },
  });
  register(pi, {
    name: "docpin_spine",
    label: "DocPin semantic spine",
    description: "Inspect the verified source-generation Semantic Spine as the preferred first non-citable navigation map. This call fixes the Evidence Program before exposing cards; inventory remains the fallback when the Spine is not ready. Only ids returned by selected cards become eligible for exact evidence fetch.",
    parameters: sourceParameters({
      card_keys: { type: "array", maxItems: MAX_SPINE_CARD_KEYS, items: { type: "string", minLength: 1, maxLength: 64 } },
    }),
    async run(params, signal, ctx, report) {
      report?.("planning", liveScopeTargets("Clarifying required support"));
      const planError = await ensureSemanticProgram(signal, ctx);
      if (planError) return planError;
      const programError = programStepError("inspect_structure");
      if (programError) return programError;
      const rawKeys = Array.isArray(params.card_keys) ? params.card_keys : [];
      const cardKeys = [...new Set(rawKeys.filter((key) => typeof key === "string" && key.trim()).map((key) => key.trim()))];
      if (rawKeys.length > MAX_SPINE_CARD_KEYS || cardKeys.length !== rawKeys.length) {
        return errorResult("semantic_spine_card_keys_invalid", "Select at most six distinct card keys exactly as returned by the current Semantic Spine index.");
      }
      const sourceId = await sourceIdForObservedRun(params, signal, observedEvidenceIdsBySource);
      const selectedStrategy = researchStrategyBySource.get(sourceId);
      if (!selectedStrategy) {
        researchStrategyBySource.set(sourceId, plannedResearchStrategy);
      } else if (selectedStrategy !== plannedResearchStrategy) {
        return errorResult("research_strategy_fixed", "The fresh semantic planner's request-scoped strategy cannot change after structural inspection begins.");
      }
      if (
        researchStrategyBySource.get(sourceId) === "structure_scout"
        && inventoryInspectedSources.has(sourceId)
        && !structureScoutDelegatedSources.has(sourceId)
      ) {
        return structureScoutRequiredResult(sourceId);
      }
      if (structureScoutDelegatedSources.has(sourceId)) {
        return textResult(delegatedTraversalResult(sourceId));
      }
      report?.("structure", liveScopeTargets("Locating document support"));
      const result = await requestJson(`/api/paper-agent/spine${query({ source_id: sourceId, card_keys: cardKeys.join(",") })}`, { signal });
      if (!result.ok) return textResult(result.data);
      const visible = boundedSemanticSpine(result.data, sourceId, cardKeys);
      bindArtifactGeneration(sourceId, visible);
      spineStatusBySource.set(sourceId, visible.spine_status);
      if (visible.spine_status === "ready") {
        spineInspectedSources.add(sourceId);
        structurallyInspectedSources.add(sourceId);
      }
      if (cardKeys.length) {
        const returnedKeys = new Set(Array.isArray(visible.cards) ? visible.cards.map((card) => card.key) : []);
        if (cardKeys.some((key) => !returnedKeys.has(key))) {
          return errorResult("semantic_spine_card_unknown", "Select only exact keys returned by the current source generation's Semantic Spine index.");
        }
        rememberEvidenceIds(visible, observedIdsForSource(observedEvidenceIdsBySource, sourceId));
        rememberScoutCandidates(visible, scoutCandidateLedger);
      }
      if (!completeProgramStep("inspect_structure")) {
        return errorResult("evidence_program_step_not_ready", "The Semantic Spine inspection could not be committed to the request-scoped Evidence Program.");
      }
      return textResult({
        ...visible,
        research_strategy: researchStrategyBySource.get(sourceId),
        scope_plan: { accepted: true, unit_count: scopePlan.length, units: publicScopePlan() },
        planner: evidenceProgramPlanner,
        evidence_program: {
          accepted: true,
          step_count: evidenceProgram?.steps.length || 0,
          steps: evidenceProgramRuntime?.snapshot() || [],
        },
      });
    },
  });
  register(pi, {
    name: "docpin_inventory",
    label: "DocPin inventory",
    description: "Inspect bounded inventory after a fresh Pi planner compiles the trusted current request into semantic obligations, tool capabilities, and one immutable research strategy. The caller does not classify or expand the question.",
    parameters: navigationParameters(),
    async run(params, signal, ctx, report) {
      report?.("planning", liveScopeTargets("Clarifying required support"));
      const planError = await ensureSemanticProgram(signal, ctx);
      if (planError) return planError;
      const programError = programStepError("inspect_structure");
      if (programError) return programError;
      const sourceId = await sourceIdForObservedRun(params, signal, observedEvidenceIdsBySource);
      const cursorError = inventoryCursorError(sourceId, params.cursor);
      if (cursorError) return cursorError;
      const continuingDocumentRecovery = pendingClosureRecovery?.actions.has("continue_document") === true;
      if (structureScoutDelegatedSources.has(sourceId) && !continuingDocumentRecovery) {
        return textResult(delegatedTraversalResult(sourceId));
      }
      if (STRUCTURE_SCOUT_ENABLED) {
        const selectedStrategy = researchStrategyBySource.get(sourceId);
        if (!selectedStrategy) {
          researchStrategyBySource.set(sourceId, plannedResearchStrategy);
        } else if (selectedStrategy !== plannedResearchStrategy) {
          return errorResult("research_strategy_fixed", "The fresh semantic planner's request-scoped strategy cannot change after the first inventory call.");
        }
        if (
          researchStrategyBySource.get(sourceId) === "structure_scout"
          && inventoryInspectedSources.has(sourceId)
          && !continuingDocumentRecovery
        ) {
          return structureScoutRequiredResult(sourceId);
        }
      }
      report?.("structure", liveScopeTargets("Locating document support"));
      const result = await requestJson(`/api/paper-agent/inventory${query(navigationQuery(sourceId, params))}`, { signal });
      if (result.ok) {
        const visible = boundedInventoryToolResult(result.data, sourceId);
        bindArtifactGeneration(sourceId, visible);
        spineStatusBySource.set(sourceId, visible.spine_status);
        rememberEvidenceIds(visible, observedIdsForSource(observedEvidenceIdsBySource, sourceId));
        rememberScoutCandidates(visible, scoutCandidateLedger);
        inventoryInspectedSources.add(sourceId);
        structurallyInspectedSources.add(sourceId);
        rememberCoverageReceipt(inventoryCoverageBySource, sourceId, visible.navigation, "inventory");
        rememberInventoryCursor(sourceId, visible.navigation);
        if (!completeProgramStep("inspect_structure")) {
          return errorResult("evidence_program_step_not_ready", "The structure inspection step could not be committed to the request-scoped Evidence Program.");
        }
        return textResult({
          ...visible,
          ...(STRUCTURE_SCOUT_ENABLED ? {
            research_strategy: researchStrategyBySource.get(sourceId),
            ...(researchStrategyBySource.get(sourceId) === "structure_scout" ? {
              next_action: "Call docpin_structure_scout once without evidence_ids before candidate traversal or evidence fetch.",
            } : {}),
          } : {}),
          scope_plan: { accepted: true, unit_count: scopePlan.length, units: publicScopePlan() },
          planner: evidenceProgramPlanner,
          evidence_program: {
            accepted: true,
            step_count: evidenceProgram?.steps.length || 0,
            steps: evidenceProgramRuntime?.snapshot() || [],
          },
        });
      }
      return textResult(result.data);
    },
  });

  register(pi, {
    name: "docpin_evidence_candidates",
    label: "DocPin evidence candidates",
    description: "Inspect bounded candidate previews across native equations, tables, figures, captions, and explanatory text without making them citable evidence.",
    parameters: navigationParameters({ max_items: { type: "number", description: "Maximum candidate ids to inspect. Defaults to 24 and caps at 32." } }),
    async run(params, signal, ctx) {
      const programError = programStepError("inspect_structure");
      if (programError) return programError;
      const sourceId = await sourceIdForObservedRun(params, signal, observedEvidenceIdsBySource);
      const cursorError = inventoryCursorError(sourceId, params.cursor);
      if (cursorError) return cursorError;
      if (structureScoutDelegatedSources.has(sourceId)) {
        return textResult(delegatedTraversalResult(sourceId));
      }
      if (researchStrategyBySource.get(sourceId) === "structure_scout") {
        return structureScoutRequiredResult(sourceId);
      }
      const limit = candidateLimit(params.max_items);
      const inventoryResult = await requestJson(`/api/paper-agent/inventory${query(navigationQuery(sourceId, params, limit))}`, { signal });
      if (!inventoryResult.ok) {
        return textResult(inventoryResult.data);
      }
      const observedIds = observedIdsForSource(observedEvidenceIdsBySource, sourceId);
      const navigation = boundedNavigation(inventoryResult.data.navigation);
      if (navigation) {
        rememberCoverageReceipt(inventoryCoverageBySource, sourceId, navigation, "inventory");
        rememberInventoryCursor(sourceId, navigation);
      }
      const ids = navigation
        ? navigation.items.map((item) => (item && typeof item.id === "string" ? item.id : "")).filter(Boolean).slice(0, limit)
        : collectCandidateIds(inventoryFrom(inventoryResult.data), limit);
      const emptyGroups = { formula_like: [], table: [], figure: [], caption: [], text: [] };
      if (ids.length === 0) {
        if (!completeProgramStep("inspect_structure")) {
          return errorResult("evidence_program_step_not_ready", "The candidate inspection could not be committed to the request-scoped Evidence Program.");
        }
        return textResult({ ok: true, source_id: sourceId, workflow: "inventory_plus_evidence_candidates", groups: emptyGroups, candidates: [], next_cursor: navigation?.next_cursor || null, has_more: navigation?.has_more === true, limitations: ["inventory_has_no_candidate_ids"] });
      }
      const evidenceResult = await requestJson("/api/paper-agent/evidence", { method: "POST", body: { source_id: sourceId, ids }, signal });
      if (!evidenceResult.ok) {
        return textResult(evidenceResult.data);
      }
      const selectedDetails = Array.isArray(evidenceResult.data.selected_details) ? evidenceResult.data.selected_details : [];
      const fallbackEvidence = Array.isArray(evidenceResult.data.evidence) ? evidenceResult.data.evidence : [];
      const details = selectedDetails.length ? selectedDetails : fallbackEvidence;
      const { grouped, candidates } = candidatesFromDetails(details);
      rememberEvidenceIds(candidates, observedIds);
      rememberScoutCandidates(details, scoutCandidateLedger);
      inventoryInspectedSources.add(sourceId);
      structurallyInspectedSources.add(sourceId);
      if (!completeProgramStep("inspect_structure")) {
        return errorResult("evidence_program_step_not_ready", "The candidate inspection could not be committed to the request-scoped Evidence Program.");
      }
      return textResult({
        ok: true,
        source_id: sourceId,
        workflow: "inventory_plus_evidence_candidates",
        inspected_ids: ids.length,
        candidate_count: candidates.length,
        groups: grouped,
        candidates,
        next_cursor: navigation?.next_cursor || null,
        has_more: navigation?.has_more === true,
        scope: navigation?.scope || "legacy",
        filter: navigation?.filter || {},
        expansion_exhausted: navigation ? navigation.has_more !== true : ids.length < limit,
        truncated: navigation ? navigation.has_more === true : ids.length >= limit,
      });
    },
  });

  register(pi, {
    name: "docpin_neighbors",
    label: "DocPin structure neighbors",
    description: "Traverse one bounded hop of actual Docling contains or caption relations from explicit inventory ids. This tool does not rank ids or infer question intent.",
    parameters: sourceParameters({
      evidence_ids: { type: "array", minItems: 1, maxItems: 16, items: { type: "string" } },
      direction: { type: "string", enum: ["incoming", "outgoing", "both"] },
      relation_types: { type: "array", minItems: 1, maxItems: 2, items: { type: "string", enum: ["contains", "caption"] } },
      limit: { type: "number", minimum: 1, maximum: MAX_NAVIGATION_LIMIT },
    }, ["evidence_ids", "direction", "relation_types", "limit"]),
    async run(params, signal) {
      const programError = programStepError("inspect_structure");
      if (programError) return programError;
      const evidenceIds = Array.isArray(params.evidence_ids) ? [...new Set(params.evidence_ids.filter((item) => typeof item === "string"))].slice(0, 16) : [];
      const direction = ["incoming", "outgoing", "both"].includes(params.direction) ? params.direction : "";
      const relationTypes = Array.isArray(params.relation_types) ? [...new Set(params.relation_types.filter((item) => ["contains", "caption"].includes(item)))].slice(0, 2) : [];
      const limit = Number.isInteger(params.limit) ? Math.max(1, Math.min(MAX_NAVIGATION_LIMIT, params.limit)) : 0;
      if (!evidenceIds.length || !direction || !relationTypes.length || !limit) {
        return errorResult("neighborhood_invalid", "Pass observed inventory ids, one direction, actual contains/caption relation types, and a limit from 1 to 60.");
      }
      const sourceId = await sourceIdForObservedRun(params, signal, observedEvidenceIdsBySource);
      const continuingDocumentRecovery = pendingClosureRecovery?.actions.has("continue_document") === true;
      if (researchStrategyBySource.get(sourceId) === "structure_scout" && !structureScoutDelegatedSources.has(sourceId)) {
        return structureScoutRequiredResult(sourceId);
      }
      const observedIds = observedEvidenceIdsBySource.get(sourceId);
      if (structureScoutDelegatedSources.has(sourceId) && !continuingDocumentRecovery) {
        if (!structureScoutEvidenceFetchedSources.has(sourceId)) {
          return errorResult(
            "structure_scout_evidence_batch_required",
            "Fetch the delegated evidence batch before expanding one of its actual structural relations.",
          );
        }
        const relationPasses = structureScoutRelationPassesBySource.get(sourceId) || 0;
        if (relationPasses >= MAX_POST_SCOUT_RELATION_PASSES) {
          return errorResult("structure_scout_relation_limit", "The bounded post-Scout relation expansion is complete for this request.");
        }
        const relationIds = structureScoutRelationIdsBySource.get(sourceId) || new Set();
        const selectedIds = structureScoutEvidenceIdsBySource.get(sourceId) || new Set();
        if (evidenceIds.some((id) => !selectedIds.has(id) && !relationIds.has(id))) {
          return errorResult("structure_scout_relation_seed_invalid", "Expand only from the fetched Scout anchors or ids returned by the preceding bounded relation hop.");
        }
      }
      const unobservedIds = evidenceIds.filter((item) => !observedIds?.has(item));
      if (unobservedIds.length) {
        return errorResult("evidence_id_unobserved", "Traverse only exact ids observed from inventory in this request.", { evidence_ids: unobservedIds.slice(0, 8) });
      }
      const result = await requestJson("/api/paper-agent/neighbors", {
        method: "POST",
        body: { source_id: sourceId, ids: evidenceIds, direction, relation_types: relationTypes, limit },
        signal,
      });
      if (!result.ok) return textResult(result.data);
      const visible = boundedNeighborhoodResult(result.data, sourceId);
      rememberEvidenceIds(visible, observedIds);
      if (structureScoutDelegatedSources.has(sourceId) && !continuingDocumentRecovery) {
        const relationIds = structureScoutRelationIdsBySource.get(sourceId) || new Set();
        const items = Array.isArray(visible?.neighborhood?.items) ? visible.neighborhood.items : [];
        for (const item of items) {
          const id = typeof item?.id === "string" ? item.id : "";
          if (STRUCTURE_ID_RE.test(id)) relationIds.add(id);
        }
        structureScoutRelationIdsBySource.set(sourceId, relationIds);
        structureScoutRelationPassesBySource.set(sourceId, (structureScoutRelationPassesBySource.get(sourceId) || 0) + 1);
      }
      if (!completeProgramStep("inspect_structure")) {
        return errorResult("evidence_program_step_not_ready", "The structure inspection step could not be committed to the request-scoped Evidence Program.");
      }
      return textResult(visible);
    },
  });

  if (STRUCTURE_SCOUT_ENABLED) register(pi, {
    name: "docpin_structure_scout",
    label: "DocPin structure scout",
    description: "Use one bounded fresh Pi child after the Parent has inspected the preferred Semantic Spine or fallback inventory and the immutable research strategy requires cross-structure evidence. With no ids, the extension uses the ready Spine first and otherwise traverses at most four bounded inventory pages without adding them to Parent context. The child returns candidate ids and observations, never an answer.",
    parameters: sourceParameters({
      evidence_ids: { type: "array", minItems: 1, maxItems: 24, items: { type: "string" } },
    }),
    async run(params, signal, ctx, report) {
      const programError = programStepError("inspect_structure");
      if (programError) return programError;
      const sourceId = await sourceIdForObservedRun(params, signal, observedEvidenceIdsBySource);
      if (pendingClosureRecovery?.actions.has("continue_document")) {
        return errorResult(
          "closure_recovery_inventory_required",
          "Continue the bounded document traversal with docpin_inventory and fetch newly observed evidence before retrying closure; do not redelegate the fixed Structure Scout strategy.",
        );
      }
      const ids = Array.isArray(params.evidence_ids) ? [...new Set(params.evidence_ids.filter((item) => typeof item === "string"))].slice(0, 24) : [];
      if (!ids.length && researchStrategyBySource.get(sourceId) !== "structure_scout") {
        return errorResult("research_strategy_fixed", "A no-id Structure Scout handoff is available only when Parent froze structure_scout on the first inventory call.");
      }
      const observedIds = observedEvidenceIdsBySource.get(sourceId);
      if (ids.some((id) => !observedIds?.has(id) || !scoutCandidateLedger.has(id))) {
        return errorResult("structure_scout_ids_unobserved", "Use only exact candidate ids returned by inventory in this request.");
      }
      if (!ids.length && !inventoryInspectedSources.has(sourceId) && !spineInspectedSources.has(sourceId)) {
        return errorResult("structure_scout_structure_required", "Inspect the ready Semantic Spine or one bounded fallback inventory page before delegating structural traversal.");
      }
      report?.("selecting", liveScopeTargets("Selecting relevant sections"));
      const result = ids.length
        ? await runStructureScout(sourceId, signal, ctx, new Map(ids.map((id) => [id, scoutCandidateLedger.get(id)])), false)
        : await runExpandedStructureScout(sourceId, signal, ctx);
      if (result?.details?.ok === true && !completeProgramStep("inspect_structure")) {
        return errorResult("evidence_program_step_not_ready", "The delegated structure inspection could not be committed to the request-scoped Evidence Program.");
      }
      return result;
    },
  });

  const visualScoutSpec = {
    name: "docpin_visual_scout",
    label: "DocPin visual scout",
    description: "Convert one to three explicitly inspected Pi-native page images into source-bound bounded visual certificates with one fresh image-capable Pi child. The child returns observations and gaps, never an answer.",
    parameters: sourceParameters({
      evidence_ids: { type: "array", minItems: 1, maxItems: MAX_VISUAL_SCOUT_ANCHORS, items: { type: "string" } },
    }, ["evidence_ids"]),
    async run(params, signal, ctx, report) {
      const certificationError = await ensureProgramCertified(ctx, signal);
      if (certificationError) return certificationError;
      const programError = programStepError("inspect_visual");
      if (programError) return programError;
      const sourceId = await sourceIdForObservedRun(params, signal, observedEvidenceIdsBySource);
      const rawIds = Array.isArray(params.evidence_ids) ? params.evidence_ids : [];
      const evidenceIds = [...new Set(rawIds.filter((item) => typeof item === "string" && item.trim()).map((item) => item.trim()))];
      if (evidenceIds.length < 1 || evidenceIds.length > MAX_VISUAL_SCOUT_ANCHORS || evidenceIds.length !== rawIds.length) {
        return errorResult("visual_scout_evidence_invalid", "Pass one to three distinct exact evidence ids whose Pi-native images were inspected in this request.");
      }
      const observedIds = observedEvidenceIdsBySource.get(sourceId);
      const pending = [];
      const existing = new Map();
      for (const evidenceId of evidenceIds) {
        if (!observedIds?.has(evidenceId)) {
          return errorResult("visual_scout_evidence_unobserved", "Inspect every exact id with docpin_visual_evidence before invoking the bounded visual scout.");
        }
        const key = visualCertificateKey(sourceId, evidenceId);
        const inFlight = visualAnchorInflight.get(key);
        if (inFlight) await inFlight;
        const pendingItem = visualPendingEvidence.get(key);
        const certificate = visualCertificates.get(key);
        if (pendingItem && (!certificate || !visualCertificateCovers(certificate, pendingItem.context?.obligation_ids || []))) {
          pending.push({ evidence_id: evidenceId, image: pendingItem.image, context: pendingItem.context });
        } else if (certificate) {
          existing.set(evidenceId, certificate);
        } else {
          return errorResult("visual_scout_evidence_unobserved", "Inspect every exact id with docpin_visual_evidence before invoking the bounded visual scout.");
        }
      }
      let result = null;
      let created = [];
      if (pending.length) {
        const obligationIds = new Set(pending.flatMap((item) => item.context.obligation_ids));
        const obligations = scopePlan
          .flatMap((unit) => unit.obligations)
          .filter((item) => obligationIds.has(item.id));
        if (obligations.length !== obligationIds.size) {
          return errorResult("visual_scout_obligations_invalid", "The pending page anchors are not bound to the immutable request obligations.");
        }
        report?.("visual", liveDocumentTargets(evidenceIds, scoutCandidateLedger).map((item) => ({ ...item, state: "checking" })));
        try {
          result = await orchestrator.visualScout(ctx, signal, { items: pending, obligations });
        } catch (error) {
          const code = typeof error?.message === "string" && /^[a-z][a-z0-9_]{0,79}$/.test(error.message)
            ? error.message : "visual_scout_unknown";
          return errorResult("visual_scout_failed", "The bounded visual scout could not inspect this evidence.", {
            failure_stage: code,
            ...(error?.schemaIssue ? { failure_issue: error.schemaIssue } : {}),
          });
        }
        const targets = pending.map((item) => ({
          evidence_id: item.evidence_id,
          obligation_ids: item.context.obligation_ids,
        }));
        created = boundedVisualScoutCertificates(result?.result, sourceId, targets, result) || [];
        if (created.length !== pending.length) {
          return errorResult("visual_scout_result_invalid", "The visual scout returned an invalid bounded result.");
        }
        const newCertificateKeys = created
          .map((certificate) => visualCertificateKey(sourceId, certificate.evidence_id))
          .filter((key) => !visualCertificates.has(key));
        if (visualCertificates.size + new Set(newCertificateKeys).size > MAX_VISUAL_CERTIFICATES) {
          return errorResult("visual_scout_certificate_limit", "The request-scoped visual-anchor certificate limit has been reached.");
        }
        if (!completeProgramStep("inspect_visual")) {
          return errorResult("evidence_program_step_not_ready", "The visual certificate step could not be committed to the request-scoped Evidence Program.");
        }
        for (const certificate of created) {
          const key = visualCertificateKey(sourceId, certificate.evidence_id);
          const merged = mergeVisualCertificates(visualCertificates.get(key), certificate);
          if (!merged) {
            return errorResult("visual_scout_certificate_overflow", "The cumulative visual certificate exceeded its bounded support contract.");
          }
          visualCertificates.set(key, merged);
          visualCertificateGenerations.set(key, artifactGenerationsBySource.get(sourceId));
          visualPendingEvidence.delete(key);
          existing.set(certificate.evidence_id, merged);
        }
      }
      const certificates = evidenceIds.map((evidenceId) => existing.get(evidenceId));
      return textResult({
        ok: true,
        source_id: sourceId,
        certificates,
        scout: {
          role: "visual_scout",
          generation: Number.isInteger(result?.generation) ? result.generation : 0,
          duration_ms: Number.isInteger(result?.duration_ms) ? Math.max(0, result.duration_ms) : 0,
          events: Array.isArray(result?.events) ? result.events.slice(0, 12) : [],
          usage: result?.usage && typeof result.usage === "object" ? result.usage : {},
          reused: pending.length === 0,
        },
      });
    },
  };
  register(pi, visualScoutSpec);

  register(pi, {
    name: "docpin_prepare",
    label: "DocPin prepare",
    description: "Ask the server to prepare Paper Agent parser/status/inventory evidence for the active source.",
    parameters: sourceParameters(),
    async run(params, signal, ctx) {
      const sourceId = await activeSourceId(params, signal);
      const result = await requestJson("/api/paper-agent/prepare", { method: "POST", body: { source_id: sourceId }, signal });
      return textResult(result.data);
    },
  });

  register(pi, {
    name: "docpin_evidence",
    label: "DocPin evidence",
    description: "Fetch selected evidence details for explicit evidence ids chosen by the agent.",
    parameters: sourceParameters({
      evidence_ids: { type: "array", items: { type: "string" } },
    }, ["evidence_ids"]),
    async run(params, signal, _ctx, report) {
      const evidenceIds = Array.isArray(params.evidence_ids) ? params.evidence_ids.filter((item) => typeof item === "string") : [];
      if (evidenceIds.length === 0) {
        return errorResult("missing_evidence_ids", "Pass one or more evidence ids selected from docpin_inventory.");
      }
      if (evidenceIds.some((item) => STATUS_CHUNK_ID_RE.test(item))) {
        return errorResult("status_chunk_id_unsupported", "Status chunk ids are not inventory evidence ids. Inspect docpin_inventory first.");
      }
      const sourceId = await sourceIdForObservedRun(params, signal, observedEvidenceIdsBySource);
      const continuingDocumentRecovery = pendingClosureRecovery?.actions.has("continue_document") === true;
      if (researchStrategyBySource.get(sourceId) === "structure_scout" && !structureScoutDelegatedSources.has(sourceId)) {
        return structureScoutRequiredResult(sourceId);
      }
      if (structureScoutDelegatedSources.has(sourceId) && !continuingDocumentRecovery) {
        const selectedIds = [...(structureScoutEvidenceIdsBySource.get(sourceId) || [])];
        if (!structureScoutEvidenceFetchedSources.has(sourceId)) {
          if (evidenceIds.length !== new Set(evidenceIds).size || !sameIdSet(evidenceIds, selectedIds)) {
            return errorResult(
              "structure_scout_evidence_batch_required",
              "Fetch the exact bounded evidence set returned by the Structure Scout in one request.",
              { evidence_ids: selectedIds },
            );
          }
        } else {
          if (structureScoutSupplementFetchedSources.has(sourceId)) {
            return errorResult("structure_scout_evidence_already_fetched", "The delegated and relation-derived evidence batches were already fetched for this request.");
          }
          const relationIds = structureScoutRelationIdsBySource.get(sourceId) || new Set();
          if (
            evidenceIds.length > MAX_POST_SCOUT_EVIDENCE_IDS
            || evidenceIds.length !== new Set(evidenceIds).size
            || evidenceIds.some((id) => !relationIds.has(id) || evidenceLedger.has(id))
          ) {
            return errorResult(
              "structure_scout_relation_evidence_required",
              "Fetch at most one bounded batch containing only new ids observed through the post-Scout relation expansion.",
            );
          }
        }
      }
      if (spineStatusBySource.get(sourceId) === "ready" && !spineInspectedSources.has(sourceId)) {
        return errorResult(
          "semantic_spine_inspection_required",
          "Inspect the ready Semantic Spine index before selecting exact evidence for this source generation.",
        );
      }
      const programError = programStepError("fetch_evidence");
      if (programError) return programError;
      const observedIds = observedEvidenceIdsBySource.get(sourceId);
      const unobservedIds = evidenceIds.filter((item) => !observedIds?.has(item));
      if (unobservedIds.length > 0) {
        return errorResult(
          "evidence_id_unobserved",
          "Use the exact evidence id returned by docpin_inventory or docpin_evidence_candidates; never reconstruct an id or its hash.",
          { evidence_ids: unobservedIds.slice(0, 8) },
        );
      }
      report?.("reading", liveDocumentTargets(evidenceIds, scoutCandidateLedger));
      const previousIds = new Set(evidenceLedger.keys());
      const result = await requestJson("/api/paper-agent/evidence", { method: "POST", body: {
        source_id: sourceId, ids: evidenceIds,
        ...(scopePlan.some(unit => unit.derivations?.length) ? {include_section_context: true} : {}),
      }, signal });
      if (result.ok) {
        bindArtifactGeneration(sourceId, result.data);
        rememberEvidenceLedger(result.data, evidenceLedger);
        rememberEvidenceIds(result.data, observedIds);
        const contextIds = new Set(result.data.section_context?.evidence_ids || []);
        if (contextIds.size) result.data.selected_details = result.data.selected_details.filter(item => (
          !contextIds.has(item.id) || !previousIds.has(item.id)
        ));
        if (structureScoutDelegatedSources.has(sourceId)) {
          if (structureScoutEvidenceFetchedSources.has(sourceId)) structureScoutSupplementFetchedSources.add(sourceId);
          else structureScoutEvidenceFetchedSources.add(sourceId);
        }
        if (!completeProgramStep("fetch_evidence")) {
          return errorResult("evidence_program_step_not_ready", "The evidence fetch step could not be committed to the request-scoped Evidence Program.");
        }
      }
      return textResult(result.data);
    },
  });

  register(pi, {
    name: "docpin_retrieval",
    label: "DocPin retrieval",
    description: "Fetch bounded structural retrieval context for a question without letting Python produce the final answer.",
    parameters: sourceParameters({
      question: { type: "string" },
    }, ["question"]),
    async run(params, signal) {
      const programError = programStepError("inspect_structure");
      if (programError) return programError;
      const question = typeof params.question === "string" ? params.question.trim() : "";
      if (!question) {
        return errorResult("missing_question", "Pass the user question for bounded retrieval.");
      }
      const sourceId = await activeSourceId(params, signal);
      if (structureScoutDelegatedSources.has(sourceId)) {
        return textResult(delegatedTraversalResult(sourceId));
      }
      if (researchStrategyBySource.get(sourceId) === "structure_scout") {
        return structureScoutRequiredResult(sourceId);
      }
      const result = await requestJson("/api/paper-agent/retrieval", { method: "POST", body: { source_id: sourceId, question }, signal });
      if (result.ok && !completeProgramStep("inspect_structure")) {
        return errorResult("evidence_program_step_not_ready", "The structure inspection step could not be committed to the request-scoped Evidence Program.");
      }
      return textResult(result.data);
    },
  });
  return {
    orchestrator,
    trustedRequestTexts: () => trustedRequestContext,
    historyReferenceContext: () => referenceExplanations,
    completionContext: () => trustedCompletionContext,
  };
}

function navigationParameters(extra = {}, required = []) {
  const parameters = sourceParameters({
    cursor: { type: "string", description: "Opaque next_cursor returned by the previous inventory call." },
    scope: { type: "string", enum: ["document", "kind", "page", "section"] },
    kind: { type: "string", enum: ["document", "page", "section", "text", "table", "figure", "caption", "equation", "reference", "unknown"] },
    page: { type: "integer", minimum: 1 },
    section_id: { type: "string", pattern: "^sec-" },
    limit: { type: "integer", minimum: 1, maximum: MAX_NAVIGATION_LIMIT },
    text_query: { type: "string", maxLength: 160, description: "Optional literal phrase in the document language. Searches native Docling text across the requested scope, in source order; results are discovery only, never proof of semantic or whole-document completeness." },
    ...extra,
  }, required);
  parameters.anyOf = [
    { required: ["cursor"], properties: { cursor: { minLength: 1 } } },
    { not: { required: ["scope"] } },
    { required: ["scope"], properties: { scope: { const: "document" } } },
    ...[["kind", "kind"], ["page", "page"], ["section", "section_id"]].map(([scope, field]) => ({
      required: ["scope", field], properties: { scope: { const: scope } },
    })),
  ];
  return parameters;
}

function navigationQuery(sourceId, params, overrideLimit) {
  if (typeof params.cursor === "string" && params.cursor) {
    return { source_id: sourceId, cursor: params.cursor };
  }
  const scope = ["document", "kind", "page", "section"].includes(params.scope) ? params.scope : "document";
  const requestedLimit = Number.isInteger(overrideLimit) ? overrideLimit : Number.isInteger(params.limit) ? params.limit : 24;
  const values = {
    source_id: sourceId,
    scope,
    limit: Math.max(1, Math.min(MAX_NAVIGATION_LIMIT, requestedLimit)),
    ...(typeof params.text_query === "string" && params.text_query.trim() ? { text_query: params.text_query.trim().slice(0, 160) } : {}),
  };
  if (scope === "kind" && typeof params.kind === "string") {
    values.kind = params.kind;
  } else if (scope === "page" && Number.isInteger(params.page)) {
    values.page = params.page;
  } else if (scope === "section" && typeof params.section_id === "string") {
    values.section_id = params.section_id;
  }
  return values;
}

export default function paperResearchCompanion(pi) {
  const historyOptions = registerPaperResearchCompanion(pi);
  registerHistoryMode(pi, historyOptions);
}
