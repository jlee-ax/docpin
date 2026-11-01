import {createHash} from "node:crypto";
import {isDeepStrictEqual} from "node:util";
import {containsUnsafeJson} from "./docpin-client.js";
import {MAX_EXTERNAL_FRAGMENT_CONTEXT_RANGES} from "./external-fragment-context.js";
import {boundedExternalAuthoritySource, externalSupportPassages,
  validAcceptedExternalAuthorityCertificate, externalAuthoritySourceInput,
  externalContinuationReadingText} from "./pi-agent-orchestrator.js";

// Existing external fetch/fragment limits; these private constants are not exported by their owners.
const MAX_READ_CHARS = 24_000, MAX_FRAGMENT_CHARS = 4_000, MAX_READS = 6, MAX_SOURCES = 3;
const MAX_NATIVE_FRAGMENTS = 512;
const ANCHOR_FIRST = "ordered_anchor_first_v2";
export const MAX_EXTERNAL_READING_SNAPSHOT_BYTES = 16 * 1024 * 1024;
const PURPOSE = "untrusted_reading_context_only";
const BINDING_KEYS = ["request_id", "claim_sha256", "source_id", "generation", "input_receipt", "code_sha256", "model", "package"];
const SPAN_KEYS = ["fragment_id", "start", "end", "offset_unit", "page_start", "page_end"];
const digest = value => createHash("sha256").update(value).digest("hex");
const hash = value => digest(JSON.stringify(value));
const isHash = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
const record = value => value && typeof value === "object" && !Array.isArray(value);
const keys = (value, names) => record(value) && Object.keys(value).length === names.length
  && names.every(name => Object.hasOwn(value, name));
const requireValid = value => {if (!value) throw new Error("external_reading_context_invalid");};
const freeze = value => {
  if (value && typeof value === "object") {
    Object.values(value).forEach(freeze);
    Object.freeze(value);
  }
  return value;
};
const indexes = (value, count) => Array.isArray(value) && value.length <= count
  && value.every((item, index) => Number.isInteger(item) && item >= 0 && item < count
    && (index === 0 || item > value[index - 1]));

function expectedContext({ledger, authority, binding} = {}) {
  requireValid(keys(binding, BINDING_KEYS) && !containsUnsafeJson(binding));
  for (const key of ["request_id", "source_id", "generation"])
    requireValid(typeof binding[key] === "string" && /^[A-Za-z0-9._-]{1,160}$/.test(binding[key]));
  for (const key of ["claim_sha256", "input_receipt", "code_sha256"]) requireValid(isHash(binding[key]));
  for (const key of ["model", "package"])
    requireValid(typeof binding[key] === "string" && binding[key].trim() === binding[key]
      && binding[key].length > 0 && binding[key].length <= 256);
  requireValid(record(ledger) && Array.isArray(authority) && authority.length <= MAX_SOURCES
    && new Set(authority.map(item => item?.source_id)).size === authority.length);
  const accepted = new Map();
  for (const item of [...authority].sort((a, b) => String(a?.source_id).localeCompare(String(b?.source_id)))) {
    requireValid(validAcceptedExternalAuthorityCertificate(item, ledger[item?.source_id] || {})
      && isHash(item.source_content_sha256));
    accepted.set(item.source_id, {certificate: item, evidence: ledger[item.source_id]});
  }
  return {binding: Object.fromEntries(BINDING_KEYS.map(key => [key, binding[key]])), accepted};
}

function originalRead(source) {
  requireValid(source?.ok === true && source.untrusted_external_content === true
    && typeof source.excerpt === "string" && source.excerpt.length > 0 && source.excerpt.length <= MAX_READ_CHARS
    && !containsUnsafeJson(source.excerpt));
  const raw = Array.from(source.excerpt), spans = source.fragment_spans ?? [];
  requireValid(raw.length <= MAX_READ_CHARS && Array.isArray(spans)
    && spans.length <= MAX_EXTERNAL_FRAGMENT_CONTEXT_RANGES
    && new Set(spans.map(span => span?.fragment_id)).size === spans.length);
  let offset = 0;
  const fragments = spans.map(span => {
    requireValid(keys(span, SPAN_KEYS) && /^fragment-[a-f0-9]{12}$/.test(span.fragment_id)
      && span.offset_unit === "codepoint" && span.start === offset
      && Number.isInteger(span.end) && span.end > span.start && span.end <= raw.length
      && Number.isInteger(span.page_start) && span.page_start > 0 && Number.isInteger(span.page_end)
      && span.page_end >= span.page_start && span.page_end <= 1_000_000);
    const text = raw.slice(span.start, span.end).join(""), header = `[Page ${span.page_start}]\n`;
    requireValid(text.startsWith(header) && text.slice(header.length).trim()
      && Array.from(text.slice(header.length)).length <= MAX_FRAGMENT_CHARS);
    if (span.end < raw.length) requireValid(raw.slice(span.end, span.end + 2).join("") === "\n\n");
    offset = span.end + 2;
    return {...span, text, text_sha256: digest(text)};
  });
  if (spans.length) requireValid(offset - 2 === raw.length);
  const bounded = boundedExternalAuthoritySource(source);
  // No native fragments means an exact whole-excerpt read, not an invented page or section.
  if (!spans.length) fragments.push({fragment_id: null, start: 0, end: raw.length,
    offset_unit: "codepoint", page_start: null, page_end: null,
    text: source.excerpt, text_sha256: digest(source.excerpt)});
  return {fragments, bounded, passages: externalSupportPassages(bounded.excerpt, bounded.fragment_spans),
    fetched_excerpt_sha256: digest(source.excerpt), authority_excerpt_sha256: digest(bounded.excerpt),
    excerpt_codepoints: raw.length, excerpt_utf16_length: source.excerpt.length};
}

