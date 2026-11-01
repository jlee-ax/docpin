import {createHash} from "node:crypto";
import {containsUnsafeJson, unsafeString} from "./docpin-client.js";
import {validAcceptedExternalAuthorityCertificate} from "./pi-agent-orchestrator.js";

export const SOURCE_COVERAGE_LIMITS = Object.freeze({bytes: 24 * 1024, items: 64, routes: 60,
  pointers: 2, quote: 240, description: 160, routeObligations: 8, spans: 128, spanBytes: 12 * 1024});
const statuses = ["needed", "not_required", "unreviewed"];
const sourceId = /^(?:txt|eq|fig|tbl|cap|ref|unk)-\d{4,8}-[0-9a-f]{8}$/i;
const sectionId = /^sec-\d{4,8}-[0-9a-f]{8}$/i;
const identityId = /^[A-Za-z0-9._-]{1,128}$/;
const object = value => value && typeof value === "object" && !Array.isArray(value);
const keys = (value, names) => object(value) && Object.keys(value).length === names.length
  && Object.keys(value).every(key => names.includes(key));
const stable = value => Array.isArray(value) ? value.map(stable) : object(value)
  ? Object.fromEntries(Object.keys(value).sort().map(key => [key, stable(value[key])])) : value;
const digest = value => createHash("sha256").update(JSON.stringify(stable(value))).digest("hex");
const bytes = value => Buffer.byteLength(JSON.stringify(value), "utf8");
const clean = value => !containsUnsafeJson(value) && !unsafeString(JSON.stringify(value));
const short = (value, limit) => typeof value === "string" && value.trim().length > 0
  && value.length <= limit && clean(value);
const routeId = id => `route-${digest(id).slice(0, 20)}`;
const itemId = item => `item-${digest([item.obligation_id, item.pointers,
  ...(Object.hasOwn(item, "requested_relation") ? [item.requested_relation] : [])]).slice(0, 20)}`;
const unreadRoute = row => row.unfetched > 0 || row.observed === 0;
const externalPointerKeys = ["external_source_id", "source_content_sha256", "authority_sha256",
  "support_span_index", "support_scope", "start", "end", "quote"];

