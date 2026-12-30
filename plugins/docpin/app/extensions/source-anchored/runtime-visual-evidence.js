// Host-only interface; no model tools are registered here.
// createRuntimeVisualEvidence({orchestration, initialFigure?, ctx, sourceId, generation,
//   scopePlan, ledger, visuals, pages, requestImage, checkpoint}) returns:
//   inspect({evidence_id, obligation_ids}, signal)
//     -> {source_id, generation, checked, unverified_ids}, never pixels
//   companions(certs, signal) -> Promise<visualEvidence[]> for closure only
//   receipt(obligation_ids?), readyPageCount() -> bounded host recovery metadata
//   releaseImages() -> permanently seals inspection and drops all image references
// scopePlan may be () => scopePlan; only independently granted visual policy may
// change. ledger is an exact-fetch object/Map, visuals a mutable certificate array.
// pages is the existing durable Set<number> or Map<number, metadata>; its values
// never contain pixels. A restored pre-freeze helper refetches only reserved pages.
// Use this same orchestration instance for source checks and subsequent closure
// so its original-pixel audit cache is reused. Never checkpoint companions().

import {containsUnsafeJson, unsafeString} from "../docpin-client.js";
import {MAX_VISUAL_OBSERVATION_CHARS, validateVisualScoutSubmission} from "../pi-agent-orchestrator.js";

const LIMIT = 12;
const ID_RE = /^(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}$/i;
const OBLIGATION_RE = /^unit-\d+-obligation-\d+$/;
const CERT_KEYS = new Set(["source_id", "generation", "evidence_id", "status", "target_obligation_ids",
  "supported_obligation_ids", "unresolved_obligation_ids", "observations", "missing_evidence",
  "page", "kind", "bbox", "attestation", "pending_obligation_ids", "source_audit_rejections"]);
const PENDING_TEXT = "Visual inspection has not yet produced source-checked observations for these bindings.";
const pageNumber = value => Number.isInteger(value) && value > 0 && value <= 1_000_000;
const record = value => value !== null && typeof value === "object" && !Array.isArray(value);
const sameIds = (a, b) => a.length === b.length && a.every(id => b.includes(id));
const safe = value => !containsUnsafeJson(value) && !unsafeString(JSON.stringify(value));

const MAX_CERTIFICATE_METADATA_CHARS = 32 * 1024;
// Keep the old metadata budget; JSON can encode one UTF-16 unit as six ASCII
// characters. Each failed range adds at most {"start":899,"end":900} plus a comma.
export const MAX_VISUAL_CERTIFICATE_CHARS = MAX_CERTIFICATE_METADATA_CHARS
  + 6 * ((12 + 24) * MAX_VISUAL_OBSERVATION_CHARS + 9 * 240)
  + 24 * 64 * (JSON.stringify({start: 899, end: 900}).length + 1);

export function visualCertificateSizeValid(cert) {
  const entries = (value, count, chars) => Array.isArray(value) && value.length <= count
    && value.every(item => record(item) && typeof item.text === "string" && item.text.length <= chars);
  if (!record(cert) || !entries(cert.observations, 12, MAX_VISUAL_OBSERVATION_CHARS)
    || !entries(cert.missing_evidence, 9, 240)
    || (cert.source_audit_rejections !== undefined
      && (!entries(cert.source_audit_rejections, 24, MAX_VISUAL_OBSERVATION_CHARS)
        || cert.source_audit_rejections.some(item => !Array.isArray(item.failed_parts)
          || item.failed_parts.length > 64 || item.failed_parts.some(part => !record(part)
            || Object.keys(part).some(key => !["start", "end"].includes(key))
            || !Number.isInteger(part.start) || !Number.isInteger(part.end)
            || part.start < 0 || part.start >= part.end || part.end > item.text.length))))) return false;
  const metadata = {...cert,
    observations: cert.observations.map(item => ({...item, text: ""})),
    missing_evidence: cert.missing_evidence.map(item => ({...item, text: ""})),
    ...(cert.source_audit_rejections === undefined ? {} : {source_audit_rejections:
      cert.source_audit_rejections.map(item => ({...item, text: "", failed_parts: []}))})};
  try {
    return JSON.stringify(cert).length <= MAX_VISUAL_CERTIFICATE_CHARS
      && JSON.stringify(metadata).length <= MAX_CERTIFICATE_METADATA_CHARS;
  } catch { return false; }
}

function requireState(condition, code) {
  if (!condition) throw new Error(code);
}