const nativeText = fragment => fragment.text.slice(`[Page ${fragment.page_start}]\n`.length);
const textSize = fragments => fragments.reduce((size, fragment) => size + fragment.text.length + 2, 0);
const nativeMaterial = context => {const {context_sha256, ...material} = context; return material;};
const sealNative = material => ({...material, context_sha256: hash(material)});
const verifiedWindowContracts = new WeakMap();
const WINDOW_SOURCE_KEYS = ["source_format", "display_url", "title", "source_type", "page_count", "excerpt_truncated"];

function validateNativeContext(context, source, anchors, excerptHash) {
  requireValid(keys(context, ["version", "purpose", "source_id", "source_content_sha256", "fetched_excerpt_sha256",
    "snapshot_sha256", "canonical_fragments_sha256", "fragment_count", "anchors", "fragments", "context_sha256"])
    && context.version === 1 && context.purpose === PURPOSE && context.source_id === source.source_id
    && context.source_content_sha256 === source.source_content_sha256 && isHash(context.source_content_sha256)
    && context.fetched_excerpt_sha256 === excerptHash && isHash(context.snapshot_sha256)
    && isHash(context.canonical_fragments_sha256) && context.context_sha256 === hash(nativeMaterial(context))
    && Number.isInteger(context.fragment_count) && context.fragment_count > 0 && context.fragment_count <= MAX_NATIVE_FRAGMENTS
    && Array.isArray(context.anchors) && context.anchors.length > 0
    && context.anchors.length <= MAX_EXTERNAL_FRAGMENT_CONTEXT_RANGES
    && isDeepStrictEqual(context.anchors.map(row => row?.fragment_id), anchors.map(row => row.fragment_id))
    && new Set(context.anchors.map(row => row?.native_index)).size === context.anchors.length
    && Array.isArray(context.fragments) && context.fragments.length <= 2 * context.anchors.length
    && new Set(context.fragments.map(row => row?.fragment_id)).size === context.fragments.length
    && new Set(context.fragments.map(row => row?.native_index)).size === context.fragments.length
    && !containsUnsafeJson(context));
  const validIndex = index => Number.isInteger(index) && index >= 0 && index < context.fragment_count;
  context.anchors.forEach((anchor, index) => requireValid(keys(anchor, ["fragment_id", "native_index", "text_sha256"])
    && /^fragment-[a-f0-9]{12}$/.test(anchor.fragment_id) && validIndex(anchor.native_index)
    && anchor.text_sha256 === digest(nativeText(anchors[index]))));
  for (const fragment of context.fragments) {
    requireValid(keys(fragment, [...SPAN_KEYS, "native_index", "offset_scope", "text", "text_sha256"])
      && /^fragment-[a-f0-9]{12}$/.test(fragment.fragment_id) && validIndex(fragment.native_index)
      && fragment.offset_scope === "native_fragment" && fragment.offset_unit === "codepoint" && fragment.start === 0
      && typeof fragment.text === "string" && fragment.text.trim() && fragment.text_sha256 === digest(fragment.text)
      && Number.isInteger(fragment.end) && fragment.end > 0 && fragment.end <= MAX_FRAGMENT_CHARS
      && fragment.end === Array.from(fragment.text).length
      && Number.isInteger(fragment.page_start) && fragment.page_start > 0 && Number.isInteger(fragment.page_end)
      && fragment.page_end >= fragment.page_start && fragment.page_end <= 1_000_000
      && context.anchors.some(anchor => Math.abs(anchor.native_index - fragment.native_index) === 1));
    for (const [index, anchor] of context.anchors.entries()) {
      if (anchor.fragment_id === fragment.fragment_id || anchor.native_index === fragment.native_index)
        requireValid(anchor.fragment_id === fragment.fragment_id && anchor.native_index === fragment.native_index
          && anchor.text_sha256 === fragment.text_sha256 && anchors[index].page_start === fragment.page_start
          && anchors[index].page_end === fragment.page_end);
    }
  }
  requireValid(textSize(context.fragments) <= MAX_READ_CHARS);
  return context;
}

function nativeSnapshot({source, snapshotBytes, snapshotSha256, requestSha256}) {
  requireValid((typeof snapshotBytes === "string" || Buffer.isBuffer(snapshotBytes))
    && Buffer.byteLength(snapshotBytes) <= MAX_EXTERNAL_READING_SNAPSHOT_BYTES
    && isHash(snapshotSha256) && digest(snapshotBytes) === snapshotSha256 && isHash(requestSha256));
  const snapshot = JSON.parse(snapshotBytes.toString());
  requireValid(keys(snapshot, ["request_sha256", "result", "fragments"]) && snapshot.request_sha256 === requestSha256
    && snapshot.result?.ok === true && snapshot.result.source_id === source.source_id
    && snapshot.result.source_content_sha256 === source.source_content_sha256
    && snapshot.result.source_format === source.source_format
    && Array.isArray(snapshot.fragments) && snapshot.fragments.length > 0 && snapshot.fragments.length <= MAX_NATIVE_FRAGMENTS);
  const canonical = snapshot.fragments, byId = new Map();
  canonical.forEach((fragment, index) => {
    requireValid(keys(fragment, ["fragment_id", "page_start", "page_end", "text"])
      && /^fragment-[a-f0-9]{12}$/.test(fragment.fragment_id) && !byId.has(fragment.fragment_id)
      && Number.isInteger(fragment.page_start) && fragment.page_start > 0 && Number.isInteger(fragment.page_end)
      && fragment.page_end >= fragment.page_start && fragment.page_end <= 1_000_000
      && typeof fragment.text === "string" && fragment.text.trim() && Array.from(fragment.text).length <= MAX_FRAGMENT_CHARS);
    byId.set(fragment.fragment_id, index);
  });
  return {canonical, byId, result: snapshot.result};
}