function context(args) {
  const {question, scopePlan, ledger, visuals = [], authority = [], sourceIdentity, structuralFrontier = null} = args || {};
  if (typeof question !== "string" || question.length > 20000 || !Array.isArray(scopePlan)
    || !object(ledger) || !Array.isArray(visuals) || !object(sourceIdentity)
    || ![sourceIdentity.source_id, sourceIdentity.generation].every(value => identityId.test(value || ""))) return null;
  const obligations = scopePlan.flatMap(unit => unit.obligations || []).map(row => row.id);
  if (!scopePlan.length || scopePlan.length > 12 || !obligations.length
    || scopePlan.some((unit, unitIndex) => !Array.isArray(unit.obligations) || !unit.obligations.length
      || unit.obligations.length > 8 || unit.obligations.some((row, index) => row?.id !== `unit-${unitIndex}-obligation-${index}`))) return null;
  if (Object.entries(ledger).some(([id, row]) => sourceId.test(id) && [
    ["source_id", sourceIdentity.source_id], ["generation", sourceIdentity.generation],
    ["artifact_generation", sourceIdentity.generation],
  ].some(([key, value]) => row?.[key] !== undefined && row[key] !== value))) return null;
  if (visuals.some(row => row?.source_id !== sourceIdentity.source_id)) return null;
  if (!Array.isArray(authority) || authority.length > 3
    || new Set(authority.map(row => row?.source_id)).size !== authority.length
    || authority.some(row => !Object.hasOwn(ledger, row?.source_id)
      || !validAcceptedExternalAuthorityCertificate(row, ledger[row.source_id]))) return null;
  const external = new Map(authority.filter(row => Array.isArray(row.support_bindings)
    && /^[a-f0-9]{64}$/.test(row.source_content_sha256 || ""))
    .map(row => [row.source_id, row]));
  const outline = structuralFrontier?.outline || [];
  const count = value => Number.isInteger(value) && value >= 0 && value <= 360;
  const pages = value => Array.isArray(value) && value.length <= 4 && new Set(value).size === value.length
    && value.every(page => Number.isInteger(page) && page > 0 && page <= 1000000);
  if (structuralFrontier !== null && (!keys(structuralFrontier, ["source_id", "generation", "non_citable", "outline_total",
    "truncated", "outline", "unfetched_items", "unfetched_items_truncated", "unmapped_observed"])
    || structuralFrontier.source_id !== sourceIdentity.source_id
    || structuralFrontier.generation !== sourceIdentity.generation || structuralFrontier.non_citable !== true
    || typeof structuralFrontier.truncated !== "boolean" || typeof structuralFrontier.unfetched_items_truncated !== "boolean"
    || !count(structuralFrontier.unmapped_observed)
    || !Array.isArray(outline) || outline.length > SOURCE_COVERAGE_LIMITS.routes
    || outline.some(row => !keys(row, ["id", "title", "pages", "observed", "fetched", "unfetched"])
      || !sectionId.test(row.id || "") || typeof row.title !== "string" || row.title.length > 80
      || /[\x00-\x1f\x7f]/.test(row.title) || !pages(row.pages) || !count(row.observed)
      || !count(row.fetched) || !count(row.unfetched) || row.fetched + row.unfetched !== row.observed)
    || new Set(outline.map(row => row.id)).size !== outline.length
    || !(structuralFrontier.outline_total === null || Number.isInteger(structuralFrontier.outline_total)
      && structuralFrontier.outline_total >= outline.length && structuralFrontier.outline_total <= 1000000)
    || !Array.isArray(structuralFrontier.unfetched_items) || structuralFrontier.unfetched_items.length > 24
    || structuralFrontier.unfetched_items.some(row => !keys(row, ["id", "kind", "section_id", "pages"])
      || !sourceId.test(row.id || "") || !["document", "page", "section", "text", "equation", "table", "figure", "caption", "reference", "unknown"].includes(row.kind)
      || typeof row.section_id !== "string" || row.section_id && !sectionId.test(row.section_id) || !pages(row.pages))
    || new Set(structuralFrontier.unfetched_items.map(row => row.id)).size !== structuralFrontier.unfetched_items.length
    || outline.reduce((sum, row) => sum + row.observed, structuralFrontier.unmapped_observed) > 360
    || bytes(structuralFrontier) > 32 * 1024 || !clean(structuralFrontier))) return null;
  if (structuralFrontier) {
    const unmatched = structuralFrontier.unfetched_items.filter(row => !outline.some(section => section.id === row.section_id));
    if (unmatched.length > structuralFrontier.unmapped_observed || outline.some(section =>
      structuralFrontier.unfetched_items.filter(row => row.section_id === section.id).length > section.unfetched)) return null;
  }
  return {ledger, visuals, external, obligations, outline, structuralFrontier,
    context_sha256: digest({question, scopePlan, ledger, visuals,
      sourceIdentity: {source_id: sourceIdentity.source_id, generation: sourceIdentity.generation}, structuralFrontier})};
}

function pointer(value, obligation, ctx, allowSentinel = false) {
  if (keys(value, externalPointerKeys)) {
    const certificate = ctx.external.get(value.external_source_id);
    const text = certificate?.support_spans?.[value.support_span_index];
    if (!certificate || !Number.isInteger(value.support_span_index) || value.support_span_index < 0
      || value.source_content_sha256 !== certificate.source_content_sha256
      || value.authority_sha256 !== digest(certificate) || value.support_scope !== certificate.support_scope
      || !certificate.support_bindings.some(row => row.span_index === value.support_span_index
        && row.obligation_ids.includes(obligation))
      || typeof text !== "string" || !Number.isInteger(value.start) || !Number.isInteger(value.end)
      || value.start < 0 || value.end <= value.start || value.end > text.length
      || value.end - value.start > SOURCE_COVERAGE_LIMITS.quote
      || !short(value.quote, SOURCE_COVERAGE_LIMITS.quote)
      || text.slice(value.start, value.end) !== value.quote) return null;
    return structuredClone(value);
  }
  if (keys(value, ["section_id"])) {
    return ctx.outline.some(row => row.id === value.section_id && unreadRoute(row))
      ? structuredClone(value) : null;
  }
  if (!keys(value, ["evidence_id", "observation_index", "start", "end", "quote"])
    || !sourceId.test(value.evidence_id || "") || !Object.hasOwn(ctx.ledger, value.evidence_id)
    || !Number.isInteger(value.observation_index) || value.observation_index < -1
    || !Number.isInteger(value.start) || !Number.isInteger(value.end)
    || value.start < 0 || (!(allowSentinel && value.start === 0 && value.end === 0)
      && (value.end <= value.start || value.end - value.start > SOURCE_COVERAGE_LIMITS.quote))
    || !short(value.quote, SOURCE_COVERAGE_LIMITS.quote)) return null;
  let text;
  if (value.observation_index === -1) {
    const row = ctx.ledger[value.evidence_id];
    if (row.text_available === false) return null;
    text = row.text;
  } else {
    const cert = ctx.visuals.find(row => row.evidence_id === value.evidence_id);
    const observation = cert?.observations?.[value.observation_index];
    if (!cert?.supported_obligation_ids?.includes(obligation)
      || !observation?.obligation_ids?.includes(obligation)) return null;
    text = observation.text;
  }
  if (typeof text !== "string") return null;
  if (allowSentinel && value.start === 0 && value.end === 0) {
    const start = text.indexOf(value.quote);
    return start >= 0 && text.indexOf(value.quote, start + 1) === -1
      ? {...value, start, end: start + value.quote.length} : null;
  }
  return value.end <= text.length && text.slice(value.start, value.end) === value.quote ? structuredClone(value) : null;
}

