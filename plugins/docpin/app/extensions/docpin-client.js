import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {isDeepStrictEqual} from 'node:util';
import {findPiPackageDir} from './source-anchored/pi-sdk-loader.js';

const DEFAULT_BASE_URL = "http://127.0.0.1:8765";
const MAX_IMAGE_BYTES = 2 * 1024 * 1024;
const MAX_JSON_BYTES = 2 * 1024 * 1024;
const MAX_ERROR_BYTES = 64 * 1024;
const SPINE_CLAIM_ID_RE = /^[0-9a-f]{32}$/;
const FORBIDDEN_KEYS = new Set(["authorization", "cookie", "token", "app_token", "api_key", "apikey", "x_api_key", "raw_docling_json", "selected_images", "full_document_text", "local_path", "file_path", "source_path", "path"]);
const WINDOWS_LOCAL_PATH_RE = /\b[A-Za-z]:\\(?:(?:Users|Documents and Settings|ProgramData|Program Files(?: \(x86\))?|Windows|Temp)(?:\\|$)|(?:[^\\{}\r\n:\"]{1,120}\\)*[^\\{}\r\n:\"]{1,120}\.[A-Za-z0-9]{1,12}(?=$|[\s)"'\]}]))/i;
const SENSITIVE_ASSIGNMENT_RE = /(?:^|[^A-Za-z0-9_])(?<keyQuote>["']?)(?<key>x[ \t_-]*api[ \t_-]*key|app[ \t_-]*token|docpin[ \t_-]*app[ \t_-]*token|openai[ \t_-]*api[ \t_-]*key|api[ \t_-]*key|access[ \t_-]*token|refresh[ \t_-]*token|auth[ \t_-]*token|id[ \t_-]*token|api[ \t_-]*token|authorization|token|secret|[A-Za-z][A-Za-z0-9_-]{0,80})\k<keyQuote>(?<before>\s*)(?<separator>[:=])(?<after>\s*)(?<valueQuote>["'`]?)(?<value>[^\s"'`;,)\]}]{1,512})\k<valueQuote>/gi;
const BEARER_VALUE_RE = /\b(?<header>Authorization\s*:\s*)?Bearer\s+(?<value>[A-Za-z0-9._~+/=-]{1,512})/gi;
const BASIC_VALUE_RE = /\bBasic\s+([A-Za-z0-9+/]{4,}={0,2})(?=$|[^A-Za-z0-9+/=])/gi;
const EXPLICIT_CREDENTIAL_KEYS = new Set([
  "x_api_key", "app_token", "docpin_app_token", "openai_api_key", "api_key", "apikey",
  "access_token", "refresh_token", "auth_token", "id_token", "api_token", "authorization", "token", "secret",
]);
const STRICT_AUTH_MARKER_RE = /\b(?:Authorization|Bearer)\b/i;
const STRICT_SECRET_KEY_RE = /(?:^|_)(?:password|passwd|passphrase|secret|private_key|credentials?)(?:$|_)/;

export const state = { baseUrl: normalizeBaseUrl(process.env.DOCPIN_BASE_URL || process.env.PUBLIC_BASE_URL || DEFAULT_BASE_URL), token: process.env.DOCPIN_APP_TOKEN || process.env.APP_TOKEN || "" };

export function normalizeBaseUrl(value) {
  const parsed = new URL(String(value || DEFAULT_BASE_URL).trim() || DEFAULT_BASE_URL);
  const localHttp = parsed.protocol === "http:" && ["127.0.0.1", "localhost", "[::1]"].includes(parsed.hostname);
  if (
    (!localHttp && parsed.protocol !== "https:")
    || parsed.username
    || parsed.password
    || !parsed.hostname
    || !["", "/"].includes(parsed.pathname)
    || parsed.search
    || parsed.hash
  ) {
    throw new Error("docpin_base_url_invalid");
  }
  return parsed.origin;
}

export function isRecord(value) {
  return Object.prototype.toString.call(value) === "[object Object]";
}

function basicCredential(match) {
  const token = match[1];
  const decoded = Buffer.from(token, "base64");
  const roundTrip = decoded.toString("base64").replace(/=+$/, "");
  return roundTrip === token.replace(/=+$/, "") && decoded.includes(0x3a);
}

function hasBasicCredential(value) {
  for (const match of value.matchAll(BASIC_VALUE_RE)) {
    if (basicCredential(match)) return true;
  }
  return false;
}

function placeholderValue(value) {
  const token = String(value || "");
  return /^\$\{?[A-Z][A-Z0-9_]*\}?$/.test(token)
    || /^(?:client|example|placeholder|redacted|string|word|value|variable|identifier|parameter|field|name)(?:[_-]?(?:name|value|\d+))?$/i.test(token)
    || /^client[_-]?setting$/i.test(token)
    || /^(?:your|example)[_-]?(?:api[_-]?key|token|secret)$/i.test(token);
}

function credentialShaped(value) {
  const token = String(value || "").replace(/[.,;:!?]+$/, "");
  if (!token || token.length > 512 || placeholderValue(token)) return false;
  if (/^(?:sk-|gh[oprsu]_|xox[baprs]-|eyJ)[A-Za-z0-9._~+/=-]+$/.test(token)) return true;
  if (/^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(token)) return true;
  const mixed = /[A-Za-z]/.test(token) && /[0-9]/.test(token);
  const encoded = /[~+/=]/.test(token);
  if ((mixed || encoded) && token.length >= 6) return true;
  if (/^\d{6,}$/.test(token) || /^[A-Z]{6,}$/.test(token)) return true;
  return token.length >= 24 && /[a-z]/.test(token) && /[A-Z]/.test(token);
}

function lineAround(value, match) {
  const start = match.index || 0;
  const end = start + match[0].length;
  const lineStart = value.lastIndexOf("\n", start - 1) + 1;
  const nextNewline = value.indexOf("\n", end);
  const lineEnd = nextNewline === -1 ? value.length : nextNewline;
  return { prefix: value.slice(lineStart, start), suffix: value.slice(end, lineEnd) };
}

function bearerCredential(value, match) {
  const rawToken = String(match.groups?.value || "");
  const token = rawToken.replace(/[.,;:!?]+$/, "");
  const { suffix } = lineAround(value, match);
  let following = suffix.trimStart();
  if (match.groups?.header) {
    return true;
  }
  if (credentialShaped(token)) return true;
  if (/^(?:Authorization\s*:|Bearer\s+|Basic\s+)/i.test(following)) return true;
  return !/^\p{L}[\p{L}\p{N}_-]*(?:\s+|[.,;!?)]*$)/u.test(following);
}

function assignmentKey(match) {
  const originalKey = String(match.groups?.key || "");
  let key = originalKey.toLowerCase().replace(/[ \t-]+/g, "_");
  if (!EXPLICIT_CREDENTIAL_KEYS.has(key) && !STRICT_SECRET_KEY_RE.test(key)) {
    key = originalKey.replace(/(?<=[a-z0-9])(?=[A-Z])/g, "_").toLowerCase().replace(/[ \t-]+/g, "_");
  }
  return key;
}

function assignmentKeySensitive(match) {
  const key = assignmentKey(match);
  return EXPLICIT_CREDENTIAL_KEYS.has(key) || STRICT_SECRET_KEY_RE.test(key);
}

function assignmentCredential(value, match) {
  const token = String(match.groups?.value || "").replace(/[.,;:!?]+$/, "");
  const key = assignmentKey(match);
  if (key === "authorization" && token.toLowerCase() === "bearer") return false;
  const placeholder = placeholderValue(token);
  if (["token", "secret"].includes(key)) {
    if (placeholder) return false;
    if (match.groups?.separator === "=" || credentialShaped(token) || /[_-]|(?<=[a-z])(?=[A-Z])/.test(token)) return true;
    const { prefix, suffix } = lineAround(value, match);
    const substantiveSuffix = suffix.replace(/\[[^\]\n]{1,160}\]/g, "").replace(/^[\s.,;:!?]+|[\s.,;:!?]+$/g, "");
    return !prefix.trim() && !substantiveSuffix;
  }
  const strictSecretKey = STRICT_SECRET_KEY_RE.test(key);
  if (!EXPLICIT_CREDENTIAL_KEYS.has(key) && !strictSecretKey) return false;
  if (strictSecretKey) return !placeholder;
  return !(placeholder && match.groups?.before && match.groups?.after);
}

function hasBearerCredential(value) {
  for (const match of value.matchAll(BEARER_VALUE_RE)) {
    if (bearerCredential(value, match)) return true;
  }
  return false;
}

function hasSensitiveAssignment(value) {
  for (const match of value.matchAll(SENSITIVE_ASSIGNMENT_RE)) {
    if (assignmentCredential(value, match)) return true;
  }
  return false;
}

function redactMatches(value, expression, predicate, replacement) {
  const matches = [...value.matchAll(expression)];
  let output = value;
  for (const match of matches.reverse()) {
    if (!predicate(match)) continue;
    const start = match.index || 0;
    output = `${output.slice(0, start)}${replacement(match)}${output.slice(start + match[0].length)}`;
  }
  return output;
}

export function redactUnsafeString(value, replacement = "[redacted]") {
  let output = String(value || "");
  if (/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/.test(output)) return replacement;
  if (
    output.includes("data:image")
    || /(?:^|[^A-Za-z0-9_])\/(?:Users|home|private|tmp|var|etc|Applications|Volumes)(?:\/|[\s)"'\]}]|$)/.test(output)
    || WINDOWS_LOCAL_PATH_RE.test(output)
  ) return replacement;
  const knownSecrets = [state.token, process.env.OPENAI_API_KEY, process.env.ANTHROPIC_API_KEY, process.env.GOOGLE_API_KEY]
    .filter((item) => typeof item === "string" && item.length >= 4 && !placeholderValue(item));
  for (const secret of knownSecrets) output = output.split(secret).join(replacement);
  output = redactMatches(output, BEARER_VALUE_RE, (match) => bearerCredential(output, match), (match) => `${match.groups?.header || ""}Bearer ${replacement}`);
  output = redactMatches(output, BASIC_VALUE_RE, basicCredential, () => `Basic ${replacement}`);
  output = redactMatches(output, SENSITIVE_ASSIGNMENT_RE, (match) => assignmentCredential(output, match), (match) => {
    const keyOffset = match[0].toLowerCase().indexOf(String(match.groups?.key || "").toLowerCase());
    return `${keyOffset > 0 ? match[0].slice(0, keyOffset) : ""}${replacement}`;
  });
  return output;
}

export function unsafeString(value) {
  const knownSecrets = [state.token, process.env.OPENAI_API_KEY, process.env.ANTHROPIC_API_KEY, process.env.GOOGLE_API_KEY]
    .filter((item) => typeof item === "string" && item.length >= 4 && !placeholderValue(item));
  return (
    /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/.test(value) ||
    value.includes("data:image") ||
    knownSecrets.some((secret) => value.includes(secret)) ||
    hasBearerCredential(value) ||
    hasBasicCredential(value) ||
    hasSensitiveAssignment(value) ||
    /(?:^|[^A-Za-z0-9_])\/(?:Users|home|private|tmp|var|etc|Applications|Volumes)(?:\/|[\s)"'\]}]|$)/.test(value) ||
    WINDOWS_LOCAL_PATH_RE.test(value)
  );
}

export function unsafeMetadataString(value) {
  const assignment = [...value.matchAll(SENSITIVE_ASSIGNMENT_RE)].some((match) => assignmentKeySensitive(match));
  return unsafeString(value) || assignment || STRICT_AUTH_MARKER_RE.test(value);
}

function forbiddenKey(value) {
  const normalized = String(value || "").toLowerCase().replace(/[\s-]+/g, "_");
  return FORBIDDEN_KEYS.has(normalized) || normalized.includes("secret") || normalized.includes("token") || normalized.includes("api_key");
}

export function containsUnsafeJson(value) {
  if (Array.isArray(value)) return value.some((item) => containsUnsafeJson(item));
  if (isRecord(value)) {
    return Object.entries(value).some(([key, child]) => forbiddenKey(key) || containsUnsafeJson(child));
  }
  return typeof value === "string" && unsafeString(value);
}

export function safeJson(value) {
  if (Array.isArray(value)) {
    return value.map((item) => safeJson(item));
  }
  if (isRecord(value)) {
    const out = {};
    for (const [key, child] of Object.entries(value)) {
      if (forbiddenKey(key)) continue;
      out[key] = safeJson(child);
    }
    return out;
  }
  return typeof value === "string" && unsafeString(value) ? redactUnsafeString(value) : value;
}

export function textResult(value) {
  const details = safeJson(value);
  return { content: [{ type: "text", text: JSON.stringify(details, null, 2) }], details };
}

export function errorResult(error, message, extra = {}) {
  return textResult({ ok: false, error, message, ...extra });
}

export function parseToolError(error) {
  if (error instanceof Error) {
    try {
      return JSON.parse(error.message);
    } catch (parseError) {
      if (parseError instanceof SyntaxError) {
        return { ok: false, error: "tool_error", message: error.message };
      }
      throw parseError;
    }
  }
  return { ok: false, error: "tool_error", message: String(error) };
}

function sourceIdFromState(data) {
  if (data && typeof data.source_id === "string" && data.source_id) {
    return data.source_id;
  }
  if (data && isRecord(data.source) && typeof data.source.source_id === "string") {
    return data.source.source_id;
  }
  return data && typeof data.active_source_id === "string" ? data.active_source_id : "";
}

export function query(params) {
  const values = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (typeof value === "string" && value) {
      values.set(key, value);
    } else if (typeof value === "number" && Number.isFinite(value)) {
      values.set(key, String(value));
    }
  }
  const text = values.toString();
  return text ? `?${text}` : "";
}

export function foregroundClaimHeaders(claim) {
  if (claim === undefined) return {};
  const keys = ["request_id", "claim_id", "artifact_generation"];
  if (!isRecord(claim) || Object.keys(claim).some(key => !keys.includes(key))
    || keys.some(key => typeof claim[key] !== "string" || !/^[A-Za-z0-9._:-]{1,160}$/.test(claim[key]))) {
    throw new Error("paper_agent_foreground_claim_invalid");
  }
  return {"X-DocPin-Request-Id": claim.request_id, "X-DocPin-Request-Claim": claim.claim_id,
    "X-DocPin-Source-Generation": claim.artifact_generation};
}

export async function requestJson(path, options = {}) {
  const headers = { Accept: "application/json", ...(options.body ? { "Content-Type": "application/json" } : {}) };
  if (state.token) {
    headers.Authorization = `Bearer ${state.token}`;
  }
  if (options.spineClaimId !== undefined) {
    if (!SPINE_CLAIM_ID_RE.test(options.spineClaimId)) throw new Error("semantic_spine_claim_invalid");
    headers["X-DocPin-Spine-Claim"] = options.spineClaimId;
  }
  const response = await fetch(`${state.baseUrl}${path}`, {
    method: options.method || "GET",
    headers,
    body: options.body ? JSON.stringify(options.body) : undefined,
    signal: options.signal,
    redirect: "error",
  });
  let raw;
  try {
    raw = await readBoundedBody(response, MAX_JSON_BYTES);
  } catch (_error) {
    return { ok: false, status: 502, data: { error: "response_too_large" } };
  }
  const text = new TextDecoder().decode(raw);
  let data = {};
  if (text) {
    try {
      data = JSON.parse(text);
    } catch (error) {
      if (error instanceof SyntaxError) {
        data = { error: "response_invalid" };
      } else {
        throw error;
      }
    }
  }
  return { ok: response.ok, status: response.status, data };
}

export async function requestImage(path, options = {}) {
  const historyOriginal = options.historyOriginal;
  if (historyOriginal !== undefined && (
    path !== '/api/history/answer-original' || options.foregroundClaim !== undefined || options.spineClaimId !== undefined
    || !isRecord(historyOriginal)
    || Object.keys(historyOriginal).sort().join(',') !== 'artifact_generation,claim_id,draft_sha256,evidence_id,request_id,source_id'
    || ['request_id', 'claim_id', 'source_id', 'artifact_generation'].some(key =>
      typeof historyOriginal[key] !== 'string' || !/^[A-Za-z0-9._:-]{1,160}$/.test(historyOriginal[key]))
    || typeof historyOriginal.evidence_id !== 'string'
    || !/^(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}$/i.test(historyOriginal.evidence_id)
    || typeof historyOriginal.draft_sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(historyOriginal.draft_sha256)
  )) throw new Error('history_original_request_invalid');
  if (path === '/api/history/answer-original' && historyOriginal === undefined) {
    throw new Error('history_original_request_invalid');
  }
  const headers = { Accept: "image/png", ...foregroundClaimHeaders(options.foregroundClaim) };
  if (historyOriginal) headers['Content-Type'] = 'application/json';
  if (state.token) {
    headers.Authorization = `Bearer ${state.token}`;
  }
  if (options.spineClaimId !== undefined) {
    if (!SPINE_CLAIM_ID_RE.test(options.spineClaimId)) throw new Error("semantic_spine_claim_invalid");
    headers["X-DocPin-Spine-Claim"] = options.spineClaimId;
  }
  const response = await fetch(`${state.baseUrl}${path}`, {
    method: historyOriginal ? 'POST' : "GET",
    headers,
    ...(historyOriginal ? {body: JSON.stringify(historyOriginal)} : {}),
    signal: options.signal,
    redirect: "error",
  });
  if (!response.ok) {
    let data = { error: "visual_evidence_failed" };
    try {
      const raw = await readBoundedBody(response, MAX_ERROR_BYTES);
      const parsed = JSON.parse(new TextDecoder().decode(raw));
      data = isRecord(parsed) ? parsed : data;
    } catch (_error) {
      // Keep the bounded generic error; binary/error bodies are not echoed.
    }
    return { ok: false, status: response.status, data: safeJson(data) };
  }
  const contentType = String(response.headers.get("content-type") || "").split(";", 1)[0].trim().toLowerCase();
  const declaredLength = Number(response.headers.get("content-length") || "0");
  if (contentType !== "image/png" || !Number.isFinite(declaredLength) || declaredLength < 1 || declaredLength > MAX_IMAGE_BYTES) {
    return { ok: false, status: 502, data: { error: "visual_evidence_invalid" } };
  }
  let body;
  try {
    body = Buffer.from(await readBoundedBody(response, MAX_IMAGE_BYTES));
  } catch (_error) {
    return { ok: false, status: 502, data: { error: "visual_evidence_invalid" } };
  }
  if (
    body.length !== declaredLength
    || body.length > MAX_IMAGE_BYTES
    || body.subarray(0, 8).toString("hex") !== "89504e470d0a1a0a"
    || body.subarray(-12).toString("hex") !== "0000000049454e44ae426082"
  ) {
    return { ok: false, status: 502, data: { error: "visual_evidence_invalid" } };
  }
  return {
    ok: true,
    status: response.status,
    data: body.toString("base64"),
    mimeType: "image/png",
    metadata: {
      page: Number(response.headers.get("x-docpin-page") || "0"),
      kind: String(response.headers.get("x-docpin-kind") || "unknown").slice(0, 32),
      bbox: String(response.headers.get("x-docpin-bbox") || "").slice(0, 160),
      pixel_scale: Number(response.headers.get("x-docpin-pixel-scale") || "0"),
      bytes: body.length,
      ...(historyOriginal ? {
        source_id: String(response.headers.get('x-docpin-source-id') || '').slice(0, 160),
        artifact_generation: String(response.headers.get('x-docpin-source-generation') || '').slice(0, 160),
        evidence_id: String(response.headers.get('x-docpin-evidence-id') || '').slice(0, 160),
        pdf_sha256: String(response.headers.get('x-docpin-pdf-sha256') || '').slice(0, 64),
        png_sha256: String(response.headers.get('x-docpin-png-sha256') || '').slice(0, 64),
      } : {}),
    },
  };
}

async function readBoundedBody(response, cap) {
  const declaredLength = Number(response.headers.get("content-length") || "0");
  if (Number.isFinite(declaredLength) && declaredLength > cap) {
    throw new Error("response body exceeds cap");
  }
  if (!response.body) {
    return new Uint8Array();
  }
  const reader = response.body.getReader();
  const chunks = [];
  let size = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) {
      break;
    }
    size += value.byteLength;
    if (size > cap) {
      await reader.cancel();
      throw new Error("response body exceeds cap");
    }
    chunks.push(value);
  }
  const body = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    body.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return body;
}

export async function config(signal) {
  const result = await requestJson("/api/config", { signal });
  if (!result.ok) {
    return result;
  }
  if (result.data && result.data.auth_required === true && !state.token) {
    return { ok: false, status: 401, data: { error: "auth_required", message: "Set DOCPIN_APP_TOKEN before using private Paper Agent APIs." } };
  }
  return result;
}

export async function activeSourceId(params, signal) {
  if (typeof params.source_id === "string" && params.source_id) {
    return params.source_id;
  }
  const configResult = await config(signal);
  if (!configResult.ok) {
    throw new Error(JSON.stringify(configResult.data));
  }
  const stateResult = await requestJson("/api/state", { signal });
  if (!stateResult.ok) {
    throw new Error(JSON.stringify(stateResult.data));
  }
  const sourceId = sourceIdFromState(stateResult.data);
  if (!sourceId) {
    throw new Error(JSON.stringify({ error: "source_unavailable", message: "No active document source is available." }));
  }
  return sourceId;
}

export function sourceParameters(extra = {}, required = []) {
  return { type: "object", properties: { source_id: { type: "string" }, ...extra }, required, additionalProperties: false };
}

function liveProgressText(value, limit) {
  if (typeof value !== "string" || /[^\x20-\x7e\p{P}]/u.test(value) || unsafeMetadataString(value)
    || /https?:\/\/|file:\/\/|<[^>]*>|\b(?:web-[0-9a-f]{12}|(?:doc|pg|sec|txt|eq|fig|tbl|cap|ref|unk)-\d{4,8}-[0-9a-f]{8})\b/i.test(value)) return "";
  const characters = Array.from(value.replace(/\s+/g, " ").trim());
  return characters.length > limit ? `${characters.slice(0, limit - 1).join("").trimEnd()}…` : characters.join("");
}

// Display scope only: neither model reasoning nor per-item completion is inferred.
export function evidenceWorkTargets(scopePlan, { phase, detail = "", closure, draft, revision } = {}) {
  const claims = draft?.blocks.flatMap(block => block.claims) || [];
  const revisionClaims = new Set((revision?.targets || []).filter(target => target.target_type === "claim").map(target => target.claim_id));
  const revisionUnits = new Set((revision?.targets || []).filter(target => target.target_type === "request_unit").map(target => target.request_unit));
  const groups = [];
  for (const [unitIndex, unit] of scopePlan.entries()) {
    for (const obligation of unit.obligations) {
      if (revision && !revisionUnits.has(unitIndex) && !claims.some(claim =>
        revisionClaims.has(claim.id) && claim.requestUnit === unitIndex && claim.obligationIds.includes(obligation.id))) continue;
      const label = liveProgressText(obligation.description, 100) || liveProgressText(unit.objective, 100);
      if (!label) continue;
      const group = groups.find(item => item.unitIndex === unitIndex && item.label === label);
      if (group) group.ids.add(obligation.id);
      else groups.push({ unitIndex, label, ids: new Set([obligation.id]) });
    }
  }
  const count = (size, noun) => `${size} ${noun}${size === 1 ? "" : "s"}`;
  return groups.flatMap(({ unitIndex, label, ids }) => {
    const unit = closure?.units.find(item => item.request_unit === unitIndex);
    const matches = claims.filter(claim => claim.requestUnit === unitIndex && claim.obligationIds.some(id => ids.has(id)));
    if (phase === "reviewing" && !matches.length) return [];
    const support = phase === "reviewing"
      ? matches.map(claim => ({ document_ids: claim.documentIds, external_ids: claim.externalIds }))
      : (unit?.support_joins || []).filter(join => ids.has(join.obligation_id));
    const paperCount = new Set(support.flatMap(item => item.document_ids)).size;
    const externalCount = new Set(support.flatMap(item => item.external_ids)).size;
    const sources = [paperCount ? count(paperCount, "paper item") : "", externalCount ? count(externalCount, "external source") : ""].filter(Boolean).join(", ");
    let description = detail;
    if (phase === "reviewing") {
      description = `Review scope: ${count(new Set(matches.map(claim => claim.id)).size, "claim")}${sources ? `; ${sources}` : ""}`;
    } else if (phase === "drafting") {
      const gap = unit?.state === "contested" || unit?.unresolved_obligation_ids.some(id => ids.has(id));
      description = revision ? `Revision requested${sources ? `; ${sources}` : ""}`
        : gap ? `Evidence gap; ${sources || "no joined support"}`
          : sources ? `Writing from ${sources}` : "Preparing the supported explanation";
    }
    return [{ label, detail: liveProgressText(description, 60), state: phase === "reviewing" ? "checking" : "focus" }];
  }).slice(0, 3);
}

export function register(pi, spec) {
  const constrained = Boolean(spec.constrainedSampling);
  const canonicalParameters = constrained ? structuredClone(spec.parameters) : null;
  pi.registerTool({
    name: spec.name,
    label: spec.label,
    description: spec.description,
    parameters: constrained ? spec.samplingParameters || spec.parameters : spec.parameters,
    ...(spec.constrainedSampling === undefined ? {} : {constrainedSampling: spec.constrainedSampling}),
    async execute(_toolCallId, params = {}, signal, _onUpdate, ctx) {
      let previous = "";
      const report = (phase, targets = []) => {
        if (typeof _onUpdate !== "function" || signal?.aborted) return;
        try {
          const projected = typeof targets === "function" ? targets() : targets;
          const progress = { phase, targets: projected.slice(0, 3).map((target) => ({
            label: liveProgressText(target.label, 100), detail: liveProgressText(target.detail, 60), state: target.state,
          })).filter((target) => target.label) };
          const encoded = JSON.stringify(progress);
          if (encoded === previous) return;
          previous = encoded;
          _onUpdate({ content: [], details: { research_live: progress } });
        } catch { /* Optional viewing must never interrupt research. */ }
      };
      try {
        if (constrained) {
          try {
            const {validateToolArguments} = await import(pathToFileURL(path.join(findPiPackageDir(),
              'node_modules', '@earendil-works', 'pi-ai', 'dist', 'index.js')).href);
            const validated = validateToolArguments({name: spec.name, parameters: canonicalParameters},
              {name: spec.name, arguments: structuredClone(params)});
            if (!isDeepStrictEqual(validated, params)) throw Error();
          } catch { throw Error('docpin_tool_arguments_invalid'); }
        }
        return await spec.run(params || {}, signal, ctx, report, _toolCallId);
      } catch (error) {
        return textResult(parseToolError(error));
      }
    },
  });
}