// Ephemeral host-owned metadata; it is never restored from a model or recovery-state JSON.
export function buildExternalFragmentWindowContract(input) {
  if (input.source?.source_format !== "pdf") return null;
  try {
    const {source, snapshotSha256, requestSha256} = input, {canonical, byId, result} = nativeSnapshot(input);
    requireValid(source.ok === true && source.untrusted_external_content === true
      && /^web-[a-f0-9]{12}$/.test(source.source_id) && isHash(source.source_content_sha256)
      && Array.isArray(source.fragment_manifest)
      && source.fragment_manifest.length > 0 && source.fragment_manifest.length <= 128
      && new Set(source.fragment_manifest.map(row => row?.fragment_id)).size === source.fragment_manifest.length
      && WINDOW_SOURCE_KEYS.every(key => isDeepStrictEqual(source[key], result[key])));
    const included = new Set();
    const anchor_indices = source.fragment_manifest.map(row => {
      const native_index = byId.get(row?.fragment_id), original = canonical[native_index];
      requireValid(original && row.page_start === original.page_start && row.page_end === original.page_end
        && row.char_count === Array.from(original.text).length);
      const window = [native_index, native_index + 1, native_index - 1]
        .filter(index => index >= 0 && index < canonical.length);
      window.forEach(index => included.add(index));
      return native_index;
    });
    const fragment_costs = [...included].sort((a, b) => a - b).map(native_index => {
      const row = canonical[native_index], header = `[Page ${row.page_start}]\n`.length;
      return [native_index, header + Array.from(row.text).length, header + row.text.length];
    });
    const material = {version: input.selectionContract === ANCHOR_FIRST ? 2 : 1,
      purpose: "native_one_hop_window_reservation", source_id: source.source_id,
      source_content_sha256: source.source_content_sha256, snapshot_sha256: snapshotSha256,
      request_sha256: requestSha256, canonical_fragments_sha256: hash(canonical), fragment_count: canonical.length,
      anchor_indices, fragment_costs};
    requireValid(input.selectionContract === undefined
      || ["ordered_anchor_prefix_v1", ANCHOR_FIRST].includes(input.selectionContract));
    if (input.selectionContract !== undefined) material.selection_contract = input.selectionContract;
    const contract = freeze({...material, contract_sha256: hash(material)});
    let authorityInput = null;
    if (input.authorityContext !== undefined) {
      const context = input.authorityContext;
      requireValid(keys(context, ["target_obligation_ids", "external_continuation_context"])
        && Array.isArray(context.target_obligation_ids) && context.target_obligation_ids.length <= 24
        && new Set(context.target_obligation_ids).size === context.target_obligation_ids.length
        && context.target_obligation_ids.every(id => typeof id === "string" && /^unit-\d+-obligation-\d+$/.test(id)));
      authorityInput = {source: {...result}, canonical,
        continuationText: externalContinuationReadingText(context.external_continuation_context,
          source, context.target_obligation_ids)};
    }
    verifiedWindowContracts.set(contract, {metadata: Object.fromEntries(WINDOW_SOURCE_KEYS.map(key => [key, result[key]])),
      anchorIds: source.fragment_manifest.map(row => row.fragment_id), nativeIds: canonical.map(row => row.fragment_id),
      authorityInput, ...(input.selectionContract === ANCHOR_FIRST ? {
        bundleInput: {source: {...result}, canonical, continuationText: authorityInput?.continuationText || ""},
      } : {})});
    return contract;
  } catch {throw new Error("external_reading_context_invalid");}
}

function nativeBundleSource({source, canonical}, indices) {
  let offset = 0;
  const texts = [], fragment_spans = indices.map(index => {
    const row = canonical[index], text = `[Page ${row.page_start}]\n${row.text}`, start = offset;
    texts.push(text);
    offset += Array.from(text).length + 2;
    return {fragment_id: row.fragment_id, start, end: offset - 2, offset_unit: "codepoint",
      page_start: row.page_start, page_end: row.page_end};
  });
  return {...source, excerpt: texts.join("\n\n"), fragment_spans};
}

function nativeBundleCost(input, indices) {
  const source = nativeBundleSource(input, indices);
  const cost = {fragment_ids: source.fragment_spans.map(row => row.fragment_id), ranges: indices.length,
    codepoints: Array.from(source.excerpt).length, utf16_length: source.excerpt.length};
  if (!indices.length) return {...cost, authority_input_fits: true};
  if (cost.ranges > MAX_EXTERNAL_FRAGMENT_CONTEXT_RANGES
    || cost.codepoints > MAX_READ_CHARS || cost.utf16_length > MAX_READ_CHARS)
    return {...cost, authority_input_fits: false};
  const serialized = externalAuthoritySourceInput(source);
  return {...cost, authority_input_utf16_length: serialized.sourceText.length + input.continuationText.length,
    authority_input_fits: input.continuationText.length <= serialized.remainingContextUtf16};
}