function proposalItem(value, ctx, allowSentinel = false, version = 1) {
  if (!keys(value, ["obligation_id", "description", "pointers", ...(version === 2 ? ["requested_relation"] : [])])
    || !ctx.obligations.includes(value.obligation_id) || !short(value.description, SOURCE_COVERAGE_LIMITS.description)
    || version === 2 && !short(value.requested_relation, SOURCE_COVERAGE_LIMITS.description)
    || !Array.isArray(value.pointers) || !value.pointers.length || value.pointers.length > SOURCE_COVERAGE_LIMITS.pointers) return null;
  const pointers = value.pointers.map(row => pointer(row, value.obligation_id, ctx, allowSentinel));
  if (pointers.some(row => !row) || new Set(pointers.map(digest)).size !== pointers.length) return null;
  return {...value, pointers};
}

function seal(table) {
  const {binding_sha256: ignored, ...body} = table;
  return {...body, binding_sha256: digest(body)};
}

function emptyTable(ctx, version = 1) {
  return {version, context_sha256: ctx.context_sha256, items: [],
    routes: ctx.outline.map(row => ({id: routeId(row.id), section_id: row.id,
      disposition: "unreviewed", obligation_ids: []})),
    complete: false, omitted: {items: 0, routes: ctx.structuralFrontier?.truncated === true
      ? Math.max(1, (ctx.structuralFrontier.outline_total || ctx.outline.length + 1) - ctx.outline.length) : 0}};
}

function finish(table) {
  table.complete = table.omitted.items === 0 && table.omitted.routes === 0
    && table.items.every(row => row.disposition !== "unreviewed")
    && table.routes.every(row => row.disposition !== "unreviewed");
  return seal(table);
}

function fitsTable(table) {
  // Reserve the finite omission counter and false/true size difference before appending.
  return bytes(seal({...table, complete: false, omitted: {...table.omitted, items: 1000000}}))
    <= SOURCE_COVERAGE_LIMITS.bytes;
}

