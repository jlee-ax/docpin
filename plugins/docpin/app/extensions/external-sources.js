import { spawn } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import { mkdtemp, open, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { isDeepStrictEqual } from "node:util";

import { containsUnsafeJson, errorResult, register, textResult } from "./docpin-client.js";
import {
  CHILD_PROVIDER_FAILURE_CODES,
  createAgentOrchestrator,
  validAcceptedExternalAuthorityCertificate,
  validExternalSupportBindings,
  boundedExternalAuthoritySource,
  boundedExternalFragmentManifest,
  externalSupportPassages,
  validateExternalFragmentSelection,
  validateExternalContinuationContext,
  externalContinuationReadingContext,
  validExternalSupportExtension,
  sourcePublicIdentityContext,
} from "./pi-agent-orchestrator.js";
import { searchLearningResources, searchScholarly, searchScholarlyRelations } from "./scholarly-search.js";
import { LOCATOR_BOUNDS, normalizeDiscoveryLocators } from "./external-discovery-locator.js";
import { mergeExternalFragmentReads } from "./external-fragment-context.js";
import { prepareExternalNativeAuthoritySource, buildExternalFragmentWindowContract,
  externalFragmentWindowCost, externalFragmentPriorityContract, reserveExternalFragmentPriorities,
  MAX_EXTERNAL_READING_SNAPSHOT_BYTES } from "./external-reading-context.js";

async function readNativeSnapshotInput(fetchOptions, rawUrl) {
  let file;
  try {
    file = await open(fetchOptions.snapshotPath, "r");
    const size = (await file.stat()).size;
    if (!Number.isSafeInteger(size) || size < 1 || size > MAX_EXTERNAL_READING_SNAPSHOT_BYTES)
      throw new Error("external_reading_context_invalid");
    const bytes = Buffer.alloc(size + 1);
    let offset = 0;
    while (offset < bytes.length) {
      const {bytesRead} = await file.read(bytes, offset, bytes.length - offset, offset);
      if (!bytesRead) break;
      offset += bytesRead;
    }
    return {snapshotBytes: bytes.subarray(0, offset), snapshotSha256: fetchOptions.snapshotDigest,
      requestSha256: createHash("sha256").update(rawUrl).digest("hex")};
  } finally {await file?.close().catch(() => {});}
}

const DEFAULT_SEARCH_BASE_URL = "http://127.0.0.1:8888";
const FETCH_HELPER = fileURLToPath(new URL("../scripts/external_source_fetch.py", import.meta.url));
const MAX_CANDIDATES = 40;
const MAX_SEARCH_RESULTS_INSPECTED = 128;
const MAX_SEARCH_PROVIDERS = 16;
const MAX_CANDIDATES_PER_PROVIDER = 8;
const MAX_LINKED_CANDIDATES = 32;
const MAX_SEARCHES = 6;
const MAX_SEARCH_TARGETS = 6;
const MAX_TOTAL_SEARCHES = 6;
const MAX_FETCHES = 6;
const MAX_ACCEPTED_SOURCES = 3;
const MAX_FETCHES_PER_SEARCH = 2;
const MAX_RECOVERY_SELECTIONS = 2;
const MAX_EXTERNAL_FRAGMENT_SELECTIONS = 6;
const MAX_EXTERNAL_FRAGMENT_QUERY_CHARS = 120;
const MAX_FRAGMENT_SELECTION_HISTORY = MAX_FETCHES * 2;
const MAX_FRAGMENT_SCOUT_CONTEXT_CHARS = 32 * 1024;
const MAX_QUERY_CHARS = 180;
const MAX_METADATA_REQUEST_SPAN_CHARS = 600;
const MAX_CERTIFIED_REQUEST_CHARS = 8_000;
const MAX_EXTERNAL_SUPPORT_SPANS = 12;
const MAX_EXTERNAL_SUPPORT_SPAN_CHARS = 1_600;
const MAX_EXTERNAL_SUPPORT_TOTAL_CHARS = 12_000;
const MAX_SEARCH_BYTES = 512 * 1024;
const MAX_HELPER_BYTES = 128 * 1024;
const MAX_HELPER_STATUS_BYTES = 2 * 1024;
const FETCH_NETWORK_TIMEOUT_MS = 30_000;
const FETCH_HELPER_TIMEOUT_MS = 120_000;
const ORIENTATION_PDF_PARSE_TIMEOUT_MS = 45_000;
const ORIENTATION_PDF_PARSE_WITH_FALLBACK_TIMEOUT_MS = 30_000;
const FETCH_HELPER_STOP_GRACE_MS = 500;
const EXTERNAL_FRAGMENT_ID_RE = /^fragment-[0-9a-f]{12}$/i;
const EXTERNAL_ERROR_CODES = new Set([
  "external_search_configuration_invalid",
  "external_search_response_invalid",
  "external_search_response_too_large",
  "external_source_fetch_aborted",
  "external_source_fetch_failed",
  "external_source_fetch_response_invalid",
  "external_source_fetch_response_too_large",
  "external_source_fetch_timeout",
]);
const SAFE_AUTHORITY_FAILURE_STAGES = new Set([
  "external_source_authority_input_invalid",
  "external_authority_review_invalid",
  "external_support_spans_too_long",
  "external_source_support_budget_exhausted",
  "external_support_span_not_exact",
  "external_support_passage_index_invalid",
  "external_authority_classification_invalid",
  "pi_agent_sdk_unavailable",
  "pi_child_context_unavailable",
  "pi_child_capability_violation",
  ...CHILD_PROVIDER_FAILURE_CODES,
  "pi_child_submission_missing",
]);
const SAFE_FRAGMENT_FAILURE_CODES = new Set([
  "external_fragment_scout_context_invalid",
  "external_fragment_scout_selection_invalid",
  "external_fragment_scout_coverage_invalid",
  "external_source_fragment_response_invalid",
  "external_evidence_focus_invalid",
  "pi_agent_sdk_unavailable",
  "pi_child_context_unavailable",
  "pi_child_capability_violation",
  "pi_child_submission_missing",
  ...CHILD_PROVIDER_FAILURE_CODES,
]);
const EXTERNAL_FETCH_RECEIPT_STATUSES = new Set([
  "accepted",
  "authority_rejected",
  "authority_failed",
  "duplicate",
  "fetch_failed",
]);
const SEARCH_ENGINES_BY_LANE = Object.freeze({
  canonical_identity: "arxiv,openalex,crossref,pubmed,google scholar,github",
  claim_relation: "arxiv,openalex,crossref,pubmed,github,google cse,google scholar",
});
const SEARCH_ENGINES_BY_STRATEGY = Object.freeze({
  official_relation_only: "brave,google cse,semantic scholar,openairepublications,wikipedia",
});
const SEARCH_SOURCE_STRATEGIES = new Set(["canonical_then_relation", "primary_relation_only", "official_relation_only"]);
const ORIENTATION_RECOVERY_RELATIONS = new Set(["canonical_pdf", "paper_pdf", "publisher_fulltext"]);
const MAX_RECOVERY_BYTES = 1024 * 1024;
const MAX_RECOVERY_FRONTIER = MAX_CANDIDATES + MAX_LINKED_CANDIDATES;
const RECOVERY_CANDIDATE_RE = /^candidate-[0-9a-f]{12}$/;
const RECOVERY_SOURCE_RE = /^web-[0-9a-f]{12}$/;
const RECOVERY_TARGET_RE = /^(?:target-[0-9a-f]{16}|target-default)$/;
const RECOVERY_OBLIGATION_RE = /^unit-\d+-obligation-\d+$/;

function recoveryAssert(valid) {
  if (!valid) throw new Error("external_recovery_state_invalid");
}

function recoveryRecord(value, required, optional = []) {
  recoveryAssert(value && typeof value === "object" && !Array.isArray(value));
  recoveryAssert(required.every(key => Object.hasOwn(value, key))
    && Object.keys(value).every(key => required.includes(key) || optional.includes(key)));
}

function recoveryString(value, limit, pattern) {
  recoveryAssert(typeof value === "string" && value.length <= limit && (!pattern || pattern.test(value)));
}

function recoveryCount(value, limit = Number.MAX_SAFE_INTEGER) {
  recoveryAssert(Number.isSafeInteger(value) && value >= 0 && value <= limit);
}

function recoveryArray(value, limit, validate, unique = false) {
  recoveryAssert(Array.isArray(value) && value.length <= limit);
  value.forEach(validate);
  if (unique) recoveryAssert(new Set(value).size === value.length);
}

function recoveryPairs(value, limit, validateKey, validateValue) {
  recoveryArray(value, limit, entry => {
    recoveryAssert(Array.isArray(entry) && entry.length === 2);
    validateKey(entry[0]);
    validateValue(entry[1]);
  });
  const result = new Map(value);
  recoveryAssert(result.size === value.length);
  return result;
}

function recoveryUrl(value) {
  recoveryString(value, 2000);
  recoveryAssert(Boolean(displayUrl(value)));
  const parsed = new URL(value);
  recoveryAssert(!parsed.hash && !containsUnsafeJson(Object.fromEntries(parsed.searchParams)));
}

function recoveryHost(value) {
  recoveryString(value, 253);
  recoveryAssert(Boolean(value) && candidateOriginHost(`https://${value}/`) === value);
}

function recoveryObligations(value) {
  recoveryArray(value, 24, id => recoveryString(id, 80, RECOVERY_OBLIGATION_RE), true);
}

function recoveryMetadata(value, seed = false) {
  recoveryRecord(value, [], ["openalex_id", "title", "candidate_id", "display_url", "relation", "label", "snippet", "discovery_provider", "untrusted_search_result", ...(seed ? ["direction"] : [])]);
  for (const [key, limit] of [["openalex_id", 160], ["title", 500], ["relation", 40], ["label", 180], ["snippet", 220], ["discovery_provider", 40]]) {
    if (Object.hasOwn(value, key)) recoveryString(value[key], limit);
  }
  if (Object.hasOwn(value, "candidate_id")) recoveryString(value.candidate_id, 22, RECOVERY_CANDIDATE_RE);
  if (Object.hasOwn(value, "display_url")) {
    recoveryUrl(value.display_url);
    recoveryAssert(displayUrl(value.display_url) === value.display_url);
  }
  if (Object.hasOwn(value, "untrusted_search_result")) recoveryAssert(value.untrusted_search_result === true);
  if (Object.hasOwn(value, "direction")) recoveryAssert(["references", "citations"].includes(value.direction));
}

function recoveryFrontier(value, nonce, target = false) {
  const entriesKey = target ? "candidateEntries" : "entries";
  const metadataKey = target ? "candidateMetadataEntries" : "metadata";
  const entries = recoveryPairs(value[entriesKey], MAX_RECOVERY_FRONTIER,
    id => recoveryString(id, 22, RECOVERY_CANDIDATE_RE), recoveryUrl);
  for (const [id, url] of entries) recoveryAssert(candidateId(url, nonce) === id);
  const metadata = recoveryPairs(value[metadataKey], MAX_RECOVERY_FRONTIER, id => {
    recoveryAssert(entries.has(id));
  }, metadata => recoveryMetadata(metadata));
  for (const [id, metadata] of value[metadataKey]) {
    recoveryAssert(!metadata.candidate_id || metadata.candidate_id === id);
    recoveryAssert(!metadata.display_url || metadata.display_url === displayUrl(entries.get(id)));
  }
  recoveryArray(value.preferredRecoveryCandidateIds, MAX_RECOVERY_SELECTIONS, id => recoveryAssert(entries.has(id)), true);
  const resourceRelations = observedResourceRelations(entries, metadata);
  if (value.candidateResourceRelations !== undefined) {
    recoveryAssert(isDeepStrictEqual(value.candidateResourceRelations, [...resourceRelations]));
  }
  if (value.candidateResourceSelection !== undefined) {
    recoveryAssert(value.candidateResourceRelations !== undefined);
    const selection = value.candidateResourceSelection;
    recoveryArray(selection, MAX_RECOVERY_SELECTIONS, choice => {
      recoveryRecord(choice, ["selected_candidate_id", "candidate_id"]);
      recoveryAssert(entries.has(choice.selected_candidate_id) && entries.has(choice.candidate_id));
      recoveryAssert(choice.selected_candidate_id === choice.candidate_id
        || resourceRelations.get(choice.selected_candidate_id) === choice.candidate_id);
    });
    recoveryAssert(new Set(selection.map(choice => choice.selected_candidate_id)).size === selection.length
      && selection.some(choice => choice.selected_candidate_id !== choice.candidate_id)
      && value.recoveryBeamConstrained && value.recoverySelectionUsed && !value.recoverySelectionRequired);
    const pending = [...new Set(selection.map(choice => choice.candidate_id))]
      .filter(id => !target || !value.attemptedCandidateIds.includes(id));
    recoveryAssert(isDeepStrictEqual(pending, value.preferredRecoveryCandidateIds));
  }
  for (const key of ["recoveryBeamConstrained", "recoverySelectionRequired", "recoverySelectionUsed"]) {
    recoveryAssert(typeof value[key] === "boolean");
  }
  recoveryAssert(!(value.recoverySelectionRequired && value.recoverySelectionUsed));
  if (value.recoverySelectionRequired) {
    const pending = [...entries.keys()].filter(id => !target || !value.attemptedCandidateIds.includes(id));
    const manifest = candidateScoutManifest(pending.map(id => metadata.get(id)));
    recoveryAssert(manifest.length === pending.length);
  }
  recoveryAssert(["none", "search", "linked", "identifier"].includes(value[target ? "currentFrontierOrigin" : "origin"]));
}

const RECOVERY_TARGET_FIELDS = [
  "searchInvocations", "searches", "searchPlan", "searchPlanIndex", "searchObservations", "lastRelationSeed", "citationRelationUsed",
  "activeSearchLane", "activeSearchConcept", "activeSearchBackend", "activeTargetSpan", "freshTargetPlan", "preferFallbackSearch",
  "attemptedCandidateIds", "candidateEntries", "candidateMetadataEntries", "fallbackCandidateFrontiers", "preferredRecoveryCandidateIds",
  "recoveryBeamConstrained", "recoverySelectionRequired", "recoverySelectionUsed", "currentFrontierOrigin", "currentSearchFetchAttempts",
  "currentSearchFetchBudget", "linkedRecoveryAllowanceUsed", "lastCandidateCount",
];

function recoveryTargetState(value, nonce, fetches) {
  recoveryRecord(value, RECOVERY_TARGET_FIELDS, ["candidateResourceRelations", "candidateResourceSelection"]);
  recoveryCount(value.searchInvocations, MAX_SEARCHES);
  recoveryCount(value.searches, value.searchInvocations);
  recoveryCount(value.searchPlanIndex, MAX_SEARCHES);
  if (value.searchPlan === null) recoveryAssert(value.searchPlanIndex === 0);
  else {
    const plan = value.searchPlan;
    recoveryRecord(plan, ["queries", "sourceStrategy", "targetSpan", "canonicalTerm", "generation", "events", "usage", "durationMs", "metadataUsed"]);
    recoveryArray(plan.queries, MAX_SEARCHES, query => {
      recoveryRecord(query, ["lane", "query"], ["search_surface"]);
      recoveryAssert(["canonical_identity", "claim_relation"].includes(query.lane));
      if (Object.hasOwn(query, "search_surface")) recoveryAssert(["general", "repository"].includes(query.search_surface)
        && (query.search_surface !== "repository" || (query.lane === "claim_relation" && plan.sourceStrategy === "primary_relation_only")));
      recoveryString(query.query, MAX_QUERY_CHARS);
      recoveryAssert(Boolean(query.query.trim()));
    });
    recoveryAssert(plan.queries.length > value.searchPlanIndex
      && new Set(plan.queries.map(query => query.query.toLowerCase())).size === plan.queries.length);
    recoveryAssert(SEARCH_SOURCE_STRATEGIES.has(plan.sourceStrategy));
    recoveryString(plan.targetSpan, MAX_METADATA_REQUEST_SPAN_CHARS);
    recoveryString(plan.canonicalTerm, 120);
    recoveryCount(plan.generation);
    recoveryCount(plan.durationMs);
    recoveryAssert(typeof plan.metadataUsed === "boolean");
    recoveryRecord(plan.usage, ["model_usage", "context_usage"]);
    recoveryRecord(plan.usage.model_usage, ["input", "output", "cache_read"]);
    Object.values(plan.usage.model_usage).forEach(value => recoveryCount(value));
    recoveryCount(plan.usage.context_usage);
    recoveryArray(plan.events, 12, event => recoveryRecord(event, ["role", "generation", "sequence", "event", "tool"], ["status"]));
    const events = boundedChildEvents(plan.events, plan.generation, "search_scout", "docpin_submit_search_plan");
    recoveryAssert(events.length === plan.events.length && events.every((event, index) => (
      Object.keys(event).length === Object.keys(plan.events[index]).length
      && Object.keys(event).every(key => event[key] === plan.events[index][key])
    )));
  }
  recoveryArray(value.searchObservations, 5, observation => {
    recoveryRecord(observation, ["lane", "query", "status", "candidates"], ["source_role", "search_surface"]);
    recoveryAssert(["canonical_identity", "claim_relation"].includes(observation.lane));
    if (Object.hasOwn(observation, "search_surface")) recoveryAssert(["general", "repository"].includes(observation.search_surface)
      && (observation.search_surface !== "repository" || observation.lane === "claim_relation"));
    recoveryString(observation.query, MAX_QUERY_CHARS);
    recoveryAssert(["attempted", "failed", "candidates", "no_candidates", "no_citable_candidate", "candidate_scout_failed", "duplicate", "authority_failed", "authority_rejected", "accepted"].includes(observation.status));
    if (Object.hasOwn(observation, "source_role")) recoveryString(observation.source_role, 40);
    recoveryArray(observation.candidates, 4, candidate => {
      recoveryRecord(candidate, ["title", "origin_host"]);
      recoveryString(candidate.title, 180);
      recoveryHost(candidate.origin_host);
    });
  });
  if (value.lastRelationSeed !== null) recoveryMetadata(value.lastRelationSeed, true);
  for (const key of ["citationRelationUsed", "freshTargetPlan", "preferFallbackSearch", "linkedRecoveryAllowanceUsed"]) recoveryAssert(typeof value[key] === "boolean");
  recoveryAssert(["", "canonical_identity", "claim_relation"].includes(value.activeSearchLane));
  recoveryString(value.activeSearchConcept, 120);
  recoveryString(value.activeSearchBackend, 40);
  recoveryString(value.activeTargetSpan, MAX_METADATA_REQUEST_SPAN_CHARS);
  recoveryArray(value.attemptedCandidateIds, MAX_FETCHES, id => recoveryString(id, 22, RECOVERY_CANDIDATE_RE), true);
  recoveryFrontier(value, nonce, true);
  recoveryAssert(value.searches > 0 || (value.candidateEntries.length === 0 && value.fallbackCandidateFrontiers.length === 0 && value.currentSearchFetchAttempts === 0));
  recoveryArray(value.fallbackCandidateFrontiers, MAX_FETCHES, frontier => {
    recoveryRecord(frontier, ["entries", "metadata", "preferredRecoveryCandidateIds", "recoveryBeamConstrained", "recoverySelectionRequired", "recoverySelectionUsed", "origin"], ["candidateResourceRelations", "candidateResourceSelection"]);
    recoveryFrontier(frontier, nonce);
  });
  recoveryCount(value.currentSearchFetchBudget, MAX_FETCHES_PER_SEARCH + 2);
  recoveryAssert(value.currentSearchFetchBudget >= MAX_FETCHES_PER_SEARCH
    && (value.linkedRecoveryAllowanceUsed || value.currentSearchFetchBudget === MAX_FETCHES_PER_SEARCH));
  recoveryCount(value.currentSearchFetchAttempts, Math.min(fetches, value.currentSearchFetchBudget));
  recoveryCount(value.lastCandidateCount, MAX_RECOVERY_FRONTIER);
}

function recoveryAuthority(value, full = false) {
  recoveryRecord(value, ["source_id", "search_lane", "authority", "claim_relation", "source_role", "acceptable", "support_spans", "support_bindings", ...(full ? ["recovery_candidate_ids"] : [])], ["support_scope", "supported_obligation_ids", "source_content_sha256"]);
  recoveryAssert(validAcceptedExternalAuthorityCertificate(value));
  const legacy = value.support_scope === undefined && value.supported_obligation_ids === undefined;
  recoveryAssert(legacy ? Array.isArray(value.support_bindings) && value.support_bindings.length === 0
    : validExternalSupportBindings(value));
  recoveryString(value.source_id, 16, RECOVERY_SOURCE_RE);
  if (Object.hasOwn(value, "supported_obligation_ids")) recoveryObligations(value.supported_obligation_ids);
  if (full) {
    recoveryArray(value.support_spans, MAX_EXTERNAL_SUPPORT_SPANS, span => {
      recoveryString(span, MAX_EXTERNAL_SUPPORT_SPAN_CHARS);
      recoveryAssert(Boolean(span) && span === span.trim());
    }, true);
    recoveryAssert(value.support_spans.length > 0 && value.support_spans.reduce((sum, span) => sum + span.length, 0) <= MAX_EXTERNAL_SUPPORT_TOTAL_CHARS);
    recoveryArray(value.recovery_candidate_ids, MAX_RECOVERY_SELECTIONS, id => recoveryString(id, 22, RECOVERY_CANDIDATE_RE), true);
  }
}

function recoveryAcceptedSource(value) {
  recoveryRecord(value, ["evidence", "authorityReview"], ["retrieval_url"]);
  if (value.retrieval_url !== undefined) recoveryUrl(value.retrieval_url);
  recoveryAuthority(value.authorityReview, true);
  const evidence = value.evidence;
  recoveryRecord(evidence, ["source_id", "search_lane", "source_role", "support_scope", "supported_obligation_ids", "source_format", "title", "display_url", "support_spans", "support_bindings", "excerpt_truncated", "untrusted_external_content"], ["page_count", "source_content_sha256"]);
  const legacy = value.authorityReview.support_scope === undefined && value.authorityReview.supported_obligation_ids === undefined;
  recoveryAssert(legacy ? evidence.support_bindings.length === 0 && evidence.supported_obligation_ids.length === 0
    : validAcceptedExternalAuthorityCertificate(value.authorityReview, evidence));
  recoveryString(evidence.title, 240);
  recoveryString(evidence.source_format, 40);
  recoveryUrl(evidence.display_url);
  recoveryAssert(displayUrl(evidence.display_url) === evidence.display_url);
  recoveryObligations(evidence.supported_obligation_ids);
  recoveryAssert(typeof evidence.excerpt_truncated === "boolean" && evidence.untrusted_external_content === true);
  if (Object.hasOwn(evidence, "page_count")) {
    recoveryCount(evidence.page_count, 1_000_000);
    recoveryAssert(evidence.page_count > 0);
  }
  for (const key of ["source_id", "search_lane", "source_role", "support_spans", "support_bindings", "source_content_sha256"]) recoveryAssert(JSON.stringify(evidence[key]) === JSON.stringify(value.authorityReview[key]));
  recoveryAssert(evidence.support_scope === (value.authorityReview.support_scope || "direct")
    && JSON.stringify(evidence.supported_obligation_ids) === JSON.stringify(value.authorityReview.supported_obligation_ids || []));
}

function cloneRecoveryJson(value) {
  let nodes = 0;
  let bytes = 0;
  const seen = new Set();
  const copy = (item, depth = 0) => {
    recoveryAssert(++nodes <= 30_000 && depth <= 16);
    if (typeof item === "string") {
      recoveryString(item, 24_000);
      bytes += Buffer.byteLength(item, "utf8");
      recoveryAssert(bytes <= MAX_RECOVERY_BYTES);
      return item;
    }
    if (item === null || typeof item === "boolean") return item;
    if (typeof item === "number") { recoveryCount(item); return item; }
    const array = Array.isArray(item);
    recoveryAssert(item && typeof item === "object" && !seen.has(item)
      && (array ? Object.getPrototypeOf(item) === Array.prototype : [Object.prototype, null].includes(Object.getPrototypeOf(item))));
    seen.add(item);
    const keys = Reflect.ownKeys(item);
    recoveryAssert(keys.every(key => typeof key === "string") && keys.length <= (array ? MAX_RECOVERY_FRONTIER + 1 : 64));
    for (const key of keys) recoveryAssert(Object.hasOwn(Object.getOwnPropertyDescriptor(item, key), "value") && !["__proto__", "constructor", "prototype"].includes(key));
    let result;
    if (array) {
      recoveryAssert(keys.length === item.length + 1);
      result = item.map(child => copy(child, depth + 1));
    } else {
      result = {};
      for (const key of keys) {
        recoveryString(key, 80);
        bytes += Buffer.byteLength(key, "utf8");
        result[key] = copy(item[key], depth + 1);
      }
    }
    seen.delete(item);
    return result;
  };
  const result = copy(value);
  recoveryAssert(Buffer.byteLength(JSON.stringify(result), "utf8") <= MAX_RECOVERY_BYTES && !containsUnsafeJson(result));
  return result;
}

function validateExternalRecovery(value, policy) {
  const state = cloneRecoveryJson(value);
  const discoveryEnabled = policy.discoveryLocatorsEnabled === true;
  recoveryRecord(state, ["version", "policy", "requestNonce", "totalSearchInvocations", "totalSearches", "fetches", "fetchAttempts", "successfulFetches", "acceptedSourceIds", "acceptedSourceUrls", "acceptedAuthorityAudits", "acceptedSources", "acceptedSourceHosts", "sourceContinuationAttempts", "recoveryTargetObligationIds", "recoveryTargetMode", "requiredCitationSourceId", "authorityRetryRequired", "explicitRequestAuthorized", "activeTargetKey", "activeTargetState", "pendingTargetRequestSpan", "pendingTargetObligationIds", "searchTerminalReason", "attemptedExactUrls", "targetSearchStates", "targetOrder", ...(discoveryEnabled ? ["discoveryRecovery"] : [])], ["fragmentSelections", "external_continuation_context"]);
  recoveryAssert(state.version === (discoveryEnabled ? 2 : 1));
  recoveryRecord(state.policy, Object.keys(policy));
  recoveryAssert(Object.keys(policy).every(key => state.policy[key] === policy[key]));
  recoveryString(state.requestNonce, 32, /^[0-9a-f]{32}$/);
  recoveryCount(state.totalSearchInvocations, MAX_TOTAL_SEARCHES);
  recoveryCount(state.totalSearches, state.totalSearchInvocations);
  recoveryCount(state.fetches, MAX_FETCHES);
  recoveryAssert(state.fetches <= state.totalSearches * (MAX_FETCHES_PER_SEARCH + 2));
  recoveryAssert(state.fetchAttempts === state.fetches);
  recoveryCount(state.successfulFetches, state.fetches);
  recoveryArray(state.acceptedSourceIds, MAX_ACCEPTED_SOURCES, id => recoveryString(id, 16, RECOVERY_SOURCE_RE), true);
  recoveryArray(state.acceptedSourceUrls, MAX_ACCEPTED_SOURCES, recoveryUrl, true);
  const audits = recoveryPairs(state.acceptedAuthorityAudits, MAX_ACCEPTED_SOURCES, id => recoveryAssert(state.acceptedSourceIds.includes(id)), value => recoveryAuthority(value));
  const accepted = recoveryPairs(state.acceptedSources, MAX_ACCEPTED_SOURCES, id => recoveryAssert(state.acceptedSourceIds.includes(id)), recoveryAcceptedSource);
  recoveryAssert(audits.size === state.acceptedSourceIds.length && accepted.size === audits.size && state.acceptedSourceUrls.length === audits.size);
  for (const [id, audit] of audits) {
    const source = accepted.get(id);
    recoveryAssert(audit.source_id === id && source.evidence.source_id === id);
    for (const key of Object.keys(audit)) recoveryAssert(JSON.stringify(audit[key]) === JSON.stringify(source.authorityReview[key]));
    recoveryAssert(!source.evidence.source_content_sha256 || Boolean(source.retrieval_url));
    if (source.retrieval_url) recoveryAssert(state.acceptedSourceUrls.includes(source.retrieval_url));
  }
  const retrievalUrls = [...accepted.values()].flatMap(source => source.retrieval_url ? [source.retrieval_url] : []);
  recoveryAssert(new Set(retrievalUrls).size === retrievalUrls.length);
  const selections = state.fragmentSelections === undefined ? [] : state.fragmentSelections;
  recoveryArray(selections, Math.min(MAX_FRAGMENT_SELECTION_HISTORY, state.fetches * 2), selection => {
    recoveryRecord(selection, ["source_id", "source_content_sha256", "target_obligation_ids", "fragment_ids", "excerpt_sha256"]);
    recoveryString(selection.source_id, 16, RECOVERY_SOURCE_RE);
    recoveryString(selection.source_content_sha256, 64, /^[0-9a-f]{64}$/);
    recoveryString(selection.excerpt_sha256, 64, /^[0-9a-f]{64}$/);
    recoveryObligations(selection.target_obligation_ids);
    recoveryAssert(selection.target_obligation_ids.length > 0);
    recoveryArray(selection.fragment_ids, MAX_EXTERNAL_FRAGMENT_SELECTIONS,
      id => recoveryString(id, 21, EXTERNAL_FRAGMENT_ID_RE), true);
    recoveryAssert(selection.fragment_ids.length > 0);
    const source = accepted.get(selection.source_id);
    recoveryAssert(!source || source.evidence.source_content_sha256 === selection.source_content_sha256);
  });
  recoveryAssert(new Set(selections.map(selection => JSON.stringify(selection))).size === selections.length);
  recoveryArray(state.sourceContinuationAttempts, MAX_FETCHES, key => recoveryString(key, 64, /^[0-9a-f]{64}$/), true);
  recoveryAssert(state.sourceContinuationAttempts.length <= state.fetches);
  recoveryArray(state.acceptedSourceHosts, MAX_FETCHES, recoveryHost, true);
  recoveryAssert(state.acceptedSourceHosts.length <= state.successfulFetches);
  for (const source of accepted.values()) recoveryAssert(state.acceptedSourceHosts.includes(candidateOriginHost(source.evidence.display_url)));
  recoveryAssert(policy.authorityReviewRequired ? audits.size === state.successfulFetches : audits.size === 0);
  recoveryString(state.requiredCitationSourceId, 16);
  recoveryAssert(!state.requiredCitationSourceId || RECOVERY_SOURCE_RE.test(state.requiredCitationSourceId));
  if (policy.authorityReviewRequired) recoveryAssert(state.requiredCitationSourceId === (state.acceptedSourceIds.at(-1) || ""));
  recoveryObligations(state.recoveryTargetObligationIds);
  recoveryAssert(["automatic", "targeted"].includes(state.recoveryTargetMode));
  recoveryAssert(state.recoveryTargetMode !== "targeted" || state.recoveryTargetObligationIds.length > 0);
  if (state.external_continuation_context !== undefined) {
    let context;
    try {context = validateExternalContinuationContext(state.external_continuation_context);} catch {recoveryAssert(false);}
    recoveryAssert(state.recoveryTargetMode === "targeted"
      && state.recoveryTargetObligationIds.every(id => context.targets.some(target => target.obligation_id === id))
      && Array.isArray(state.pendingTargetObligationIds)
      && state.pendingTargetObligationIds.every(id => state.recoveryTargetObligationIds.includes(id)));
    for (const source of context.sources) {
      const retained = accepted.get(source.source_id), current = audits.get(source.source_id);
      recoveryAssert(retained && current && retained.evidence.source_content_sha256 === source.source_content_sha256);
      const originalRecord = {...retained.evidence, support_spans: source.authority.support_spans,
        support_bindings: source.authority.support_bindings, supported_obligation_ids: source.authority.supported_obligation_ids};
      recoveryAssert(isDeepStrictEqual(source.authority, current)
        || validExternalSupportExtension(source.authority, current, originalRecord, retained.evidence));
    }
  }
  recoveryObligations(state.pendingTargetObligationIds);
  recoveryString(state.pendingTargetRequestSpan, MAX_METADATA_REQUEST_SPAN_CHARS);
  recoveryAssert(typeof state.authorityRetryRequired === "boolean" && typeof state.explicitRequestAuthorized === "boolean");
  recoveryAssert(["", "external_search_anchor_missing"].includes(state.searchTerminalReason));
  recoveryArray(state.attemptedExactUrls, MAX_TOTAL_SEARCHES, recoveryUrl, true);
  recoveryArray(state.targetOrder, MAX_SEARCH_TARGETS, key => recoveryString(key, 23, RECOVERY_TARGET_RE), true);
  recoveryString(state.activeTargetKey, 23);
  recoveryAssert(!state.activeTargetKey || state.targetOrder.includes(state.activeTargetKey));
  recoveryTargetState(state.activeTargetState, state.requestNonce, state.fetches);
  const targets = recoveryPairs(state.targetSearchStates, MAX_SEARCH_TARGETS, key => recoveryAssert(state.targetOrder.includes(key) && key !== state.activeTargetKey), value => recoveryTargetState(value, state.requestNonce, state.fetches));
  recoveryAssert(targets.size + (state.activeTargetKey ? 1 : 0) === state.targetOrder.length);
  const allTargets = [...targets.values(), state.activeTargetState];
  recoveryAssert(allTargets.reduce((sum, target) => sum + target.searchInvocations, 0) === state.totalSearchInvocations
    && allTargets.reduce((sum, target) => sum + target.searches, 0) === state.totalSearches
    && allTargets.reduce((sum, target) => sum + target.attemptedCandidateIds.length, 0) <= state.fetches
    && allTargets.reduce((sum, target) => sum + target.currentSearchFetchAttempts, 0) <= state.fetches);
  recoveryAssert(state.activeTargetKey || (state.totalSearchInvocations === 0 && state.fetches === 0 && state.targetOrder.length === 0));
  if (discoveryEnabled) {
    const discovery = state.discoveryRecovery;
    recoveryRecord(discovery, ["attempted", "supplied", "query", "targetKey", "targetObligationIds", "searchAttempt", "locators"]);
    recoveryAssert(typeof discovery.attempted === "boolean" && typeof discovery.supplied === "boolean");
    recoveryString(discovery.query, MAX_QUERY_CHARS);
    recoveryString(discovery.targetKey, 23);
    recoveryObligations(discovery.targetObligationIds);
    recoveryCount(discovery.searchAttempt, state.totalSearches);
    recoveryArray(discovery.locators, LOCATOR_BOUNDS.proposals, locator => {
      recoveryRecord(locator, ["title", "url", "source_name", "resource_name", "engine", "discovery_only", "content"]);
      recoveryUrl(locator.url);
    });
    recoveryAssert(JSON.stringify(normalizeDiscoveryLocators(discovery.locators)) === JSON.stringify(discovery.locators)
      && discovery.supplied === (discovery.locators.length > 0));
    recoveryAssert(discovery.attempted
      ? discovery.searchAttempt > 0 && state.targetOrder.includes(discovery.targetKey)
        && discovery.targetObligationIds.length > 0 && Boolean(discovery.query.trim())
        && !/[\u0000-\u001f\u007f]/u.test(discovery.query)
      : discovery.searchAttempt === 0 && !discovery.targetKey && !discovery.query && !discovery.targetObligationIds.length && !discovery.supplied);
  }
  return state;
}

function externalErrorCode(error, fallback) {
  return error instanceof Error && EXTERNAL_ERROR_CODES.has(error.message) ? error.message : fallback;
}

export function safeAuthorityFailureStage(error) {
  const code = error instanceof Error ? error.message : "";
  return SAFE_AUTHORITY_FAILURE_STAGES.has(code) ? code : "authority_runtime_error";
}

function compactText(value, limit) {
  return String(value || "").replace(/[\u0000-\u001f\u007f]+/g, " ").replace(/\s+/g, " ").trim().slice(0, limit);
}

function trimIdentifier(value) {
  let result = String(value || "").trim();
  try { result = decodeURIComponent(result); } catch {}
  result = result.split(/[?#]/, 1)[0].replace(/[.,;:]+$/g, "");
  while (result.endsWith(")") && (result.match(/\(/g) || []).length < (result.match(/\)/g) || []).length) {
    result = result.slice(0, -1);
  }
  return result;
}

function sourceIdentifierText(value) {
  const text = String(value || "");
  const pattern = /https?:\/\/[^\s<>"'`]+/gi;
  const parts = [];
  let cursor = 0;
  for (let match; (match = pattern.exec(text));) {
    const raw = match[0];
    const opening = text.slice(0, match.index).trimEnd().at(-1);
    const closing = {"(": ")", "[": "]", "{": "}"}[opening];
    if (!closing) continue;
    let depth = 0;
    // An outer prose delimiter is not URL data; balanced inner pairs are.
    for (let index = 0; index < raw.length; index++) {
      if (raw[index] === opening) depth++;
      else if (raw[index] === closing) {
        if (!depth) {
          const end = match.index + index;
          parts.push(text.slice(cursor, end), " ");
          cursor = pattern.lastIndex = end;
          break;
        }
        depth--;
      }
    }
  }
  return parts.length ? parts.join("") + text.slice(cursor) : text;
}

export function exactScholarlySource(value) {
  const text = sourceIdentifierText(value);
  const found = new Map();
  const add = (kind, rawId, urlFor) => {
    const id = trimIdentifier(rawId);
    if (!id) return;
    const key = `${kind}:${id.toLowerCase()}`;
    found.set(key, { kind, id, url: urlFor(id) });
  };
  for (const pattern of [
    /\barxiv\s*:\s*([a-z-]+(?:\.[a-z]{2})?\/\d{7}(?:v\d+)?|\d{4}\.\d{4,5}(?:v\d+)?)/gi,
    /https?:\/\/(?:www\.)?arxiv\.org\/(?:abs|pdf|html)\/([a-z-]+(?:\.[a-z]{2})?\/\d{7}(?:v\d+)?|\d{4}\.\d{4,5}(?:v\d+)?)(?:\.pdf)?(?:[?#][^\s]*)?/gi,
  ]) {
    for (const match of text.matchAll(pattern)) add("arxiv", match[1], (id) => `https://arxiv.org/html/${id}`);
  }
  for (const match of text.matchAll(/(?:\bdoi\s*:\s*|https?:\/\/(?:dx\.)?doi\.org\/)(10\.\d{4,9}\/[^\s<>"']+)/gi)) {
    add("doi", match[1].toLowerCase(), (id) => `https://doi.org/${id}`);
  }
  for (const pattern of [
    /\bACL(?:\s+Anthology)?(?:\s*:\s*|\s+)([a-z]\d{2}-\d{4}|\d{4}\.[a-z0-9-]+(?:\.[a-z0-9-]+)+)/gi,
    /https?:\/\/(?:www\.)?aclanthology\.org\/([a-z0-9][a-z0-9.-]{1,79})(?:\.pdf)?\/?(?:[?#][^\s]*)?/gi,
  ]) {
    for (const match of text.matchAll(pattern)) {
      const id = trimIdentifier(match[1]).replace(/\.pdf$/i, "");
      add("acl", id, (normalized) => `https://aclanthology.org/${normalized}/`);
    }
  }
  for (const pattern of [
    /\bPMID\s*:\s*(\d{1,12})\b/gi,
    /https?:\/\/pubmed\.ncbi\.nlm\.nih\.gov\/(\d{1,12})\/?/gi,
  ]) {
    for (const match of text.matchAll(pattern)) add("pmid", match[1], (id) => `https://pubmed.ncbi.nlm.nih.gov/${id}/`);
  }
  for (const pattern of [
    /\bPMCID\s*:\s*(PMC\d+)\b/gi,
    /https?:\/\/pmc\.ncbi\.nlm\.nih\.gov\/articles\/(PMC\d+)\/?/gi,
  ]) {
    for (const match of text.matchAll(pattern)) add("pmcid", match[1].toUpperCase(), (id) => `https://pmc.ncbi.nlm.nih.gov/articles/${id}/`);
  }
  return found.size === 1 ? [...found.values()][0] : null;
}

export function exactRequestedSource(value) {
  const text = sourceIdentifierText(value);
  const scholarly = exactScholarlySource(text);
  if (scholarly) return scholarly;
  const urls = new Set();
  for (const match of text.matchAll(/https?:\/\/[^\s<>"'`]+/gi)) {
    let raw = match[0].replace(/[.,;:!?]+$/g, "");
    while (raw.endsWith(")") && (raw.match(/\(/g) || []).length < (raw.match(/\)/g) || []).length) raw = raw.slice(0, -1);
    try {
      const url = new URL(raw);
      if (url.username || url.password || url.href.length > 2000
        || containsUnsafeJson({ url: url.href, query: Object.fromEntries(url.searchParams) })) return null;
      url.hash = "";
      urls.add(url.href);
    } catch { return null; }
  }
  if (urls.size !== 1) return null;
  const url = [...urls][0];
  return { kind: "url", id: displayUrl(url), url };
}

function boundedFetchReceipt(payload, attempt, searchAttempt, lane, durationMs) {
  const rawError = typeof payload?.error === "string" && /^[a-z][a-z0-9_]{0,95}$/.test(payload.error)
    ? payload.error
    : "external_source_fetch_failed";
  let status = "fetch_failed";
  let failure = rawError;
  if (payload?.ok === true && /^web-[0-9a-f]{12}$/i.test(payload?.source_id || "")) {
    status = "accepted";
    failure = "none";
  } else if (rawError === "external_source_authority_insufficient") {
    status = "authority_rejected";
  } else if (rawError === "external_source_authority_review_failed") {
    status = "authority_failed";
    if (SAFE_AUTHORITY_FAILURE_STAGES.has(payload?.failure_stage)
      && payload.failure_stage.startsWith("external_")) failure = payload.failure_stage;
  } else if (rawError === "external_source_duplicate") {
    status = "duplicate";
  }
  if (!EXTERNAL_FETCH_RECEIPT_STATUSES.has(status)) throw new Error("external_fetch_receipt_invalid");
  return {
    attempt: Math.max(1, Math.min(MAX_FETCHES, attempt)),
    search_attempt: Math.max(1, Math.min(MAX_TOTAL_SEARCHES, searchAttempt)),
    lane: ["canonical_identity", "claim_relation"].includes(lane) ? lane : "canonical_identity",
    status,
    failure,
    duration_ms: Math.max(0, Math.min(FETCH_HELPER_TIMEOUT_MS, Math.round(durationMs))),
  };
}

export function boundedExternalEvidence(source, authorityReview) {
  const sourceId = typeof source?.source_id === "string" ? source.source_id : "";
  const boundedSource = boundedExternalAuthoritySource(source);
  const excerpt = boundedSource.excerpt;
  const passages = externalSupportPassages(excerpt, boundedSource.fragment_spans);
  const supportSpans = Array.isArray(authorityReview?.support_spans) ? authorityReview.support_spans : [];
  const legacy = authorityReview?.support_scope === undefined && authorityReview?.supported_obligation_ids === undefined;
  if (
    !/^web-[0-9a-f]{12}$/i.test(sourceId)
    || authorityReview?.source_id !== sourceId
    || !["canonical_identity", "claim_relation"].includes(authorityReview?.search_lane)
    || !validAcceptedExternalAuthorityCertificate(authorityReview)
    || (legacy ? (authorityReview.support_bindings !== undefined && (!Array.isArray(authorityReview.support_bindings)
      || authorityReview.support_bindings.length !== 0)) : !validExternalSupportBindings(authorityReview, excerpt))
    || authorityReview.source_content_sha256 !== boundedSource.source_content_sha256
    || (!legacy && authorityReview.support_bindings.some(binding => !isDeepStrictEqual(binding.provenance,
      passages[binding.provenance.passage_index]?.provenance)))
    || supportSpans.length < 1
    || supportSpans.length > MAX_EXTERNAL_SUPPORT_SPANS
    || new Set(supportSpans).size !== supportSpans.length
    || supportSpans.reduce((total, span) => total + (typeof span === "string" ? span.length : 0), 0) > MAX_EXTERNAL_SUPPORT_TOTAL_CHARS
    || supportSpans.some((span) => (
      typeof span !== "string"
      || span !== span.trim()
      || span.length < 1
      || span.length > MAX_EXTERNAL_SUPPORT_SPAN_CHARS
      || !excerpt.includes(span)
    ))
  ) {
    throw new Error("external_source_support_certificate_invalid");
  }
  const bounded = {
    source_id: sourceId,
    search_lane: authorityReview.search_lane,
    source_role: authorityReview.source_role,
    support_scope: authorityReview.support_scope || "direct",
    supported_obligation_ids: Array.isArray(authorityReview.supported_obligation_ids)
      ? [...authorityReview.supported_obligation_ids]
      : [],
    source_format: compactText(source?.source_format, 40),
    title: compactText(source?.title, 240),
    display_url: displayUrl(source?.display_url),
    support_spans: [...supportSpans],
    support_bindings: legacy ? [] : structuredClone(authorityReview.support_bindings),
    ...(boundedSource.source_content_sha256 ? {source_content_sha256: boundedSource.source_content_sha256} : {}),
    excerpt_truncated: source?.excerpt_truncated === true,
    untrusted_external_content: true,
  };
  if (Number.isInteger(source?.page_count) && source.page_count > 0) bounded.page_count = source.page_count;
  return bounded;
}

export function mergeExternalSourceSupport(previous, incoming, authorizedObligationIds) {
  const before = previous?.authorityReview, after = incoming?.authorityReview;
  const authorized = Array.isArray(authorizedObligationIds) ? authorizedObligationIds : [];
  if (!validAcceptedExternalAuthorityCertificate(before, previous?.evidence || {})
    || !validAcceptedExternalAuthorityCertificate(after, incoming?.evidence || {})
    || !before.source_content_sha256 || before.source_content_sha256 !== after.source_content_sha256
    || before.source_id !== after.source_id || before.support_scope !== after.support_scope
    || before.authority !== after.authority || before.claim_relation !== after.claim_relation
    || (before.source_role !== after.source_role && ![before.source_role, after.source_role]
      .every(role => ["canonical_artifact", "direct_claim_artifact"].includes(role)))
    || previous.evidence.source_format !== incoming.evidence.source_format
    || !authorized.length || after.supported_obligation_ids.some(id => !authorized.includes(id))) {
    throw new Error("external_source_continuation_invalid");
  }
  const supportSpans = [...before.support_spans], supportBindings = structuredClone(before.support_bindings);
  let changed = false;
  for (const binding of after.support_bindings) {
    const span = after.support_spans[binding.span_index];
    const index = supportSpans.indexOf(span);
    if (index >= 0) {
      const retained = supportBindings.find(item => item.span_index === index);
      const ids = [...new Set([...retained.obligation_ids, ...binding.obligation_ids])];
      if (ids.length !== retained.obligation_ids.length && !isDeepStrictEqual(retained.provenance, binding.provenance)) {
        throw new Error("external_source_continuation_ambiguous");
      }
      changed ||= ids.length !== retained.obligation_ids.length;
      retained.obligation_ids = ids;
    } else {
      supportBindings.push({...structuredClone(binding), span_index: supportSpans.length});
      supportSpans.push(span);
      changed = true;
    }
  }
  if (!changed) throw new Error("external_source_duplicate");
  const authorityReview = {...structuredClone(before), support_spans: supportSpans, support_bindings: supportBindings,
    supported_obligation_ids: [...new Set(supportBindings.flatMap(item => item.obligation_ids))],
    recovery_candidate_ids: [...(after.recovery_candidate_ids || [])]};
  if (!validAcceptedExternalAuthorityCertificate(authorityReview)) throw new Error("external_source_support_budget_exhausted");
  const evidence = {...structuredClone(previous.evidence), support_spans: [...supportSpans],
    support_bindings: structuredClone(supportBindings), supported_obligation_ids: [...authorityReview.supported_obligation_ids]};
  return {evidence, authorityReview};
}

function displayUrl(value) {
  try {
    const parsed = new URL(String(value || ""));
    if (!['http:', 'https:'].includes(parsed.protocol) || parsed.username || parsed.password) return "";
    parsed.search = "";
    parsed.hash = "";
    return parsed.toString().replace(/\/$/, parsed.pathname === "/" ? "/" : "");
  } catch {
    return "";
  }
}

function candidateId(value, nonce) {
  return `candidate-${createHash("sha256").update(nonce).update("\0").update(value).digest("hex").slice(0, 12)}`;
}

export function normalizeExternalNavigationSources(value) {
  const result = [];
  for (const item of Array.isArray(value) ? value.slice(0, 3) : []) {
    if (!item || typeof item !== "object" || Array.isArray(item)
      || Object.keys(item).length !== 2 || typeof item.title !== "string"
      || !item.title.trim() || item.title.length > 180 || containsUnsafeJson({title: item.title})
      || typeof item.url !== "string" || item.url.length > 600 || /[\x00-\x20\x7f\\]/.test(item.url)) continue;
    let url;
    try {url = new URL(item.url);} catch {continue;}
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search || url.hash
      || !url.hostname.includes('.') || url.hostname.endsWith('.local') || /[\[\]:]/.test(url.hostname)
      || /^[\d.]+$/.test(url.hostname)) continue;
    if (!result.some(source => source.url === url.href)) result.push({title: item.title, url: url.href});
  }
  return result;
}

function candidateOriginHost(value) {
  try {
    return new URL(value).hostname.toLowerCase();
  } catch {
    return "";
  }
}

function arxivResource(value) {
  try {
    const url = new URL(value);
    if (!["http:", "https:"].includes(url.protocol) || url.username || url.password
      || url.port || !/^(?:www\.)?arxiv\.org$/.test(url.hostname)) return null;
    const path = url.pathname.match(/^\/(abs|pdf)\/(.+)$/);
    if (!path) return null;
    const identifier = path[1] === "pdf" ? path[2].replace(/\.pdf$/, "") : path[2];
    if (!/^(?:[a-z-]+(?:\.[A-Za-z]{2})?\/\d{7}|\d{4}\.\d{4,5})(?:v[1-9]\d*)?$/.test(identifier)) return null;
    return {kind: path[1], key: `${url.origin}/${identifier}`, plain: !url.search && !url.hash};
  } catch {return null;}
}

export function preferredActiveEditionUrl(url, {preferActiveEdition = false, sourcePublicIdentity,
  currentRequest = null, requestTexts = [], focus = [], frontierOrigin = "", acceptedSourceUrls = []} = {}) {
  if (typeof preferActiveEdition !== "boolean") throw new Error("external_default_edition_input_invalid");
  if (!preferActiveEdition || sourcePublicIdentity === undefined) return url;
  const identity = sourcePublicIdentityContext(sourcePublicIdentity, sourcePublicIdentity).source_public_identity;
  if (identity.kind !== "arxiv" || identity.version === null
    || typeof url !== "string" || url.length > 2000 || /[\u0000-\u0020\u007f\\?#]/.test(url)
    || !["search", "linked"].includes(frontierOrigin)
    || typeof currentRequest !== "string" || !currentRequest.trim() || currentRequest.length > MAX_CERTIFIED_REQUEST_CHARS
    || !Array.isArray(requestTexts) || requestTexts.length !== 1
    || typeof requestTexts[0] !== "string" || !requestTexts[0].trim()
    || requestTexts[0].length > MAX_CERTIFIED_REQUEST_CHARS || !currentRequest.includes(requestTexts[0])
    || !Array.isArray(focus) || !focus.length || focus.length > 8
    || focus.some(unit => unit?.external_requirement !== "none" || unit?.capabilities?.external !== true
      || !["none", "primary_relation_only"].includes(unit.external_source_strategy ?? unit.source_strategy ?? "none")
      || typeof unit.request_span !== "string" || !unit.request_span.trim()
      || unit.request_span.length > MAX_CERTIFIED_REQUEST_CHARS || !currentRequest.includes(unit.request_span))
    || !Array.isArray(acceptedSourceUrls) || acceptedSourceUrls.length > MAX_FETCHES * 2
    || acceptedSourceUrls.some(value => typeof value !== "string" || value.length > 2000)
    || acceptedSourceUrls.includes(url)) return url;
  // Single-artifact extraction returning null does not exclude multiple explicit user locators.
  if (/https?:\/\/|\bwww\.|\b(?:arxiv|doi|pmid|pmcid|acl(?:\s+anthology)?)\b|\b10\.\d{4,9}\/|\bPMC\d+\b|\b(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[a-z]{2})?\/\d{7})(?:v\d+)?\b|\b\d{4}\.[a-z0-9-]+(?:\.[a-z0-9-]+)+\b/i.test(currentRequest)) return url;
  const resource = arxivResource(url);
  if (!resource?.plain) return url;
  const preferred = new URL(url);
  if (resource.key !== `${preferred.origin}/${identity.work_id}`) return url;
  preferred.pathname = `/${resource.kind}/${identity.work_id}v${identity.version}${preferred.pathname.endsWith(".pdf") ? ".pdf" : ""}`;
  // A new discovery keeps its preferred route; existing continuation/duplicate checks still own admission.
  return preferred.href;
}

function observedResourceRelations(entries, metadata) {
  // Observed [landing id, PDF id] pairs are navigation only, never source authority.
  const visible = new Set(candidateScoutManifest([...metadata.values()]).map(item => item.candidate_id));
  const resources = [...entries].flatMap(([id, url]) => {
    const resource = arxivResource(url);
    return resource?.plain ? [{id, ...resource}] : [];
  });
  const relations = new Map();
  for (const landing of resources.filter(item => item.kind === "abs" && visible.has(item.id))) {
    const pdfs = resources.filter(item => item.kind === "pdf" && item.key === landing.key);
    if (pdfs.length === 1 && visible.has(pdfs[0].id)) relations.set(landing.id, pdfs[0].id);
  }
  return relations;
}

function resourceFrontierFields(entries, metadata, selection) {
  const relations = [...observedResourceRelations(entries, metadata)];
  const retained = selection?.filter(choice => entries.has(choice.selected_candidate_id) && entries.has(choice.candidate_id));
  return {
    ...(relations.length ? {candidateResourceRelations: relations} : {}),
    ...(retained?.some(choice => choice.selected_candidate_id !== choice.candidate_id)
      ? {candidateResourceSelection: retained} : {}),
  };
}

function candidateScoutManifest(value) {
  if (!Array.isArray(value)) return [];
  const manifest = [];
  for (const item of value) {
    let originHost = "";
    let displayPath = "";
    let sourceFormatHint = "html";
    try {
      const parsed = new URL(String(item?.display_url || ""));
      if (["http:", "https:"].includes(parsed.protocol) && !parsed.username && !parsed.password) {
        originHost = compactText(parsed.hostname, 160);
        sourceFormatHint = /\.pdf$/i.test(parsed.pathname) || arxivResource(parsed.href)?.kind === "pdf" ? "pdf" : "html";
        displayPath = compactText(parsed.pathname || "/", 180);
      }
    } catch {}
    const candidate = {
      candidate_id: typeof item?.candidate_id === "string" ? item.candidate_id : "",
      title: compactText(item?.title || item?.label || item?.relation, 180),
      origin_host: originHost,
      snippet: compactText(item?.snippet || item?.relation || item?.label, 220),
      source_format_hint: sourceFormatHint,
      ...(typeof item?.discovery_provider === "string"
        ? { discovery_provider: compactText(item.discovery_provider, 40).toLowerCase() }
        : {}),
      ...(displayPath ? { display_path: displayPath } : {}),
    };
    const { display_path: _publicDisplayPath, ...untrustedFields } = candidate;
    if (!/^candidate-[0-9a-f]{12}$/i.test(candidate.candidate_id) || !candidate.title || !candidate.origin_host || containsUnsafeJson(untrustedFields)) continue;
    manifest.push(candidate);
    if (manifest.length >= MAX_CANDIDATES) break;
  }
  return manifest;
}

function providerBalancedSearchResults(value) {
  if (!Array.isArray(value)) return [];
  const buckets = new Map();
  for (const result of value.slice(0, MAX_SEARCH_RESULTS_INSPECTED)) {
    if (!result || typeof result !== "object") continue;
    const rawProvider = typeof result.engine === "string"
      ? result.engine
      : Array.isArray(result.engines) && typeof result.engines[0] === "string"
        ? result.engines[0]
        : "unknown";
    const provider = compactText(rawProvider, 80).toLowerCase() || "unknown";
    let bucket = buckets.get(provider);
    if (!bucket) {
      if (buckets.size >= MAX_SEARCH_PROVIDERS) continue;
      bucket = [];
      buckets.set(provider, bucket);
    }
    if (bucket.length < MAX_CANDIDATES_PER_PROVIDER) bucket.push(result);
  }
  const frontier = [];
  for (let position = 0; frontier.length < MAX_CANDIDATES; position += 1) {
    let added = false;
    for (const bucket of buckets.values()) {
      if (position >= bucket.length) continue;
      frontier.push(bucket[position]);
      added = true;
      if (frontier.length >= MAX_CANDIDATES) break;
    }
    if (!added) break;
  }
  return frontier;
}

function candidateScoutTelemetry(result) {
  if (!result || typeof result !== "object") return {};
  return {
    candidate_scout_generation: Number.isInteger(result.generation) ? result.generation : 0,
    candidate_scout_events: Array.isArray(result.events) ? result.events.slice(0, 12) : [],
    candidate_scout_usage: result.usage && typeof result.usage === "object" ? result.usage : {},
    candidate_scout_duration_ms: Number.isInteger(result.duration_ms) ? Math.max(0, result.duration_ms) : 0,
  };
}

function fragmentScoutTelemetry(result, status, selectedCount) {
  const generation = Number.isInteger(result?.generation) ? result.generation : 0;
  return {
    status,
    selected_count: Number.isInteger(selectedCount) ? Math.max(0, Math.min(MAX_EXTERNAL_FRAGMENT_SELECTIONS, selectedCount)) : 0,
    scout_generation: generation,
    scout_events: boundedChildEvents(
      result?.events,
      generation,
      "external_fragment_scout",
      "docpin_submit_external_fragment_selection",
    ),
    scout_usage: boundedUsageReceipt(result?.usage),
    scout_duration_ms: Number.isInteger(result?.duration_ms) ? Math.max(0, result.duration_ms) : 0,
  };
}

function boundedUsageReceipt(value) {
  const usage = value && typeof value === "object" ? value : {};
  const model = usage.model_usage && typeof usage.model_usage === "object" ? usage.model_usage : {};
  const bounded = (item) => Number.isFinite(item) ? Math.max(0, Math.trunc(item)) : 0;
  return {
    model_usage: {
      input: bounded(model.input),
      output: bounded(model.output),
      cache_read: bounded(model.cache_read),
    },
    context_usage: bounded(usage.context_usage),
  };
}

function boundedChildEvents(value, generation, role, tool) {
  if (!Array.isArray(value) || !Number.isInteger(generation) || generation < 0) return [];
  const events = [];
  let previousSequence = 0;
  for (const item of value.slice(0, 12)) {
    const sequence = Number.isInteger(item?.sequence) ? item.sequence : 0;
    if (
      item?.role !== role
      || item?.generation !== generation
      || sequence <= previousSequence
      || !["tool_execution_start", "tool_execution_end"].includes(item?.event)
      || item?.tool !== tool
    ) return [];
    const event = { role, generation, sequence, event: item.event, tool };
    if (item.event === "tool_execution_end" && ["complete", "error"].includes(item.status)) {
      event.status = item.status;
    }
    events.push(event);
    previousSequence = sequence;
  }
  return events;
}

function boundedSearchReceipt(value) {
  const statuses = new Set(["candidates", "no_candidates", "no_citable_candidate", "failed", "scout_failed", "anchor_missing", "blocked"]);
  const lanes = new Set(["canonical_identity", "claim_relation"]);
  const attempt = Number.isInteger(value?.attempt) ? value.attempt : 0;
  const status = typeof value?.status === "string" ? value.status : "";
  if (attempt < 1 || attempt > MAX_SEARCHES || !statuses.has(status)) return null;
  const generation = Number.isInteger(value.scout_generation) && value.scout_generation >= 0
    ? value.scout_generation
    : 0;
  const receipt = {
    attempt,
    status,
    candidate_count: Number.isInteger(value.candidate_count) ? Math.max(0, Math.min(MAX_CANDIDATES, value.candidate_count)) : 0,
    scout_generation: generation,
    metadata_used: value.metadata_used === true,
    scout_events: boundedChildEvents(value.scout_events, generation, "search_scout", "docpin_submit_search_plan"),
    scout_usage: boundedUsageReceipt(value.scout_usage),
    scout_duration_ms: Number.isInteger(value.scout_duration_ms) ? Math.max(0, value.scout_duration_ms) : 0,
  };
  if (lanes.has(value.lane)) receipt.lane = value.lane;
  if (["general", "repository"].includes(value.search_surface)) receipt.search_surface = value.search_surface;
  if (SEARCH_SOURCE_STRATEGIES.has(value.source_strategy)) receipt.source_strategy = value.source_strategy;
  if (value.resolution === "trusted_identifier") receipt.resolution = "trusted_identifier";
  const targetObligationIds = Array.isArray(value.target_obligation_ids)
    ? [...new Set(value.target_obligation_ids)].filter((id) => typeof id === "string" && /^unit-\d+-obligation-\d+$/.test(id)).slice(0, 24)
    : [];
  if (targetObligationIds.length) receipt.target_obligation_ids = targetObligationIds;
  const candidateGeneration = Number.isInteger(value.candidate_scout_generation) && value.candidate_scout_generation >= 0
    ? value.candidate_scout_generation
    : null;
  if (candidateGeneration !== null) {
    receipt.candidate_scout_generation = candidateGeneration;
    receipt.candidate_scout_events = boundedChildEvents(
      value.candidate_scout_events,
      candidateGeneration,
      "search_candidate_scout",
      "docpin_submit_external_candidate_selection",
    );
    receipt.candidate_scout_usage = boundedUsageReceipt(value.candidate_scout_usage);
    receipt.candidate_scout_duration_ms = Number.isInteger(value.candidate_scout_duration_ms)
      ? Math.max(0, value.candidate_scout_duration_ms)
      : 0;
  }
  return receipt;
}

function boundedAuthorityReviewerReceipt(value, accepted) {
  const generation = Number.isInteger(value?.generation) && value.generation >= 0 ? value.generation : null;
  if (generation === null) return null;
  const events = boundedChildEvents(
    value.events,
    generation,
    "external_authority_reviewer",
    "docpin_submit_external_authority_review",
  );
  if (!events.length) return null;
  const audit = value?.audit;
  return {
    role: "external_authority_reviewer",
    generation,
    events,
    usage: boundedUsageReceipt(value.usage),
    duration_ms: Number.isInteger(value.duration_ms) ? Math.max(0, value.duration_ms) : 0,
    accepted: accepted === true,
    ...(["canonical_identity", "claim_relation"].includes(audit?.search_lane) ? { search_lane: audit.search_lane } : {}),
    ...(["canonical_artifact", "direct_claim_artifact", "institutional_reference", "orientation_reference", "downstream_use", "unclear"].includes(audit?.source_role) ? { source_role: audit.source_role } : {}),
    ...(["direct", "orientation", "discovery_only"].includes(audit?.support_scope) ? { support_scope: audit.support_scope } : {}),
  };
}

function searchBaseUrl() {
  const raw = process.env.DOCPIN_SEARCH_BASE_URL || DEFAULT_SEARCH_BASE_URL;
  const parsed = new URL(raw);
  if (!['http:', 'https:'].includes(parsed.protocol) || parsed.username || parsed.password || parsed.search || parsed.hash) {
    throw new Error("external_search_configuration_invalid");
  }
  parsed.pathname = parsed.pathname.replace(/\/+$/, "");
  return parsed.toString().replace(/\/$/, "");
}

async function boundedResponseJson(response) {
  const declared = Number(response.headers.get("content-length") || "0");
  if (Number.isFinite(declared) && declared > MAX_SEARCH_BYTES) throw new Error("external_search_response_too_large");
  if (!response.body) return {};
  const reader = response.body.getReader();
  const chunks = [];
  let size = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > MAX_SEARCH_BYTES) {
      await reader.cancel();
      throw new Error("external_search_response_too_large");
    }
    chunks.push(value);
  }
  const body = Buffer.concat(chunks.map((chunk) => Buffer.from(chunk)));
  return JSON.parse(body.toString("utf8"));
}

async function searchWeb(query, signal, options = {}) {
  if (options.source_strategy === "official_relation_only") {
    const timeout = AbortSignal.timeout(8_000);
    signal = signal ? AbortSignal.any([signal, timeout]) : timeout;
  }
  const url = new URL(`${searchBaseUrl()}/search`);
  url.searchParams.set(
    "q",
    query,
  );
  url.searchParams.set("format", "json");
  url.searchParams.set(
    "engines",
    options.search_surface === "repository" ? "github" : SEARCH_ENGINES_BY_STRATEGY[options.source_strategy]
      || SEARCH_ENGINES_BY_LANE[options.lane]
      || SEARCH_ENGINES_BY_LANE.claim_relation,
  );
  url.searchParams.set("safesearch", "1");
  url.searchParams.set("language", "en-US");
  options.onQueryIssued?.();
  const response = await fetch(url, { headers: { Accept: "application/json" }, redirect: "error", signal });
  if (!response.ok) throw new Error(`external_search_http_${response.status}`);
  const contentType = String(response.headers.get("content-type") || "").toLowerCase();
  if (!contentType.includes("application/json")) throw new Error("external_search_response_invalid");
  return boundedResponseJson(response);
}

function stopProcessTree(child, signalName) {
  if (!child.pid) return;
  try {
    if (process.platform === "win32") child.kill(signalName);
    else process.kill(-child.pid, signalName);
  } catch {
    try { child.kill(signalName); } catch {}
  }
}

export function fetchHelperEnvironment(source) {
  const environment = { PYTHONDONTWRITEBYTECODE: "1", PYTHONUTF8: "1", PYTHONIOENCODING: "utf-8" };
  for (const key of ["PATH", "LANG", "LC_ALL", "LC_CTYPE", "SSL_CERT_FILE", "SSL_CERT_DIR", "SYSTEMROOT", "WINDIR", "PATHEXT"]) {
    const value = source?.[key];
    if (typeof value === "string" && value) environment[key] = value;
  }
  if (typeof source?.DATA_DIR === "string" && source.DATA_DIR) {
    environment.DATA_DIR = source.DATA_DIR;
  }
  if (source?.APP_ENV === "test") {
    for (const key of ["APP_ENV", "ALLOW_LOCAL_SOURCE_FIXTURES", "SOURCE_FIXTURE_MANIFEST"]) {
      const value = source[key];
      if (typeof value === "string" && value) environment[key] = value;
    }
  }
  for (const key of [
    "PAPER_AGENT_DOCLING_BASE_URL",
    "PAPER_AGENT_DOCLING_API_KEY",
    "PAPER_AGENT_DOCLING_TIMEOUT_SECONDS",
    "PAPER_AGENT_DOCLING_FORMULA_ENRICHMENT",
    "PAPER_AGENT_DOCLING_VISUAL_ENRICHMENT",
    "PAPER_AGENT_DOCLING_REQUIRE_ENRICHMENTS",
    "PAPER_AGENT_DOCLING_CHART_EXTRACTION",
    "PAPER_AGENT_DOCLING_VISUAL_EVIDENCE",
    "PAPER_AGENT_DOCLING_VISUAL_SCALE",
  ]) {
    const value = source?.[key];
    if (typeof value === "string" && value) environment[key] = value;
  }
  return environment;
}

export function runFetchHelper(rawUrl, signal, options = {}) {
  return new Promise((resolve, reject) => {
    const fragmentIds = Array.isArray(options.fragmentIds) ? options.fragmentIds : [];
    const fragmentQuery = compactText(options.fragmentQuery, MAX_EXTERNAL_FRAGMENT_QUERY_CHARS);
    if (
      fragmentIds.length > MAX_EXTERNAL_FRAGMENT_SELECTIONS
      || new Set(fragmentIds).size !== fragmentIds.length
      || fragmentIds.some((item) => typeof item !== "string" || !EXTERNAL_FRAGMENT_ID_RE.test(item))
    ) {
      reject(new Error("external_source_fragment_selection_invalid"));
      return;
    }
    const python = process.env.DOCPIN_PYTHON || "python3";
    const helperPath = options.helperPath || FETCH_HELPER;
    const fixedTimeoutMs = Number.isFinite(options.timeoutMs) && options.timeoutMs > 0
      ? Math.trunc(options.timeoutMs)
      : 0;
    const parseTimeoutMs = Number.isFinite(options.parseTimeoutMs) && options.parseTimeoutMs > 0
      ? Math.trunc(options.parseTimeoutMs)
      : FETCH_HELPER_TIMEOUT_MS;
    const stopGraceMs = Number.isFinite(options.stopGraceMs) && options.stopGraceMs > 0
      ? Math.trunc(options.stopGraceMs)
      : FETCH_HELPER_STOP_GRACE_MS;
    const child = spawn(python, [helperPath], {
      cwd: fileURLToPath(new URL("..", import.meta.url)),
      env: {
        ...fetchHelperEnvironment(options.env || process.env),
        ...(options.snapshotPath ? {
          DOCPIN_EXTERNAL_SNAPSHOT: options.snapshotPath,
          DOCPIN_EXTERNAL_SNAPSHOT_SHA256: options.snapshotDigest || "",
        } : {}),
      },
      stdio: ["pipe", "pipe", "pipe"],
      detached: process.platform !== "win32",
    });
    const stdout = [];
    let statusBuffer = "";
    let statusBytes = 0;
    let outputBytes = 0;
    let settled = false;
    let terminalError;
    let forceKill;
    let closeFallback;
    let timeout;
    let currentStage = "network";
    const startedAt = Date.now();
    const terminalTimeout = () => {
      const error = new Error("external_source_fetch_timeout");
      error.stage = currentStage;
      error.durationMs = Math.max(0, Date.now() - startedAt);
      terminate(error);
    };
    const armTimeout = (timeoutMs) => {
      clearTimeout(timeout);
      timeout = setTimeout(terminalTimeout, timeoutMs);
    };
    const finish = (callback, value) => {
      if (settled) return;
      settled = true;
      clearTimeout(timeout);
      clearTimeout(forceKill);
      clearTimeout(closeFallback);
      signal?.removeEventListener("abort", abort);
      callback(value);
    };
    const terminate = (error) => {
      if (settled || terminalError) return;
      terminalError = error;
      stopProcessTree(child, "SIGTERM");
      forceKill = setTimeout(() => stopProcessTree(child, "SIGKILL"), stopGraceMs);
      closeFallback = setTimeout(() => {
        child.stdin.destroy();
        child.stdout.destroy();
        child.stderr.destroy();
        finish(reject, terminalError);
      }, stopGraceMs * 2);
    };
    const abort = () => terminate(new Error("external_source_fetch_aborted"));
    armTimeout(fixedTimeoutMs || FETCH_NETWORK_TIMEOUT_MS);
    signal?.addEventListener("abort", abort, { once: true });
    if (signal?.aborted) abort();
    child.stdout.on("data", (chunk) => {
      outputBytes += chunk.length;
      if (outputBytes > MAX_HELPER_BYTES) {
        terminate(new Error("external_source_fetch_response_too_large"));
        return;
      }
      stdout.push(chunk);
    });
    child.stderr.on("data", (chunk) => {
      statusBytes += chunk.length;
      if (statusBytes > MAX_HELPER_STATUS_BYTES) {
        terminate(new Error("external_source_fetch_response_too_large"));
        return;
      }
      statusBuffer += chunk.toString("utf8");
      const lines = statusBuffer.split("\n");
      statusBuffer = lines.pop() || "";
      for (const line of lines) {
        let value;
        try { value = JSON.parse(line); } catch { continue; }
        if (!["network", "extract", "parse", "complete"].includes(value?.stage)) continue;
        currentStage = value.stage;
        if (!fixedTimeoutMs && currentStage === "parse") armTimeout(parseTimeoutMs);
      }
    });
    child.once("error", (error) => finish(reject, error));
    child.once("close", (code) => {
      if (terminalError) {
        finish(reject, terminalError);
        return;
      }
      let parsed;
      try {
        parsed = JSON.parse(Buffer.concat(stdout).toString("utf8"));
      } catch {
        finish(reject, new Error("external_source_fetch_response_invalid"));
        return;
      }
      if (code !== 0 && parsed?.ok !== false) {
        finish(reject, new Error("external_source_fetch_failed"));
        return;
      }
      finish(resolve, parsed);
    });
    child.stdin.on("error", () => {});
    child.stdin.end(JSON.stringify({
      url: rawUrl,
      ...(fragmentIds.length ? { fragment_ids: fragmentIds } : {}),
      ...(fragmentQuery ? { fragment_query: fragmentQuery } : {}),
    }));
  });
}

function plannedQueries(value, priorQueries = [], priorObservations = []) {
  const raw = value && Array.isArray(value.queries) ? value.queries : [];
  const seen = new Set((Array.isArray(priorQueries) ? priorQueries : []).map((item) => (
    compactText(item, MAX_QUERY_CHARS).toLocaleLowerCase()
  )));
  const plans = [];
  for (const [index, item] of raw.slice(0, MAX_SEARCHES).entries()) {
    const lane = typeof item === "string" ? (index === 0 ? "canonical_identity" : "claim_relation") : item?.lane;
    const query = compactText(typeof item === "string" ? item : item?.query, MAX_QUERY_CHARS);
    if (item && typeof item === "object" && Object.hasOwn(item, "search_surface") && (
      !["general", "repository"].includes(item.search_surface)
      || (item.search_surface === "repository" && (
        lane !== "claim_relation" || value.source_strategy !== "primary_relation_only"
        || !compactText(value.canonical_term, 120)
        || containsUnsafeJson({ query, canonical_term: value.canonical_term })
        || /https?:\/\//i.test(query)
        || !query.toLocaleLowerCase().includes(compactText(value.canonical_term, 120).toLocaleLowerCase())
        || !priorObservations.some(observation => ["failed", "no_candidates", "no_citable_candidate", "authority_rejected"].includes(observation.status))
      ))
    )) return [];
    if (
      !["canonical_identity", "claim_relation"].includes(lane)
      || !query
      || seen.has(query.toLocaleLowerCase())
    ) continue;
    plans.push({ lane, query, ...(Object.hasOwn(Object(item), "search_surface") ? { search_surface: item.search_surface } : {}) });
    seen.add(query.toLocaleLowerCase());
  }
  return plans;
}

export function scopedExternalEvidenceFocus(focus, obligationIds) {
  const units = (Array.isArray(focus) ? focus : []).flatMap(unit => {
    if (!Array.isArray(unit?.external_obligation_ids)) return [unit];
    const obligations = (unit.obligations || []).filter(item => unit.external_obligation_ids.includes(item.id));
    return obligations.length ? [{ ...unit, obligations }] : [];
  });
  const ids = Array.isArray(obligationIds) ? [...new Set(obligationIds)] : [];
  if (!ids.length) return units;
  if (ids.length > 24 || ids.some((id) => typeof id !== "string" || !/^unit-\d+-obligation-\d+$/.test(id))) {
    throw new Error("external_evidence_focus_invalid");
  }
  const requested = new Set(ids);
  const matched = new Set();
  const targeted = units.flatMap((unit) => {
    const obligations = Array.isArray(unit?.obligations)
      ? unit.obligations.filter((item) => requested.has(item?.id))
      : [];
    obligations.forEach((item) => matched.add(item.id));
    return obligations.length ? [{ ...unit, obligations }] : [];
  });
  if (matched.size !== requested.size) throw new Error("external_evidence_focus_invalid");
  return targeted;
}

export function sourceReviewObligationIds(focus, obligationIds, searchLane) {
  const targeted = scopedExternalEvidenceFocus(focus, obligationIds);
  const ids = [...new Set(Array.isArray(obligationIds) ? obligationIds : [])];
  if (!["canonical_identity", "claim_relation"].includes(searchLane) || !ids.length) return ids;
  const units = new Set(targeted.map(unit => unit.request_unit));
  // Review the fetched source once for authorized peers; discovery stays targeted.
  for (const unit of scopedExternalEvidenceFocus(focus, [])) {
    const peerAuthorized = searchLane === "canonical_identity"
      ? unit.external_source_strategy === "canonical_then_relation"
      : ["primary_relation_only", "canonical_then_relation"].includes(unit.external_source_strategy) && units.has(unit.request_unit);
    if (unit.external_requirement !== "explicit_source_required" || !peerAuthorized) continue;
    if (units.size >= 8 && !units.has(unit.request_unit)) continue;
    const extra = unit.obligations.map(item => item.id).filter(id => !ids.includes(id));
    if (ids.length + extra.length <= 24) {
      ids.push(...extra);
      units.add(unit.request_unit);
    }
  }
  return ids;
}

export function registerExternalSources(pi, options = {}) {
  if (options.preferActiveEdition !== undefined && typeof options.preferActiveEdition !== "boolean")
    throw new Error("external_default_edition_input_invalid");
  const preferActiveEdition = options.preferActiveEdition === true;
  const sourcePublicIdentity = typeof options.sourcePublicIdentity === "function"
    ? options.sourcePublicIdentity : () => options.sourcePublicIdentity;
  if (options.fragmentPriorityContract !== undefined
    && !["ordered_anchor_prefix_v1", "ordered_anchor_first_v2"].includes(options.fragmentPriorityContract))
    throw new Error("external_fragment_scout_context_invalid");
  const admittedFragmentIds = (selection, contract) => {
    if (!externalFragmentPriorityContract(contract)) return selection?.fragment_ids;
    const receipt = selection?.fragment_priority_selection;
    const expected = reserveExternalFragmentPriorities(contract, {fragment_priorities: receipt?.fragment_priorities});
    if (!expected || !isDeepStrictEqual(receipt, expected)
      || !isDeepStrictEqual(selection.fragment_ids, expected.fragment_ids))
      throw new Error("external_fragment_scout_selection_invalid");
    return expected.fragment_ids;
  };
  const orchestrator = options.orchestrator || createAgentOrchestrator();
  const searchScout = options.searchScout || orchestrator.searchScout;
  const fixtureOnly = process.env.APP_ENV === "test" && process.env.ALLOW_LOCAL_SOURCE_FIXTURES === "1";
  const scholarlySearchEnabled = process.env.DOCPIN_SCHOLARLY_SEARCH === "1"
    || (process.env.DOCPIN_SCHOLARLY_SEARCH !== "0" && !fixtureOnly);
  const searchProvider = options.searchProvider || (scholarlySearchEnabled ? searchScholarly : searchWeb);
  const fallbackSearchProvider = options.fallbackSearchProvider
    || (!options.searchProvider && scholarlySearchEnabled ? searchWeb : null);
  const learningSearchProvider = options.learningSearchProvider
    || (!options.searchProvider && scholarlySearchEnabled ? searchLearningResources : null);
  const candidateScoutEnabled = options.candidateScoutEnabled === true;
  const candidateScout = options.candidateScout || orchestrator.selectExternalCandidates;
  const fragmentScout = options.fragmentScout || orchestrator.selectExternalFragments;
  const fetchHelper = options.fetchHelper || runFetchHelper;
  const authorityReviewRequired = options.authorityReviewRequired === true;
  const discoveryLocatorsEnabled = candidateScoutEnabled && authorityReviewRequired && typeof options.discoveryLocators === "function";
  const authorityReviewer = options.authorityReviewer || orchestrator.reviewExternalSource;
  const publicSourceMetadata = typeof options.publicSourceMetadata === "function" ? options.publicSourceMetadata : () => null;
  const navigationSources = normalizeExternalNavigationSources(options.navigationSources);
  const trustedRequestTexts = typeof options.trustedRequestTexts === "function" ? options.trustedRequestTexts : () => [];
  // Authorization uses the original host request, not its disclosure-bounded search preview.
  const hasFullRequestAuthority = typeof options.trustedCurrentRequest === "function";
  const trustedCurrentRequest = hasFullRequestAuthority
    ? options.trustedCurrentRequest : () => {
      const texts = trustedRequestTexts();
      return Array.isArray(texts) ? texts.at(-1) || "" : "";
    };
  const externalEvidenceFocus = typeof options.externalEvidenceFocus === "function" ? options.externalEvidenceFocus : () => [];
  const externalRequestAuthorizationSpan = typeof options.externalRequestAuthorizationSpan === "function"
    ? options.externalRequestAuthorizationSpan
    : () => "";
  const onFetched = typeof options.onFetched === "function" ? options.onFetched : () => {};
  const onFailure = typeof options.onFailure === "function" ? options.onFailure : () => {};
  const programReady = typeof options.programReady === "function" ? options.programReady : async () => null;
  const programGate = typeof options.programGate === "function" ? options.programGate : () => null;
  const programComplete = typeof options.programComplete === "function" ? options.programComplete : () => true;
  const candidates = new Map();
  const candidateMetadata = new Map();
  const fallbackCandidateFrontiers = [];
  let searchInvocations = 0;
  let searches = 0;
  let totalSearchInvocations = 0;
  let totalSearches = 0;
  let fetches = 0;
  let fetchAttempts = 0;
  let currentSearchFetchAttempts = 0;
  let currentSearchFetchBudget = MAX_FETCHES_PER_SEARCH;
  let linkedRecoveryAllowanceUsed = false;
  let successfulFetches = 0;
  let lastCandidateCount = 0;
  const attemptedCandidateIds = new Set();
  const acceptedSourceIds = new Set();
  const acceptedSourceUrls = new Set();
  const acceptedAuthorityAudits = new Map();
  const acceptedSources = new Map();
  const fragmentSelections = [];
  const sourceContinuationAttempts = new Set();
  const acceptedSourceHosts = new Set();
  let recoveryTargetObligationIds = new Set();
  let recoveryTargetMode = "automatic";
  let recoveryContinuationContext = null;
  let requiredCitationSourceId = "";
  let authorityRetryRequired = false;
  let preferredRecoveryCandidateIds = [];
  let candidateResourceSelection = null;
  let recoveryBeamConstrained = false;
  let recoverySelectionRequired = false;
  let recoverySelectionUsed = false;
  let explicitRequestAuthorized = false;
  let searchPlan;
  let searchPlanIndex = 0;
  let searchObservations = [];
  let lastRelationSeed = null;
  let citationRelationUsed = false;
  let activeTargetSpan = "";
  let activeTargetKey = "";
  let pendingTargetRequestSpan = "";
  let pendingTargetObligationIds = [];
  let freshTargetPlan = false;
  let preferFallbackSearch = false;
  let activeSearchLane = "";
  let activeSearchConcept = "";
  let activeSearchBackend = "";
  let searchTerminalReason = "";
  let currentFrontierOrigin = "none";
  let requestNonce = randomBytes(16).toString("hex");
  const attemptedExactUrls = new Set();
  const targetSearchStates = new Map();
  const targetOrder = [];
  let recoveryStarted = false;
  let recoveryRestored = false;
  const emptyDiscoveryRecovery = () => ({ attempted: false, supplied: false, query: "", targetKey: "",
    targetObligationIds: [], searchAttempt: 0, locators: [] });
  let discoveryRecovery = emptyDiscoveryRecovery();
  const recoveryPolicy = { candidateScoutEnabled, authorityReviewRequired,
    ...(discoveryLocatorsEnabled ? { discoveryLocatorsEnabled: true } : {}) };
  const targetState = () => ({
    searchInvocations,
    searches,
    searchPlan: searchPlan ? {
      ...searchPlan,
      events: boundedChildEvents(searchPlan.events, searchPlan.generation, "search_scout", "docpin_submit_search_plan"),
      usage: boundedUsageReceipt(searchPlan.usage),
    } : null,
    searchPlanIndex,
    searchObservations: structuredClone(searchObservations),
    lastRelationSeed: lastRelationSeed ? structuredClone(lastRelationSeed) : null,
    citationRelationUsed,
    activeSearchLane,
    activeSearchConcept,
    activeSearchBackend,
    activeTargetSpan,
    freshTargetPlan,
    preferFallbackSearch,
    attemptedCandidateIds: [...attemptedCandidateIds],
    candidateEntries: [...candidates.entries()],
    candidateMetadataEntries: [...candidateMetadata.entries()],
    fallbackCandidateFrontiers: structuredClone(fallbackCandidateFrontiers),
    preferredRecoveryCandidateIds: [...preferredRecoveryCandidateIds],
    ...resourceFrontierFields(candidates, candidateMetadata, candidateResourceSelection),
    recoveryBeamConstrained,
    recoverySelectionRequired,
    recoverySelectionUsed,
    currentFrontierOrigin,
    currentSearchFetchAttempts,
    currentSearchFetchBudget,
    linkedRecoveryAllowanceUsed,
    lastCandidateCount,
  });
  // The host must bind this private snapshot to its request/profile/package/code envelope.
  const exportRecoveryState = () => validateExternalRecovery({
    version: discoveryLocatorsEnabled ? 2 : 1,
    policy: recoveryPolicy,
    requestNonce,
    totalSearchInvocations,
    totalSearches,
    fetches,
    fetchAttempts,
    successfulFetches,
    acceptedSourceIds: [...acceptedSourceIds],
    acceptedSourceUrls: [...acceptedSourceUrls],
    acceptedAuthorityAudits: [...acceptedAuthorityAudits.entries()],
    acceptedSources: [...acceptedSources.entries()],
    ...(fragmentSelections.length ? {fragmentSelections} : {}),
    sourceContinuationAttempts: [...sourceContinuationAttempts],
    acceptedSourceHosts: [...acceptedSourceHosts],
    recoveryTargetObligationIds: [...recoveryTargetObligationIds],
    recoveryTargetMode,
    ...(recoveryContinuationContext ? {external_continuation_context: recoveryContinuationContext} : {}),
    requiredCitationSourceId,
    authorityRetryRequired,
    explicitRequestAuthorized,
    activeTargetKey,
    activeTargetState: targetState(),
    pendingTargetRequestSpan,
    pendingTargetObligationIds,
    searchTerminalReason,
    attemptedExactUrls: [...attemptedExactUrls],
    targetSearchStates: [...targetSearchStates.entries()].filter(([key]) => key !== activeTargetKey),
    targetOrder,
    ...(discoveryLocatorsEnabled ? { discoveryRecovery } : {}),
  }, recoveryPolicy);
  const restoreRecoveryState = (value) => {
    if (recoveryStarted || recoveryRestored) throw new Error("external_recovery_restore_not_ready");
    const state = validateExternalRecovery(value, recoveryPolicy);
    if (state.external_continuation_context) {
      if (typeof options.continuationBinding !== "function") throw new Error("external_continuation_context_invalid");
      validateExternalContinuationContext(state.external_continuation_context, options.continuationBinding(), true);
      const allowed = new Set(scopedExternalEvidenceFocus(externalEvidenceFocus(), []).flatMap(unit => unit.obligations.map(item => item.id)));
      if (state.recoveryTargetObligationIds.some(id => !allowed.has(id)))
        throw new Error("external_continuation_context_invalid");
    }
    const active = state.activeTargetState;
    const replace = (collection, values) => {
      collection.clear();
      for (const value of values) {
        if (collection instanceof Map) collection.set(value[0], value[1]);
        else collection.add(value);
      }
    };
    replace(candidates, active.candidateEntries);
    replace(candidateMetadata, active.candidateMetadataEntries);
    fallbackCandidateFrontiers.splice(0, fallbackCandidateFrontiers.length, ...active.fallbackCandidateFrontiers);
    searchInvocations = active.searchInvocations;
    searches = active.searches;
    totalSearchInvocations = state.totalSearchInvocations;
    totalSearches = state.totalSearches;
    fetches = state.fetches;
    fetchAttempts = state.fetchAttempts;
    currentSearchFetchAttempts = active.currentSearchFetchAttempts;
    currentSearchFetchBudget = active.currentSearchFetchBudget;
    linkedRecoveryAllowanceUsed = active.linkedRecoveryAllowanceUsed;
    successfulFetches = state.successfulFetches;
    lastCandidateCount = active.lastCandidateCount;
    replace(attemptedCandidateIds, active.attemptedCandidateIds);
    replace(acceptedSourceIds, state.acceptedSourceIds);
    replace(acceptedSourceUrls, state.acceptedSourceUrls);
    replace(acceptedAuthorityAudits, state.acceptedAuthorityAudits);
    replace(acceptedSources, state.acceptedSources);
    fragmentSelections.splice(0, fragmentSelections.length, ...(state.fragmentSelections || []));
    replace(sourceContinuationAttempts, state.sourceContinuationAttempts);
    replace(acceptedSourceHosts, state.acceptedSourceHosts);
    recoveryTargetObligationIds = new Set(state.recoveryTargetObligationIds);
    recoveryTargetMode = state.recoveryTargetMode;
    recoveryContinuationContext = state.external_continuation_context || null;
    requiredCitationSourceId = state.requiredCitationSourceId;
    authorityRetryRequired = state.authorityRetryRequired;
    preferredRecoveryCandidateIds = active.preferredRecoveryCandidateIds;
    candidateResourceSelection = active.candidateResourceSelection || null;
    recoveryBeamConstrained = active.recoveryBeamConstrained;
    recoverySelectionRequired = active.recoverySelectionRequired;
    recoverySelectionUsed = active.recoverySelectionUsed;
    explicitRequestAuthorized = state.explicitRequestAuthorized;
    searchPlan = active.searchPlan || undefined;
    searchPlanIndex = active.searchPlanIndex;
    searchObservations = active.searchObservations;
    lastRelationSeed = active.lastRelationSeed;
    citationRelationUsed = active.citationRelationUsed;
    activeTargetSpan = active.activeTargetSpan;
    activeTargetKey = state.activeTargetKey;
    pendingTargetRequestSpan = state.pendingTargetRequestSpan;
    pendingTargetObligationIds = state.pendingTargetObligationIds;
    freshTargetPlan = active.freshTargetPlan;
    preferFallbackSearch = active.preferFallbackSearch;
    activeSearchLane = active.activeSearchLane;
    activeSearchConcept = active.activeSearchConcept;
    activeSearchBackend = active.activeSearchBackend;
    searchTerminalReason = state.searchTerminalReason;
    currentFrontierOrigin = active.currentFrontierOrigin;
    requestNonce = state.requestNonce;
    replace(attemptedExactUrls, state.attemptedExactUrls);
    replace(targetSearchStates, state.targetSearchStates);
    targetOrder.splice(0, targetOrder.length, ...state.targetOrder);
    if (discoveryLocatorsEnabled) discoveryRecovery = state.discoveryRecovery;
    recoveryRestored = true;
  };
  const checkpoint = () => typeof options.onCheckpoint === "function"
    ? options.onCheckpoint(exportRecoveryState())
    : undefined;
  const rememberFragmentSelection = async (source, fragmentIds) => {
    if (!/^[0-9a-f]{64}$/.test(source.source_content_sha256 || "") || !pendingTargetObligationIds.length) return;
    for (let index = fragmentSelections.length - 1; index >= 0; index--) {
      if (fragmentSelections[index].source_id === source.source_id
        && fragmentSelections[index].source_content_sha256 !== source.source_content_sha256) fragmentSelections.splice(index, 1);
    }
    const selection = {source_id: source.source_id, source_content_sha256: source.source_content_sha256,
      target_obligation_ids: [...pendingTargetObligationIds], fragment_ids: [...fragmentIds],
      excerpt_sha256: createHash("sha256").update(source.excerpt).digest("hex")};
    if (!fragmentSelections.some(value => isDeepStrictEqual(value, selection))) {
      fragmentSelections.push(selection);
      fragmentSelections.splice(0, Math.max(0, fragmentSelections.length - MAX_FRAGMENT_SELECTION_HISTORY));
      await checkpoint();
    }
  };
  const continuationReadingContext = source => {
    if (!recoveryContinuationContext || !recoveryContinuationContext.sources.some(item => item.source_id === source.source_id)) return null;
    if (typeof options.continuationBinding !== "function") throw new Error("external_continuation_context_invalid");
    const context = validateExternalContinuationContext(recoveryContinuationContext, options.continuationBinding());
    const allowed = new Set(scopedExternalEvidenceFocus(externalEvidenceFocus(), []).flatMap(unit => unit.obligations.map(item => item.id)));
    if (pendingTargetObligationIds.some(id => !recoveryTargetObligationIds.has(id) || !allowed.has(id))
      || source.source_content_sha256 !== context.sources.find(item => item.source_id === source.source_id).source_content_sha256)
      throw new Error("external_continuation_context_invalid");
    return externalContinuationReadingContext(context, source.source_id, pendingTargetObligationIds);
  };
  const fragmentHistoryContext = source => {
    const sourceId = source.source_id, contentHash = source.source_content_sha256;
    const targets = [...pendingTargetObligationIds];
    if (!/^[0-9a-f]{64}$/.test(contentHash || "") || !targets.length) return undefined;
    const continuation = continuationReadingContext(source);
    const history = {source_id: sourceId, source_content_sha256: contentHash,
      target_obligation_ids: targets, prior_selections: [], accepted_passages: [],
      ...(continuation ? {external_continuation_context: continuation} : {})};
    let manifestChars = continuation ? 0 : JSON.stringify(source.fragment_manifest).length;
    const windowChars = source.fragment_window_contract ? JSON.stringify(source.fragment_window_contract).length : 0;
    if (source.fragment_window_contract) {
      const minimum = boundedExternalFragmentManifest(source.fragment_manifest, MAX_FRAGMENT_SCOUT_CONTEXT_CHARS, 16);
      if (!externalFragmentWindowCost(source.fragment_window_contract, [], {...source, fragment_manifest: minimum}))
        throw new Error("external_fragment_scout_context_invalid");
      manifestChars = JSON.stringify(minimum).length;
    }
    const budget = MAX_FRAGMENT_SCOUT_CONTEXT_CHARS - manifestChars - windowChars - 256;
    if (JSON.stringify(history).length > budget) throw new Error("external_continuation_context_invalid");
    const append = (key, value) => {
      history[key].push(value);
      if (JSON.stringify(history).length > budget) history[key].pop();
    };
    const retained = acceptedSources.get(sourceId);
    if (retained?.evidence.source_content_sha256 === contentHash
      && validAcceptedExternalAuthorityCertificate(retained.authorityReview, retained.evidence)) {
      for (const binding of retained.authorityReview.support_bindings) {
        const obligationIds = binding.obligation_ids.filter(id => targets.includes(id));
        if (!obligationIds.length) continue;
        const span = retained.authorityReview.support_spans[binding.span_index];
        append("accepted_passages", {span_index: binding.span_index, obligation_ids: obligationIds,
          support_scope: retained.authorityReview.support_scope, char_count: span.length,
          span_sha256: createHash("sha256").update(span).digest("hex"), provenance: structuredClone(binding.provenance)});
      }
    }
    // Selection history is navigation only; it neither excludes old pages nor extends source authority.
    for (const selection of [...fragmentSelections].reverse()) {
      if (selection.source_id !== sourceId || selection.source_content_sha256 !== contentHash) continue;
      const obligationIds = selection.target_obligation_ids.filter(id => targets.includes(id));
      if (obligationIds.length) append("prior_selections", {target_obligation_ids: obligationIds,
        fragment_ids: [...selection.fragment_ids], excerpt_sha256: selection.excerpt_sha256});
    }
    return continuation || history.prior_selections.length || history.accepted_passages.length ? history : undefined;
  };
  const registerExternalTool = (tool) => {
    const run = tool.run;
    tool.run = async (...args) => {
      recoveryStarted = true;
      try { return await run(...args); }
      finally { await checkpoint(); }
    };
    register(pi, tool);
  };
  const reset = () => {
    recoveryStarted = true;
    candidates.clear();
    candidateMetadata.clear();
    fallbackCandidateFrontiers.length = 0;
    searchInvocations = 0;
    searches = 0;
    totalSearchInvocations = 0;
    totalSearches = 0;
    fetches = 0;
    fetchAttempts = 0;
    currentSearchFetchAttempts = 0;
    currentSearchFetchBudget = MAX_FETCHES_PER_SEARCH;
    linkedRecoveryAllowanceUsed = false;
    successfulFetches = 0;
    lastCandidateCount = 0;
    attemptedCandidateIds.clear();
    acceptedSourceIds.clear();
    acceptedSourceUrls.clear();
    acceptedAuthorityAudits.clear();
    acceptedSources.clear();
    fragmentSelections.length = 0;
    sourceContinuationAttempts.clear();
    acceptedSourceHosts.clear();
    recoveryTargetObligationIds = new Set();
    recoveryTargetMode = "automatic";
    recoveryContinuationContext = null;
    requiredCitationSourceId = "";
    authorityRetryRequired = false;
    preferredRecoveryCandidateIds = [];
    candidateResourceSelection = null;
    recoveryBeamConstrained = false;
    recoverySelectionRequired = false;
    recoverySelectionUsed = false;
    explicitRequestAuthorized = false;
    searchPlan = undefined;
    searchPlanIndex = 0;
    searchObservations = [];
    lastRelationSeed = null;
    citationRelationUsed = false;
    activeTargetSpan = "";
    activeTargetKey = "";
    pendingTargetRequestSpan = "";
    pendingTargetObligationIds = [];
    freshTargetPlan = false;
    preferFallbackSearch = false;
    activeSearchLane = "";
    activeSearchConcept = "";
    activeSearchBackend = "";
    searchTerminalReason = "";
    currentFrontierOrigin = "none";
    requestNonce = randomBytes(16).toString("hex");
    attemptedExactUrls.clear();
    targetSearchStates.clear();
    targetOrder.length = 0;
    discoveryRecovery = emptyDiscoveryRecovery();
  };
  const currentFrontierHasUnattemptedCandidate = () => {
    if (recoverySelectionRequired && selectableCandidateCount() > 0) return true;
    if (preferredRecoveryCandidateIds.some((candidateId) => (
      candidates.has(candidateId) && !attemptedCandidateIds.has(candidateId)
    ))) return true;
    return !recoveryBeamConstrained && [...candidates.keys()].some((id) => !attemptedCandidateIds.has(id));
  };
  const currentFrontierHasNewSourceHost = () => [...candidates.values()].some((url) => {
    const host = candidateOriginHost(url);
    return host && !acceptedSourceHosts.has(host);
  });
  const selectCandidateResources = (ids) => {
    const relations = observedResourceRelations(candidates, candidateMetadata);
    const selection = ids.map(selected_candidate_id => {
      const pdfId = relations.get(selected_candidate_id);
      const candidate_id = pdfId && !attemptedCandidateIds.has(pdfId) && !acceptedSourceUrls.has(candidates.get(pdfId))
        ? pdfId : selected_candidate_id;
      return {selected_candidate_id, candidate_id};
    });
    preferredRecoveryCandidateIds = [...new Set(selection.map(choice => choice.candidate_id))];
    candidateResourceSelection = selection.some(choice => choice.selected_candidate_id !== choice.candidate_id) ? selection : null;
  };
  const currentFrontierHasCandidate = () => (
    fetches < MAX_FETCHES
    && currentSearchFetchAttempts < currentSearchFetchBudget
    && currentFrontierHasUnattemptedCandidate()
  );
  const stashCandidateFrontier = () => {
    const entries = [...candidates.entries()].filter(([id]) => !attemptedCandidateIds.has(id));
    if (!entries.length) return;
    const ids = new Set(entries.map(([id]) => id));
    fallbackCandidateFrontiers.push({
      entries,
      metadata: entries.flatMap(([id]) => candidateMetadata.has(id) ? [[id, candidateMetadata.get(id)]] : []),
      preferredRecoveryCandidateIds: preferredRecoveryCandidateIds.filter((id) => ids.has(id)),
      ...resourceFrontierFields(new Map(entries), new Map([...candidateMetadata].filter(([id]) => ids.has(id))), candidateResourceSelection),
      recoveryBeamConstrained,
      recoverySelectionRequired,
      recoverySelectionUsed,
      origin: currentFrontierOrigin,
    });
  };
  const restoreCandidateFrontier = (distinctHost = false) => {
    if (currentFrontierHasUnattemptedCandidate()) return false;
    while (fallbackCandidateFrontiers.length) {
      const frontier = fallbackCandidateFrontiers.pop();
      candidates.clear();
      candidateMetadata.clear();
      for (const [id, url] of frontier.entries) {
        const host = candidateOriginHost(url);
        if (
          !attemptedCandidateIds.has(id)
          && (!distinctHost || (host && !acceptedSourceHosts.has(host)))
        ) candidates.set(id, url);
      }
      for (const [id, metadata] of frontier.metadata || []) {
        if (candidates.has(id)) candidateMetadata.set(id, metadata);
      }
      preferredRecoveryCandidateIds = frontier.preferredRecoveryCandidateIds.filter((id) => candidates.has(id));
      candidateResourceSelection = resourceFrontierFields(candidates, candidateMetadata, frontier.candidateResourceSelection).candidateResourceSelection || null;
      recoveryBeamConstrained = frontier.recoveryBeamConstrained;
      recoverySelectionRequired = frontier.recoverySelectionRequired;
      recoverySelectionUsed = frontier.recoverySelectionUsed;
      currentFrontierOrigin = frontier.origin;
      lastCandidateCount = candidates.size;
      if (currentFrontierHasUnattemptedCandidate()) return true;
    }
    return false;
  };
  const rawNextCandidateId = () => {
    if (fetches >= MAX_FETCHES || currentSearchFetchAttempts >= currentSearchFetchBudget) return "";
    for (const candidateId of preferredRecoveryCandidateIds) {
      if (candidates.has(candidateId) && !attemptedCandidateIds.has(candidateId)) return candidateId;
    }
    if (recoveryBeamConstrained) return "";
    for (const id of candidates.keys()) {
      if (!attemptedCandidateIds.has(id)) return id;
    }
    return "";
  };
  const selectableCandidateCount = () => [...candidates.keys()].filter((id) => !attemptedCandidateIds.has(id)).length;
  const selectionRequiredActive = () => (
    recoverySelectionRequired
    && !recoverySelectionUsed
    && fetches < MAX_FETCHES
    && currentSearchFetchAttempts < currentSearchFetchBudget
    && selectableCandidateCount() > 0
    && (!authorityReviewRequired || successfulFetches < 1 || authorityRetryRequired)
  );
  const hasContinuableSource = () => [...acceptedSources.values()].some(value => (
    /^[0-9a-f]{64}$/.test(value.evidence?.source_content_sha256 || "")
    && acceptedSourceUrls.has(value.retrieval_url)
    && (!recoveryTargetObligationIds.size || !sourceContinuationAttempts.has(sourceContinuationKey(value.evidence.source_id)))
    && validAcceptedExternalAuthorityCertificate(value.authorityReview, value.evidence)
  ));
  const sourceContinuationKey = sourceId => createHash("sha256").update(JSON.stringify({source_id: sourceId,
    target_ids: [...recoveryTargetObligationIds].sort(), support: acceptedSources.get(sourceId)?.authorityReview})).digest("hex");
  const sourceContinuationAuthorized = (sourceId, requireRetry = true) => {
    const retained = acceptedSources.get(sourceId);
    return Boolean(authorityReviewRequired && (!requireRetry || authorityRetryRequired)
      && recoveryTargetObligationIds.size > 0 && pendingTargetObligationIds.length > 0
      && pendingTargetObligationIds.every(id => recoveryTargetObligationIds.has(id))
      && retained && /^[0-9a-f]{64}$/.test(retained.evidence.source_content_sha256 || "")
      && acceptedSourceUrls.has(retained.retrieval_url)
      && !sourceContinuationAttempts.has(sourceContinuationKey(sourceId))
      && validAcceptedExternalAuthorityCertificate(retained.authorityReview, retained.evidence));
  };
  const continuationSourceIdForUrl = url => {
    const sourceId = [...acceptedSources.entries()].find(([, value]) => value.retrieval_url === url)?.[0];
    return sourceContinuationAuthorized(sourceId) ? sourceId : "";
  };
  const authorityRetryAvailable = () => (
    successfulFetches > 0
    && (acceptedSourceIds.size < MAX_ACCEPTED_SOURCES || hasContinuableSource())
    && fetches < MAX_FETCHES
    && (
      Boolean(rawNextCandidateId())
      || (hasContinuableSource() && currentSearchFetchAttempts < currentSearchFetchBudget)
      || (recoverySelectionRequired && !recoverySelectionUsed && currentFrontierHasCandidate())
      || (
        searches < MAX_SEARCHES
        && searchInvocations < MAX_SEARCHES
        && totalSearches < MAX_TOTAL_SEARCHES
        && totalSearchInvocations < MAX_TOTAL_SEARCHES
      )
    )
  );
  const nextCandidateId = () => {
    if (authorityReviewRequired && successfulFetches > 0 && !authorityRetryRequired) return "";
    return rawNextCandidateId();
  };
  const candidateFetchReady = () => Boolean(nextCandidateId());
  const retryableCandidateCount = () => {
    if (!candidateFetchReady()) return 0;
    if (recoveryBeamConstrained) {
      return preferredRecoveryCandidateIds.filter((candidateId) => (
        candidates.has(candidateId) && !attemptedCandidateIds.has(candidateId)
      )).length;
    }
    return selectableCandidateCount();
  };
  const nextFetchAction = () => {
    const id = nextCandidateId();
    return id ? { action: "fetch_candidate", candidate_id: id } : null;
  };
  const withNextFetchAction = (value) => {
    if (selectionRequiredActive()) {
      return { ...value, candidate_selection_required: true };
    }
    const nextAction = nextFetchAction();
    return nextAction ? { ...value, next_action: nextAction } : value;
  };
  const applyLinkedRecovery = (linkedCandidates, authorityReview) => {
    const relations = new Map(linkedCandidates.map((item) => [item.candidate_id, item.relation]));
    let recoveryCandidateIds = Array.isArray(authorityReview?.recovery_candidate_ids)
      ? authorityReview.recovery_candidate_ids.filter((candidateId) => candidates.has(candidateId))
      : [];
    if (activeSearchLane === "canonical_identity") {
      const canonicalId = recoveryCandidateIds.find((candidateId) => relations.get(candidateId) === "canonical_pdf");
      if (canonicalId) {
        recoveryCandidateIds = recoveryCandidateIds.filter((candidateId) => (
          candidateId === canonicalId || relations.get(candidateId) !== "supplementary_attachment"
        ));
      }
      recoveryCandidateIds.sort((left, right) => (
        (relations.get(left) === "canonical_pdf" ? 0 : 1)
        - (relations.get(right) === "canonical_pdf" ? 0 : 1)
      ));
    }
    candidateResourceSelection = null;
    preferredRecoveryCandidateIds = recoveryCandidateIds.slice(0, 2);
    if (!preferredRecoveryCandidateIds.length && linkedCandidates.length === 1) {
      preferredRecoveryCandidateIds = [linkedCandidates[0].candidate_id];
    }
    recoverySelectionRequired = preferredRecoveryCandidateIds.length < 1 && linkedCandidates.length > 1;
    // A cited landing page must not strand its selected original PDF behind the discovery quota.
    if (currentSearchFetchAttempts >= currentSearchFetchBudget
      && currentSearchFetchBudget < MAX_FETCHES_PER_SEARCH + 2
      && fetches < MAX_FETCHES && !hasUntouchedExternalTarget()
      && preferredRecoveryCandidateIds.some(id => relations.get(id) === "canonical_pdf"
        && candidates.has(id) && !attemptedCandidateIds.has(id))) {
      currentSearchFetchBudget = Math.min(MAX_FETCHES_PER_SEARCH + 2, currentSearchFetchAttempts + 1);
      linkedRecoveryAllowanceUsed = true;
    }
  };
  const targetKeyFor = (requestSpan, obligationIds = []) => {
    const normalized = compactText(requestSpan, MAX_METADATA_REQUEST_SPAN_CHARS).toLowerCase();
    const units = [...new Set(obligationIds.flatMap((id) => {
      const match = typeof id === "string" ? id.match(/^(unit-\d+)-obligation-\d+$/) : null;
      return match ? [match[1]] : [];
    }))].sort();
    const identity = units.length ? `${normalized}\0${units.join(",")}` : normalized;
    return identity ? `target-${createHash("sha256").update(identity).digest("hex").slice(0, 16)}` : "target-default";
  };
  const saveActiveTargetState = () => {
    if (!activeTargetKey) return;
    targetSearchStates.set(activeTargetKey, targetState());
  };
  const clearTargetFrontier = () => {
    candidates.clear();
    candidateMetadata.clear();
    attemptedCandidateIds.clear();
    fallbackCandidateFrontiers.length = 0;
    preferredRecoveryCandidateIds = [];
    candidateResourceSelection = null;
    recoveryBeamConstrained = false;
    recoverySelectionRequired = false;
    recoverySelectionUsed = false;
    currentFrontierOrigin = "none";
    currentSearchFetchAttempts = 0;
    currentSearchFetchBudget = MAX_FETCHES_PER_SEARCH;
    linkedRecoveryAllowanceUsed = false;
    lastCandidateCount = 0;
  };
  const activateTarget = (requestSpan, obligationIds = []) => {
    const key = targetKeyFor(requestSpan, obligationIds);
    if (!key) return false;
    if (key === activeTargetKey) {
      pendingTargetRequestSpan = compactText(requestSpan, MAX_METADATA_REQUEST_SPAN_CHARS);
      pendingTargetObligationIds = [...obligationIds];
      return true;
    }
    if (!targetSearchStates.has(key) && targetOrder.length >= MAX_SEARCH_TARGETS) return false;
    saveActiveTargetState();
    const prior = targetSearchStates.get(key);
    if (!prior) targetOrder.push(key);
    activeTargetKey = key;
    pendingTargetRequestSpan = compactText(requestSpan, MAX_METADATA_REQUEST_SPAN_CHARS);
    pendingTargetObligationIds = [...obligationIds];
    searchInvocations = prior?.searchInvocations || 0;
    searches = prior?.searches || 0;
    searchPlan = prior?.searchPlan;
    searchPlanIndex = prior?.searchPlanIndex || 0;
    searchObservations = Array.isArray(prior?.searchObservations)
      ? prior.searchObservations.map((item) => ({
          ...item,
          candidates: Array.isArray(item?.candidates)
            ? item.candidates.map((candidate) => ({ ...candidate }))
            : [],
        }))
      : [];
    lastRelationSeed = prior?.lastRelationSeed || null;
    citationRelationUsed = prior?.citationRelationUsed === true;
    activeSearchLane = prior?.activeSearchLane || "";
    activeSearchConcept = prior?.activeSearchConcept || "";
    activeSearchBackend = prior?.activeSearchBackend || "";
    activeTargetSpan = prior?.activeTargetSpan || pendingTargetRequestSpan;
    freshTargetPlan = prior ? prior.freshTargetPlan === true : true;
    preferFallbackSearch = prior?.preferFallbackSearch === true;
    clearTargetFrontier();
    for (const id of Array.isArray(prior?.attemptedCandidateIds) ? prior.attemptedCandidateIds : []) {
      if (/^candidate-[0-9a-f]{12}$/i.test(id)) attemptedCandidateIds.add(id);
    }
    for (const entry of Array.isArray(prior?.candidateEntries) ? prior.candidateEntries : []) {
      const [id, url] = Array.isArray(entry) ? entry : [];
      if (/^candidate-[0-9a-f]{12}$/i.test(id) && typeof url === "string" && displayUrl(url) && !attemptedCandidateIds.has(id)) {
        candidates.set(id, url);
      }
    }
    for (const entry of Array.isArray(prior?.candidateMetadataEntries) ? prior.candidateMetadataEntries : []) {
      const [id, metadata] = Array.isArray(entry) ? entry : [];
      if (candidates.has(id) && metadata && typeof metadata === "object") candidateMetadata.set(id, { ...metadata });
    }
    for (const frontier of Array.isArray(prior?.fallbackCandidateFrontiers) ? prior.fallbackCandidateFrontiers : []) {
      fallbackCandidateFrontiers.push(structuredClone(frontier));
    }
    preferredRecoveryCandidateIds = (Array.isArray(prior?.preferredRecoveryCandidateIds)
      ? prior.preferredRecoveryCandidateIds
      : []).filter((id) => candidates.has(id));
    candidateResourceSelection = resourceFrontierFields(candidates, candidateMetadata, prior?.candidateResourceSelection).candidateResourceSelection || null;
    recoveryBeamConstrained = prior?.recoveryBeamConstrained === true;
    recoverySelectionRequired = prior?.recoverySelectionRequired === true && candidates.size > 0;
    recoverySelectionUsed = prior?.recoverySelectionUsed === true;
    currentFrontierOrigin = ["search", "linked", "identifier"].includes(prior?.currentFrontierOrigin)
      ? prior.currentFrontierOrigin
      : "none";
    currentSearchFetchAttempts = Number.isInteger(prior?.currentSearchFetchAttempts)
      ? Math.max(0, prior.currentSearchFetchAttempts)
      : 0;
    currentSearchFetchBudget = Number.isInteger(prior?.currentSearchFetchBudget)
      ? Math.max(MAX_FETCHES_PER_SEARCH, prior.currentSearchFetchBudget)
      : MAX_FETCHES_PER_SEARCH;
    linkedRecoveryAllowanceUsed = prior?.linkedRecoveryAllowanceUsed === true;
    lastCandidateCount = candidates.size;
    if (
      currentFrontierOrigin === "linked"
      && candidates.size > 0
      && currentSearchFetchAttempts >= currentSearchFetchBudget
      && !linkedRecoveryAllowanceUsed
      && !hasUntouchedExternalTarget()
    ) {
      currentSearchFetchBudget = Math.min(MAX_FETCHES_PER_SEARCH + 1, currentSearchFetchAttempts + 1);
      linkedRecoveryAllowanceUsed = true;
    }
    return true;
  };
  const priorTargetSearchConcepts = () => [...new Set(targetOrder.flatMap((key) => {
    if (key === activeTargetKey) return [];
    const concept = compactText(targetSearchStates.get(key)?.activeSearchConcept, 120);
    return concept ? [concept] : [];
  }))].slice(-5);
  const coveredExternalObligationIds = () => new Set(
    [...acceptedAuthorityAudits.values()].flatMap((audit) => (
      Array.isArray(audit?.supported_obligation_ids) ? audit.supported_obligation_ids : []
    )),
  );
  const uncoveredRecoveryObligationIds = () => {
    return [...recoveryTargetObligationIds];
  };
  const firstSearchTarget = (explicitOnly = false) => {
    let focus;
    try { focus = externalEvidenceFocus(); } catch { return null; }
    if (!Array.isArray(focus)) return null;
    const coveredObligations = coveredExternalObligationIds();
    let nextTarget = null;
    for (const unit of focus) {
      if (explicitOnly && unit?.external_requirement !== "explicit_source_required") continue;
      const requestSpan = compactText(unit?.request_span, MAX_METADATA_REQUEST_SPAN_CHARS);
      const obligationIds = Array.isArray(unit?.obligations)
        ? unit.obligations.map((item) => item?.id).filter((id) => typeof id === "string")
        : [];
      const unresolvedObligationIds = obligationIds.filter((id) => !coveredObligations.has(id));
      if (!requestSpan || (obligationIds.length && !unresolvedObligationIds.length)) continue;
      const key = targetKeyFor(requestSpan, unresolvedObligationIds);
      const state = key === activeTargetKey ? { searches } : targetSearchStates.get(key);
      const searchCount = state?.searches || 0;
      const hasAcceptedCoverage = obligationIds.some((id) => coveredObligations.has(id));
      if (
        nextTarget === null
        || (nextTarget.hasAcceptedCoverage && !hasAcceptedCoverage)
        || (nextTarget.hasAcceptedCoverage === hasAcceptedCoverage && searchCount < nextTarget.searchCount)
      ) {
        nextTarget = { requestSpan, obligationIds: unresolvedObligationIds, searchCount, hasAcceptedCoverage };
      }
    }
    return nextTarget && {
      requestSpan: nextTarget.requestSpan,
      obligationIds: nextTarget.obligationIds,
    };
  };
  const hasUntouchedExternalTarget = () => {
    const target = firstSearchTarget();
    if (!target) return false;
    const key = targetKeyFor(target.requestSpan, target.obligationIds);
    return key !== activeTargetKey && (targetSearchStates.get(key)?.searches || 0) === 0;
  };
  const firstUncoveredExplicitTarget = () => {
    let focus;
    try { focus = externalEvidenceFocus(); } catch { return null; }
    if (!Array.isArray(focus)) return null;
    const coveredObligations = coveredExternalObligationIds();
    const recoveryObligations = new Set(uncoveredRecoveryObligationIds());
    const fairTarget = firstSearchTarget(true);
    const fairKey = fairTarget ? targetKeyFor(fairTarget.requestSpan, fairTarget.obligationIds) : "";
    if (
      fairTarget
      && fairKey !== activeTargetKey
      && (targetSearchStates.get(fairKey)?.searches || 0) === 0
    ) return fairTarget;
    if (authorityRetryRequired && recoveryObligations.size) {
      for (const unit of focus) {
        const requestSpan = compactText(unit?.request_span, MAX_METADATA_REQUEST_SPAN_CHARS);
        const obligationIds = Array.isArray(unit?.obligations)
          ? unit.obligations
              .map((item) => item?.id)
              .filter((id) => typeof id === "string" && recoveryObligations.has(id))
          : [];
        if (requestSpan && obligationIds.length) return { requestSpan, obligationIds };
      }
    }
    for (const unit of focus) {
      if (unit?.external_requirement !== "explicit_source_required") continue;
      const obligationIds = Array.isArray(unit?.obligations)
        ? unit.obligations.map((item) => item?.id).filter((id) => typeof id === "string")
        : [];
      const covered = [...acceptedAuthorityAudits.values()].some((audit) => (
        Array.isArray(audit?.supported_obligation_ids)
          ? audit.supported_obligation_ids.some((id) => obligationIds.includes(id))
          : false
      ));
      const requestSpan = compactText(unit?.request_span, MAX_METADATA_REQUEST_SPAN_CHARS);
      if (Array.isArray(unit.external_obligation_ids)) {
        const missingIds = obligationIds.filter(id => !coveredObligations.has(id));
        if (missingIds.length && requestSpan) return { requestSpan, obligationIds: missingIds };
        continue;
      }
      if (!covered && requestSpan) return { requestSpan, obligationIds };
    }
    return null;
  };
  const activeTargetUsesOrientationSources = () => {
    let focus;
    try { focus = externalEvidenceFocus(); } catch { return false; }
    const pendingIds = new Set(pendingTargetObligationIds);
    return Array.isArray(focus) && focus.some((unit) => (
      (unit?.external_source_strategy || unit?.source_strategy) === "official_relation_only"
      && Array.isArray(unit?.obligations)
      && unit.obligations.some((item) => pendingIds.has(item?.id))
    ));
  };
  const fetchOptionsForActiveTarget = () => {
    const fragmentOptions = activeSearchConcept
      ? { fragmentQuery: activeSearchConcept }
      : {};
    if (!activeTargetUsesOrientationSources()) return fragmentOptions;
    return {
      ...fragmentOptions,
      parseTimeoutMs: retryableCandidateCount() > 0
        ? ORIENTATION_PDF_PARSE_WITH_FALLBACK_TIMEOUT_MS
        : ORIENTATION_PDF_PARSE_TIMEOUT_MS,
    };
  };
  const snapshot = () => ({
    search_invocations: totalSearchInvocations,
    search_attempts: totalSearches,
    candidate_count: lastCandidateCount,
    candidate_fetch_ready: candidateFetchReady(),
    next_candidate_id: nextCandidateId(),
    current_search_fetch_attempts: currentSearchFetchAttempts,
    fetch_attempts: fetchAttempts,
    successful_fetches: successfulFetches,
    authority_retry_required: authorityRetryRequired,
    authority_retry_available: authorityRetryAvailable(),
    candidate_selection_required: selectionRequiredActive(),
    explicit_request_authorized: explicitRequestAuthorized,
    required_citation_source_id: requiredCitationSourceId,
    recovery_obligation_ids: uncoveredRecoveryObligationIds(),
    ...(searchTerminalReason ? { terminal_reason: searchTerminalReason } : {}),
  });
  const acceptedSourceIdsSnapshot = () => new Set(acceptedSourceIds);
  const acceptedAuthorityAuditSnapshot = () => structuredClone([...acceptedAuthorityAudits.values()]);
  const unsearchedObligationIds = () => {
    let focus;
    try {focus = externalEvidenceFocus();} catch {return [];}
    return (Array.isArray(focus) ? focus : []).flatMap(unit => {
      const ids = (unit.obligations || []).map(item => item.id);
      const key = targetKeyFor(unit.request_span, ids);
      const state = key === activeTargetKey ? {searchInvocations} : targetSearchStates.get(key);
      return (state?.searchInvocations || 0) === 0 ? ids : [];
    });
  };
  const requireAuthorityRetry = () => {
    if (!authorityRetryAvailable()) return false;
    authorityRetryRequired = true;
    checkpoint();
    return true;
  };
  const recoveryTarget = (obligationIds) => {
    let focus;
    try { focus = externalEvidenceFocus(); } catch { return null; }
    if (!Array.isArray(focus)) return null;
    const requested = new Set(obligationIds);
    const targets = [];
    for (const unit of focus) {
      const requestSpan = compactText(unit?.request_span, MAX_METADATA_REQUEST_SPAN_CHARS);
      const ids = Array.isArray(unit?.obligations)
        ? unit.obligations.map((item) => item?.id).filter((id) => requested.has(id))
        : [];
      if (requestSpan && ids.length) targets.push({
        requestSpan,
        obligationIds: ids,
        key: targetKeyFor(requestSpan, ids),
      });
    }
    const hasCapacity = (target) => {
      if (target.key === activeTargetKey && (candidateFetchReady() || selectionRequiredActive())) return true;
      const state = target.key === activeTargetKey
        ? { searches, searchInvocations }
        : targetSearchStates.get(target.key);
      return (
        totalSearches < MAX_TOTAL_SEARCHES
        && totalSearchInvocations < MAX_TOTAL_SEARCHES
        && (state?.searches || 0) < MAX_SEARCHES
        && (state?.searchInvocations || 0) < MAX_SEARCHES
      );
    };
    const viable = targets.filter(hasCapacity);
    return viable.find((target) => target.key !== activeTargetKey && !targetOrder.includes(target.key))
      || viable.find((target) => target.key === activeTargetKey)
      || viable.find((target) => target.key !== activeTargetKey)
      || null;
  };
  const requestRecovery = (obligationIds = [], targetMode = "targeted", continuationContext = null) => {
    if (!["automatic", "targeted"].includes(targetMode)) return false;
    recoveryStarted = true;
    const normalizedIds = [...new Set(
      (Array.isArray(obligationIds) ? obligationIds : [])
        .filter((id) => typeof id === "string" && /^unit-\d+-obligation-\d+$/.test(id)),
    )].slice(0, 24);
    const mode = normalizedIds.length && targetMode === "targeted" ? "targeted" : "automatic";
    if (successfulFetches > 0 && !normalizedIds.length) {
      const target = firstUncoveredExplicitTarget();
      if (target?.obligationIds.length) normalizedIds.push(...target.obligationIds);
      else if (scopedExternalEvidenceFocus(externalEvidenceFocus(), []).some(unit => unit.obligations?.length)) return false;
    }
    if (normalizedIds.length) {
      const allowedIds = new Set(scopedExternalEvidenceFocus(externalEvidenceFocus(), [])
        .flatMap(unit => (unit.obligations || []).map(item => item.id)));
      if (normalizedIds.some(id => !allowedIds.has(id))) return false;
    }
    const sameTargets = normalizedIds.length === recoveryTargetObligationIds.size
      && normalizedIds.every(id => recoveryTargetObligationIds.has(id));
    const retainedContext = continuationContext ?? (sameTargets ? recoveryContinuationContext : null);
    if (retainedContext) {
      try {
        if (mode !== "targeted" || typeof options.continuationBinding !== "function"
          || !Array.isArray(obligationIds) || new Set(obligationIds).size !== normalizedIds.length
          || normalizedIds.some(id => !retainedContext.targets.some(target => target.obligation_id === id))) return false;
        validateExternalContinuationContext(retainedContext, options.continuationBinding());
        if (retainedContext.sources.some(source => !isDeepStrictEqual(source.authority, acceptedAuthorityAudits.get(source.source_id))
          || !validAcceptedExternalAuthorityCertificate(source.authority, acceptedSources.get(source.source_id)?.evidence || {}))) return false;
      } catch {return false;}
    }
    recoveryContinuationContext = retainedContext ? structuredClone(retainedContext) : null;
    if (searchTerminalReason || (acceptedSourceIds.size >= MAX_ACCEPTED_SOURCES && !hasContinuableSource()) || fetches >= MAX_FETCHES) {
      if (normalizedIds.length) {
        recoveryTargetObligationIds = new Set(normalizedIds);
        recoveryTargetMode = mode;
        pendingTargetObligationIds = [...normalizedIds];
        authorityRetryRequired = successfulFetches > 0;
        checkpoint();
      }
      return false;
    }
    if (normalizedIds.length) {
      const target = recoveryTarget(normalizedIds);
      if (target) {
        if (!activateTarget(target.requestSpan, target.obligationIds)) return false;
      } else {
        pendingTargetObligationIds = [...normalizedIds];
      }
      recoveryTargetObligationIds = new Set(normalizedIds);
      recoveryTargetMode = mode;
      if (
        successfulFetches > 0
        && activeTargetUsesOrientationSources()
        && currentFrontierOrigin === "linked"
        && !currentFrontierHasNewSourceHost()
      ) {
        candidates.clear();
        candidateMetadata.clear();
        preferredRecoveryCandidateIds = [];
        candidateResourceSelection = null;
        recoveryBeamConstrained = false;
        recoverySelectionRequired = false;
        recoverySelectionUsed = false;
        currentFrontierOrigin = "none";
        lastCandidateCount = 0;
        restoreCandidateFrontier(true);
      }
      if (
        successfulFetches > 0
        && !freshTargetPlan
        && activeSearchLane === "canonical_identity"
      ) {
        activeSearchLane = "claim_relation";
        if (currentFrontierOrigin !== "linked") {
          candidates.clear();
          candidateMetadata.clear();
          fallbackCandidateFrontiers.length = 0;
          preferredRecoveryCandidateIds = [];
          candidateResourceSelection = null;
          recoveryBeamConstrained = false;
          recoverySelectionRequired = false;
          recoverySelectionUsed = false;
          currentFrontierOrigin = "none";
          lastCandidateCount = 0;
        }
      }
    } else if (currentSearchFetchAttempts > 0 && !currentFrontierHasCandidate()) {
      const target = firstSearchTarget();
      if (
        target
        && targetKeyFor(target.requestSpan, target.obligationIds) !== activeTargetKey
      ) activateTarget(target.requestSpan, target.obligationIds);
    }
    if (successfulFetches > 0) {
      if (normalizedIds.length && searches > 0 && currentSearchFetchAttempts < currentSearchFetchBudget) {
        const continuable = [...acceptedSources].filter(([sourceId]) => sourceContinuationAuthorized(sourceId, false));
        const retainedCandidateIds = new Set(continuable.map(([, retained]) => candidateId(retained.retrieval_url, requestNonce)));
        if (continuable.length && [...candidates.keys()].some(id => !attemptedCandidateIds.has(id) && !retainedCandidateIds.has(id))) {
          stashCandidateFrontier();
          candidates.clear();
          candidateMetadata.clear();
          preferredRecoveryCandidateIds = [];
          candidateResourceSelection = null;
        }
        let sourceReopened = false;
        for (const [, retained] of continuable) {
          const url = retained.retrieval_url;
          const id = candidateId(url, requestNonce);
          // Reopen only this previously accepted source under the current exact recovery target.
          sourceReopened ||= !candidates.has(id) || attemptedCandidateIds.has(id);
          attemptedCandidateIds.delete(id);
          candidates.set(id, url);
          candidateMetadata.set(id, {candidate_id: id, title: retained.evidence.title, display_url: displayUrl(retained.retrieval_url),
            snippet: "Previously fetched source; inspect the remaining exact obligations."});
        }
        if (sourceReopened) {
          recoveryBeamConstrained = false;
          recoverySelectionRequired = candidateScoutEnabled;
          recoverySelectionUsed = !candidateScoutEnabled;
          currentFrontierOrigin = currentFrontierOrigin === "none" ? "identifier" : currentFrontierOrigin;
          lastCandidateCount = candidates.size;
        }
      }
      const available = requireAuthorityRetry();
      if (!available) checkpoint();
      return available;
    }
    checkpoint();
    return fetches < MAX_FETCHES && (
      candidateFetchReady()
      || selectionRequiredActive()
      || (searchInvocations < MAX_SEARCHES && totalSearchInvocations < MAX_TOTAL_SEARCHES)
    );
  };
  const settleRecovery = () => {
    recoveryStarted = true;
    authorityRetryRequired = false;
    recoveryTargetObligationIds = new Set();
    recoveryTargetMode = "automatic";
    pendingTargetRequestSpan = "";
    pendingTargetObligationIds = [];
    freshTargetPlan = false;
    // Preserve the reviewed frontier; clearing its beam would revive excluded candidates.
    checkpoint();
  };
  const prepareBoundedRecovery = () => {
    const action = nextFetchAction();
    if (action) return action;
    if (searches >= MAX_SEARCHES || totalSearches >= MAX_TOTAL_SEARCHES || selectionRequiredActive()) return null;
    candidates.clear();
    candidateMetadata.clear();
    preferredRecoveryCandidateIds = [];
    candidateResourceSelection = null;
    recoveryBeamConstrained = false;
    recoverySelectionRequired = false;
    recoverySelectionUsed = false;
    fallbackCandidateFrontiers.length = 0;
    currentFrontierOrigin = "none";
    lastCandidateCount = 0;
    return null;
  };
  const terminalWithoutFetch = () => successfulFetches < 1 && (
    fetches >= MAX_FETCHES
    || (totalSearches >= MAX_TOTAL_SEARCHES && !candidateFetchReady() && !selectionRequiredActive())
  );
  const completeSearchProgram = () => (
    programComplete("search_external")
      ? null
      : errorResult("evidence_program_step_not_ready", "The external research step could not be committed to the request-scoped Evidence Program.")
  );
  const inspectCandidateBeam = async (ctx, signal, visible) => {
    const manifest = candidateScoutManifest(visible);
    const manifestIds = new Set(manifest.map((item) => item.candidate_id));
    if (typeof candidateScout !== "function") throw new Error("external_candidate_scout_unavailable");
    let result;
    try {
      result = await candidateScout(ctx, signal, {
        candidates: manifest,
        search_lane: activeSearchLane,
        ...(activeSearchConcept ? { search_concept: activeSearchConcept } : {}),
        target_obligation_ids: [...pendingTargetObligationIds],
        accepted_source_hosts: [...acceptedSourceHosts],
      });
    } catch {
      throw new Error("external_candidate_scout_unavailable");
    }
    const selectedIds = Array.isArray(result?.candidate_ids) ? result.candidate_ids : null;
    if (
      selectedIds === null
      || selectedIds.length > MAX_RECOVERY_SELECTIONS
      || new Set(selectedIds).size !== selectedIds.length
      || selectedIds.some((id) => typeof id !== "string" || !manifestIds.has(id) || !candidates.has(id))
    ) throw new Error("external_candidate_scout_invalid");
    return { result, selectedIds };
  };
  const armSearchFallback = () => {
    if (activeSearchBackend === "scholarly_registry" && typeof fallbackSearchProvider === "function") {
      preferFallbackSearch = true;
    }
  };
  const recordSearchObservation = (queryPlan, status, visible = []) => {
    const candidatesForScout = visible.slice(0, 4).flatMap((item) => {
      try {
        const parsed = new URL(String(item?.display_url || ""));
        const title = compactText(item?.title, 180);
        return title && parsed.hostname ? [{ title, origin_host: parsed.hostname }] : [];
      } catch {
        return [];
      }
    });
    const observation = {
      lane: queryPlan.lane,
      query: queryPlan.query,
      ...(queryPlan.search_surface ? { search_surface: queryPlan.search_surface } : {}),
      status,
      candidates: candidatesForScout,
    };
    const latest = searchObservations.at(-1);
    searchObservations = latest?.query === queryPlan.query
      ? [...searchObservations.slice(0, -1), observation]
      : [...searchObservations, observation].slice(-5);
  };
  const recordAuthorityOutcome = (authorityReview, status) => {
    const latest = searchObservations.at(-1);
    if (!latest) return;
    searchObservations[searchObservations.length - 1] = {
      ...latest,
      status,
      ...(typeof authorityReview?.source_role === "string"
        ? { source_role: compactText(authorityReview.source_role, 40) }
        : {}),
    };
  };
  const runSearchProviderBase = async (queryPlan, sourceStrategy, signal, canonicalTerm, actualQuery, onQueryIssued) => {
    if (queryPlan.search_surface === "repository") return { payload: await (options.searchProvider || searchWeb)(queryPlan.query, signal, {
      lane: queryPlan.lane, source_strategy: sourceStrategy, canonical_term: canonicalTerm,
      search_surface: "repository", onQueryIssued,
    }), fallbackUsed: false };
    if (actualQuery) {
      if (options.searchProvider) return {payload: await options.searchProvider(queryPlan.query, signal, {
        lane: queryPlan.lane, source_strategy: sourceStrategy, canonical_term: canonicalTerm, onQueryIssued,
      }), fallbackUsed: false};
      // An observed web query does not require discarding the scholarly registry.
      const referenceSeed = scholarlySearchEnabled && sourceStrategy !== "official_relation_only"
        && queryPlan.lane === "claim_relation" && lastRelationSeed && !citationRelationUsed ? {...lastRelationSeed} : null;
      if (referenceSeed) {citationRelationUsed = true; await checkpoint();}
      const registry = referenceSeed ? (_query, signal) => searchScholarlyRelations(referenceSeed, signal) : searchScholarly;
      // Keep registry identifiers when URL deduplication meets the same web result.
      const providers = [...(scholarlySearchEnabled ? [["scholarly_registry", registry]] : []), ["searxng", searchWeb]];
      const settled = await Promise.allSettled(providers.map(([, provider]) => provider(queryPlan.query, signal, {
        lane: queryPlan.lane, source_strategy: sourceStrategy, canonical_term: canonicalTerm, onQueryIssued,
      })));
      if (signal?.aborted) throw signal.reason || new Error("external_source_fetch_aborted");
      const payloads = settled.flatMap(outcome => outcome.status === "fulfilled" ? [outcome.value || {}] : []);
      if (!payloads.length) throw settled.find(outcome => outcome.status === "rejected")?.reason
        || new Error("external_search_unavailable");
      return {payload: {backend: payloads.map(payload => compactText(payload.backend, 40) || "searxng").join("+"),
        results: payloads.flatMap(payload => Array.isArray(payload.results) ? payload.results : []),
        unresponsive_engines: [...payloads.flatMap(payload => Array.isArray(payload.unresponsive_engines)
          ? payload.unresponsive_engines : []), ...settled.flatMap((outcome, index) => outcome.status === "rejected"
          ? [[providers[index][0], "unavailable"]] : [])].slice(0, MAX_SEARCH_PROVIDERS)}, fallbackUsed: false};
    }
    if (
      sourceStrategy !== "official_relation_only"
      && queryPlan.lane === "claim_relation"
      && lastRelationSeed
      && !citationRelationUsed
    ) {
      citationRelationUsed = true;
      await checkpoint();
      const related = await searchScholarlyRelations(lastRelationSeed, signal);
      if (Array.isArray(related?.results) && related.results.length) {
        return { payload: related, fallbackUsed: false };
      }
    }
    if (sourceStrategy === "official_relation_only" && typeof learningSearchProvider === "function") {
      const providers = [learningSearchProvider, fallbackSearchProvider, searchProvider]
        .filter((provider, index, values) => typeof provider === "function" && values.indexOf(provider) === index);
      const settled = await Promise.allSettled(providers.map((provider) => provider(queryPlan.query, signal, {
        lane: queryPlan.lane,
        source_strategy: sourceStrategy,
        canonical_term: canonicalTerm,
      })));
      if (signal?.aborted) throw signal.reason || new Error("external_source_fetch_aborted");
      const payloads = settled.flatMap((outcome) => outcome.status === "fulfilled" ? [outcome.value] : []);
      if (!payloads.length) throw settled.find((outcome) => outcome.status === "rejected")?.reason
        || new Error("external_search_unavailable");
      const backends = [...new Set(payloads.map((payload) => compactText(payload?.backend, 40)).filter(Boolean))];
      return {
        payload: {
          backend: backends.join("+") || "federated_learning",
          results: payloads.flatMap((payload) => Array.isArray(payload?.results) ? payload.results : []),
          unresponsive_engines: payloads.flatMap((payload) => (
            Array.isArray(payload?.unresponsive_engines) ? payload.unresponsive_engines : []
          )).slice(0, MAX_SEARCH_PROVIDERS),
        },
        fallbackUsed: providers.includes(fallbackSearchProvider),
      };
    }
    const fallbackAvailable = typeof fallbackSearchProvider === "function" && fallbackSearchProvider !== searchProvider;
    const useFallbackFirst = fallbackAvailable && (
      preferFallbackSearch || sourceStrategy === "official_relation_only"
    );
    preferFallbackSearch = false;
    const primary = useFallbackFirst ? fallbackSearchProvider : searchProvider;
    const secondary = useFallbackFirst ? searchProvider : fallbackSearchProvider;
    let payload;
    let primaryFailed = false;
    let primaryError;
    try {
      payload = await primary(queryPlan.query, signal, {
        lane: queryPlan.lane,
        source_strategy: sourceStrategy,
        canonical_term: canonicalTerm,
      });
    } catch (error) {
      primaryFailed = true;
      primaryError = error;
      if (typeof secondary !== "function") throw error;
    }
    const primaryResults = Array.isArray(payload?.results) ? payload.results : [];
    const registryUndercovered = primary === searchProvider
      && Number.isInteger(payload?.responsive_provider_count)
      && payload.responsive_provider_count < 2;
    if (
      !primaryFailed
      && !registryUndercovered
      && (primaryResults.length || typeof secondary !== "function")
    ) {
      return { payload, fallbackUsed: useFallbackFirst };
    }
    let fallback;
    try {
      fallback = await secondary(queryPlan.query, signal, {
        lane: queryPlan.lane,
        source_strategy: sourceStrategy,
        canonical_term: canonicalTerm,
      });
    } catch (error) {
      if (!primaryFailed && primaryResults.length) {
        return { payload, fallbackUsed: primary === fallbackSearchProvider };
      }
      throw primaryError || error;
    }
    const fallbackResults = Array.isArray(fallback?.results) ? fallback.results : [];
    const primaryBackend = compactText(payload?.backend, 40);
    const fallbackBackend = compactText(fallback?.backend, 40);
    const backend = primaryResults.length && fallbackResults.length
      ? [primaryBackend, fallbackBackend].filter(Boolean).join("+")
      : fallbackResults.length
        ? fallbackBackend
        : primaryBackend || fallbackBackend;
    const degraded = [
      ...(Array.isArray(payload?.unresponsive_engines) ? payload.unresponsive_engines : []),
      ...(primaryFailed ? [[primary === searchProvider ? "scholarly_registry" : "searxng", "unavailable"]] : []),
      ...(Array.isArray(fallback?.unresponsive_engines) ? fallback.unresponsive_engines : []),
    ].slice(0, MAX_SEARCH_PROVIDERS);
    return {
      payload: {
        ...fallback,
        backend: backend || (useFallbackFirst ? "scholarly_registry" : "searxng"),
        results: [...primaryResults, ...fallbackResults],
        unresponsive_engines: degraded,
      },
      fallbackUsed: primary === fallbackSearchProvider || secondary === fallbackSearchProvider,
    };
  };
  const recoverDiscoveryLocators = async (queryPlan, signal, ctx, searchObserved, backend = activeSearchBackend) => {
    if (!discoveryLocatorsEnabled || !searchObserved || discoveryRecovery.attempted || fetches >= MAX_FETCHES
      || acceptedSourceIds.size >= MAX_ACCEPTED_SOURCES) return [];
    const targetIds = [...pendingTargetObligationIds];
    discoveryRecovery = { ...emptyDiscoveryRecovery(), attempted: true, query: queryPlan.query,
      targetKey: activeTargetKey, targetObligationIds: targetIds, searchAttempt: totalSearches };
    await checkpoint();
    let proposals = [];
    try {
      proposals = await options.discoveryLocators({ ctx, signal, target_obligation_ids: targetIds,
        public_query: queryPlan.query, search_observed: true });
    } catch { /* The one locator attempt remains spent even on child failure. */ }
    if (signal?.aborted) throw signal.reason || new Error("external_source_fetch_aborted");
    const locators = normalizeDiscoveryLocators(proposals).filter(item => item.url.length <= 2000);
    discoveryRecovery.locators = locators;
    discoveryRecovery.supplied = locators.length > 0;
    if (locators.length) {
      // Commit the unselected frontier with the supplied receipt, even on search attempt six.
      candidates.clear();
      candidateMetadata.clear();
      for (const locator of locators) {
        const id = candidateId(locator.url, requestNonce);
        if (attemptedCandidateIds.has(id) || (acceptedSourceUrls.has(locator.url) && !continuationSourceIdForUrl(locator.url))) continue;
        candidates.set(id, locator.url);
        candidateMetadata.set(id, { candidate_id: id, title: locator.title, display_url: displayUrl(locator.url),
          snippet: compactText(locator.content, 220), discovery_provider: locator.engine, untrusted_search_result: true });
      }
      preferredRecoveryCandidateIds = [];
      candidateResourceSelection = null;
      recoveryBeamConstrained = true;
      recoverySelectionRequired = candidates.size > 0;
      recoverySelectionUsed = false;
      currentFrontierOrigin = "search";
      lastCandidateCount = candidates.size;
      if (successfulFetches > 0) authorityRetryRequired = true;
      activeSearchBackend = `${compactText(backend, 20) || "searxng"}+unverified_locator`;
    }
    await checkpoint();
    return locators;
  };
  const runSearchProvider = async (queryPlan, sourceStrategy, signal, canonicalTerm = "", ctx) => {
    const targetIds = [...pendingTargetObligationIds];
    let actualQuery = false, queryIssued = false;
    try {
      const focus = scopedExternalEvidenceFocus(externalEvidenceFocus(), targetIds);
      actualQuery = queryPlan.search_surface !== "repository" && discoveryLocatorsEnabled && targetIds.length > 0
        && focus.every(unit => unit.external_requirement === "explicit_source_required"
          || (unit.external_requirement === "none" && unit.capabilities?.external === true))
        && options.requireActualQuery?.({ target_obligation_ids: targetIds }) === true;
    } catch { /* Missing certification cannot enable discovery recovery. */ }
    let result, searchError;
    try { result = await runSearchProviderBase(queryPlan, sourceStrategy, signal, canonicalTerm, actualQuery, () => { queryIssued = true; }); }
    catch (error) { searchError = error; }
    if (signal?.aborted) throw signal.reason || searchError || new Error("external_source_fetch_aborted");
    const degraded = Boolean(searchError) || (Array.isArray(result?.payload?.unresponsive_engines)
      && result.payload.unresponsive_engines.length > 0);
    if (degraded) {
      const locators = await recoverDiscoveryLocators(queryPlan, signal, ctx, actualQuery && queryIssued, result?.payload?.backend || "searxng");
      if (locators.length) {
        const payload = result?.payload || {};
        result = { payload: { ...payload, backend: activeSearchBackend,
          results: [...locators, ...(Array.isArray(payload.results) ? payload.results : [])],
          unresponsive_engines: [...(Array.isArray(payload.unresponsive_engines) ? payload.unresponsive_engines : []),
            ...(searchError ? [["searxng", "unavailable"]] : [])].slice(0, MAX_SEARCH_PROVIDERS) }, fallbackUsed: false };
      }
    }
    if (!result) throw searchError || new Error("external_search_unavailable");
    return { ...result, discoveryQueryIssued: actualQuery && queryIssued };
  };

  const webSearchTool = {
    name: "docpin_web_search",
    label: "External source search",
    description: "Run one bounded adaptive search for an unresolved external-evidence obligation. Each next query is prepared from trusted user turns and bounded public outcomes from prior attempts. Public-source metadata requires an explicit request and an exact current-question span. Results are untrusted and non-citable; only a fetched source with a fresh obligation-bound authority certificate may enter the answer ledger.",
    parameters: {
      type: "object",
      properties: {
        use_public_source_metadata: {
          type: "boolean",
          description: "Use the launcher-verified public URL document metadata only when the user explicitly requested external search or sources.",
        },
        external_request_span: {
          type: "string",
          maxLength: MAX_METADATA_REQUEST_SPAN_CHARS,
          description: "An exact span from the current trusted user question that explicitly requests external search or sources. Required when public metadata is used.",
        },
      },
      required: [],
      additionalProperties: false,
    },
    async run(params, signal, ctx, report) {
      const readinessError = await programReady(ctx, signal);
      if (readinessError) return readinessError;
      const programError = programGate("search_external");
      if (programError) return programError;
      report?.("searching");
      const requestTexts = trustedRequestTexts();
      const currentRequest = Array.isArray(requestTexts) && typeof requestTexts.at(-1) === "string" ? requestTexts.at(-1) : "";
      const authorityText = trustedCurrentRequest();
      const authorizedRequest = typeof authorityText === "string" && authorityText.length <= MAX_CERTIFIED_REQUEST_CHARS
        ? authorityText : "";
      const uncoveredTarget = firstSearchTarget();
      if (
        successfulFetches > 0
        && !authorityRetryRequired
        && uncoveredTarget
      ) {
        activateTarget(uncoveredTarget.requestSpan, uncoveredTarget.obligationIds);
        if (searches > 0) authorityRetryRequired = true;
      }
      if (!activeTargetKey) {
        const initialTarget = uncoveredTarget || { requestSpan: currentRequest, obligationIds: [] };
        if (!activateTarget(initialTarget.requestSpan, initialTarget.obligationIds)) {
          return errorResult("external_search_target_limit", "No bounded external target slot is available for this request.");
        }
      }
      if (searches >= MAX_SEARCHES) {
        return errorResult("external_search_limit", "The bounded external search budget for this target is exhausted.");
      }
      if (totalSearches >= MAX_TOTAL_SEARCHES) {
        return errorResult("external_search_limit", "The bounded external search budget is exhausted for this Evidence turn.");
      }
      if (
        searches > 0
        && (
          (authorityRetryRequired && (candidateFetchReady() || selectionRequiredActive()))
          || (!authorityRetryRequired && (successfulFetches > 0 || candidateFetchReady() || selectionRequiredActive()))
        )
      ) {
        return errorResult(
          "external_search_retry_not_ready",
          "A new adaptive search starts only after the current candidate frontier is exhausted or closure requests another exact obligation.",
          { search: { attempt: totalSearches + 1, status: "blocked" } },
        );
      }
      if (searchInvocations >= MAX_SEARCHES || totalSearchInvocations >= MAX_TOTAL_SEARCHES) {
        return errorResult("external_search_limit", "The bounded external search-attempt budget is exhausted for this target.");
      }
      let authorizedMetadata = null;
      if (!searchPlan) {
        const automaticAuthorization = externalRequestAuthorizationSpan(pendingTargetObligationIds);
        const automaticRequestSpan = typeof automaticAuthorization === "string"
          ? automaticAuthorization.trim()
          : "";
        const metadataRequested = params.use_public_source_metadata === true || Boolean(automaticRequestSpan);
        const suppliedRequestSpan = typeof params.external_request_span === "string" ? params.external_request_span.trim() : "";
        const requestSpan = suppliedRequestSpan || automaticRequestSpan;
        const requestSpanLimit = suppliedRequestSpan || !hasFullRequestAuthority
          ? MAX_METADATA_REQUEST_SPAN_CHARS : MAX_CERTIFIED_REQUEST_CHARS;
        if (
          (metadataRequested && (!requestSpan || (typeof options.externalRequestAuthorizationSpan === "function"
            && !automaticRequestSpan)))
          || (requestSpan && (requestSpan.length > requestSpanLimit || !authorizedRequest.includes(requestSpan)))
        ) {
          return errorResult(
            "external_metadata_request_span_invalid",
            "Public source metadata requires an exact span from the current trusted user request.",
          );
        }
        if (requestSpan) explicitRequestAuthorized = true;
        authorizedMetadata = metadataRequested ? publicSourceMetadata() : null;
      }
      searchInvocations += 1;
      totalSearchInvocations += 1;
      await checkpoint();
      const retainedUrls = [...acceptedSources.entries()].filter(([id]) => sourceContinuationAuthorized(id))
        .map(([, value]) => value.retrieval_url);
      if (retainedUrls.length) {
        // A known-source continuation consumes a normal attempt, never a new-source or search exemption.
        searches += 1;
        totalSearches += 1;
        activeSearchLane = "claim_relation";
        activeSearchBackend = "accepted_source_continuation";
        activeTargetSpan = pendingTargetRequestSpan || currentRequest;
        freshTargetPlan = false;
        candidates.clear();
        candidateMetadata.clear();
        fallbackCandidateFrontiers.length = 0;
        preferredRecoveryCandidateIds = [];
        candidateResourceSelection = null;
        recoveryBeamConstrained = false;
        recoverySelectionRequired = candidateScoutEnabled;
        recoverySelectionUsed = !candidateScoutEnabled;
        currentFrontierOrigin = "identifier";
        currentSearchFetchAttempts = 0;
        currentSearchFetchBudget = MAX_FETCHES_PER_SEARCH;
        linkedRecoveryAllowanceUsed = false;
        for (const url of retainedUrls) {
          const retained = acceptedSources.get(continuationSourceIdForUrl(url));
          const id = candidateId(url, requestNonce);
          attemptedCandidateIds.delete(id);
          candidates.set(id, url);
          candidateMetadata.set(id, {candidate_id: id, title: retained.evidence.title, display_url: retained.evidence.display_url,
            snippet: "Previously fetched source; inspect the remaining exact obligations."});
        }
        lastCandidateCount = candidates.size;
        await checkpoint();
        return textResult(withNextFetchAction({ok: true,
          candidates: [...candidateMetadata.entries()].map(([candidate_id, metadata]) => ({candidate_id,
            ...metadata, untrusted_search_result: true})),
          candidate_selection_required: selectionRequiredActive(), citable: false,
          search: {attempt: totalSearches, lane: activeSearchLane, status: "candidates",
            resolution: "accepted_source_continuation", candidate_count: candidates.size,
            discovered_candidate_count: candidates.size, scout_generation: 0, metadata_used: false,
            scout_events: [], scout_usage: boundedUsageReceipt({}), scout_duration_ms: 0},
        }));
      }
      // Scheduling labels are clipped; recover identifiers only from this target's exact authorized unit.
      const targetSpans = () => {
        if (!hasFullRequestAuthority || !pendingTargetObligationIds.length) return [pendingTargetRequestSpan, currentRequest];
        let focus;
        try {focus = externalEvidenceFocus();} catch {return [];}
        if (!Array.isArray(focus)) return [];
        return focus.filter(unit => (["explicit_source_required", "prerequisite_if_gap"].includes(unit?.external_requirement)
          || (unit?.external_requirement === "none" && unit?.capabilities?.external === true))
          && typeof unit.request_span === "string" && unit.request_span.trim()
          && unit.request_span.length <= MAX_CERTIFIED_REQUEST_CHARS && authorizedRequest.includes(unit.request_span)
          && pendingTargetObligationIds.every(id => unit.obligations?.some(item => item.id === id)
            && (!Array.isArray(unit.external_obligation_ids) || unit.external_obligation_ids.includes(id))))
          .map(unit => unit.request_span);
      };
      const exactSource = !searchPlan ? targetSpans().map(exactRequestedSource).find(Boolean) || null : null;
      if (exactSource && !attemptedExactUrls.has(exactSource.url)) {
        attemptedExactUrls.add(exactSource.url);
        searches += 1;
        totalSearches += 1;
        activeSearchLane = exactSource.kind === "url" ? "claim_relation" : "canonical_identity";
        activeSearchConcept = exactSource.kind === "url" ? "" : compactText(exactSource.id, 120);
        activeSearchBackend = "trusted_identifier";
        activeTargetSpan = pendingTargetRequestSpan || currentRequest;
        freshTargetPlan = false;
        authorityRetryRequired = false;
        candidates.clear();
        candidateMetadata.clear();
        attemptedCandidateIds.clear();
        fallbackCandidateFrontiers.length = 0;
        preferredRecoveryCandidateIds = [];
        candidateResourceSelection = null;
        recoveryBeamConstrained = true;
        recoverySelectionRequired = false;
        recoverySelectionUsed = true;
        currentFrontierOrigin = "identifier";
        currentSearchFetchAttempts = 0;
        currentSearchFetchBudget = MAX_FETCHES_PER_SEARCH;
        linkedRecoveryAllowanceUsed = false;
        const id = candidateId(exactSource.url, requestNonce);
        candidates.set(id, exactSource.url);
        preferredRecoveryCandidateIds = [id];
        lastCandidateCount = 1;
        await checkpoint();
        return textResult({
          ok: true,
          candidates: [{
            candidate_id: id,
            title: `${exactSource.kind.toUpperCase()} ${exactSource.id}`,
            display_url: displayUrl(exactSource.url),
            snippet: "",
            untrusted_search_result: true,
          }],
          candidate_selection_required: false,
          citable: false,
          next_action: nextFetchAction(),
          search: {
            attempt: totalSearches,
            lane: activeSearchLane,
            status: "candidates",
            resolution: "trusted_identifier",
            candidate_count: 1,
            discovered_candidate_count: 1,
            scout_generation: 0,
            metadata_used: false,
            scout_events: [],
            scout_usage: boundedUsageReceipt({}),
            scout_duration_ms: 0,
            fetchable_candidate_count: 1,
            degraded_provider_count: 0,
            ...(pendingTargetObligationIds.length ? { target_obligation_ids: [...pendingTargetObligationIds] } : {}),
          },
        });
      }
      if (!searchPlan) {
        let result;
        try {
          result = await searchScout(ctx, signal, {
            ...(authorizedMetadata ? { public_source_metadata: authorizedMetadata } : {}),
            ...(pendingTargetObligationIds.length ? { target_obligation_ids: [...pendingTargetObligationIds] } : {}),
            ...(priorTargetSearchConcepts().length ? { prior_target_terms: priorTargetSearchConcepts() } : {}),
            ...(searchObservations.length ? {
              prior_search_observations: searchObservations.map((item) => ({
                ...item,
                candidates: item.candidates.map((candidate) => ({ ...candidate })),
              })),
            } : {}),
          });
        } catch (error) {
          const errorCode = error instanceof Error ? error.message : "";
          const code = CHILD_PROVIDER_FAILURE_CODES.includes(errorCode)
            ? errorCode
            : ["search_scout_query_invalid", "search_scout_target_invalid"].includes(errorCode)
              ? "external_search_scout_invalid"
              : "external_search_scout_unavailable";
          onFailure(code);
          return errorResult(
            code,
            code === "external_search_scout_invalid"
              ? "The constrained search scout returned no safe query."
              : "A bounded official-source query could not be prepared.",
            { search: { attempt: Math.max(1, totalSearchInvocations), status: "scout_failed" } },
          );
        }
        let queries = plannedQueries(result, searchObservations.map((item) => item.query), searchObservations);
        if (queries.some(item => item.search_surface === "repository")) {
          const focus = scopedExternalEvidenceFocus(externalEvidenceFocus(), pendingTargetObligationIds);
          if (!focus.length || focus.some(unit => unit.external_requirement !== "explicit_source_required"
            || unit.external_source_strategy !== "primary_relation_only")) queries = [];
        }
        if (!queries.length) {
          const anchorMissing = result?.search_anchor_missing === true;
          const code = anchorMissing ? "external_search_anchor_missing" : "external_search_scout_invalid";
          if (anchorMissing) searchTerminalReason = code;
          onFailure(code);
          return errorResult(
            code,
            anchorMissing
              ? "No public search topic can be derived from the trusted request or authorized public metadata without exposing private document content or guessing. Name the concept to search, or open the paper from a public URL."
              : "The constrained search scout returned no safe query.",
            {
              search: {
                attempt: Math.max(1, totalSearchInvocations),
                status: anchorMissing ? "anchor_missing" : "scout_failed",
                source_strategy: result?.source_strategy,
                scout_generation: Number.isInteger(result?.generation) ? result.generation : 0,
                metadata_used: result?.metadata_used === true,
                scout_events: Array.isArray(result?.events) ? result.events : [],
                scout_usage: result?.usage,
                scout_duration_ms: Number.isInteger(result?.duration_ms) ? result.duration_ms : 0,
                ...(pendingTargetObligationIds.length ? { target_obligation_ids: [...pendingTargetObligationIds] } : {}),
              },
            },
          );
        }
        searchPlan = {
          queries,
          sourceStrategy: SEARCH_SOURCE_STRATEGIES.has(result.source_strategy)
            ? result.source_strategy
            : "canonical_then_relation",
          targetSpan: compactText(result.target_span, MAX_METADATA_REQUEST_SPAN_CHARS),
          canonicalTerm: (
            result.source_strategy === "official_relation_only"
            && searches > 0
            && activeSearchConcept
          ) ? activeSearchConcept : compactText(result.canonical_term, 120),
          generation: Number.isInteger(result.generation) ? result.generation : 0,
          events: Array.isArray(result.events) ? result.events.slice(0, 12) : [],
          usage: result.usage && typeof result.usage === "object" ? result.usage : {},
          durationMs: Number.isInteger(result.duration_ms) ? Math.max(0, result.duration_ms) : 0,
          metadataUsed: result.metadata_used === true,
        };
        searchPlanIndex = 0;
        freshTargetPlan = false;
      }
      const firstPlanQuery = searchPlanIndex === 0;
      const queryPlan = searchPlan.queries[searchPlanIndex];
      if (!queryPlan) return errorResult("external_search_limit", "No bounded next query was prepared for this request.");
      report?.("searching", [{ label: queryPlan.query, detail: "Search query", state: "query" }]);
      const activePlan = searchPlan;
      const queryPlans = [queryPlan];
      // The next query must see this search's actual public outcome.
      searchPlan = undefined;
      searchPlanIndex = 0;
      searches += queryPlans.length;
      totalSearches += queryPlans.length;
      activeSearchLane = queryPlan.lane;
      activeSearchConcept = activePlan.canonicalTerm;
      activeTargetSpan = activePlan.targetSpan || pendingTargetRequestSpan || currentRequest;
      const attempt = searches;
      const authorityRecoverySearch = authorityRetryRequired;
      authorityRetryRequired = false;
      lastCandidateCount = 0;
      currentSearchFetchAttempts = 0;
      currentSearchFetchBudget = MAX_FETCHES_PER_SEARCH;
      linkedRecoveryAllowanceUsed = false;
      preferredRecoveryCandidateIds = [];
      candidateResourceSelection = null;
      recoveryBeamConstrained = false;
      recoverySelectionRequired = false;
      recoverySelectionUsed = false;
      fallbackCandidateFrontiers.length = 0;
      let payload;
      let fallbackUsed = false;
      let observedDiscoveryQuery = null;
      const failedQueryPlans = new Set();
      for (const plan of queryPlans) recordSearchObservation(plan, "attempted");
      await checkpoint();
      try {
        const settledProviders = await Promise.allSettled(
          queryPlans.map((plan) => runSearchProvider(plan, activePlan.sourceStrategy, signal, activePlan.canonicalTerm, ctx)),
        );
        const providerResults = [];
        let firstProviderError;
        settledProviders.forEach((settled, index) => {
          const plan = queryPlans[index];
          if (settled.status === "fulfilled") {
            providerResults.push({ plan, ...settled.value });
            return;
          }
          firstProviderError ||= settled.reason;
          failedQueryPlans.add(plan);
          recordSearchObservation(plan, "failed");
        });
        if (!providerResults.length) throw firstProviderError || new Error("external_search_unavailable");
        observedDiscoveryQuery = providerResults.find(item => item.discoveryQueryIssued)?.plan || null;
        const payloads = providerResults.map((item) => item.payload || {});
        const resultGroups = payloads.map((item) => Array.isArray(item.results) ? item.results : []);
        const mergedResults = [];
        const longestGroup = Math.max(0, ...resultGroups.map((items) => items.length));
        for (let index = 0; index < longestGroup; index += 1) {
          for (const items of resultGroups) {
            if (items[index]) mergedResults.push(items[index]);
          }
        }
        const backends = [...new Set(payloads.map((item) => compactText(item.backend, 40)).filter(Boolean))];
        payload = {
          ...payloads[0],
          backend: backends.join("+"),
          results: mergedResults,
          unresponsive_engines: [
            ...payloads.flatMap((item) => Array.isArray(item.unresponsive_engines) ? item.unresponsive_engines : []),
            ...[...failedQueryPlans].map(() => ["alternate_query", "unavailable"]),
          ].slice(0, MAX_SEARCH_PROVIDERS),
        };
        fallbackUsed = providerResults.some((item) => item.fallbackUsed);
        activeSearchBackend = compactText(payload?.backend, 40) || (fallbackUsed ? "searxng" : "custom");
      } catch (error) {
        const code = externalErrorCode(error, "external_search_unavailable");
        onFailure(code);
        if (searches >= MAX_SEARCHES || totalSearches >= MAX_TOTAL_SEARCHES) {
          const completionError = completeSearchProgram();
          if (completionError) return completionError;
        }
        return errorResult(
          code,
          "External search is temporarily unavailable.",
          { search: { attempt: totalSearches, lane: queryPlan.lane, ...(queryPlan.search_surface ? { search_surface: queryPlan.search_surface } : {}), status: "failed", scout_generation: activePlan.generation } },
        );
      }
      const results = [
        ...(totalSearches === 1 && candidateScoutEnabled && authorityReviewRequired
          ? navigationSources.map(source => ({...source, engine: "conversation_navigation",
            content: "Public location cited in an earlier version of this same question; navigation only, not evidence."})) : []),
        ...(Array.isArray(payload?.results) ? payload.results : []),
      ];
      const degradedProviderCount = Array.isArray(payload?.unresponsive_engines)
        ? Math.min(payload.unresponsive_engines.length, 16)
        : 0;
      if (!results.length && degradedProviderCount > 0) {
        const code = "external_search_unavailable";
        onFailure(code);
        recordSearchObservation(queryPlan, "failed");
        if (searches >= MAX_SEARCHES || totalSearches >= MAX_TOTAL_SEARCHES) {
          const completionError = completeSearchProgram();
          if (completionError) return completionError;
        }
        return errorResult(
          code,
          "External search providers did not complete this bounded attempt.",
          { search: { attempt: totalSearches, lane: queryPlan.lane, ...(queryPlan.search_surface ? { search_surface: queryPlan.search_surface } : {}), status: "failed", degraded_provider_count: degradedProviderCount, scout_generation: activePlan.generation } },
        );
      }
      let visible = [];
      candidates.clear();
      candidateMetadata.clear();
      currentFrontierOrigin = "search";
      const frontier = payload?.backend === "openalex_reference"
        ? results.slice(0, MAX_LINKED_CANDIDATES)
        : providerBalancedSearchResults(results);
      for (const result of frontier) {
        if (!result || typeof result !== "object" || typeof result.url !== "string") continue;
        const safeUrl = displayUrl(result.url);
        if (!safeUrl || (acceptedSourceUrls.has(result.url) && !continuationSourceIdForUrl(result.url))) continue;
        const id = candidateId(result.url, requestNonce);
        if (attemptedCandidateIds.has(id) || candidates.has(id)) continue;
        candidates.set(id, result.url);
        if (typeof result.openalex_id === "string" && result.openalex_id) {
          candidateMetadata.set(id, { openalex_id: result.openalex_id });
        }
        candidateMetadata.set(id, {
          ...candidateMetadata.get(id),
          candidate_id: id,
          title: compactText(result.title, 500) || "Untitled source",
          display_url: safeUrl,
          snippet: compactText(result.content, 220),
          ...(typeof result.engine === "string" ? { discovery_provider: compactText(result.engine, 40).toLowerCase() } : {}),
        });
        visible.push({
          candidate_id: id,
          title: compactText(result.title, 180) || "Untitled source",
          display_url: safeUrl,
          snippet: compactText(result.content, 220),
          ...(typeof result.engine === "string"
            ? { discovery_provider: compactText(result.engine, 40).toLowerCase() }
            : {}),
          untrusted_search_result: true,
        });
        if (visible.length >= MAX_CANDIDATES) break;
      }
      let discoveredCandidateCount = visible.length;
      report?.("candidates", visible.map((candidate) => ({
        label: candidate.title, detail: new URL(candidate.display_url).hostname, state: "candidate",
      })));
      let selectedVisible = visible;
      let candidateScoutResult = null;
      while (candidateScoutEnabled && visible.length) {
        recoveryBeamConstrained = true;
        recoverySelectionRequired = true;
        recoverySelectionUsed = false;
        lastCandidateCount = visible.length;
        await checkpoint();
        try {
          const inspected = await inspectCandidateBeam(ctx, signal, visible);
          candidateScoutResult = inspected.result;
          selectCandidateResources(inspected.selectedIds);
        } catch (error) {
          candidates.clear();
          candidateMetadata.clear();
          currentFrontierOrigin = "none";
          lastCandidateCount = 0;
          const code = error instanceof Error && error.message === "external_candidate_scout_invalid"
            ? "external_candidate_scout_invalid"
            : "external_candidate_scout_unavailable";
          onFailure(code);
          recordSearchObservation(queryPlan, "candidate_scout_failed", visible);
          return errorResult(
            code,
            "The bounded search shortlist could not be inspected before fetching.",
            { search: { attempt, lane: queryPlan.lane, ...(queryPlan.search_surface ? { search_surface: queryPlan.search_surface } : {}), status: "candidate_scout_failed", discovered_candidate_count: discoveredCandidateCount } },
          );
        }
        recoveryBeamConstrained = true;
        recoverySelectionRequired = false;
        recoverySelectionUsed = true;
        selectedVisible = preferredRecoveryCandidateIds.map((id) => visible.find((item) => item.candidate_id === id)).filter(Boolean);
        if (selectedVisible.length) break;
        candidates.clear();
        candidateMetadata.clear();
        currentFrontierOrigin = "none";
        lastCandidateCount = 0;
        preferFallbackSearch = activeSearchBackend === "scholarly_registry" && typeof fallbackSearchProvider === "function";
        if (!observedDiscoveryQuery) break;
        const locators = await recoverDiscoveryLocators(observedDiscoveryQuery, signal, ctx, true);
        if (!locators.length) break;
        visible = [...candidateMetadata.values()];
        discoveredCandidateCount += visible.length;
        selectedVisible = visible;
      }
      lastCandidateCount = selectedVisible.length;
      for (const plan of queryPlans) {
        if (failedQueryPlans.has(plan)) continue;
        recordSearchObservation(
          plan,
          selectedVisible.length ? "candidates" : discoveredCandidateCount ? "no_citable_candidate" : "no_candidates",
          selectedVisible,
        );
      }
      if (authorityRecoverySearch && selectedVisible.length) authorityRetryRequired = true;
      if (!selectedVisible.length && (searches >= MAX_SEARCHES || totalSearches >= MAX_TOTAL_SEARCHES)) {
        const completionError = completeSearchProgram();
        if (completionError) return completionError;
      }
      const response = {
        ok: true,
        candidates: selectedVisible,
        candidate_selection_required: candidateScoutEnabled ? false : selectedVisible.length > 0,
        citable: false,
        search: {
          attempt: totalSearches,
          lane: queryPlan.lane,
          ...(queryPlan.search_surface ? { search_surface: queryPlan.search_surface } : {}),
          status: selectedVisible.length ? "candidates" : discoveredCandidateCount ? "no_citable_candidate" : "no_candidates",
          candidate_count: selectedVisible.length,
          discovered_candidate_count: discoveredCandidateCount,
          scout_generation: activePlan.generation,
          metadata_used: activePlan.metadataUsed,
          scout_events: firstPlanQuery ? activePlan.events : [],
          scout_usage: firstPlanQuery ? activePlan.usage : {},
          scout_duration_ms: firstPlanQuery ? activePlan.durationMs : 0,
          fetchable_candidate_count: selectedVisible.length,
          degraded_provider_count: degradedProviderCount,
          search_backend: activeSearchBackend,
          fallback_used: fallbackUsed,
          source_strategy: activePlan.sourceStrategy,
          ...(pendingTargetObligationIds.length ? { target_obligation_ids: [...pendingTargetObligationIds] } : {}),
          ...candidateScoutTelemetry(candidateScoutResult),
          ...(candidateResourceSelection ? {candidate_resource_selection: candidateResourceSelection} : {}),
        },
      };
      if (candidateScoutEnabled && selectedVisible.length) response.next_action = nextFetchAction();
      return textResult(response);
    },
  };
  registerExternalTool(webSearchTool);

  const webSelectCandidatesTool = {
    name: "docpin_web_select_candidates",
    label: "Select external provenance candidates",
    description: "Select an ordered beam of one or two opaque ids from the linked candidate manifest already observed in this Pi run. Use this only when a fetched repository or publisher manifest says candidate_selection_required and no authority-ranked next_action exists. Selection is semantic Pi output; DocPin validates only provenance, bounds, uniqueness, and request ownership.",
    parameters: {
      type: "object",
      properties: {
        candidate_ids: {
          type: "array",
          minItems: 1,
          maxItems: MAX_RECOVERY_SELECTIONS,
          items: { type: "string" },
          description: "One or two exact candidate_ids from the current linked_candidates manifest, ordered by semantic fit to the immutable external evidence gap.",
        },
      },
      required: ["candidate_ids"],
      additionalProperties: false,
    },
    async run(params, signal, ctx) {
      const readinessError = await programReady(ctx, signal);
      if (readinessError) return readinessError;
      const programError = programGate("search_external");
      if (programError) return programError;
      if (!selectionRequiredActive() || recoverySelectionUsed) {
        return errorResult("external_candidate_selection_not_ready", "No bounded linked-candidate selection is currently awaiting Pi judgment.");
      }
      const ids = Array.isArray(params?.candidate_ids) ? params.candidate_ids : [];
      if (
        ids.length < 1
        || ids.length > MAX_RECOVERY_SELECTIONS
        || new Set(ids).size !== ids.length
        || ids.some((id) => typeof id !== "string" || !candidates.has(id) || attemptedCandidateIds.has(id))
      ) {
        return errorResult(
          "external_candidate_selection_invalid",
          "Select one or two unique exact ids from the current bounded linked_candidates manifest.",
        );
      }
      selectCandidateResources(ids);
      recoveryBeamConstrained = true;
      recoverySelectionRequired = false;
      recoverySelectionUsed = true;
      return textResult({
        ok: true,
        selected_candidate_count: preferredRecoveryCandidateIds.length,
        ...(candidateResourceSelection ? {candidate_resource_selection: candidateResourceSelection} : {}),
        next_action: nextFetchAction(),
      });
    },
  };
  registerExternalTool(webSelectCandidatesTool);

  const webFetchTool = {
    name: "docpin_web_fetch",
    label: "External source fetch",
    description: "Fetch one observed candidate through DocPin's bounded SSRF-safe reader. Choose the id most likely to satisfy the exact external obligation. A fresh reviewer must bind accepted direct or orientation support to that obligation before citation. After failure, follow a bounded provenance candidate or allow the adaptive scout to plan another query.",
    parameters: {
      type: "object",
      properties: {
        candidate_id: { type: "string", description: "One candidate_id returned by docpin_web_search in this agent run." },
      },
      required: ["candidate_id"],
      additionalProperties: false,
    },
    async run(params, signal, ctx, report) {
      const readinessError = await programReady(ctx, signal);
      if (readinessError) return readinessError;
      const programError = programGate("search_external");
      if (programError) return programError;
      const id = typeof params.candidate_id === "string" ? params.candidate_id : "";
      const discoveryUrl = candidates.get(id);
      if (!discoveryUrl) {
        return errorResult(
          "external_candidate_unknown",
          "Use the exact next candidate from the current bounded shortlist.",
          withNextFetchAction({}),
        );
      }
      if (attemptedCandidateIds.has(id)) {
        return errorResult(
          "external_candidate_already_attempted",
          "Choose a different candidate id from the current observed search result.",
          withNextFetchAction({}),
        );
      }
      if (selectionRequiredActive()) {
        return errorResult(
          "external_candidate_selection_required",
          "Select a bounded ordered provenance beam before fetching another linked candidate.",
          withNextFetchAction({}),
        );
      }
      if (recoveryBeamConstrained && id !== nextCandidateId()) {
        return errorResult(
          "external_candidate_not_selected",
          "Fetch only the next candidate in the bounded Pi-selected provenance beam.",
          withNextFetchAction({}),
        );
      }
      if (!candidateFetchReady()) return errorResult("external_candidate_fetch_limit", "Use the bounded follow-up query after this search attempt is exhausted.");
      if (fetches >= MAX_FETCHES) return errorResult("external_source_limit", "At most six external source pages may be fetched per Evidence turn.");
      const rawUrl = preferActiveEdition ? preferredActiveEditionUrl(discoveryUrl, {
        preferActiveEdition, sourcePublicIdentity: sourcePublicIdentity(),
        currentRequest: hasFullRequestAuthority ? trustedCurrentRequest() : null,
        requestTexts: trustedRequestTexts(),
        focus: scopedExternalEvidenceFocus(externalEvidenceFocus(), pendingTargetObligationIds),
        frontierOrigin: currentFrontierOrigin,
        acceptedSourceUrls: [...new Set([...acceptedSourceUrls,
          ...[...acceptedSources.values()].map(value => value.evidence.display_url)])],
      }) : discoveryUrl;
      const expectedContinuationId = continuationSourceIdForUrl(rawUrl);
      if (expectedContinuationId) sourceContinuationAttempts.add(sourceContinuationKey(expectedContinuationId));
      const relationSeed = candidateMetadata.get(id) || null;
      const liveTarget = { label: relationSeed?.title || new URL(rawUrl).hostname, detail: new URL(rawUrl).hostname, state: "reading" };
      report?.("fetching", [liveTarget]);
      fetches += 1;
      fetchAttempts += 1;
      currentSearchFetchAttempts += 1;
      attemptedCandidateIds.add(id);
      preferredRecoveryCandidateIds = preferredRecoveryCandidateIds.filter((candidateId) => candidateId !== id);
      await checkpoint();
      let snapshotDirectory;
      try {
        snapshotDirectory = await mkdtemp(join(tmpdir(), "docpin-external-snapshot-"));
        const fetchOptions = { ...fetchOptionsForActiveTarget(), snapshotPath: join(snapshotDirectory, "source.json") };
        let result = await fetchHelper(rawUrl, signal, fetchOptions);
        fetchOptions.snapshotDigest = result?._snapshot_sha256;
        if (result) delete result._snapshot_sha256;
        if (result?.ok === true && expectedContinuationId && result.source_id !== expectedContinuationId) {
          onFailure("external_source_continuation_identity_changed");
          return errorResult("external_source_continuation_identity_changed", "The retained retrieval URL no longer resolves to the exact accepted source.", withNextFetchAction({}));
        }
        let fragmentExpansion = null;
        let nativeSnapshotInput = null, nativeSnapshotAttempted = false, windowContract = null, reservedAuthoritySource = null;
        if (
          result?.ok === true
          && (!acceptedSourceIds.has(result.source_id) || (expectedContinuationId === result.source_id
            && result.source_content_sha256 === acceptedSources.get(result.source_id).evidence.source_content_sha256))
          && result.excerpt_truncated === true
          && Array.isArray(result.fragment_manifest)
          && result.fragment_manifest.length > 0
        ) {
          let inspected = null;
          try {
            if (authorityReviewRequired && result.source_format === "pdf"
              && /^[a-f0-9]{64}$/.test(fetchOptions.snapshotDigest || "")) {
              nativeSnapshotAttempted = true;
              try {
                nativeSnapshotInput = await readNativeSnapshotInput(fetchOptions, rawUrl);
                windowContract = buildExternalFragmentWindowContract({source: result, ...nativeSnapshotInput,
                  authorityContext: {target_obligation_ids: [...pendingTargetObligationIds],
                    external_continuation_context: continuationReadingContext(result) || undefined},
                  ...(options.fragmentPriorityContract ? {selectionContract: options.fragmentPriorityContract} : {})});
              } catch {nativeSnapshotInput = null; onFailure("external_reading_context_invalid");}
            }
            const windowContext = windowContract ? {fragment_window_contract: windowContract} : {};
            const history = fragmentHistoryContext({...result, fragment_window_contract: windowContract});
            const selectionContext = {
              source_id: result.source_id,
              source_content_sha256: result.source_content_sha256,
              search_lane: activeSearchLane,
              ...(activeSearchConcept ? { search_concept: activeSearchConcept } : {}),
              target_obligation_ids: [...pendingTargetObligationIds],
              fragment_manifest: result.fragment_manifest,
              ...windowContext,
              ...(history ? {fragment_history: history} : {}),
            };
            inspected = await fragmentScout(ctx, signal, selectionContext);
            const allowedIds = new Set(
              result.fragment_manifest
                .map((item) => item?.fragment_id)
                .filter((item) => typeof item === "string" && EXTERNAL_FRAGMENT_ID_RE.test(item)),
            );
            const fragmentIds = externalFragmentPriorityContract(windowContract)
              ? admittedFragmentIds(inspected, windowContract)
              : Array.isArray(inspected?.fragment_ids) ? inspected.fragment_ids : [];
            if (validateExternalFragmentSelection({fragment_ids: fragmentIds}, [...allowedIds], result.fragment_manifest,
              null, windowContract) === null) {
              throw new Error("external_fragment_scout_selection_invalid");
            }
            if (fragmentIds.length) {
              const selectedOptions = {...fetchOptions, fragmentIds};
              const firstSnapshot = {path: selectedOptions.snapshotPath, sha256: selectedOptions.snapshotDigest};
              const expanded = await fetchHelper(rawUrl, signal, selectedOptions);
              if (
                expanded?.ok !== true
                || expanded.source_id !== result.source_id
                || expanded.source_content_sha256 !== result.source_content_sha256
                || expanded.fragment_selection_applied !== true
                || expanded.selected_fragment_count !== fragmentIds.length
                || typeof expanded.excerpt !== "string"
                || !expanded.excerpt.trim()
                || expanded.excerpt.length > 24_000
                || containsUnsafeJson(expanded)
              ) throw new Error("external_source_fragment_response_invalid");
              if (windowContract) {
                if (!isDeepStrictEqual(expanded.fragment_spans?.map(row => row.fragment_id), fragmentIds))
                  throw new Error("external_source_fragment_response_invalid");
                try {
                  reservedAuthoritySource = prepareExternalNativeAuthoritySource({source: expanded,
                    ...nativeSnapshotInput, windowContract});
                } catch {throw new Error("external_source_fragment_response_invalid");}
              }
              result = expanded;
              await rememberFragmentSelection(result, fragmentIds);
              fragmentExpansion = fragmentScoutTelemetry(inspected, "selected", fragmentIds.length);
              if (externalFragmentPriorityContract(windowContract))
                fragmentExpansion.navigation_selection = inspected.fragment_priority_selection;
              // Inspect the retrieved text once before freezing a preview-only choice.
              // Both reads use the same hash-bound snapshot, never another network fetch.
              let refined = null;
              try {
                const refinementHistory = fragmentHistoryContext({...result, fragment_window_contract: windowContract,
                  fragment_manifest: selectionContext.fragment_manifest});
                refined = await fragmentScout(ctx, signal, {...selectionContext,
                  ...(refinementHistory ? {fragment_history: refinementHistory} : {}),
                  inspected_selection: {
                  fragment_ids: fragmentIds,
                  excerpt: expanded.excerpt,
                  source_content_sha256: expanded.source_content_sha256,
                }});
                const refinedIds = admittedFragmentIds(refined, windowContract);
                if (validateExternalFragmentSelection({fragment_ids: refinedIds}, [...allowedIds],
                  selectionContext.fragment_manifest, null, windowContract) === null) throw new Error("external_fragment_scout_selection_invalid");
                if (refinedIds.length && JSON.stringify(refinedIds) !== JSON.stringify(fragmentIds)) {
                  const refinedOptions = {...fetchOptions, fragmentIds: refinedIds};
                  const refinedSnapshot = {path: refinedOptions.snapshotPath, sha256: refinedOptions.snapshotDigest};
                  const reread = await fetchHelper(rawUrl, signal, refinedOptions);
                  if (reread?.ok !== true || reread.source_id !== result.source_id
                    || reread.source_content_sha256 !== result.source_content_sha256
                    || reread.fragment_selection_applied !== true || reread.selected_fragment_count !== refinedIds.length
                    || typeof reread.excerpt !== "string" || !reread.excerpt.trim()
                    || reread.excerpt.length > 24_000 || containsUnsafeJson(reread))
                    throw new Error("external_source_fragment_response_invalid");
                  const union = [...new Set([...fragmentIds, ...refinedIds])];
                  const keepInitial = !externalFragmentPriorityContract(windowContract) && (!windowContract
                    || validateExternalFragmentSelection({fragment_ids: union},
                      [...allowedIds], selectionContext.fragment_manifest, null, windowContract) !== null);
                  const merged = externalFragmentPriorityContract(windowContract) ? null : mergeExternalFragmentReads(
                    {source: expanded, fragmentIds, snapshot: firstSnapshot},
                    {source: reread, fragmentIds: refinedIds, snapshot: refinedSnapshot});
                  const assembled = keepInitial ? merged : reread;
                  let nextReserved = reservedAuthoritySource;
                  if (windowContract) {
                    try {
                      const prepared = prepareExternalNativeAuthoritySource({source: assembled,
                        ...nativeSnapshotInput, windowContract});
                      nextReserved = prepared;
                    } catch {throw new Error("external_source_fragment_response_invalid");}
                  }
                  await rememberFragmentSelection(reread, refinedIds);
                  result = assembled;
                  reservedAuthoritySource = nextReserved;
                }
                fragmentExpansion.refinement = fragmentScoutTelemetry(refined,
                  refinedIds.length ? "selected" : "no_selection", refinedIds.length);
                if (externalFragmentPriorityContract(windowContract))
                  fragmentExpansion.refinement.navigation_selection = refined.fragment_priority_selection;
              } catch (error) {
                signal?.throwIfAborted();
                const code = error instanceof Error && SAFE_FRAGMENT_FAILURE_CODES.has(error.message)
                  ? error.message : "external_fragment_scout_failed";
                // A failed navigation refinement cannot erase already fetched text
                // or grant it authority. The fresh authority review still follows.
                fragmentExpansion.refinement = {...fragmentScoutTelemetry(refined || error,
                  code === "external_source_fragment_response_invalid" ? "fetch_failed" : "scout_failed", 0),
                  failure_code: code};
              }
            } else {
              fragmentExpansion = fragmentScoutTelemetry(inspected, "no_selection", 0);
              if (externalFragmentPriorityContract(windowContract))
                fragmentExpansion.navigation_selection = inspected.fragment_priority_selection;
            }
          } catch (error) {
            signal?.throwIfAborted();
            const code = error instanceof Error && SAFE_FRAGMENT_FAILURE_CODES.has(error.message)
              ? error.message : "external_fragment_scout_failed";
            fragmentExpansion = {
              ...fragmentScoutTelemetry(inspected || error,
                code === "external_source_fragment_response_invalid" ? "fetch_failed" : "scout_failed", 0),
              failure_code: code,
            };
          }
        }
        if (result && result.ok === true) {
          const linkedCandidates = [];
          const linkedSources = (Array.isArray(result.linked_sources) ? result.linked_sources : [])
            .filter((item) => (
              !activeTargetUsesOrientationSources()
              || ORIENTATION_RECOVERY_RELATIONS.has(item?.relation)
            ));
          const observedUrls = new Set(candidates.values());
          for (const item of linkedSources.slice(0, MAX_LINKED_CANDIDATES)) {
            const linkedUrl = typeof item?.url === "string" ? item.url : "";
            const visibleUrl = displayUrl(linkedUrl);
            if (!linkedUrl || !visibleUrl || observedUrls.has(linkedUrl)
              || (acceptedSourceUrls.has(linkedUrl) && !continuationSourceIdForUrl(linkedUrl))) continue;
            const linkedId = candidateId(linkedUrl, requestNonce);
            candidates.set(linkedId, linkedUrl);
            observedUrls.add(linkedUrl);
            linkedCandidates.push({
              candidate_id: linkedId,
              display_url: visibleUrl,
              relation: compactText(item?.relation, 40) || "publisher_link",
              label: compactText(item?.label, 180),
            });
          }
          let publicResult = { ...result };
          delete publicResult.linked_sources;
          delete publicResult.fragment_manifest;
          delete publicResult.fragment_selection_applied;
          delete publicResult.selected_fragment_count;
          delete publicResult.native_reading_context;
          delete publicResult.fragment_window_contract;
          if (fragmentExpansion) publicResult.fragment_expansion = fragmentExpansion;
          if (linkedCandidates.length) {
            if (!linkedRecoveryAllowanceUsed && !hasUntouchedExternalTarget()) {
              currentSearchFetchBudget = Math.min(
                MAX_FETCHES_PER_SEARCH + 1,
                Math.max(currentSearchFetchBudget, currentSearchFetchAttempts + MAX_RECOVERY_SELECTIONS),
              );
              linkedRecoveryAllowanceUsed = true;
            }
            stashCandidateFrontier();
            candidates.clear();
            candidateMetadata.clear();
            currentFrontierOrigin = "linked";
            preferredRecoveryCandidateIds = [];
            candidateResourceSelection = null;
            recoveryBeamConstrained = authorityReviewRequired;
            recoverySelectionRequired = authorityReviewRequired;
            recoverySelectionUsed = false;
            for (const item of linkedCandidates) {
              candidates.set(item.candidate_id, linkedSources.find((source) => candidateId(source?.url || "", requestNonce) === item.candidate_id)?.url || "");
              candidateMetadata.set(item.candidate_id, {
                ...item,
                ...(item.relation === "canonical_pdf" && relationSeed?.openalex_id
                  ? { openalex_id: relationSeed.openalex_id, title: relationSeed.title }
                  : {}),
              });
            }
            lastCandidateCount = linkedCandidates.length;
            publicResult.linked_candidates = linkedCandidates;
          } else {
            lastCandidateCount = candidates.size;
          }
          await checkpoint();
          const sourceId = typeof publicResult.source_id === "string" ? publicResult.source_id : "";
          const previousSource = acceptedSources.get(sourceId);
          const continuingSource = previousSource && expectedContinuationId === sourceId
            && publicResult.source_content_sha256 === previousSource.evidence.source_content_sha256;
          if (sourceId && acceptedSourceIds.has(sourceId) && !continuingSource) {
            recordAuthorityOutcome(null, "duplicate");
            if (linkedCandidates.length) applyLinkedRecovery(linkedCandidates, null);
            authorityRetryRequired = true;
            armSearchFallback();
            restoreCandidateFrontier();
            return errorResult(
              expectedContinuationId ? "external_source_content_changed" : "external_source_duplicate",
              "The fetched candidate resolved to an outside source already present in this request ledger.",
              withNextFetchAction({
                duplicate_source: true,
                retryable_candidate_count: retryableCandidateCount(),
                ...(linkedCandidates.length ? { linked_candidates: linkedCandidates } : {}),
              }),
            );
          }
          let authorityReview = null;
          let authorityReviewerReceipt = null;
          if (authorityReviewRequired) {
            let nativeReadingContext = null;
            if (reservedAuthoritySource) {
              // Already expanded from original anchors; never expand its neighbors again.
              publicResult = {...publicResult, excerpt: reservedAuthoritySource.source.excerpt,
                fragment_spans: reservedAuthoritySource.source.fragment_spans};
              nativeReadingContext = reservedAuthoritySource.nativeReadingContext;
            } else if (publicResult.fragment_spans?.length && /^[a-f0-9]{64}$/.test(fetchOptions.snapshotDigest || "")
              && (!nativeSnapshotAttempted || nativeSnapshotInput)) {
              try {
                ({source: publicResult, nativeReadingContext} = prepareExternalNativeAuthoritySource({source: publicResult,
                  ...(nativeSnapshotInput || await readNativeSnapshotInput(fetchOptions, rawUrl))}));
              } catch {
                // Optional reading context cannot erase fetched support or acquire authority on failure.
                onFailure("external_reading_context_invalid");
              }
            }
            if (!citationRelationUsed && relationSeed?.openalex_id && publicResult.source_format === "pdf"
              && ["canonical_identity", "claim_relation"].includes(activeSearchLane) && !activeTargetUsesOrientationSources()) {
              lastRelationSeed = { ...relationSeed, direction: "references" };
            }
            await checkpoint();
            report?.("verifying", [{ ...liveTarget, label: publicResult.title || liveTarget.label, state: "checking" }]);
            try {
              const reviewed = await authorityReviewer(ctx, signal, {
                ...publicResult,
                ...(nativeReadingContext ? {native_reading_context: nativeReadingContext} : {}),
                ...(continuingSource && continuationReadingContext(publicResult)
                  ? {external_continuation_context: continuationReadingContext(publicResult)} : {}),
                search_lane: activeSearchLane,
                ...(activeSearchConcept ? { search_concept: activeSearchConcept } : {}),
                target_obligation_ids: [...pendingTargetObligationIds],
                ...(continuingSource ? {retained_support_reservation: previousSource.authorityReview.support_spans.map(text => ({
                  sha256: createHash("sha256").update(text).digest("hex"), utf16_length: text.length,
                }))} : {}),
              });
              authorityReview = reviewed?.audit;
              if (authorityReview?.support_scope === undefined && authorityReview?.supported_obligation_ids === undefined) {
                authorityReview = {...authorityReview, support_bindings: [],
                  ...(authorityReview.source_content_sha256 === undefined && /^[0-9a-f]{64}$/.test(publicResult.source_content_sha256 || "")
                    ? {source_content_sha256: publicResult.source_content_sha256} : {})};
              }
              authorityReviewerReceipt = boundedAuthorityReviewerReceipt(reviewed, authorityReview?.acceptable === true);
            } catch (error) {
              onFailure("external_source_authority_review_failed");
              recordAuthorityOutcome(null, "authority_failed");
              authorityRetryRequired = true;
              armSearchFallback();
              let recoveryScoutResult = null;
              let recoveryScoutFailure = "";
              if (candidateScoutEnabled && linkedCandidates.length) {
                try {
                  const inspected = await inspectCandidateBeam(ctx, signal, linkedCandidates);
                  recoveryScoutResult = inspected.result;
                  selectCandidateResources(inspected.selectedIds);
                  recoveryBeamConstrained = true;
                  recoverySelectionRequired = false;
                  recoverySelectionUsed = true;
                  if (!preferredRecoveryCandidateIds.length) {
                    candidates.clear();
                    candidateMetadata.clear();
                    currentFrontierOrigin = "none";
                  }
                } catch (scoutError) {
                  recoveryScoutFailure = scoutError instanceof Error && scoutError.message === "external_candidate_scout_invalid"
                    ? "external_candidate_scout_invalid"
                    : "external_candidate_scout_unavailable";
                  candidates.clear();
                  candidateMetadata.clear();
                  currentFrontierOrigin = "none";
                }
              }
              restoreCandidateFrontier();
              if ((searches >= MAX_SEARCHES || totalSearches >= MAX_TOTAL_SEARCHES) && !candidateFetchReady() && !selectionRequiredActive()) {
                const completionError = completeSearchProgram();
                if (completionError) return completionError;
              }
              return errorResult(
                "external_source_authority_review_failed",
                "The fetched source could not be independently verified before citation.",
                withNextFetchAction({
                  failure_stage: safeAuthorityFailureStage(error),
                  ...candidateScoutTelemetry(recoveryScoutResult),
                  ...(recoveryScoutFailure ? { recovery_scout_failure_stage: recoveryScoutFailure } : {}),
                  retryable_candidate_count: retryableCandidateCount(),
                  ...(linkedCandidates.length ? { linked_candidates: linkedCandidates } : {}),
                }),
              );
            }
            if (!validAcceptedExternalAuthorityCertificate(authorityReview)) {
              onFailure("external_source_authority_insufficient");
              recordAuthorityOutcome(authorityReview, "authority_rejected");
              authorityRetryRequired = true;
              armSearchFallback();
              const rejectedOrientationIndex = activeTargetUsesOrientationSources()
                && linkedCandidates.filter((item) => item.relation === "publisher_fulltext").length > 1
                && fallbackCandidateFrontiers.length > 0;
              if (rejectedOrientationIndex) {
                candidates.clear();
                candidateMetadata.clear();
                preferredRecoveryCandidateIds = [];
                candidateResourceSelection = null;
                recoveryBeamConstrained = false;
                recoverySelectionRequired = false;
                recoverySelectionUsed = false;
                currentFrontierOrigin = "none";
                lastCandidateCount = 0;
              } else if (linkedCandidates.length) {
                applyLinkedRecovery(linkedCandidates, authorityReview);
              }
              restoreCandidateFrontier();
              if ((searches >= MAX_SEARCHES || totalSearches >= MAX_TOTAL_SEARCHES) && !candidateFetchReady() && !selectionRequiredActive()) {
                const completionError = completeSearchProgram();
                if (completionError) return completionError;
              }
              return errorResult(
                "external_source_authority_insufficient",
                "The fetched source was not certified for the exact external-evidence obligation.",
                withNextFetchAction({
                  authority_review: authorityReview,
                  ...(authorityReviewerReceipt ? { authority_reviewer: authorityReviewerReceipt } : {}),
                  retryable_candidate_count: retryableCandidateCount(),
                  ...(linkedCandidates.length ? { linked_candidates: linkedCandidates } : {}),
                }),
              );
            }
          }
          if (authorityReviewRequired && sourceId && !continuingSource && acceptedSourceIds.size >= MAX_ACCEPTED_SOURCES) {
            return errorResult("external_source_limit", "At most three independently verified outside sources may enter one Evidence answer.");
          }
          let acceptedEvidence = authorityReview ? boundedExternalEvidence(publicResult, authorityReview) : publicResult;
          if (continuingSource) {
            let merged;
            try { merged = mergeExternalSourceSupport(previousSource, {evidence: acceptedEvidence, authorityReview},
              sourceReviewObligationIds(externalEvidenceFocus(), pendingTargetObligationIds, activeSearchLane)); }
            catch (error) {
              const code = error instanceof Error && ["external_source_duplicate", "external_source_continuation_invalid",
                "external_source_continuation_ambiguous", "external_source_support_budget_exhausted"].includes(error.message)
                ? error.message : "external_source_continuation_invalid";
              onFailure(code);
              authorityRetryRequired = true;
              restoreCandidateFrontier();
              await checkpoint();
              return errorResult(code, "The separately checked continuation could not safely extend the retained exact source support.", withNextFetchAction({}));
            }
            acceptedEvidence = merged.evidence;
            authorityReview = merged.authorityReview;
          } else successfulFetches += 1;
          if (relationSeed?.openalex_id) lastRelationSeed = relationSeed;
          recordAuthorityOutcome(authorityReview, "accepted");
          authorityRetryRequired = false;
          if (linkedCandidates.length) {
            applyLinkedRecovery(linkedCandidates, authorityReview);
          }
          if (!continuingSource) requiredCitationSourceId = sourceId || requiredCitationSourceId;
          if (sourceId) {
            const host = candidateOriginHost(publicResult.display_url);
            if (host) acceptedSourceHosts.add(host);
          }
          if (authorityReviewRequired && sourceId) {
            acceptedSourceIds.add(sourceId);
            acceptedSourceUrls.add(rawUrl);
            acceptedAuthorityAudits.set(sourceId, {
              source_id: sourceId,
              search_lane: authorityReview.search_lane,
              authority: authorityReview.authority,
              claim_relation: authorityReview.claim_relation,
              source_role: authorityReview.source_role,
              ...(authorityReview.support_scope ? { support_scope: authorityReview.support_scope } : {}),
              ...(Array.isArray(authorityReview.supported_obligation_ids)
                ? { supported_obligation_ids: [...authorityReview.supported_obligation_ids] }
                : {}),
              support_spans: [...authorityReview.support_spans],
              support_bindings: structuredClone(authorityReview.support_bindings),
              ...(authorityReview.source_content_sha256 ? {source_content_sha256: authorityReview.source_content_sha256} : {}),
              acceptable: true,
            });
            acceptedSources.set(sourceId, {
              evidence: structuredClone(acceptedEvidence),
              authorityReview: structuredClone(authorityReview),
              retrieval_url: continuingSource ? previousSource.retrieval_url : rawUrl,
            });
          }
          await checkpoint();
          const completionError = completeSearchProgram();
          if (completionError) return completionError;
          onFetched(acceptedEvidence);
          return textResult(withNextFetchAction({
            ...publicResult,
            ...(authorityReview ? { authority_review: authorityReview } : {}),
            ...(authorityReviewerReceipt ? { authority_reviewer: authorityReviewerReceipt } : {}),
          }));
        } else {
          onFailure(typeof result?.error === "string" ? result.error : "external_source_fetch_failed");
          if (!signal?.aborted && searchObservations.at(-1)?.status === "candidates") {
            recordAuthorityOutcome(null, "no_citable_candidate");
            await checkpoint();
          }
          armSearchFallback();
          restoreCandidateFrontier();
        }
        if (terminalWithoutFetch()) {
          const completionError = completeSearchProgram();
          if (completionError) return completionError;
        }
        return textResult(withNextFetchAction({
          ...result,
          retryable_candidate_count: retryableCandidateCount(),
        }));
      } catch (error) {
        signal?.throwIfAborted();
        const code = externalErrorCode(error, "external_source_fetch_failed");
        onFailure(code);
        if (searchObservations.at(-1)?.status === "candidates") {
          recordAuthorityOutcome(null, "no_citable_candidate");
          await checkpoint();
        }
        const stage = ["network", "extract", "parse"].includes(error?.stage) ? error.stage : "unknown";
        const durationMs = Number.isFinite(error?.durationMs) ? Math.max(0, Math.trunc(error.durationMs)) : 0;
        restoreCandidateFrontier();
        if (terminalWithoutFetch()) {
          const completionError = completeSearchProgram();
          if (completionError) return completionError;
        }
        return errorResult(code, "The selected external source could not be fetched.", withNextFetchAction({
          fetch: {
            status: "failed",
            stage,
            duration_ms: durationMs,
            retryable_candidate_count: retryableCandidateCount(),
          },
        }));
      } finally {
        if (snapshotDirectory) await rm(snapshotDirectory, { recursive: true, force: true });
      }
    },
  };
  registerExternalTool(webFetchTool);

  const externalResearchTool = {
    name: "docpin_external_research",
    label: "Verified external research",
    description: "Run one bounded obligation-driven external-source transaction. DocPin executes adaptive query planning, semantic candidate selection, SSRF-safe fetches, linked-provenance recovery, and fresh authority review as one host-owned state machine. The result contains only an actually fetched source certified for an exact obligation or a bounded terminal failure; opaque candidate ids remain internal.",
    parameters: {
      type: "object",
      properties: {},
      required: [],
      additionalProperties: false,
    },
    async run(_params, signal, ctx, report) {
      const readinessError = await programReady(ctx, signal);
      if (readinessError) return readinessError;
      const programError = programGate("search_external");
      if (programError) return programError;
      if (!candidateScoutEnabled || !authorityReviewRequired) {
        return errorResult(
          "external_research_transaction_unavailable",
          "Verified external research requires the bounded candidate and authority reviewers.",
        );
      }

      const telemetry = {
        status: "running",
        search_attempts: totalSearches,
        fetch_attempts: fetchAttempts,
        rejected_fetches: 0,
        metadata_used: false,
        search_duration_ms: 0,
        fetch_duration_ms: 0,
      };
      const searchReceipts = [];
      const authorityReviewerReceipts = [];
      const fetchReceipts = [];
      const fragmentScoutReceipts = [];
      const boundedFragmentScoutReceipt = value => {
        if (!value || !["selected", "no_selection", "scout_failed", "fetch_failed"].includes(value.status)
          || !Number.isInteger(value.selected_count) || value.selected_count < 0
          || value.selected_count > MAX_EXTERNAL_FRAGMENT_SELECTIONS
          || !Number.isInteger(value.scout_generation) || value.scout_generation < 0
          || value.scout_generation > 1_000_000) return null;
        return {
          ...fragmentScoutTelemetry({generation: value.scout_generation, events: value.scout_events,
            usage: value.scout_usage, duration_ms: value.scout_duration_ms}, value.status, value.selected_count),
          ...(SAFE_FRAGMENT_FAILURE_CODES.has(value.failure_code) ? {failure_code: value.failure_code} : {}),
        };
      };
      const transactionReceipt = (status, extra = {}) => ({
        external_research: {
          ...telemetry,
          status,
          searches: searchReceipts,
          fetches: fetchReceipts,
          authority_reviews: authorityReviewerReceipts,
          fragment_scouts: fragmentScoutReceipts,
          ...extra,
        },
      });
      const acceptedTransaction = (sourceId, extra = {}) => {
        const retained = acceptedSources.get(sourceId);
        const authorityReview = acceptedAuthorityAudits.get(sourceId);
        if (!retained || !authorityReview || !acceptedSourceIds.has(sourceId)) return null;
        try {
          recoveryAcceptedSource(retained);
          recoveryAuthority(authorityReview);
          if (Object.keys(authorityReview).some(key => !isDeepStrictEqual(authorityReview[key], retained.authorityReview[key]))) return null;
        } catch { return null; }
        return textResult({
          ok: true,
          ...structuredClone(retained.evidence),
          additional_external_support_required: firstUncoveredExplicitTarget() !== null,
          authority_review: structuredClone(authorityReview),
          ...transactionReceipt("accepted", extra),
        });
      };
      const uncoveredTarget = firstUncoveredExplicitTarget();
      if (successfulFetches > 0 && !authorityRetryRequired) {
        if (!uncoveredTarget) {
          // An accepted transaction waits for closure, not an implicit zero-id retry.
          return acceptedTransaction(requiredCitationSourceId, {retained: true}) || errorResult(
            "external_source_support_certificate_invalid",
            "The retained source no longer has an exact accepted authority certificate.",
            transactionReceipt("insufficient"),
          );
        }
        if (!requestRecovery(uncoveredTarget.obligationIds, "automatic")) {
          return errorResult(
            "external_research_exhausted",
            "The remaining external obligation has no bounded recovery capacity.",
            transactionReceipt("insufficient"),
          );
        }
      }
      // Automatic scheduling may yield; a closure's exact recovery scope may not.
      const retryTransaction = () => recoveryTargetMode === "targeted"
        ? requestRecovery([...recoveryTargetObligationIds]) : requestRecovery([], "automatic");
      let nextAction = nextFetchAction();
      // A rejection checkpoint may precede the in-loop scheduling step.
      if (authorityRetryRequired && !nextAction && !selectionRequiredActive() && retryTransaction()) {
        nextAction = prepareBoundedRecovery();
      }
      if (successfulFetches > 0 && authorityRetryRequired && !authorityRetryAvailable()) {
        return errorResult(
          "external_research_exhausted",
          "The authorized external recovery has no remaining bounded capacity.",
          transactionReceipt("insufficient"),
        );
      }
      for (let step = 0; step < MAX_SEARCHES + MAX_FETCHES + MAX_RECOVERY_SELECTIONS; step += 1) {
        if (selectionRequiredActive()) {
          const selectionStartedAt = Date.now();
          try {
            const visible = [...candidates.keys()]
              .filter(id => !attemptedCandidateIds.has(id))
              .map(id => candidateMetadata.get(id));
            const inspected = await inspectCandidateBeam(ctx, signal, visible);
            if (inspected.selectedIds.length) {
              await webSelectCandidatesTool.run({ candidate_ids: inspected.selectedIds }, signal, ctx);
            }
          } catch {
            onFailure("external_candidate_scout_unavailable");
          } finally {
            telemetry.search_duration_ms += Math.max(0, Date.now() - selectionStartedAt);
          }
          if (selectionRequiredActive()) {
            candidates.clear();
            candidateMetadata.clear();
            preferredRecoveryCandidateIds = [];
            candidateResourceSelection = null;
            recoverySelectionRequired = false;
            recoverySelectionUsed = true;
            currentFrontierOrigin = "none";
            restoreCandidateFrontier();
            await checkpoint();
          }
          nextAction = nextFetchAction();
        }
        if (!nextAction) {
          const searchStartedAt = Date.now();
          const searchResult = await webSearchTool.run({}, signal, ctx, report);
          telemetry.search_duration_ms += Math.max(0, Date.now() - searchStartedAt);
          const searchPayload = searchResult?.details;
          telemetry.search_attempts = totalSearches;
          telemetry.metadata_used = telemetry.metadata_used || searchPayload?.search?.metadata_used === true;
          const searchReceipt = boundedSearchReceipt(searchPayload?.search);
          if (searchReceipt && searchReceipts.length < MAX_SEARCHES) searchReceipts.push(searchReceipt);
          nextAction = searchPayload?.next_action || null;
          if (!nextAction) {
            if (["external_search_anchor_missing", "external_search_scout_invalid",
              "external_metadata_request_span_invalid"].includes(searchPayload?.error)) {
              return errorResult(
                searchPayload.error,
                searchPayload.message || "No safe public search topic is available for this request.",
                transactionReceipt("insufficient"),
              );
            }
            const retryAvailable = retryTransaction();
            if (retryAvailable) {
              nextAction = prepareBoundedRecovery();
              if (nextAction || selectionRequiredActive() || totalSearches < MAX_TOTAL_SEARCHES) continue;
            }
            const terminalError = typeof searchPayload?.error === "string"
              ? searchPayload.error
              : "external_research_no_candidate";
            return errorResult(
              terminalError,
              "No fetched source could be certified for the exact obligation within the bounded transaction.",
              transactionReceipt("insufficient"),
            );
          }
        }

        const fetchStartedAt = Date.now();
        const fetchResult = await webFetchTool.run({ candidate_id: nextAction.candidate_id }, signal, ctx, report);
        const fetchDurationMs = Math.max(0, Date.now() - fetchStartedAt);
        telemetry.fetch_duration_ms += fetchDurationMs;
        const fetchPayload = fetchResult?.details;
        if (fetchPayload?.ok !== true) report?.("unavailable");
        telemetry.fetch_attempts = fetchAttempts;
        if (fetchReceipts.length < MAX_FETCHES) {
          fetchReceipts.push(boundedFetchReceipt(
            fetchPayload,
            fetchReceipts.length + 1,
            totalSearches,
            activeSearchLane,
            fetchDurationMs,
          ));
        }
        const authorityReviewerReceipt = fetchPayload?.authority_reviewer;
        if (
          authorityReviewerReceipt
          && typeof authorityReviewerReceipt === "object"
          && authorityReviewerReceipts.length < MAX_FETCHES
        ) authorityReviewerReceipts.push(authorityReviewerReceipt);
        const expansion = fetchPayload?.fragment_expansion;
        const initialFragment = boundedFragmentScoutReceipt(expansion);
        const refinedFragment = boundedFragmentScoutReceipt(expansion?.refinement);
        if ((initialFragment || refinedFragment) && fragmentScoutReceipts.length < MAX_FETCHES) {
          fragmentScoutReceipts.push({...initialFragment,
            ...(refinedFragment ? {refinement: refinedFragment} : {})});
        }
        nextAction = fetchPayload?.next_action || null;

        if (fetchPayload?.ok === true && /^web-[0-9a-f]{12}$/i.test(fetchPayload.source_id || "")) {
          return acceptedTransaction(fetchPayload.source_id) || errorResult(
            "external_source_support_certificate_invalid",
            "The fetched source has no retained exact accepted authority certificate.",
            transactionReceipt("insufficient"),
          );
        }

        telemetry.rejected_fetches += 1;
        if (nextAction) continue;
        if (retryTransaction()) {
          nextAction = prepareBoundedRecovery();
          if (nextAction || selectionRequiredActive() || totalSearches < MAX_TOTAL_SEARCHES) continue;
        }
        const terminalError = typeof fetchPayload?.error === "string"
          ? fetchPayload.error
          : "external_research_exhausted";
        return errorResult(
          terminalError,
          "No fetched source passed the obligation-bound authority transaction.",
          transactionReceipt("insufficient"),
        );
      }

      return errorResult(
        "external_research_exhausted",
        "The bounded external research transaction exhausted its search and fetch budget.",
        transactionReceipt("insufficient"),
      );
    },
  };
  registerExternalTool(externalResearchTool);
  return {
    reset,
    snapshot,
    exportRecoveryState,
    restoreRecoveryState,
    requestRecovery,
    settleRecovery,
    research(signal, ctx, report) {
      return externalResearchTool.run({}, signal, ctx, report);
    },
    acceptedSourceIds: acceptedSourceIdsSnapshot,
    acceptedAuthorityAudits: acceptedAuthorityAuditSnapshot,
    unsearchedObligationIds,
  };
}