function anchorFirstWindowCost(input, anchors) {
  const indices = [...anchors], seen = new Set(indices);
  let cost = nativeBundleCost(input, indices);
  if (cost.authority_input_fits === false) return cost;
  // Optional context cannot evict a selected anchor or create another hop.
  for (const direction of [1, -1]) for (const anchor of anchors) {
    const next = anchor + direction;
    if (next < 0 || next >= input.canonical.length || seen.has(next)) continue;
    seen.add(next);
    const candidate = nativeBundleCost(input, [...indices, next]);
    if (candidate.authority_input_fits === false) continue;
    indices.push(next); cost = candidate;
  }
  return cost;
}

export function externalFragmentWindowCost(contract, fragmentIds, source = null) {
  if (!verifiedWindowContracts.has(contract) || !Array.isArray(fragmentIds) || fragmentIds.length > 6
    || new Set(fragmentIds).size !== fragmentIds.length || source !== null && (!record(source) || source.source_id !== contract.source_id
      || source.source_content_sha256 !== contract.source_content_sha256)) return null;
  const {anchorIds, nativeIds, authorityInput} = verifiedWindowContracts.get(contract);
  if (source && Object.hasOwn(source, "fragment_manifest") && (!Array.isArray(source.fragment_manifest)
    || !isDeepStrictEqual(source.fragment_manifest.map(row => row?.fragment_id), anchorIds))) return null;
  const selected = fragmentIds.map(id => anchorIds.indexOf(id));
  if (selected.some(index => index < 0)) return null;
  if (contract.selection_contract === ANCHOR_FIRST)
    return anchorFirstWindowCost(verifiedWindowContracts.get(contract).bundleInput,
      selected.map(index => contract.anchor_indices[index]));
  const indices = [...new Set(selected.flatMap(index => {
    const anchor = contract.anchor_indices[index];
    return [anchor, anchor + 1, anchor - 1].filter(i => i >= 0 && i < contract.fragment_count);
  }))];
  let codepoints = Math.max(0, indices.length - 1) * 2, utf16_length = codepoints;
  for (const index of indices) {
    const [, cp, utf16] = contract.fragment_costs.find(row => row[0] === index);
    codepoints += cp;
    utf16_length += utf16;
  }
  const cost = {fragment_ids: indices.map(index => nativeIds[index]), ranges: indices.length, codepoints, utf16_length};
  if (!authorityInput || !fragmentIds.length) return cost;
  if (indices.length > MAX_EXTERNAL_FRAGMENT_CONTEXT_RANGES || codepoints > MAX_READ_CHARS || utf16_length > MAX_READ_CHARS)
    return {...cost, authority_input_fits: false};
  // Match the actual producer's anchor, successor, predecessor order before serializing passages.
  const ordered = selected.map(index => contract.anchor_indices[index]);
  for (const direction of [1, -1]) for (const index of selected) {
    const next = contract.anchor_indices[index] + direction;
    if (next >= 0 && next < contract.fragment_count && !ordered.includes(next)) ordered.push(next);
  }
  let offset = 0;
  const texts = [], fragment_spans = ordered.map(index => {
    const row = authorityInput.canonical[index], text = `[Page ${row.page_start}]\n${row.text}`, start = offset;
    texts.push(text);
    offset += Array.from(text).length + 2;
    return {fragment_id: row.fragment_id, start, end: offset - 2, offset_unit: "codepoint",
      page_start: row.page_start, page_end: row.page_end};
  });
  const serialized = externalAuthoritySourceInput({...authorityInput.source, excerpt: texts.join("\n\n"), fragment_spans});
  return {...cost, authority_input_utf16_length: serialized.sourceText.length + authorityInput.continuationText.length,
    authority_input_fits: authorityInput.continuationText.length <= serialized.remainingContextUtf16};
}

export function externalFragmentPriorityContract(contract) {
  return verifiedWindowContracts.has(contract)
    && ["ordered_anchor_prefix_v1", ANCHOR_FIRST].includes(contract.selection_contract);
}

// V1 reserves complete windows; V2 reserves complete anchors before optional context.
// Both validate the whole proposal and never skip an unfitting mandatory anchor.
export function reserveExternalFragmentPriorities(contract, proposal, source = null) {
  if (!externalFragmentPriorityContract(contract) || !record(proposal)
    || !keys(proposal, ["fragment_priorities"])
    || !Array.isArray(proposal.fragment_priorities)
    || !Array.from(proposal.fragment_priorities).every(id => typeof id === "string")
    || !externalFragmentWindowCost(contract, proposal.fragment_priorities, source)) return null;
  const priorities = proposal.fragment_priorities;
  let count = 0;
  for (let end = 1; end <= priorities.length; end++) {
    const cost = externalFragmentWindowCost(contract, priorities.slice(0, end), source);
    if (cost.ranges > MAX_EXTERNAL_FRAGMENT_CONTEXT_RANGES
      || cost.codepoints > MAX_READ_CHARS || cost.utf16_length > MAX_READ_CHARS
      || cost.authority_input_fits === false) break;
    count = end;
  }
  const admitted = priorities.slice(0, count);
  return freeze({contract_sha256: contract.contract_sha256, fragment_priorities: [...priorities],
    fragment_ids: admitted, deferred_fragment_ids: priorities.slice(count),
    ...(contract.selection_contract === ANCHOR_FIRST ? {
      context_fragment_ids: externalFragmentWindowCost(contract, admitted, source).fragment_ids
        .filter(id => !admitted.includes(id)),
    } : {})});
}