export function boundSourceCoverage(value, args) {
  try {
    const ctx = context(args);
    if (!ctx || !keys(value, ["version", "context_sha256", "binding_sha256", "items", "routes", "complete", "omitted"])
      || ![1, 2].includes(value.version) || value.context_sha256 !== ctx.context_sha256 || value.binding_sha256 !== seal(value).binding_sha256
      || bytes(value) > SOURCE_COVERAGE_LIMITS.bytes || !clean(value)
      || !Array.isArray(value.items) || value.items.length > SOURCE_COVERAGE_LIMITS.items
      || !Array.isArray(value.routes) || value.routes.length !== ctx.outline.length
      || !keys(value.omitted, ["items", "routes"])
      || Object.values(value.omitted).some(n => !Number.isSafeInteger(n) || n < 0 || n > 1000000)) return null;
    if (value.items.some(row => !keys(row, ["id", "obligation_id", "description", "pointers", "disposition",
      ...(value.version === 2 ? ["requested_relation"] : [])])
      || !statuses.includes(row.disposition)
      || !proposalItem({obligation_id: row.obligation_id, description: row.description, pointers: row.pointers,
        ...(value.version === 2 ? {requested_relation: row.requested_relation} : {})}, ctx, false, value.version)
      || row.id !== itemId(row)) || new Set(value.items.map(row => row.id)).size !== value.items.length) return null;
    if (value.routes.some((row, index) => !keys(row, ["id", "section_id", "disposition", "obligation_ids"])
      || row.section_id !== ctx.outline[index].id || row.id !== routeId(row.section_id)
      || !statuses.includes(row.disposition) || !Array.isArray(row.obligation_ids)
      || row.obligation_ids.length > SOURCE_COVERAGE_LIMITS.routeObligations
      || new Set(row.obligation_ids).size !== row.obligation_ids.length
      || row.obligation_ids.some(id => !ctx.obligations.includes(id))
      || (row.disposition === "needed" ? !row.obligation_ids.length : row.obligation_ids.length > 0))) return null;
    if (value.complete !== finish(structuredClone(value)).complete
      || value.omitted.routes !== emptyTable(ctx).omitted.routes) return null;
    return structuredClone(value);
  } catch { return null; }
}
export const validateSourceCoverage = boundSourceCoverage;

const sidecarSchema = properties => ({type: "object", properties,
  required: Object.keys(properties), additionalProperties: false});
const enumIds = ids => ids.length ? {type: "string", enum: ids} : {type: "string"};

function sourceSpans(ctx) {
  const texts = [];
  for (const [evidence_id, row] of Object.entries(ctx.ledger)) {
    if (!sourceId.test(evidence_id)) continue;
    if (row.text_available !== false && typeof row.text === "string")
      texts.push({evidence_id, observation_index: -1, text: row.text, start: 0});
    const cert = ctx.visuals.find(item => item.evidence_id === evidence_id);
    for (const [observation_index, observation] of (cert?.observations || []).entries()) {
      if (typeof observation?.text === "string" && observation.obligation_ids?.some(id =>
        ctx.obligations.includes(id) && cert.supported_obligation_ids?.includes(id)))
        texts.push({evidence_id, observation_index, text: observation.text, start: 0});
    }
  }
  for (const certificate of ctx.external.values()) {
    for (const [support_span_index, text] of certificate.support_spans.entries()) {
      if (!certificate.support_bindings.some(row => row.span_index === support_span_index
        && row.obligation_ids.some(id => ctx.obligations.includes(id)))) continue;
      texts.push({external_source_id: certificate.source_id,
        source_content_sha256: certificate.source_content_sha256, authority_sha256: digest(certificate),
        support_span_index, support_scope: certificate.support_scope, text, start: 0});
    }
  }
  const groups = new Map();
  for (const row of texts) {
    const source = row.external_source_id || "document";
    if (!groups.has(source)) groups.set(source, []);
    groups.get(source).push(row);
  }
  const ordered = [];
  for (let index = 0; index < Math.max(0, ...[...groups.values()].map(rows => rows.length)); index++)
    for (const rows of groups.values()) if (rows[index]) ordered.push(rows[index]);
  const spans = []; let inspected = 0;
  // Interleave exact slices across sources; selection has no question-dependent ranking.
  while (texts.some(row => row.start < row.text.length) && inspected < SOURCE_COVERAGE_LIMITS.spans) {
    for (const row of ordered) {
      if (row.start >= row.text.length) continue;
      inspected++;
      const start = row.start;
      let end = Math.min(row.text.length, start + SOURCE_COVERAGE_LIMITS.quote);
      if (end < row.text.length && /[\uD800-\uDBFF]/.test(row.text[end - 1])
        && /[\uDC00-\uDFFF]/.test(row.text[end])) end--;
      row.start = end;
      const {text, start: ignored, ...identity} = row;
      const pointer = {...identity, start, end, quote: text.slice(start, end)};
      if (!short(pointer.quote, SOURCE_COVERAGE_LIMITS.quote)) {
        if (inspected === SOURCE_COVERAGE_LIMITS.spans) break;
        continue;
      }
      const span = {id: `span-${digest(pointer).slice(0, 20)}`, ...pointer};
      if (bytes([...spans, span]) > SOURCE_COVERAGE_LIMITS.spanBytes) return spans;
      spans.push(span);
      if (inspected === SOURCE_COVERAGE_LIMITS.spans) break;
    }
  }
  return spans;
}