function boundedIds(ids) {
  return Array.isArray(ids) && ids.length > 0 && ids.length <= 8
    && new Set(ids).size === ids.length && ids.every(id => typeof id === "string" && OBLIGATION_RE.test(id));
}

function boundedBox(box) {
  if (box === "full-page") return true;
  return record(box) && Object.keys(box).every(key => ["l", "t", "r", "b", "coord_origin"].includes(key))
    && [box.l, box.t, box.r, box.b].every(n => Number.isFinite(n) && Math.abs(n) <= 1_000_000)
    && (box.coord_origin === undefined || ["TOPLEFT", "BOTTOMLEFT"].includes(box.coord_origin));
}

function mergeEntries(previous, current, max) {
  const result = structuredClone(previous);
  for (const entry of current) {
    const existing = result.find(item => item.text === entry.text);
    if (existing) existing.obligation_ids = [...new Set([...existing.obligation_ids, ...entry.obligation_ids])];
    else result.push(structuredClone(entry));
  }
  requireState(result.length <= max, "visual_certificate_merge_limit");
  return result;
}

export function createRuntimeVisualEvidence({orchestration, initialFigure, ctx, sourceId, generation,
  scopePlan, ledger, visuals, pages, requestImage, checkpoint = () => {}}) {
  requireState(typeof sourceId === "string" && /^[A-Za-z0-9_-]{1,160}$/.test(sourceId)
    && typeof generation === "string" && /^[A-Za-z0-9_-]{1,160}$/.test(generation)
    && typeof orchestration?.visualScout === "function" && typeof orchestration?.checkVisualSources === "function"
    && typeof requestImage === "function" && typeof checkpoint === "function"
    && (record(ledger) || ledger instanceof Map) && Array.isArray(visuals) && visuals.length <= LIMIT
    && (pages instanceof Set || pages instanceof Map) && pages.size <= LIMIT, "visual_runtime_state_invalid");

  let planBinding;
  function planState() {
    const plan = typeof scopePlan === "function" ? scopePlan() : scopePlan;
    requireState(Array.isArray(plan) && plan.length > 0 && plan.length <= 12, "visual_scope_invalid");
    const obligations = new Map();
    const authorized = new Set();
    for (const unit of plan) {
      requireState(Array.isArray(unit?.obligations) && unit.obligations.length > 0
        && unit.obligations.length <= 8, "visual_scope_invalid");
      for (const item of unit.obligations) {
        requireState(typeof item?.id === "string" && OBLIGATION_RE.test(item.id) && !obligations.has(item.id)
          && typeof item.description === "string" && item.description.trim() && item.description.length <= 320
          && safe(item.description), "visual_scope_invalid");
        obligations.set(item.id, {id: item.id, description: item.description});
      }
      const policy = unit.visual_policy;
      const permitted = policy ? [...(policy.required_obligation_ids || []), ...(policy.conditional_obligation_ids || [])]
        : unit.capabilities?.visual === true ? unit.obligations.map(item => item.id) : [];
      requireState((!policy || (Array.isArray(policy.required_obligation_ids)
        && Array.isArray(policy.conditional_obligation_ids))) && permitted.length <= 8
        && new Set(permitted).size === permitted.length
        && permitted.every(id => unit.obligations.some(item => item.id === id)), "visual_authorization_invalid");
      for (const id of permitted) authorized.add(id);
    }
    const binding = JSON.stringify(plan.map(unit => ({...unit, visual_policy: undefined,
      capabilities: {...unit.capabilities, visual: undefined}})));
    requireState(!planBinding || planBinding === binding, "visual_plan_binding_changed");
    planBinding = binding;
    return {plan, obligations, authorized};
  }
  planState();

  function anchorFor(id) {
    requireState(typeof id === "string" && ID_RE.test(id), "visual_anchor_invalid");
    const item = ledger instanceof Map ? ledger.get(id) : Object.hasOwn(ledger, id) ? ledger[id] : null;
    requireState(record(item) && item.id === id && item.visual_available === true
      && (item.source_id === undefined || item.source_id === sourceId)
      && (item.generation === undefined || item.generation === generation)
      && (item.artifact_generation === undefined || item.artifact_generation === generation), "visual_anchor_binding_invalid");
    const page = item.pages?.find(pageNumber) || (item.kind === "page" ? item.page : 0);
    const bbox = item.kind === "page" ? "full-page" : item.bbox;
    requireState(pageNumber(page) && typeof item.kind === "string" && /^[a-z_]{1,32}$/.test(item.kind)
      && boundedBox(bbox), "visual_anchor_location_invalid");
    return {evidence_id: id, page, kind: item.kind, bbox: structuredClone(bbox)};
  }

  function targetsFor(cert) {
    const ids = cert?.target_obligation_ids || [...(Array.isArray(cert?.supported_obligation_ids)
      ? cert.supported_obligation_ids : []), ...(Array.isArray(cert?.unresolved_obligation_ids) ? cert.unresolved_obligation_ids : [])];
    const {authorized} = planState();
    requireState(boundedIds(ids) && ids.every(id => authorized.has(id)), "visual_obligation_ids_invalid");
    return ids;
  }

  function validateCertificate(cert) {
    const ids = targetsFor(cert);
    const anchor = anchorFor(cert?.evidence_id);
    requireState(record(cert) && Object.keys(cert).every(key => CERT_KEYS.has(key))
      && cert.source_id === sourceId && cert.generation === generation
      && (cert.page === undefined || cert.page === anchor.page)
      && (cert.kind === undefined || cert.kind === anchor.kind)
      && (cert.bbox === undefined || JSON.stringify(cert.bbox) === JSON.stringify(anchor.bbox))
      && (cert.pending_obligation_ids === undefined || (boundedIds(cert.pending_obligation_ids)
        && cert.pending_obligation_ids.every(id => cert.unresolved_obligation_ids?.includes(id))))
      && visualCertificateSizeValid(cert) && safe(cert)
      && validateVisualScoutSubmission({items: [cert]}, [{evidence_id: cert.evidence_id, obligation_ids: ids}]),
    "visual_certificate_invalid");
    return anchor;
  }

  for (const [page, metadata] of pages instanceof Map ? pages : [...pages].map(page => [page, true])) {
    requireState(pageNumber(page) && (metadata === true || (record(metadata)
      && Object.keys(metadata).every(key => ["source_id", "generation", "page", "status"].includes(key))
      && metadata.source_id === sourceId && metadata.generation === generation && metadata.page === page
      && ["reserved", "ready"].includes(metadata.status))), "visual_page_state_invalid");
  }
  requireState(new Set(visuals.map(cert => cert?.evidence_id)).size === visuals.length, "visual_certificate_duplicate");
  for (const cert of visuals) requireState(pages.has(validateCertificate(cert).page), "visual_certificate_page_unreserved");

  const images = new Map();
  const inspectedPages = new Set(visuals.filter(cert => !cert.pending_obligation_ids?.length
    || cert.supported_obligation_ids.length).map(cert => anchorFor(cert.evidence_id).page));
  let released = false;
  let tail = Promise.resolve();
  function live(signal) {
    requireState(!released, "visual_runtime_released");
    requireState(!signal?.aborted, "visual_runtime_aborted");
  }
  function serialized(action) {
    const pending = tail.then(action);
    tail = pending.then(() => {}, () => {});
    return pending;
  }

  function reservePage(anchor) {
    if (!pages.has(anchor.page)) {
      requireState(pages.size < LIMIT, "visual_page_limit");
      if (pages instanceof Set) pages.add(anchor.page);
      else pages.set(anchor.page, {source_id: sourceId, generation, page: anchor.page, status: "reserved"});
    }
  }

  async function imageFor(anchor, signal) {
    live(signal);
    if (images.has(anchor.page)) return images.get(anchor.page);
    reservePage(anchor);
    // Re-persist even an earlier failed reservation before any retry dispatch.
    await checkpoint();
    live(signal);
    const response = await requestImage(`/api/paper-agent/visual-evidence?source_id=${encodeURIComponent(sourceId)}&evidence_id=${encodeURIComponent(anchor.evidence_id)}`, {signal});
    live(signal);
    const metadata = response?.metadata;
    requireState(response?.ok === true && response.mimeType === "image/png" && typeof response.data === "string"
      && response.data.length > 0 && response.data.length <= 2_796_204
      && response.data.length % 4 === 0 && /^[A-Za-z0-9+/]+={0,2}$/.test(response.data)
      && Buffer.from(response.data, "base64").length <= 2 * 1024 * 1024
      && metadata?.page === anchor.page && metadata.kind === anchor.kind
      && (metadata.source_id === undefined || metadata.source_id === sourceId)
      && (metadata.generation === undefined || metadata.generation === generation)
      && (response.source_id === undefined || response.source_id === sourceId)
      && (response.generation === undefined || response.generation === generation), "visual_image_binding_invalid");
    const value = {image: {type: "image", mimeType: "image/png", data: response.data},
      ...(Number.isFinite(metadata.pixel_scale) && metadata.pixel_scale >= 0.5 && metadata.pixel_scale <= 2
        ? {pixel_scale: metadata.pixel_scale} : {})};
    images.set(anchor.page, value);
    if (pages instanceof Map) pages.set(anchor.page, {source_id: sourceId, generation, page: anchor.page, status: "ready"});
    await checkpoint();
    live(signal);
    return value;
  }

  async function companionFor(cert, signal) {
    const anchor = validateCertificate(cert);
    requireState(pages.has(anchor.page), "visual_companion_page_unreserved");
    const pixels = await imageFor(anchor, signal);
    return {source_id: sourceId, evidence_id: cert.evidence_id, image: pixels.image,
      context: {...anchor, ...(pixels.pixel_scale === undefined ? {} : {pixel_scale: pixels.pixel_scale}),
        obligation_ids: [...targetsFor(cert)]}};
  }

  return {
    inspect({evidence_id, obligation_ids}, signal) {
      return serialized(async () => {
        live(signal);
        const {plan, obligations, authorized} = planState();
        requireState(ctx?.model?.input?.includes("image"), "visual_image_model_unavailable");
        requireState(boundedIds(obligation_ids) && obligation_ids.every(id => authorized.has(id)), "visual_obligation_ids_invalid");
        const anchor = anchorFor(evidence_id);
        const index = visuals.findIndex(cert => cert.evidence_id === evidence_id);
        const previous = index < 0 ? null : visuals[index];
        if (previous) validateCertificate(previous);
        requireState(previous || visuals.length < LIMIT, "visual_certificate_limit");
        const targets = [...new Set([...(previous ? targetsFor(previous) : []), ...obligation_ids])];
        requireState(targets.length <= 8, "visual_obligation_ids_invalid");
        const newIds = obligation_ids.filter(id => !previous || !targetsFor(previous).includes(id)
          || previous.pending_obligation_ids?.includes(id));
        if (newIds.length) {
          const pending = [...new Set([...(previous?.pending_obligation_ids || []), ...newIds])];
          const supported = previous?.supported_obligation_ids || [];
          const reserved = {source_id: sourceId, generation, ...anchor, target_obligation_ids: targets,
            status: supported.length ? "partial" : "unresolved", supported_obligation_ids: [...supported],
            unresolved_obligation_ids: targets.filter(id => !supported.includes(id)),
            observations: structuredClone(previous?.observations || []),
            ...(previous?.source_audit_rejections ? {source_audit_rejections: structuredClone(previous.source_audit_rejections)} : {}),
            missing_evidence: mergeEntries(previous?.missing_evidence || [], [{text: PENDING_TEXT, obligation_ids: newIds}], 9),
            pending_obligation_ids: pending};
          validateCertificate(reserved);
          // Failed scouts/audits consume an anchor slot and retain exact retry targets.
          reservePage(anchor);
          if (index < 0) visuals.push(reserved);
          else visuals[index] = reserved;
          await checkpoint();
          live(signal);
        }
        const pixels = await imageFor(anchor, signal);
        let proposed = previous;
        if (newIds.length) {
          const input = {
            items: [{evidence_id, image: pixels.image, context: {...anchor,
              ...(pixels.pixel_scale === undefined ? {} : {pixel_scale: pixels.pixel_scale}), obligation_ids: newIds}}],
            obligations: newIds.map(id => obligations.get(id)),
          };
          // A restored or pending certificate is a recheck, even when it has no observations.
          const scout = !previous && anchor.kind === "figure" && initialFigure
            ? await initialFigure(orchestration, ctx, signal, input)
            : await orchestration.visualScout(ctx, signal, input);
          live(signal);
          requireState(validateVisualScoutSubmission(scout?.result, [{evidence_id, obligation_ids: newIds}]), "visual_scout_certificate_invalid");
          const current = scout.result.items[0];
          const supported = [...new Set([...(previous?.supported_obligation_ids || []), ...current.supported_obligation_ids])];
          const unresolved = targets.filter(id => !supported.includes(id));
          const previousMissing = (previous?.missing_evidence || []).map(entry => entry.text === PENDING_TEXT
            ? {...entry, obligation_ids: entry.obligation_ids.filter(id => !newIds.includes(id))} : entry)
            .filter(entry => entry.obligation_ids.length);
          const missing = mergeEntries(previousMissing, current.missing_evidence, 9);
          const pending = (previous?.pending_obligation_ids || []).filter(id => !newIds.includes(id));
          proposed = {source_id: sourceId, generation, ...anchor, target_obligation_ids: targets,
            status: !supported.length ? "unresolved" : unresolved.length || missing.length ? "partial" : "resolved",
            supported_obligation_ids: supported, unresolved_obligation_ids: unresolved,
            observations: mergeEntries(previous?.observations || [], current.observations, 12), missing_evidence: missing,
            ...(previous?.source_audit_rejections ? {source_audit_rejections: structuredClone(previous.source_audit_rejections)} : {}),
            ...(pending.length ? {pending_obligation_ids: pending} : {})};
        }
        validateCertificate(proposed);
        const companion = await companionFor(proposed, signal);
        const audited = await orchestration.checkVisualSources(ctx, signal,
          {scopePlan: plan, visualCertificates: [proposed], visualEvidence: [companion]});
        live(signal);
        requireState(Array.isArray(audited?.visualCertificates) && audited.visualCertificates.length === 1
          && audited.visualCertificates[0].evidence_id === evidence_id
          && sameIds(targetsFor(audited.visualCertificates[0]), targets), "visual_source_check_invalid");
        const checked = audited.visualCertificates[0];
        validateCertificate(checked);
        visuals[visuals.findIndex(cert => cert.evidence_id === evidence_id)] = structuredClone(checked);
        inspectedPages.add(anchor.page);
        await checkpoint();
        live(signal);
        return {source_id: sourceId, generation, checked: [structuredClone(checked)],
          unverified_ids: checked.unresolved_obligation_ids.some(id => obligation_ids.includes(id)) ? [evidence_id] : []};
      });
    },
    companions(certs, signal) {
      return serialized(async () => {
        live(signal);
        requireState(Array.isArray(certs) && certs.length <= LIMIT
          && new Set(certs.map(cert => cert?.evidence_id)).size === certs.length, "visual_companions_invalid");
        // Validate the entire batch before fetching any missing restored pixels.
        for (const cert of certs) {
          const anchor = validateCertificate(cert);
          requireState(pages.has(anchor.page), "visual_companion_page_unreserved");
          const saved = visuals.find(item => item.evidence_id === cert.evidence_id);
          requireState(saved && JSON.stringify(saved) === JSON.stringify(cert), "visual_companion_certificate_mismatch");
        }
        const result = [];
        for (const cert of certs) result.push(await companionFor(cert, signal));
        return result;
      });
    },
    readyPageCount() { return images.size; },
    receipt(obligation_ids) {
      const {authorized} = planState();
      const targets = obligation_ids === undefined ? [...authorized] : obligation_ids;
      requireState(Array.isArray(targets) && targets.length <= 96 && new Set(targets).size === targets.length
        && targets.every(id => authorized.has(id)), "visual_obligation_ids_invalid");
      const candidates = new Set();
      for (const [id, item] of ledger instanceof Map ? ledger : Object.entries(ledger)) {
        if (!ID_RE.test(id) || item?.visual_available !== true) continue;
        const cert = visuals.find(value => value.evidence_id === id);
        if (!targets.some(target => !cert || !targetsFor(cert).includes(target)
          || cert.pending_obligation_ids?.includes(target)) || (!cert && visuals.length >= LIMIT)) continue;
        candidates.add(anchorFor(id).page);
      }
      const ordered = [...candidates].sort((a, b) => a - b);
      const reserved = ordered.filter(page => pages.has(page));
      const slots = LIMIT - pages.size;
      const eligible = [...reserved, ...ordered.filter(page => !pages.has(page)).slice(0, slots)].slice(0, LIMIT);
      const unavailable = released || !ctx?.model?.input?.includes("image") || !targets.length;
      const complete = targets.length > 0 && targets.every(id => visuals.some(cert =>
        cert.supported_obligation_ids.includes(id) && !cert.missing_evidence.some(entry => entry.obligation_ids.includes(id))));
      const status = unavailable ? "unavailable" : eligible.length ? "available"
        : candidates.size || visuals.some(cert => cert.unresolved_obligation_ids.some(id => targets.includes(id)))
          ? "exhausted" : complete ? "satisfied" : "unavailable";
      return {status, recovery_available: status === "available", candidate_pages: Math.min(candidates.size, 60),
        candidate_page_numbers: eligible, inspected_pages: inspectedPages.size,
        remaining_pages: unavailable ? 0 : eligible.length, reserved_pages: pages.size,
        failure: released ? "visual_images_released" : status === "exhausted" ? "visual_recovery_bounded" : ""};
    },
    releaseImages() { released = true; images.clear(); },
  };
}