function prepareAnchorFirstAuthoritySource(input, reserved) {
  const {source, windowContract} = input, {canonical, byId} = nativeSnapshot(input);
  const read = originalRead(source);
  for (const fragment of read.fragments) {
    const original = canonical[byId.get(fragment.fragment_id)];
    requireValid(original && original.page_start === fragment.page_start && original.page_end === fragment.page_end
      && nativeText(fragment) === original.text);
  }
  requireValid(windowContract.canonical_fragments_sha256 === hash(canonical));
  const indices = reserved.fragment_ids.map(id => byId.get(id));
  requireValid(indices.every(Number.isInteger));
  if (source.page_count !== undefined) requireValid(Number.isInteger(source.page_count) && source.page_count > 0
    && source.page_count <= 1_000_000 && indices.every(index => canonical[index].page_end <= source.page_count));
  const {native_reading_context, fragment_selection_applied, selected_fragment_count, ...original} = source;
  const expanded = nativeBundleSource({source: original, canonical}, indices), expandedRead = originalRead(expanded);
  const bundleInput = verifiedWindowContracts.get(windowContract).bundleInput;
  requireValid(expanded.excerpt.length === reserved.utf16_length
    && expandedRead.excerpt_codepoints === reserved.codepoints
    && externalAuthoritySourceInput(expanded).sourceText.length + bundleInput.continuationText.length
      === reserved.authority_input_utf16_length);
  const anchors = read.fragments.map(row => byId.get(row.fragment_id)), included = new Set(indices), contextIndices = [];
  // Preserve adjacent selected anchors too, but never expose a neighbor omitted from this bundle.
  for (const direction of [1, -1]) for (const anchor of anchors) {
    const next = anchor + direction;
    if (included.has(next) && !contextIndices.includes(next)) contextIndices.push(next);
  }
  const fragments = contextIndices.map(native_index => {
    const row = canonical[native_index];
    return {...row, native_index, start: 0, end: Array.from(row.text).length, offset_unit: "codepoint",
      offset_scope: "native_fragment", text_sha256: digest(row.text)};
  });
  if (!fragments.length) return {source: expanded, nativeReadingContext: null};
  const context = sealNative({version: 1, purpose: PURPOSE, source_id: source.source_id,
    source_content_sha256: source.source_content_sha256, fetched_excerpt_sha256: expandedRead.fetched_excerpt_sha256,
    snapshot_sha256: input.snapshotSha256, canonical_fragments_sha256: hash(canonical), fragment_count: canonical.length,
    anchors: indices.map(native_index => ({fragment_id: canonical[native_index].fragment_id, native_index,
      text_sha256: digest(canonical[native_index].text)})), fragments});
  return {source: expanded, nativeReadingContext: freeze(validateNativeContext(context, expanded,
    expandedRead.fragments, expandedRead.fetched_excerpt_sha256))};
}

// The existing fetch snapshot, not page numbers or model suggestions, supplies native order.
// Only this producer sees the complete snapshot; no new fetch or authority review is performed.
export function buildExternalNativeReadingContext(input) {
  const {source, snapshotSha256} = input;
  if (!source?.fragment_spans?.length) return null;
  try {
    const {canonical, byId} = nativeSnapshot(input);
    const read = originalRead(source);
    const anchors = read.fragments.map(fragment => {
      const native_index = byId.get(fragment.fragment_id), original = canonical[native_index];
      requireValid(original && fragment.page_start === original.page_start && fragment.page_end === original.page_end
        && nativeText(fragment) === original.text);
      return {fragment_id: fragment.fragment_id, native_index, text_sha256: digest(original.text)};
    });
    const fragments = [], seen = new Set();
    // Fair one-hop continuation first, then predecessor context, in the existing anchor order.
    for (const direction of [1, -1]) for (const anchor of anchors) {
      const native_index = anchor.native_index + direction, original = canonical[native_index];
      if (!original || seen.has(native_index)) continue;
      seen.add(native_index);
      const fragment = {...original, native_index, start: 0, end: Array.from(original.text).length,
        offset_unit: "codepoint", offset_scope: "native_fragment", text_sha256: digest(original.text)};
      if (textSize([...fragments, fragment]) <= MAX_READ_CHARS) fragments.push(fragment);
    }
    const context = sealNative({version: 1, purpose: PURPOSE, source_id: source.source_id,
      source_content_sha256: source.source_content_sha256, fetched_excerpt_sha256: read.fetched_excerpt_sha256,
      snapshot_sha256: snapshotSha256, canonical_fragments_sha256: hash(canonical), fragment_count: canonical.length,
      anchors, fragments});
    return freeze(validateNativeContext(context, source, read.fragments, read.fetched_excerpt_sha256));
  } catch {throw new Error("external_reading_context_invalid");}
}