export function sourceCoverageProducer(args, prior = null) {
  const ctx = context(args);
  if (!ctx) return null;
  const retained = boundSourceCoverage(prior, args);
  const version = retained?.version || (args.atomicExplanation === true ? 2 : 1);
  const spans = sourceSpans(ctx), selections = new Map(spans.map(({id, ...pointer}) => [id, pointer]));
  for (const row of ctx.outline.filter(unreadRoute)) selections.set(routeId(row.id), {section_id: row.id});
  const selectionIds = new Map([...selections].map(([id, pointer]) => [digest(pointer), id]));
  const legacyPointerKeys = ["evidence_id", "observation_index", "start", "end", "quote", "section_id"];
  const parse = value => {
    if (!keys(value, ["items"]) || !Array.isArray(value.items) || value.items.length > SOURCE_COVERAGE_LIMITS.items
      || bytes(value) > SOURCE_COVERAGE_LIMITS.bytes) return null;
    const items = []; let omitted = 0;
    for (const row of value.items) {
      if (!keys(row, ["obligation_id", "description", "pointers", ...(version === 2 ? ["requested_relation"] : [])]) || !Array.isArray(row.pointers)
        || !row.pointers.length || row.pointers.length > SOURCE_COVERAGE_LIMITS.pointers || !clean(row)) {
        omitted++; continue;
      }
      const pointers = row.pointers.map(p => {
        if (typeof p === "string") return selections.get(p) || null;
        if (keys(p, externalPointerKeys)) return p;
        if (!keys(p, legacyPointerKeys)) return null;
        if (p.section_id) return p.evidence_id === "" && p.observation_index === -1 && p.start === 0
          && p.end === 0 && p.quote === "" ? {section_id: p.section_id} : null;
        const {section_id: ignored, ...exact} = p;
        return exact;
      });
      const bound = pointers.some(p => !p) ? null : proposalItem({...row, pointers}, ctx, true, version);
      if (!bound) {omitted++; continue;}
      items.push(bound);
    }
    return {items, omitted};
  };
  const normalize = value => {
    const safe = parse(value);
    if (!safe || !safe.items.length && safe.omitted) return null;
    const items = safe.items.flatMap(row => {
      const pointers = row.pointers.map(p => selectionIds.get(digest(p)));
      return pointers.every(Boolean) ? [{...row, pointers}] : [];
    });
    return {items};
  };
  const accept = value => {
    const table = retained ? structuredClone(retained) : emptyTable(ctx, version), safe = parse(value);
    if (!safe && !retained) table.omitted.items = 1;
    else if (!safe && value != null) table.omitted.items = Math.min(1000000, table.omitted.items + 1);
    else if (safe) table.omitted.items = Math.min(1000000, table.omitted.items + safe.omitted);
    for (const row of safe?.items || []) {
      const item = {...row, disposition: "unreviewed"};
      item.id = itemId(item);
      if (table.items.some(old => old.id === item.id)) continue;
      table.items.push(item);
      if (table.items.length > SOURCE_COVERAGE_LIMITS.items || !fitsTable(table)) {
        table.items.pop(); table.omitted.items = Math.min(1000000, table.omitted.items + 1);
      }
    }
    const result = finish(table);
    // A legacy table may have no metadata headroom; retain its exact valid snapshot.
    return bytes(result) <= SOURCE_COVERAGE_LIMITS.bytes ? result : retained ? structuredClone(retained) : null;
  };
  return {empty: {items: []}, parameters: sidecarSchema({items: {type: "array", maxItems: selections.size ? SOURCE_COVERAGE_LIMITS.items : 0,
    items: {type: "object", properties: {obligation_id: enumIds(ctx.obligations),
      description: {type: "string", maxLength: SOURCE_COVERAGE_LIMITS.description},
      ...(version === 2 ? {requested_relation: {type: "string", minLength: 1,
        maxLength: SOURCE_COVERAGE_LIMITS.description}} : {}),
      pointers: {type: "array", minItems: 1, maxItems: SOURCE_COVERAGE_LIMITS.pointers, items: enumIds([...selections.keys()])}},
    required: ["obligation_id", "description", "pointers", ...(version === 2 ? ["requested_relation"] : [])], additionalProperties: false}}}), normalize, accept,
    instruction: (version === 2 ? "Atomic explanation contract: each flat item names ONE source-based connection in requested_relation, at the original request's explanatory depth. Separate independently material formula/quantity, parameter-effect and applicability relations even when they share exact pointers. Do not add optional details, impose a full proof on a conceptual request, or classify every source sentence as required. The fresh source-only reviewer decides needed/not_required.\n" : "")
      + "In source_coverage, nominate source-defined details materially needed by the original request, not topic summaries or extra scope. Include definitions, parameter conventions, implementation variants and comparison applicability. Nominate independently explainable details separately using their own exact spans when available: a formula and its material parameter effect or applicability limit are not interchangeable explanations. Multiple pointers may jointly support one detail; do not split every pointer or require every source detail. When distinct requested details share a span, preserve their material qualifications in the item rather than silently dropping one. For a claimed property of a whole effective coefficient, retain material conditions on all factors, not one component alone. Missing printed algebra is not a missing premise when accepted facts suffice for deduction. Bind each item to one existing obligation and exact span or needed unread-route IDs; do not transcribe quotes or offsets. Spans are bounded, nonexhaustive pointers: check surrounding originals and obligation-checked observations. External spans retain their certified obligations and scope; local facts cannot substitute for external results. Reading-only context grants no support. Needed unread routes are navigation only; observed=0 means unknown membership, not an empty section. Preserve existing needed findings. Return items:[] if unavailable; this fallible sidecar cannot approve or invalidate canonical closure.\n"
      + JSON.stringify({spans, routes: ctx.outline.filter(unreadRoute).map(row => ({id: routeId(row.id), section_id: row.id,
        membership: row.observed === 0 ? "unknown" : "unread"}))}),
  };
}