// Only the original verified snapshot supplies one-hop candidates for this same fresh review.
export function prepareExternalNativeAuthoritySource(input) {
  const {source, windowContract = null} = input;
  const reserved = windowContract === null ? null : externalFragmentWindowCost(windowContract,
    source.fragment_spans?.map(row => row.fragment_id), source);
  if (windowContract !== null) requireValid(reserved && reserved.ranges <= MAX_EXTERNAL_FRAGMENT_CONTEXT_RANGES
    && reserved.codepoints <= MAX_READ_CHARS && reserved.utf16_length <= MAX_READ_CHARS
    && reserved.authority_input_fits !== false
    && windowContract.snapshot_sha256 === input.snapshotSha256
    && windowContract.request_sha256 === input.requestSha256
    && WINDOW_SOURCE_KEYS.every(key => isDeepStrictEqual(source[key], verifiedWindowContracts.get(windowContract).metadata[key])));
  if (windowContract?.selection_contract === ANCHOR_FIRST)
    return prepareAnchorFirstAuthoritySource(input, reserved);
  const nativeReadingContext = buildExternalNativeReadingContext(input);
  if (source?.source_format !== "pdf" || !nativeReadingContext) return {source, nativeReadingContext};
  const read = originalRead(source);
  if (source.page_count !== undefined) requireValid(Number.isInteger(source.page_count)
    && source.page_count > 0 && source.page_count <= 1_000_000
    && [...read.fragments, ...nativeReadingContext.fragments].every(fragment => fragment.page_end <= source.page_count));
  let excerpt = source.excerpt, codepoints = read.excerpt_codepoints;
  const fragment_spans = source.fragment_spans.map(span => ({...span}));
  const ids = new Set(fragment_spans.map(span => span.fragment_id));
  const texts = new Set(read.fragments.map(nativeText));
  for (const fragment of nativeReadingContext.fragments) {
    if (ids.has(fragment.fragment_id) || windowContract === null && texts.has(fragment.text)) continue;
    const text = `[Page ${fragment.page_start}]\n${fragment.text}`, size = Array.from(text).length;
    // Partial expansion would discard still-unread one-hop context below.
    if (fragment_spans.length >= MAX_EXTERNAL_FRAGMENT_CONTEXT_RANGES
      || excerpt.length + 2 + text.length > MAX_READ_CHARS || codepoints + 2 + size > MAX_READ_CHARS) {
      requireValid(windowContract === null);
      return {source, nativeReadingContext};
    }
    const start = codepoints + 2;
    excerpt += "\n\n" + text;
    codepoints = start + size;
    fragment_spans.push({fragment_id: fragment.fragment_id, start, end: codepoints,
      offset_unit: "codepoint", page_start: fragment.page_start, page_end: fragment.page_end});
    ids.add(fragment.fragment_id);
    texts.add(fragment.text);
  }
  if (windowContract !== null) requireValid(reserved.fragment_ids.length === ids.size
    && reserved.fragment_ids.every(id => ids.has(id)) && excerpt.length === reserved.utf16_length
    && codepoints === reserved.codepoints);
  if (fragment_spans.length === source.fragment_spans.length)
    return {source, nativeReadingContext: windowContract === null ? nativeReadingContext : null};
  const {native_reading_context, fragment_selection_applied, selected_fragment_count, ...original} = source;
  const expanded = {...original, excerpt, fragment_spans};
  const expandedRead = originalRead(expanded);
  const nativeById = new Map([...nativeReadingContext.anchors, ...nativeReadingContext.fragments]
    .map(fragment => [fragment.fragment_id, fragment]));
  // Rebind only the original window; expanding again from the new anchors would add a second hop.
  const retained = sealNative({...nativeMaterial(nativeReadingContext),
    fetched_excerpt_sha256: expandedRead.fetched_excerpt_sha256,
    anchors: expandedRead.fragments.map(fragment => ({fragment_id: fragment.fragment_id,
      native_index: nativeById.get(fragment.fragment_id).native_index, text_sha256: digest(nativeText(fragment))}))});
  return {source: expanded, nativeReadingContext: freeze(validateNativeContext(retained, expanded,
    expandedRead.fragments, expandedRead.fetched_excerpt_sha256))};
}

function adjacentRead(source, read, fragments) {
  if (!source.native_reading_context) return null;
  const context = validateNativeContext(source.native_reading_context, source, read.fragments, read.fetched_excerpt_sha256);
  const ids = new Set(fragments.map(fragment => fragment.fragment_id));
  const anchors = context.anchors.filter(anchor => ids.has(anchor.fragment_id));
  const adjacent = [];
  for (const fragment of context.fragments) {
    if (!ids.has(fragment.fragment_id) && anchors.some(anchor => Math.abs(anchor.native_index - fragment.native_index) === 1)
      && textSize([...fragments, ...adjacent, fragment]) <= MAX_READ_CHARS) adjacent.push(fragment);
  }
  if (!adjacent.length) return null;
  return sealNative({...nativeMaterial(context), anchors, fragments: adjacent});
}

function selectedRead(entry, certificate) {
  const {source, audit} = entry;
  requireValid(source.source_id === certificate.source_id && audit.source_id === certificate.source_id
    && source.source_content_sha256 === certificate.source_content_sha256
    && audit.source_content_sha256 === certificate.source_content_sha256
    && validAcceptedExternalAuthorityCertificate(audit));
  const read = originalRead(source);
  for (const row of audit.support_bindings) {
    const passage = read.passages[row.provenance.passage_index];
    requireValid(passage && passage.text === audit.support_spans[row.span_index]
      && isDeepStrictEqual(passage.provenance, row.provenance));
  }
  const matched = certificate.support_bindings.filter(row => audit.support_bindings.some(old =>
    audit.support_spans[old.span_index] === certificate.support_spans[row.span_index]
    && isDeepStrictEqual(old.provenance, row.provenance)
    && old.obligation_ids.every(id => row.obligation_ids.includes(id))));
  const fragments = read.fragments.flatMap((fragment, index) => {
    const whole = fragment.fragment_id === null;
    const accepted = matched.filter(row => whole ? row.provenance.fragment_ids.length === 0
      : row.provenance.fragment_ids.includes(fragment.fragment_id))
      .map(row => row.span_index).sort((a, b) => a - b);
    if (!accepted.length) return [];
    const span = whole ? {start: 0, end: read.bounded.excerpt.length, offset_unit: "utf16"}
      : read.bounded.fragment_spans[index];
    return [{...fragment, authority_range: {start: span.start, end: span.end, offset_unit: span.offset_unit},
      accepted_span_indexes: accepted}];
  });
  if (!fragments.length) return null;
  const nativeContext = adjacentRead(source, read, fragments);
  return {fetched_excerpt_sha256: read.fetched_excerpt_sha256,
    authority_excerpt_sha256: read.authority_excerpt_sha256,
    excerpt_codepoints: read.excerpt_codepoints, excerpt_utf16_length: read.excerpt_utf16_length, fragments,
    ...(nativeContext ? {native_context: nativeContext} : {})};
}

function build({records = [], ledger, authority, binding} = {}) {
  const expected = expectedContext({ledger, authority, binding});
  requireValid(Array.isArray(records) && records.length <= MAX_READS);
  const sources = [];
  for (const [source_id, {certificate, evidence}] of expected.accepted) {
    const reads = [], seen = new Set();
    for (const entry of records) {
      requireValid(record(entry) && record(entry.source) && record(entry.audit));
      if (entry.source.source_id !== source_id || entry.audit.acceptable !== true) continue;
      const read = selectedRead(entry, certificate);
      if (read && !seen.has(hash(read))) {reads.push(read); seen.add(hash(read));}
    }
    const covered = new Set(reads.flatMap(read => read.fragments.flatMap(fragment => fragment.accepted_span_indexes)));
    sources.push({source_id, source_content_sha256: certificate.source_content_sha256,
      authority_sha256: hash(certificate), record_sha256: hash(evidence), reads,
      unavailable_span_indexes: certificate.support_spans.map((_, index) => index).filter(index => !covered.has(index))});
  }
  if (!sources.some(source => source.reads.length)) return null;
  const packet = {version: 1, purpose: PURPOSE, binding: expected.binding, sources};
  return {...packet, context_sha256: hash(packet)};
}

// Host-owned original reads only. This packet adds no accepted facts, witnesses or tool permissions.
export function buildExternalReadingContext(input) {
  try {return validateExternalReadingContext(build(input), input);}
  catch {throw new Error("external_reading_context_invalid");}
}