export function sourceCoverageReviewer(table, args) {
  const base = boundSourceCoverage(table, args), ctx = context(args);
  if (!base || !ctx) return null;
  const retainedItems = new Set(base.items.filter(row => row.disposition === "needed").map(row => row.id));
  const retainedRoutes = new Map(base.routes.filter(row => row.disposition === "needed")
    .map(row => [row.id, [...row.obligation_ids]]));
  let latest = null;
  const routeSchema = {type: "object", properties: {
    disposition: {type: "string", enum: statuses}, obligation_ids: {type: "array", maxItems: SOURCE_COVERAGE_LIMITS.routeObligations,
      items: enumIds(ctx.obligations)},
  }, required: ["disposition", "obligation_ids"], additionalProperties: false};
  const normalize = value => {
    const result = {items: {}, routes: {}};
    const safe = object(value) && bytes(value) <= SOURCE_COVERAGE_LIMITS.bytes && clean(value)
      && Object.keys(value).every(key => ["items", "routes"].includes(key)) ? value : null;
    for (const item of base.items) {
      const status = safe?.items?.[item.id];
      if (status === "needed") retainedItems.add(item.id);
      result.items[item.id] = retainedItems.has(item.id) ? "needed" : statuses.includes(status) ? status : "unreviewed";
    }
    for (const route of base.routes) {
      const row = safe?.routes?.[route.id];
      const valid = keys(row, routeSchema.required) && statuses.includes(row.disposition)
        && Array.isArray(row.obligation_ids) && row.obligation_ids.length <= SOURCE_COVERAGE_LIMITS.routeObligations
        && new Set(row.obligation_ids).size === row.obligation_ids.length
        && row.obligation_ids.every(id => ctx.obligations.includes(id))
        && (row.disposition === "needed" ? row.obligation_ids.length > 0 : row.obligation_ids.length === 0);
      if (valid && row.disposition === "needed") {
        const ids = [...new Set([...(retainedRoutes.get(route.id) || []), ...row.obligation_ids])];
        if (ids.length <= SOURCE_COVERAGE_LIMITS.routeObligations) retainedRoutes.set(route.id, ids);
      }
      const itemNeeds = base.items.filter(item => retainedItems.has(item.id)
        && item.pointers.some(p => p.section_id === route.section_id)).map(item => item.obligation_id);
      if (itemNeeds.length) {
        const ids = [...new Set([...(retainedRoutes.get(route.id) || []), ...itemNeeds])];
        if (ids.length <= SOURCE_COVERAGE_LIMITS.routeObligations) retainedRoutes.set(route.id, ids);
      }
      result.routes[route.id] = retainedRoutes.has(route.id)
        ? {disposition: "needed", obligation_ids: retainedRoutes.get(route.id)}
        : valid ? structuredClone(row) : {disposition: "unreviewed", obligation_ids: []};
    }
    latest = result;
    return result;
  };
  const accept = value => {
    const current = normalize(value), next = structuredClone(base);
    next.items = next.items.map(item => ({...item, disposition: current.items[item.id]}));
    next.routes = next.routes.map(route => ({...route, ...current.routes[route.id]}));
    const items = next.items.sort((a, b) => Number(b.disposition === "needed") - Number(a.disposition === "needed"));
    // Existing bounded rows need no extra append reserve merely to be reviewed again.
    if (bytes(finish(structuredClone(next))) > SOURCE_COVERAGE_LIMITS.bytes) {
      next.items = [];
      for (const item of items) {
        next.items.push(item);
        if (!fitsTable(next)) {next.items.pop(); next.omitted.items = Math.min(1000000, next.omitted.items + 1);}
      }
    }
    // Legacy v1 maps navigation to items; v2 keeps routes separate from nominated explanation duties.
    if (base.version === 1) for (const route of next.routes.filter(row => row.disposition === "needed")) {
      if (!ctx.outline.some(row => row.id === route.section_id && unreadRoute(row))) continue;
      for (const obligation_id of route.obligation_ids) {
        const item = {obligation_id, description: "Required observed source route remains unread.",
          ...(base.version === 2 ? {requested_relation: "Explain the warranted limit of this required unread source route."} : {}),
          pointers: [{section_id: route.section_id}], disposition: "needed"};
        item.id = itemId(item);
        const existing = next.items.find(row => row.id === item.id);
        if (existing) {existing.disposition = "needed"; continue;}
        next.items.push(item);
        if (next.items.length > SOURCE_COVERAGE_LIMITS.items || !fitsTable(next)) {
          next.items.pop(); next.omitted.items = Math.min(1000000, next.omitted.items + 1);
        }
      }
    }
    const result = finish(next);
    // New metadata cannot evict an already retained required detail at the byte bound.
    return bytes(result) > SOURCE_COVERAGE_LIMITS.bytes || base.items.some(item => item.disposition === "needed"
      && !result.items.some(row => row.id === item.id)) ? structuredClone(base) : result;
  };
  return {empty: normalize(null), parameters: sidecarSchema({items: {type: "object", properties: Object.fromEntries(base.items.map(row =>
    [row.id, {type: "string", enum: statuses}])), required: base.items.map(row => row.id), additionalProperties: false},
    routes: {type: "object", properties: Object.fromEntries(base.routes.map(row => [row.id, structuredClone(routeSchema)])),
      required: base.routes.map(row => row.id), additionalProperties: false}}), normalize, accept,
    unreadNeeds() {
      return base.routes.flatMap(route => {
        const row = latest?.routes[route.id];
        return row?.disposition === "needed" && ctx.outline.some(item => item.id === route.section_id && unreadRoute(item))
          ? row.obligation_ids.map(obligation_id => ({obligation_id, section_id: route.section_id})) : [];
      });
    },
    instruction: (base.version === 2 ? "Audit each atomic requested_relation independently from the original request and exact pointers. A shared source span does not merge a formula, its parameter effect and a material scope condition. Needed means this one connection is materially required, not every detail in its span; mark optional or irrelevant connections not_required. No answer or prior answer judgment is supplied.\n" : "")
      + "Audit source_coverage independently against originals, checked observations and EVERY observed outline route. Preserve definitions, parameter conventions, implementation variants and comparison applicability materially needed by the original request, not just conclusions. Check conditions on the whole effective coefficient, not one component alone. Missing printed algebra is not a missing premise when accepted facts suffice for deduction. Use existing items and needed routes; not_required means optional or irrelevant, never merely uncited. Bind needed routes to existing obligations; others use []. observed=0 means unknown membership, not an empty section. Use existing authorized read_document/open boundary for needed unread routes. Report a particular unavailable source condition through existing missing_required_fact, never as support; use read_external only for an authorized external gap, including conditions noticed only in reading context. Keep established qualifications in support_boundary. Retain needed findings. Missing or malformed notes remain unreviewed; this table is fallible context, not citation authority or future-answer approval.\n" + JSON.stringify(base),
  };
}