function validateRead(read, certificate) {
  requireValid(keys(read, ["fetched_excerpt_sha256", "authority_excerpt_sha256", "excerpt_codepoints", "excerpt_utf16_length", "fragments",
    ...(Object.hasOwn(read, "native_context") ? ["native_context"] : [])])
    && isHash(read.fetched_excerpt_sha256) && isHash(read.authority_excerpt_sha256)
    && Number.isInteger(read.excerpt_codepoints) && read.excerpt_codepoints > 0 && read.excerpt_codepoints <= MAX_READ_CHARS
    && Number.isInteger(read.excerpt_utf16_length) && read.excerpt_utf16_length >= read.excerpt_codepoints
    && read.excerpt_utf16_length <= MAX_READ_CHARS && Array.isArray(read.fragments) && read.fragments.length > 0
    && read.fragments.length <= MAX_EXTERNAL_FRAGMENT_CONTEXT_RANGES
    && new Set(read.fragments.map(fragment => fragment?.fragment_id)).size === read.fragments.length);
  let rawEnd = -2, authorityEnd = -1;
  const normalized = new Map();
  for (const fragment of read.fragments) {
    const whole = fragment?.fragment_id === null;
    requireValid(keys(fragment, [...SPAN_KEYS, "text", "text_sha256", "authority_range", "accepted_span_indexes"])
      && (whole || typeof fragment.fragment_id === "string" && /^fragment-[a-f0-9]{12}$/.test(fragment.fragment_id))
      && fragment.offset_unit === "codepoint" && Number.isInteger(fragment.start) && fragment.start >= rawEnd + 2
      && Number.isInteger(fragment.end) && fragment.end > fragment.start && fragment.end <= read.excerpt_codepoints
      && typeof fragment.text === "string" && fragment.text.length <= read.excerpt_utf16_length
      && Array.from(fragment.text).length === fragment.end - fragment.start
      && fragment.text.trim()
      && fragment.text_sha256 === digest(fragment.text)
      && indexes(fragment.accepted_span_indexes, certificate.support_spans.length)
      && fragment.accepted_span_indexes.length > 0
      && keys(fragment.authority_range, ["start", "end", "offset_unit"])
      && fragment.authority_range.offset_unit === "utf16" && Number.isInteger(fragment.authority_range.start)
      && fragment.authority_range.start >= authorityEnd + 1 && Number.isInteger(fragment.authority_range.end)
      && fragment.authority_range.end > fragment.authority_range.start && fragment.authority_range.end <= MAX_READ_CHARS);
    const text = boundedExternalAuthoritySource({excerpt: fragment.text}).excerpt;
    requireValid(text.length === fragment.authority_range.end - fragment.authority_range.start);
    if (whole) {
      requireValid(read.fragments.length === 1 && fragment.start === 0 && fragment.end === read.excerpt_codepoints
        && fragment.text.length === read.excerpt_utf16_length && fragment.page_start === null && fragment.page_end === null
        && fragment.authority_range.start === 0 && fragment.text_sha256 === read.fetched_excerpt_sha256
        && digest(text) === read.authority_excerpt_sha256);
    } else {
      requireValid(Number.isInteger(fragment.page_start) && fragment.page_start > 0 && Number.isInteger(fragment.page_end)
        && fragment.page_end >= fragment.page_start && fragment.page_end <= 1_000_000
        && fragment.text.startsWith(`[Page ${fragment.page_start}]\n`)
        && fragment.text.slice(`[Page ${fragment.page_start}]\n`.length).trim()
        && Array.from(fragment.text.slice(`[Page ${fragment.page_start}]\n`.length)).length <= MAX_FRAGMENT_CHARS);
    }
    normalized.set(fragment.fragment_id, text);
    for (const index of fragment.accepted_span_indexes) {
      const provenance = certificate.support_bindings.find(row => row.span_index === index)?.provenance;
      requireValid(provenance?.excerpt_sha256 === read.authority_excerpt_sha256
        && (whole ? provenance.fragment_ids.length === 0 : provenance.fragment_ids.includes(fragment.fragment_id))
        && provenance.start < fragment.authority_range.end && provenance.end > fragment.authority_range.start
        && (whole || provenance.page_start <= fragment.page_start && provenance.page_end >= fragment.page_end));
    }
    rawEnd = fragment.end; authorityEnd = fragment.authority_range.end;
  }
  // Reassemble only an already accepted passage's exact recorded ranges, never a new page/section relation.
  const covered = new Set(read.fragments.flatMap(fragment => fragment.accepted_span_indexes));
  for (const index of covered) {
    const provenance = certificate.support_bindings.find(row => row.span_index === index).provenance;
    const fragments = read.fragments.filter(fragment => fragment.accepted_span_indexes.includes(index));
    requireValid(isDeepStrictEqual(fragments.filter(fragment => fragment.fragment_id !== null)
      .map(fragment => fragment.fragment_id), provenance.fragment_ids)
      && fragments.every((fragment, i) => i === 0 || fragment.authority_range.start === fragments[i - 1].authority_range.end + 1));
    const start = fragments[0].authority_range.start, end = fragments.at(-1).authority_range.end;
    const text = fragments.map(fragment => normalized.get(fragment.fragment_id)).join(" ");
    requireValid(provenance.start >= start && provenance.end <= end
      && text.slice(provenance.start - start, provenance.end - start) === certificate.support_spans[index]);
  }
  if (Object.hasOwn(read, "native_context")) {
    const native = validateNativeContext(read.native_context, certificate, read.fragments, read.fetched_excerpt_sha256);
    requireValid(native.fragments.length > 0 && native.fragments.every(fragment => !normalized.has(fragment.fragment_id))
      && textSize([...read.fragments, ...native.fragments]) <= MAX_READ_CHARS);
  }
  return covered;
}

// Validate against the caller's full request binding, never the packet's own binding as authority.
// The host must retain the built digest in its frozen input; a digest is integrity, not authentication.
export function validateExternalReadingContext(packet, input) {
  if (packet === null) return null;
  try {
    const {binding, accepted} = expectedContext(input);
    requireValid(keys(packet, ["version", "purpose", "binding", "sources", "context_sha256"])
      && packet.version === 1 && packet.purpose === PURPOSE && isDeepStrictEqual(packet.binding, binding)
      && Array.isArray(packet.sources) && packet.sources.length === accepted.size
      && isDeepStrictEqual(packet.sources.map(source => source?.source_id), [...accepted.keys()])
      && !containsUnsafeJson(packet));
    let readCount = 0;
    for (const source of packet.sources) {
      const {certificate, evidence} = accepted.get(source.source_id);
      requireValid(keys(source, ["source_id", "source_content_sha256", "authority_sha256", "record_sha256", "reads", "unavailable_span_indexes"])
        && source.source_content_sha256 === certificate.source_content_sha256
        && source.authority_sha256 === hash(certificate) && source.record_sha256 === hash(evidence)
        && Array.isArray(source.reads) && source.reads.length <= MAX_READS
        && new Set(source.reads.map(read => hash(read))).size === source.reads.length);
      const covered = new Set(source.reads.flatMap(read => [...validateRead(read, certificate)]));
      requireValid(indexes(source.unavailable_span_indexes, certificate.support_spans.length)
        && isDeepStrictEqual(source.unavailable_span_indexes,
          certificate.support_spans.map((_, index) => index).filter(index => !covered.has(index))));
      readCount += source.reads.length;
    }
    requireValid(readCount > 0 && readCount <= MAX_READS);
    const {context_sha256, ...material} = packet;
    requireValid(isHash(context_sha256) && context_sha256 === hash(material));
    // Optional originals give the building host an exact replay check, including unaccepted prefix bytes.
    if (Object.hasOwn(input, "records")) requireValid(isDeepStrictEqual(packet, build(input)));
    return freeze(structuredClone(packet));
  } catch {throw new Error("external_reading_context_invalid");}
}
