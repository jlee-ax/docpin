import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import path from "node:path";
import {pathToFileURL} from "node:url";
import {createRequire} from "node:module";
import {findPiPackageDir} from "./source-anchored/pi-sdk-loader.js";
import {ChildSubmissionError, privateOutputDetected} from "./pi-agent-orchestrator.js";
import {answerReviewWireIssue} from "./answer-review-wire.js";
import {validRetentionContext} from "./review-retention.js";
import {narrowTotalCitationDecisions} from "./citation-decisions.js";

const ROLE = "math_fidelity_reviewer", TOOL = "docpin_submit_math_fidelity";
const CHECKPOINT = "quality_math_partition_state", ROWS = 8, MAX_ROWS = 256;
const contexts = new WeakMap();
const modelValidation = Symbol("model-review-validation");
const clone = value => structuredClone(value);
const hash = value => createHash("sha256").update(typeof value === "string" ? value : JSON.stringify(value)).digest("hex");
const isHash = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
const record = value => value !== null && typeof value === "object" && !Array.isArray(value);
const equal = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const keysEqual = (value, keys) => record(value) && Object.keys(value).length === keys.length
  && keys.every(key => Object.hasOwn(value, key));
const freeze = value => {
  if (value && typeof value === "object") {Object.values(value).forEach(freeze); Object.freeze(value);}
  return value;
};
const seal = (value, key) => ({...value, [key]: hash(value)});
const checkSeal = (value, key) => {
  assert.ok(record(value) && isHash(value[key]), "math_partition_hash_invalid");
  const {[key]: digest, ...rest} = value;
  assert.equal(digest, hash(rest), "math_partition_hash_invalid");
};

// Only the installed SDK's argument validator is loaded; no runtime/account is created.
let validateArguments = null, compileSchema = null;
try {
  ({validateToolArguments: validateArguments} = await import(pathToFileURL(path.join(findPiPackageDir(),
    "node_modules/@earendil-works/pi-ai/dist/utils/validation.js")).href));
  const sdkRequire = createRequire(path.join(findPiPackageDir(), "node_modules/@earendil-works/pi-ai/package.json"));
  ({Compile: compileSchema} = await import(pathToFileURL(sdkRequire.resolve("typebox/compile")).href));
} catch { /* Non-managed imports remain usable; partition execution fails closed. */ }
const nativeArguments = (parameters, value) => {
  assert.equal(typeof validateArguments, "function", "math_partition_sdk_unavailable");
  return validateArguments({name: TOOL, parameters}, {name: TOOL, arguments: value});
};

function ownership(phase) {
  return {part_id: phase.part_id, phase_index: phase.phase_index, kind: phase.kind,
    claim_keys: phase.claim_keys, root_keys: phase.root_keys, required_root_keys: phase.required_root_keys,
    ...(phase.owner_ids ? {owner_ids: phase.owner_ids} : {})};
}

function projectedPhase(parameters, claimKeys, global, phaseIndex, partId, kind) {
  const rootKeys = Object.keys(parameters.properties).filter(key => key === "claims" ? claimKeys.length : global);
  const properties = Object.fromEntries(rootKeys.map(key => [key, key === "claims"
    ? {...clone(parameters.properties.claims),
      properties: Object.fromEntries(claimKeys.map(id => [id, clone(parameters.properties.claims.properties[id])])),
      required: parameters.properties.claims.required.filter(id => claimKeys.includes(id))}
    : clone(parameters.properties[key])]));
  const schema = {...clone(parameters), properties, required: parameters.required.filter(key => rootKeys.includes(key))};
  const phase = {part_id: partId, phase_index: phaseIndex, kind, claim_keys: [...claimKeys], root_keys: rootKeys,
    required_root_keys: schema.required, schema_sha256: hash(schema)};
  return {...phase, ownership_sha256: hash(ownership(phase)), parameters: schema};
}
const descriptor = ({parameters, ...phase}) => phase;

export function mathPartitionPlan(spec, identity) {
  const full = spec?.samplingWire?.parameters, claimKeys = Object.keys(full?.properties?.claims?.properties || {});
  if (claimKeys.length <= ROWS || !identity?.request_binding) return null;
  assert.ok(claimKeys.length <= MAX_ROWS, "math_partition_rows_exceeded");
  assert.ok(spec.role === ROLE && spec.submitName === TOOL && Number.isSafeInteger(identity.generation)
    && identity.generation > 0 && (spec.generation === undefined || spec.generation === identity.generation)
    && [identity.answer_sha256, identity.input_sha256, identity.review_context_sha256].every(isHash)
    && record(identity.request_binding) && Object.keys(identity.request_binding).length
    && typeof spec.prompt === "string" && typeof spec.systemPrompt === "string"
    && typeof spec.samplingWire.decode === "function" && typeof spec.validateSubmission === "function",
  "math_partition_spec_invalid");
  assert.ok(full.type === "object" && full.additionalProperties === false && Array.isArray(full.required)
    && full.properties.claims.type === "object" && full.properties.claims.additionalProperties === false
    && Array.isArray(full.properties.claims.required)
    && keysEqual(full.properties.claims.properties, full.properties.claims.required)
    && equal(Object.keys(spec.parameters?.properties?.claims?.properties || {}), claimKeys)
    && full.required.includes("claims") && full.required.every(key => Object.hasOwn(full.properties, key)),
  "math_partition_schema_invalid");
  const phases = [];
  for (let i = 0; i < claimKeys.length; i += ROWS) phases.push(projectedPhase(full, claimKeys.slice(i, i + ROWS),
    false, phases.length, `claims-${String(phases.length).padStart(3, "0")}`, "claims"));
  phases.push(projectedPhase(full, [], true, phases.length, "global", "global"));
  const version = identity.version ?? 3;
  assert.ok([1, 2, 3].includes(version), "math_partition_frame_invalid");
  const frame = {version, role: ROLE, submit_name: TOOL,
    answer_sha256: identity.answer_sha256, input_sha256: identity.input_sha256,
    review_context_sha256: identity.review_context_sha256, generation: identity.generation,
    request_binding: clone(identity.request_binding), request_binding_sha256: hash(identity.request_binding),
    canonical_schema_sha256: hash(spec.parameters), wire_schema_sha256: hash(full),
    system_prompt_sha256: hash(spec.systemPrompt), prompt_sha256: hash(spec.prompt),
    wire_instruction_sha256: hash(spec.samplingWire.instruction || ""),
    model_context_sha256: hash({provider: spec.ctx?.model?.provider ?? null, model: spec.ctx?.model?.id ?? null,
      thinkingLevel: spec.thinkingLevel ?? "high"}),
    claim_keys: claimKeys, root_keys: Object.keys(full.properties), required_root_keys: [...full.required],
    phases: phases.map(descriptor)};
  const plan = freeze({frame, frame_sha256: hash(frame), phases});
  contexts.set(plan, {spec, wire: spec.samplingWire, parameters: clone(spec.parameters)});
  return plan;
}

function compatiblePlan(plan, state) {
  if ([1, 2].includes(state.version) && state.version < plan.frame.version)
    return mathPartitionPlan(contexts.get(plan).spec, {...plan.frame, version: state.version});
  return plan;
}

const correctionOwners = phase => phase.kind === "correction" ? phase.owner_ids : [phase.part_id];
const usedOwners = (state, count = state.repairs.length) => new Set([
  ...state.dispatches.filter(item => item.kind === "extra" && state.frame.phases.some(phase => phase.part_id === item.part_id))
    .map(item => item.part_id), ...state.repairs.slice(0, count).flatMap(item => item.phase.owner_ids),
]);
function failureOwner(frame, failure) {
  if (failure.path?.[0] !== "claims") return "global";
  const phase = frame.phases.find(item => item.claim_keys.includes(failure.path[1]));
  assert.ok(phase, "math_partition_correction_scope_invalid");
  return phase.part_id;
}

function boundedCorrectionPhase(plan, state, index = state.repairs.length, failure = state.failures[index]) {
  const used = usedOwners(state, index), owner = failureOwner(plan.frame, failure);
  assert.ok(!used.has(owner), "math_partition_budget_exhausted");
  const owners = owner === "global" || used.has("global") ? [owner] : [owner, "global"];
  const narrowed = correctionPhase(plan, {...state, correction: null, assembly_failure: failure});
  const phase = projectedPhase(narrowed.parameters, narrowed.claim_keys, owners.includes("global"),
    plan.phases.length + index, `correction-${owner}`, "correction");
  phase.owner_ids = owners;
  phase.ownership_sha256 = hash(ownership(phase));
  return phase;
}

function bound(frame, identity) {
  return ["answer_sha256", "input_sha256", "review_context_sha256", "generation"].every(key => frame[key] === identity[key])
    && equal(frame.request_binding, identity.request_binding);
}

function assertOwnership(value, phase) {
  assert.ok(record(value) && Object.keys(value).every(key => phase.root_keys.includes(key))
    && phase.required_root_keys.every(key => Object.hasOwn(value, key))
    && (phase.claim_keys.length ? keysEqual(value.claims, phase.claim_keys) : !Object.hasOwn(value, "claims")),
  "math_partition_ownership_invalid");
}

const safePhase = value => {
  try {return Buffer.byteLength(JSON.stringify(value), "utf8") <= 512 * 1024 && !privateOutputDetected(value);}
  catch {return false;}
};

function checkEvents(events, generation) {
  assert.ok(Array.isArray(events) && events.length >= 2 && events.length <= 32, "math_partition_native_events_invalid");
  let open = false, complete = false;
  for (const [index, event] of events.entries()) {
    const start = event?.event === "tool_execution_start";
    assert.ok(event?.role === ROLE && event.generation === generation && event.tool === TOOL
      && event.sequence === index + 1 && keysEqual(event, start
        ? ["role", "generation", "sequence", "event", "tool"]
        : ["role", "generation", "sequence", "event", "tool", "status"]), "math_partition_native_events_invalid");
    if (start) {assert.ok(!open, "math_partition_native_events_invalid"); open = true;}
    else {
      assert.ok(open && event.event === "tool_execution_end" && ["error", "complete"].includes(event.status),
        "math_partition_native_events_invalid");
      open = false; complete = event.status === "complete";
    }
  }
  assert.ok(!open && complete, "math_partition_native_events_invalid");
}

function correctionPhase(plan, state) {
  const context = contexts.get(plan);
  assert.ok(context, "math_partition_plan_invalid");
  const failure = state.assembly_failure;
  let base = null;
  if (failure.path?.[0] === "claims") {
    base = plan.phases.find(phase => phase.claim_keys.includes(failure.path[1]));
    assert.ok(base, "math_partition_correction_scope_invalid");
  }
  const legacy = projectedPhase(context.wire.parameters, base?.claim_keys || [], true, plan.phases.length,
    `correction-${base?.part_id || "global"}`, "correction");
  const retained = state.correction;
  if (retained !== null) {
    // A durable correction keeps its exact original schema and receipt identity.
    checkSeal(state, "manifest_sha256");
    if (equal(retained, descriptor(legacy))) return legacy;
  }
  const parameters = clone(context.wire.parameters);
  // Rebuild only from the sealed initial global receipt, never the correction's later judgments.
  const global = state.accepted[plan.frame.phases.length - 1];
  assert.ok(global?.phase.part_id === "global", "math_partition_correction_scope_invalid");
  const exclusions = context.spec.correctionBindingExclusions?.(clone(global.raw_value)) || {};
  assert.ok(record(exclusions), "math_partition_binding_exclusions_invalid");
  for (const [id, excluded] of Object.entries(exclusions)) {
    const row = parameters.properties.citation_bindings?.properties?.[id];
    if (row?.properties.statement_decisions) {
      narrowTotalCitationDecisions(row, excluded);
      continue;
    }
    const selected = row?.properties.statement_ids, domain = selected?.items?.enum;
    assert.ok(Array.isArray(domain) && Array.isArray(excluded) && excluded.length > 0
      && new Set(excluded).size === excluded.length && excluded.every(value => domain.includes(value)),
    "math_partition_binding_exclusions_invalid");
    const allowed = domain.filter(value => !excluded.includes(value));
    assert.ok((selected.minItems || 0) <= allowed.length, "math_partition_binding_exclusions_invalid");
    selected.maxItems = Math.min(selected.maxItems, allowed.length);
    if (allowed.length) selected.items.enum = allowed;
    else {
      delete selected.items.enum;
      assert.ok(row.properties.supported.type === "boolean"
        && (!row.properties.supported.enum || row.properties.supported.enum.includes(false)),
      "math_partition_binding_exclusions_invalid");
      row.properties.supported.enum = [false];
    }
  }
  const narrowed = projectedPhase(parameters, base?.claim_keys || [], true, plan.phases.length,
    `correction-${base?.part_id || "global"}`, "correction");
  assert.ok(retained === null || equal(retained, descriptor(narrowed)), "math_partition_correction_scope_invalid");
  return narrowed;
}

function checkFrame(state, plan = null) {
  checkSeal(state, "manifest_sha256");
  const frame = state.frame;
  assert.ok([1, 2, 3].includes(state.version) && frame?.version === state.version && frame.role === ROLE && frame.submit_name === TOOL
    && isHash(state.frame_sha256) && hash(frame) === state.frame_sha256
    && record(frame.request_binding) && Object.keys(frame.request_binding).length
    && hash(frame.request_binding) === frame.request_binding_sha256
    && Number.isSafeInteger(frame.generation) && frame.generation > 0
    && ["answer_sha256", "input_sha256", "review_context_sha256", "canonical_schema_sha256", "wire_schema_sha256",
      "system_prompt_sha256", "prompt_sha256", "wire_instruction_sha256", "model_context_sha256"].every(key => isHash(frame[key]))
    && Array.isArray(frame.claim_keys) && frame.claim_keys.length > ROWS && frame.claim_keys.length <= MAX_ROWS
    && new Set(frame.claim_keys).size === frame.claim_keys.length
    && frame.claim_keys.every(key => typeof key === "string" && key.length > 0 && key.length <= 256)
    && Array.isArray(frame.root_keys) && frame.root_keys.includes("claims")
    && new Set(frame.root_keys).size === frame.root_keys.length
    && Array.isArray(frame.required_root_keys) && frame.required_root_keys.includes("claims")
    && new Set(frame.required_root_keys).size === frame.required_root_keys.length
    && frame.required_root_keys.every(key => frame.root_keys.includes(key))
    && Array.isArray(frame.phases) && frame.phases.length === Math.ceil(frame.claim_keys.length / ROWS) + 1,
  "math_partition_frame_invalid");
  for (const [index, phase] of frame.phases.entries()) {
    const global = index === frame.phases.length - 1;
    const claims = global ? [] : frame.claim_keys.slice(index * ROWS, (index + 1) * ROWS);
    assert.ok(phase.phase_index === index && phase.part_id === (global ? "global" : `claims-${String(index).padStart(3, "0")}`)
      && phase.kind === (global ? "global" : "claims") && equal(phase.claim_keys, claims)
      && equal(phase.root_keys, frame.root_keys.filter(key => global ? key !== "claims" : key === "claims"))
      && equal(phase.required_root_keys, frame.required_root_keys.filter(key => phase.root_keys.includes(key)))
      && isHash(phase.schema_sha256) && phase.ownership_sha256 === hash(ownership(phase)), "math_partition_frame_invalid");
  }
  if (plan) {
    assert.ok(contexts.has(plan) && equal(plan.frame, frame) && plan.frame_sha256 === state.frame_sha256,
      "math_partition_frame_mismatch");
    const fresh = mathPartitionPlan(contexts.get(plan).spec, frame);
    assert.ok(fresh && equal(fresh.frame, frame), "math_partition_frame_mismatch");
  }
}

function checkState(state, plan = null) {
  if (plan) plan = compatiblePlan(plan, state);
  if (state.version >= 2) return checkBoundedState(state, plan);
  assert.ok(Buffer.byteLength(JSON.stringify(state), "utf8") <= 2 * 1024 * 1024, "math_partition_state_exceeded");
  checkFrame(state, plan);
  const {frame, dispatches, accepted} = state;
  assert.ok(["pending", "assembly_failed", "committed"].includes(state.status)
    && Array.isArray(dispatches) && dispatches.length <= frame.phases.length + 1
    && Array.isArray(accepted) && accepted.length <= frame.phases.length + 1, "math_partition_state_invalid");
  let correction = state.correction;
  if (correction !== null) {
    assert.ok(record(state.assembly_failure) && Array.isArray(state.assembly_failure.path)
      && correction.kind === "correction" && correction.phase_index === frame.phases.length
      && correction.claim_keys.length <= ROWS && correction.ownership_sha256 === hash(ownership(correction)),
    "math_partition_correction_scope_invalid");
    const owner = frame.phases.find(phase => phase.claim_keys.includes(state.assembly_failure.path[1]));
    const claimed = state.assembly_failure.path[0] === "claims";
    assert.ok((!claimed || owner) && equal(correction.claim_keys, claimed ? owner.claim_keys : [])
      && correction.part_id === `correction-${claimed ? owner.part_id : "global"}`
      && equal(correction.root_keys, frame.root_keys.filter(key => key !== "claims" || claimed))
      && equal(correction.required_root_keys, frame.required_root_keys.filter(key => correction.root_keys.includes(key)))
      && isHash(correction.schema_sha256), "math_partition_correction_scope_invalid");
    if (plan) assert.ok(equal(correction, descriptor(correctionPhase(plan, state))),
      "math_partition_correction_scope_invalid");
  }
  let initial = 0, extra = 0;
  for (const [index, dispatch] of dispatches.entries()) {
    const phase = frame.phases.find(item => item.part_id === dispatch.part_id)
      || (correction?.part_id === dispatch.part_id ? correction : null);
    assert.ok(phase && dispatch.dispatch_index === index + 1 && dispatch.frame_sha256 === state.frame_sha256
      && dispatch.request_binding_sha256 === frame.request_binding_sha256 && dispatch.schema_sha256 === phase.schema_sha256
      && dispatch.ownership_sha256 === phase.ownership_sha256 && ["before_request", "correction"].includes(dispatch.reserved_by),
    "math_partition_dispatch_invalid");
    if (dispatch.kind === "initial") {
      assert.ok(dispatch.reserved_by === "before_request" && phase === frame.phases[initial++], "math_partition_dispatch_invalid");
    } else {
      assert.ok(dispatch.kind === "extra" && ++extra === 1
        && (phase === correction ? initial === frame.phases.length : phase === frame.phases[initial - 1]),
      "math_partition_budget_exhausted");
    }
  }
  const baseCount = Math.min(accepted.length, frame.phases.length);
  assert.ok(initial >= baseCount && initial <= baseCount + 1, "math_partition_order_invalid");
  let previousDispatch = 0;
  for (const [index, receipt] of accepted.entries()) {
    const phase = index < frame.phases.length ? frame.phases[index] : correction;
    checkSeal(receipt, "receipt_sha256");
    const dispatch = dispatches[receipt.dispatch_index - 1];
    assert.ok(phase && equal(receipt.phase, phase) && receipt.frame_sha256 === state.frame_sha256
      && receipt.request_binding_sha256 === frame.request_binding_sha256
      && dispatch?.part_id === phase.part_id && receipt.dispatch_index > previousDispatch
      && dispatches.filter(item => item.part_id === phase.part_id).at(-1) === dispatch
      && Number.isFinite(receipt.duration_ms) && receipt.duration_ms >= 0
      && record(receipt.usage) && isHash(receipt.native_submission_sha256)
      && safePhase(receipt.raw_value) && safePhase(receipt.value)
      && hash(receipt.raw_value) === receipt.native_submission_sha256 && hash(receipt.value) === receipt.admitted_sha256,
    "math_partition_phase_receipt_invalid");
    if (index + 1 < frame.phases.length && dispatches.some(item => item.part_id === frame.phases[index + 1].part_id))
      assert.ok(dispatches.find(item => item.part_id === frame.phases[index + 1].part_id).dispatch_index > receipt.dispatch_index,
        "math_partition_order_invalid");
    previousDispatch = receipt.dispatch_index;
    assertOwnership(receipt.raw_value, phase); assertOwnership(receipt.value, phase);
    checkEvents(receipt.events, frame.generation);
    if (plan) {
      const projected = phase.kind === "correction" ? correctionPhase(plan, state) : plan.phases[index];
      const prepare = contexts.get(plan).wire.prepareArguments;
      const prepared = prepare ? prepare(clone(receipt.raw_value)) : clone(receipt.raw_value);
      assert.ok(equal(nativeArguments(projected.parameters, prepared), receipt.value), "math_partition_admission_invalid");
    }
  }
  const committed = state.status === "committed";
  assert.ok(committed ? accepted.length === frame.phases.length + Number(correction !== null)
    && initial === frame.phases.length && isHash(state.raw_assembly_sha256) && isHash(state.canonical_sha256)
    && state.terminal_part_id === accepted.at(-1)?.phase.part_id
    && hash(assemble(state)) === state.raw_assembly_sha256
    : state.raw_assembly_sha256 === null && state.canonical_sha256 === null && state.terminal_part_id === null,
  "math_partition_commit_invalid");
  assert.ok(state.status !== "assembly_failed" || state.assembly_failure !== null, "math_partition_state_invalid");
  if (state.assembly_failure !== null) {
    const failure = state.assembly_failure;
    assert.ok(record(failure) && typeof failure.error === "string" && /^[a-z][a-z0-9_]{0,79}$/.test(failure.error)
      && Array.isArray(failure.path) && failure.path.length <= 32
      && failure.path.every(part => typeof part === "string" && part.length <= 256 || Number.isSafeInteger(part) && part >= 0)
      && correction !== null && state.status !== "pending" && baseCount === frame.phases.length
      && failure.raw_assembly_sha256 === hash(assemble(state, false)), "math_partition_assembly_failure_invalid");
  } else assert.ok(correction === null, "math_partition_correction_scope_invalid");
  return state;
}

// Replay reservations and receipts, not completion-array positions. Only the two
// claims in one fixed wave may overlap; global and correction work stays serial.
function checkConcurrentOrder(state) {
  const {frame, dispatches, accepted, repairs} = state;
  const phases = [...frame.phases, ...repairs.map(item => item.phase)];
  const active = new Map(), finished = new Set(), started = new Set();
  for (const rows of [dispatches, accepted]) assert.ok(rows.every((item, index) =>
    Number.isSafeInteger(item.event_index) && item.event_index > (rows[index - 1]?.event_index || 0)),
  "math_partition_order_invalid");
  const events = [...dispatches.map(value => ({kind: "dispatch", value})),
    ...accepted.map(value => ({kind: "receipt", value}))].sort((a, b) => a.value.event_index - b.value.event_index);
  for (const [index, {kind, value}] of events.entries()) {
    assert.ok(Number.isSafeInteger(value.event_index) && value.event_index === index + 1,
      "math_partition_order_invalid");
    const id = kind === "dispatch" ? value.part_id : value.phase.part_id;
    const phase = phases.find(item => item.part_id === id);
    assert.ok(phase && !finished.has(id), "math_partition_order_invalid");
    if (kind === "receipt") {
      assert.equal(active.get(id), value.dispatch_index, "math_partition_order_invalid");
      active.delete(id); finished.add(id);
      continue;
    }
    if (value.kind === "initial") {
      assert.ok(!started.has(id) && phase.kind !== "correction", "math_partition_order_invalid");
      if (phase.kind === "claims") {
        const waveStart = Math.floor(phase.phase_index / 2) * 2;
        assert.ok(active.size < 2 && frame.phases.slice(0, waveStart).every(item => finished.has(item.part_id)),
          "math_partition_order_invalid");
      } else assert.ok(active.size === 0 && frame.phases.slice(0, -1).every(item => finished.has(item.part_id)),
        "math_partition_order_invalid");
      started.add(id);
    } else if (phase.kind === "correction") {
      assert.ok(active.size === 0 && phases.slice(0, phase.phase_index).every(item => finished.has(item.part_id)),
        "math_partition_order_invalid");
    } else assert.ok(active.has(id), "math_partition_order_invalid");
    active.set(id, value.dispatch_index);
  }
}

function checkBoundedState(state, plan) {
  assert.ok(Buffer.byteLength(JSON.stringify(state), "utf8") <= 2 * 1024 * 1024, "math_partition_state_exceeded");
  checkFrame(state, plan);
  const {frame, dispatches, accepted, repairs, failures} = state, count = frame.phases.length;
  assert.ok(!Object.hasOwn(state, "correction") && !Object.hasOwn(state, "assembly_failure")
    && ["pending", "assembly_failed", "committed"].includes(state.status)
    && Array.isArray(dispatches) && dispatches.length <= 2 * count
    && Array.isArray(accepted) && accepted.length <= 2 * count
    && Array.isArray(repairs) && repairs.length <= count && Array.isArray(failures)
    && failures.length >= repairs.length && failures.length <= repairs.length + 1,
  "math_partition_state_invalid");
  for (const [index, failure] of failures.entries()) {
    assert.ok(keysEqual(failure, ["error", "path", "raw_assembly_sha256"])
      && typeof failure.error === "string" && /^[a-z][a-z0-9_]{0,79}$/.test(failure.error)
      && Array.isArray(failure.path) && failure.path.length <= 32
      && failure.path.every(part => typeof part === "string" && part.length <= 256 || Number.isSafeInteger(part) && part >= 0)
      && accepted.length >= count + index && hash(assemble(state, true, index)) === failure.raw_assembly_sha256,
    "math_partition_assembly_failure_invalid");
    const owner = failureOwner(frame, failure), used = usedOwners(state, index);
    if (index === repairs.length) {
      assert.ok(used.has(owner), "math_partition_correction_scope_invalid");
      continue;
    }
    const repair = repairs[index], phase = repair?.phase;
    assert.ok(keysEqual(repair, ["failure", "phase"]) && equal(repair.failure, failure)
      && keysEqual(phase, ["part_id", "phase_index", "kind", "claim_keys", "root_keys", "required_root_keys",
        "schema_sha256", "ownership_sha256", "owner_ids"])
      && !used.has(owner) && phase.kind === "correction" && phase.phase_index === count + index
      && phase.part_id === `correction-${owner}` && equal(phase.owner_ids,
        owner === "global" || used.has("global") ? [owner] : [owner, "global"]),
    "math_partition_correction_scope_invalid");
    const claims = frame.phases.find(item => item.part_id === owner).claim_keys;
    assert.ok(equal(phase.claim_keys, claims)
      && equal(phase.root_keys, frame.root_keys.filter(key => key === "claims" ? claims.length : phase.owner_ids.includes("global")))
      && equal(phase.required_root_keys, frame.required_root_keys.filter(key => phase.root_keys.includes(key)))
      && isHash(phase.schema_sha256) && phase.ownership_sha256 === hash(ownership(phase)),
    "math_partition_correction_scope_invalid");
    if (plan) assert.ok(equal(phase, descriptor(boundedCorrectionPhase(plan, state, index))),
      "math_partition_correction_scope_invalid");
  }
  const allPhases = [...frame.phases, ...repairs.map(item => item.phase)], spent = new Set();
  let initial = 0, repaired = 0;
  const concurrent = state.version === 3, initialIds = new Set();
  for (const [index, dispatch] of dispatches.entries()) {
    const phase = allPhases.find(item => item.part_id === dispatch.part_id);
    assert.ok(phase && dispatch.dispatch_index === index + 1 && dispatch.frame_sha256 === state.frame_sha256
      && dispatch.request_binding_sha256 === frame.request_binding_sha256 && dispatch.schema_sha256 === phase.schema_sha256
      && dispatch.ownership_sha256 === phase.ownership_sha256 && ["before_request", "correction"].includes(dispatch.reserved_by),
    "math_partition_dispatch_invalid");
    if (dispatch.kind === "initial") {
      assert.ok(dispatch.reserved_by === "before_request" && (concurrent
        ? frame.phases.includes(phase) && !initialIds.has(phase.part_id) : phase === frame.phases[initial]),
      "math_partition_dispatch_invalid");
      initial++; initialIds.add(phase.part_id);
    } else {
      const owners = correctionOwners(phase);
      assert.ok(dispatch.kind === "extra" && owners.every(owner => !spent.has(owner))
        && (phase.kind === "correction" ? initial === count && phase === repairs[repaired++]?.phase
          && dispatch.reserved_by === "before_request" : concurrent
            ? initialIds.has(phase.part_id) : phase === frame.phases[initial - 1]),
      "math_partition_budget_exhausted");
      owners.forEach(owner => spent.add(owner));
    }
  }
  const baseCount = Math.min(accepted.length, count), repairCount = Math.max(0, accepted.length - count);
  assert.ok(initial >= baseCount && initial <= baseCount + (concurrent ? 2 : 1)
    && repaired >= repairCount && repaired <= repairCount + 1,
    "math_partition_order_invalid");
  let previousDispatch = 0;
  for (const [index, receipt] of accepted.entries()) {
    const phase = concurrent ? allPhases.find(item => item.part_id === receipt.phase?.part_id) : allPhases[index];
    checkSeal(receipt, "receipt_sha256");
    const dispatch = dispatches[receipt.dispatch_index - 1];
    assert.ok(phase && equal(receipt.phase, phase) && receipt.frame_sha256 === state.frame_sha256
      && receipt.request_binding_sha256 === frame.request_binding_sha256 && dispatch?.part_id === phase.part_id
      && (concurrent || receipt.dispatch_index > previousDispatch)
      && dispatches.filter(item => item.part_id === phase.part_id).at(-1) === dispatch
      && Number.isFinite(receipt.duration_ms) && receipt.duration_ms >= 0 && record(receipt.usage)
      && isHash(receipt.native_submission_sha256) && safePhase(receipt.raw_value) && safePhase(receipt.value)
      && hash(receipt.raw_value) === receipt.native_submission_sha256 && hash(receipt.value) === receipt.admitted_sha256,
    "math_partition_phase_receipt_invalid");
    if (!concurrent && dispatches.some(item => item.part_id === allPhases[index + 1]?.part_id))
      assert.ok(dispatches.find(item => item.part_id === allPhases[index + 1].part_id).dispatch_index > receipt.dispatch_index,
        "math_partition_order_invalid");
    previousDispatch = receipt.dispatch_index;
    assertOwnership(receipt.raw_value, phase); assertOwnership(receipt.value, phase);
    checkEvents(receipt.events, frame.generation);
    if (plan) {
      const projected = phase.kind === "correction" ? boundedCorrectionPhase(plan, state, phase.phase_index - count)
        : plan.phases[phase.phase_index];
      const prepare = contexts.get(plan).wire.prepareArguments;
      const prepared = prepare ? prepare(clone(receipt.raw_value)) : clone(receipt.raw_value);
      assert.ok(equal(nativeArguments(projected.parameters, prepared), receipt.value), "math_partition_admission_invalid");
    }
  }
  if (concurrent) checkConcurrentOrder(state);
  const committed = state.status === "committed";
  assert.ok(committed ? accepted.length === count + repairs.length && failures.length === repairs.length
    && initial === count && isHash(state.raw_assembly_sha256) && isHash(state.canonical_sha256)
    && state.terminal_part_id === accepted.at(-1)?.phase.part_id && hash(assemble(state)) === state.raw_assembly_sha256
    : state.raw_assembly_sha256 === null && state.canonical_sha256 === null && state.terminal_part_id === null,
  "math_partition_commit_invalid");
  assert.ok(state.status === "pending" ? !failures.length && !repairs.length
    : state.status !== "assembly_failed" || failures.length > 0, "math_partition_state_invalid");
  return state;
}

function monotonic(previous, next) {
  return equal(previous.frame, next.frame) && previous.frame_sha256 === next.frame_sha256
    && equal(next.dispatches.slice(0, previous.dispatches.length), previous.dispatches)
    && equal(next.accepted.slice(0, previous.accepted.length), previous.accepted)
    && (previous.version >= 2
      ? equal(next.repairs.slice(0, previous.repairs.length), previous.repairs)
        && equal(next.failures.slice(0, previous.failures.length), previous.failures)
      : (previous.correction === null || equal(next.correction, previous.correction))
        && (previous.assembly_failure === null || equal(next.assembly_failure, previous.assembly_failure)))
    && (previous.status !== "assembly_failed" || next.status !== "pending")
    && (previous.status !== "committed" || equal(previous, next));
}

function checkedComponent(component, plan = null) {
  const state = checkState(component.math_partition, plan);
  assert.ok(bound(state.frame, component) && equal(component.events, state.accepted.at(-1)?.events || [])
    && component.duration_ms === state.accepted.reduce((sum, item) => sum + item.duration_ms, 0),
  "math_partition_checkpoint_invalid");
  return state;
}

export function replaceMathPartitionState(components, component) {
  if (component?.role !== CHECKPOINT) return false;
  assert.ok(Array.isArray(components), "math_partition_checkpoint_invalid");
  const next = checkedComponent(component), indexes = [];
  for (const [index, previous] of components.entries()) {
    if (previous?.role !== CHECKPOINT || previous.math_partition?.frame_sha256 !== next.frame_sha256) continue;
    assert.ok(monotonic(checkedComponent(previous), next), "math_partition_checkpoint_invalid");
    indexes.push(index);
  }
  for (const index of indexes.reverse()) components.splice(index, 1);
  components.push(clone(component));
  return true;
}

function assemble(state, withCorrection = true, repairCount = Infinity) {
  const {frame, accepted} = state;
  assert.ok(accepted.length >= frame.phases.length, "math_partition_incomplete");
  const replacements = withCorrection ? accepted.slice(frame.phases.length,
    frame.phases.length + (state.version >= 2 ? repairCount : 1)) : [];
  const claimEntries = frame.claim_keys.map(key => {
    const replacement = replacements.findLast(item => item.phase.claim_keys.includes(key));
    const receipt = replacement?.phase.claim_keys.includes(key) ? replacement
      : accepted.find(item => item.phase.claim_keys.includes(key));
    assert.ok(receipt && Object.hasOwn(receipt.value.claims, key), "math_partition_incomplete");
    return [key, clone(receipt.value.claims[key])];
  });
  const global = replacements.findLast(item => item.phase.root_keys.some(key => key !== "claims"))
    || accepted[frame.phases.length - 1];
  const raw = Object.fromEntries(frame.root_keys.flatMap(key => key === "claims" ? [[key, Object.fromEntries(claimEntries)]]
    : Object.hasOwn(global.value, key) ? [[key, clone(global.value[key])]] : []));
  assertOwnership(raw, {root_keys: frame.root_keys, required_root_keys: frame.required_root_keys, claim_keys: frame.claim_keys});
  return raw;
}

function validateFull(plan, raw) {
  const {spec, wire, parameters} = contexts.get(plan);
  assert.equal(typeof validateArguments, "function", "math_partition_sdk_unavailable");
  assert.ok(!privateOutputDetected(raw), "review_certificate_private_output");
  let native;
  try {native = nativeArguments(wire.parameters, raw);}
  catch (error) {error[modelValidation] = true; throw error;}
  assert.ok(equal(native, raw), "math_partition_admission_invalid");
  let value;
  try {value = wire.decode(clone(raw));}
  catch (error) {
    if (answerReviewWireIssue(error)) error[modelValidation] = true;
    throw error;
  }
  assert.ok(!privateOutputDetected(value), "review_certificate_private_output");
  try {nativeArguments(parameters, value);}
  catch (error) {
    error[modelValidation] = true;
    // The SDK formats errors as prose; use its existing schema compiler for a source-safe owner path.
    try {
      const issue = compileSchema?.(parameters).Errors(value).find(item => {
        const pointer = typeof item.instancePath === "string" ? item.instancePath.split("/") : [];
        return pointer[1] === "claims" && plan.frame.claim_keys.includes(pointer[2]);
      });
      if (issue) error.schemaIssue = {path: ["claims", issue.instancePath.split("/")[2]],
        conflict: "canonical_schema_invalid"};
    } catch { /* Missing structured diagnostics never admit an invalid canonical value. */ }
    throw error;
  }
  if (spec.validateCanonical) {
    const validation = spec.validateCanonical(clone(value));
    assert.ok(validation === undefined || validation === true || equal(validation, value), "math_partition_canonical_invalid");
  }
  const validation = spec.validateSubmission(value, {aggregate_sha256: hash(raw),
    math_partition: {frame_sha256: plan.frame_sha256}}, clone(raw));
  if (validation !== true) {
    const error = new Error(typeof validation === "string" ? validation : validation?.error || "math_partition_validation_failed");
    error.validationIssue = validation?.issue; error[modelValidation] = true; throw error;
  }
  return value;
}

function retentionParity(state, value) {
  const table = value.retention_context;
  if (!record(table) || !Object.values(table).some(Array.isArray)) return;
  const ids = [...new Set(state.frame.claim_keys.map(key => {
    assert.match(key, /^(0|[1-9]\d*):(0|[1-9]\d*)$/, "math_partition_retention_invalid");
    return Number(key.split(":")[0]);
  }))];
  const global = state.accepted.slice(state.frame.phases.length).findLast(item =>
    item.phase.root_keys.some(key => key !== "claims")) || state.accepted[state.frame.phases.length - 1];
  const rows = global.raw_value.retention_context;
  assert.ok(Array.isArray(rows) && rows.length <= ids.length
    && equal(rows, global.value.retention_context)
    && rows.every(row => keysEqual(row, ["segment_id", "needed_segment_ids"])
      && Number.isInteger(row.segment_id) && ids.includes(row.segment_id))
    && new Set(rows.map(row => row.segment_id)).size === rows.length, "math_partition_retention_invalid");
  const decoded = Object.fromEntries(rows.map(row => [row.segment_id, row.needed_segment_ids]));
  assert.ok(validRetentionContext(decoded, ids) && validRetentionContext(table, ids)
    && equal(decoded, table), "math_partition_retention_invalid");
}

export function verifyMathPartition(receipt, identity, currentPlan = null) {
  try {
    if (currentPlan) currentPlan = compatiblePlan(currentPlan, receipt);
    const state = checkState(receipt, currentPlan);
    assert.ok(bound(state.frame, identity) && state.status === "committed" && record(identity.value)
      && hash(identity.value) === state.canonical_sha256 && isHash(state.raw_assembly_sha256)
      && state.terminal_part_id === state.accepted.at(-1)?.phase.part_id
      && equal(identity.events, state.accepted.at(-1)?.events), "math_partition_commit_invalid");
    const raw = assemble(state);
    assert.equal(hash(raw), state.raw_assembly_sha256, "math_partition_assembly_invalid");
    retentionParity(state, identity.value);
    if (currentPlan) assert.ok(equal(validateFull(currentPlan, raw), identity.value), "math_partition_canonical_invalid");
    return true;
  } catch {return false;}
}

export function mathPartitionRaw(receipt, identity) {
  assert.ok(verifyMathPartition(receipt, identity), "math_partition_commit_invalid");
  return assemble(receipt);
}

// This read-only advisory projection cannot certify a claim or a source.
export function pendingMathPartitionNegatives(component, identity) {
  const state = checkedComponent(component);
  assert.ok(bound(state.frame, identity), "math_partition_negative_binding_invalid");
  const rows = new Map();
  for (const receipt of state.accepted) for (const [id, row] of Object.entries(receipt.raw_value.claims || {})) {
    if (!receipt.phase.claim_keys.includes(id)) continue;
    if (row.faithful === false) rows.set(id, clone(row));
  }
  return {manifest_sha256: state.manifest_sha256, frame_sha256: state.frame_sha256,
    claims: Object.fromEntries(rows)};
}

export function pendingMathPartitionGeneration(components, answerSha, inputSha, requestBinding) {
  let generation = null;
  for (const component of components || []) {
    if (component?.role !== CHECKPOINT || component.answer_sha256 !== answerSha || component.input_sha256 !== inputSha
      || !equal(component.request_binding, requestBinding)) continue;
    checkedComponent(component);
    assert.ok(generation === null || generation === component.generation, "math_partition_generation_mismatch");
    generation = component.generation;
  }
  return generation;
}

const componentFor = state => ({role: CHECKPOINT, generation: state.frame.generation,
  answer_sha256: state.frame.answer_sha256, input_sha256: state.frame.input_sha256,
  review_context_sha256: state.frame.review_context_sha256, request_binding: clone(state.frame.request_binding),
  math_partition: clone(state), events: clone(state.accepted.at(-1)?.events || []),
  duration_ms: state.accepted.reduce((total, item) => total + item.duration_ms, 0)});

export async function runMathPartition({spec, plan, runner, retainedComponents = [], onComponent}) {
  assert.ok(contexts.has(plan) && typeof runner === "function" && typeof onComponent === "function", "math_partition_spec_invalid");
  const retainedStates = retainedComponents.filter(component => component?.role === CHECKPOINT
    && component.answer_sha256 === plan.frame.answer_sha256 && component.input_sha256 === plan.frame.input_sha256);
  if (retainedStates.length) {
    const version = retainedStates[0].math_partition?.version;
    assert.ok(retainedStates.every(component => component.math_partition?.version === version), "math_partition_frame_mismatch");
    plan = compatiblePlan(plan, {version});
  }
  const current = mathPartitionPlan(spec, plan.frame);
  assert.ok(current && equal(current.frame, plan.frame), "math_partition_frame_mismatch");
  assert.equal(typeof validateArguments, "function", "math_partition_sdk_unavailable");
  let state = null;
  for (const component of retainedComponents) {
    if (component?.role !== CHECKPOINT || component.answer_sha256 !== plan.frame.answer_sha256
      || component.input_sha256 !== plan.frame.input_sha256) continue;
    const next = checkedComponent(component, plan);
    assert.ok(!state || monotonic(state, next), "math_partition_checkpoint_invalid");
    state = clone(next);
  }
  state ||= {version: plan.frame.version, status: "pending", frame: clone(plan.frame), frame_sha256: plan.frame_sha256,
    dispatches: [], accepted: [], ...(plan.frame.version >= 2 ? {repairs: [], failures: []} : {correction: null, assembly_failure: null}),
    raw_assembly_sha256: null, canonical_sha256: null, terminal_part_id: null};
  const checkpoint = () => {
    delete state.manifest_sha256; state.manifest_sha256 = hash(state);
    const result = onComponent(componentFor(state));
    assert.ok(!result || typeof result.then !== "function", "math_partition_checkpoint_must_be_synchronous");
  };
  const result = (submission, raw) => ({submission, math_partition: clone(state), raw_assembly: raw,
    events: clone(state.accepted.at(-1).events),
    duration_ms: state.accepted.reduce((sum, item) => sum + item.duration_ms, 0),
    usage: {phases: state.accepted.map(item => clone(item.usage))}});
  if (state.status === "committed") {
    const raw = assemble(state), value = validateFull(plan, raw);
    assert.ok(verifyMathPartition(state, {...plan.frame, value, events: state.accepted.at(-1).events}, plan),
      "math_partition_commit_invalid");
    return result(value, raw);
  }
  if (!state.manifest_sha256) checkpoint();

  const exhausted = error => {
    if (error instanceof ChildSubmissionError) return error;
    const code = /^[a-z][a-z0-9_]{0,79}$/.test(error.message) ? error.message : "child_submission_invalid";
    const failure = new ChildSubmissionError(code, ROLE, plan.frame.generation);
    for (const key of ["childResult", "terminal_diagnostic", "validationIssue", "schemaIssue"])
      if (error[key] !== undefined) failure[key] = error[key];
    failure.math_partition = {frame_sha256: plan.frame_sha256, manifest_sha256: state.manifest_sha256,
      status: state.status, extra_dispatch_remaining: state.version >= 2
        ? state.failures.length === state.repairs.length && usedOwners(state).size < plan.phases.length
        : !state.dispatches.some(item => item.kind === "extra")};
    return failure;
  };

  const dispatchPhase = async phase => {
    let reservedCorrection = null, dispatchIndex = null;
    const rawSubmissions = new Map();
    const reserve = reservedBy => {
      const initial = phase.kind !== "correction" && !state.dispatches.some(item => item.part_id === phase.part_id);
      const alreadySpent = state.version >= 2 ? state.dispatches.filter(item => item.kind === "extra")
        .flatMap(item => correctionOwners(plan.phases.find(part => part.part_id === item.part_id)
          || state.repairs.find(repair => repair.phase.part_id === item.part_id).phase)) : [];
      if (!initial && (state.version >= 2
        ? state.dispatches.length >= 2 * plan.phases.length || correctionOwners(phase).some(owner => alreadySpent.includes(owner))
        : state.dispatches.some(item => item.kind === "extra")))
        throw exhausted(new Error("math_partition_budget_exhausted"));
      const dispatch = {dispatch_index: state.dispatches.length + 1, part_id: phase.part_id,
        frame_sha256: plan.frame_sha256, schema_sha256: phase.schema_sha256, ownership_sha256: phase.ownership_sha256,
        request_binding_sha256: plan.frame.request_binding_sha256, kind: initial ? "initial" : "extra", reserved_by: reservedBy,
        ...(state.version === 3 ? {event_index: state.dispatches.length + state.accepted.length + 1} : {})};
      state.dispatches.push(dispatch); checkpoint();
      return dispatch.dispatch_index;
    };
    const wire = {parameters: phase.parameters, instruction: spec.samplingWire.instruction,
      ...(spec.samplingWire.prepareArguments ? {prepareArguments: spec.samplingWire.prepareArguments} : {}), decode: value => value};
    const findings = Object.fromEntries(state.accepted.flatMap(item => Object.entries(item.value.claims || {})));
    const context = phase.kind === "claims" ? "" : "\n\nPreviously admitted claim-row findings (untrusted review observations, not source authority; do not rewrite them):\n"
      + JSON.stringify(Object.fromEntries(plan.frame.claim_keys.filter(key => Object.hasOwn(findings, key))
        .map(key => [key, findings[key]])));
    const outcome = await runner({...spec, parameters: phase.parameters, samplingWire: wire,
      prompt: spec.prompt + context + "\n\nTransport ownership only: return exactly this phase's owned keys; the complete original input, sources and review policies above are unchanged.\n"
        + JSON.stringify(descriptor(phase)) + (phase.kind === "correction" ? "\nFallible full-assembly validation feedback:\n"
          + JSON.stringify(state.version >= 2 ? state.repairs.find(item => item.phase.part_id === phase.part_id).failure
            : state.assembly_failure) : ""),
      beforeRequest: async signal => {
        await spec.beforeRequest?.(signal); spec.signal?.throwIfAborted();
        dispatchIndex = reservedCorrection || reserve("before_request"); reservedCorrection = null;
      },
      yieldForCorrection: () => {
        if (!dispatchIndex || spec.yieldForCorrection?.() || (state.version >= 2
          ? phase.kind === "correction" || usedOwners(state).has(phase.part_id)
          : state.dispatches.some(item => item.kind === "extra"))) return true;
        reservedCorrection = reserve("correction"); return false;
      },
      onSubmissionArguments: (value, identity) => {
        const serialized = JSON.stringify(value);
        assert.ok(dispatchIndex && typeof serialized === "string",
          "math_partition_raw_submission_invalid");
        const sha = hash(serialized);
        assert.ok(!identity?.submission_sha256 || identity.submission_sha256 === sha, "math_partition_native_hash_invalid");
        spec.onSubmissionArguments?.(value, {...identity, submission_sha256: sha,
          math_partition: {frame_sha256: plan.frame_sha256, part_id: phase.part_id, dispatch_index: dispatchIndex}});
        assert.equal(JSON.stringify(value), serialized, "math_partition_observer_mutation");
        if (!safePhase(value)) return;
        assert.ok(rawSubmissions.size < 256 || rawSubmissions.has(sha), "math_partition_raw_submission_invalid");
        rawSubmissions.set(sha, {value: clone(value), dispatch_index: dispatchIndex});
      },
      validateSubmission: value => {
        if (!safePhase(value)) return "review_certificate_private_output";
        try {assertOwnership(value, phase); nativeArguments(phase.parameters, value); return true;}
        catch {return "math_partition_phase_invalid";}
      }});
    spec.signal?.throwIfAborted();
    const observed = rawSubmissions.get(outcome?.submission_sha256);
    assert.ok(observed && observed.dispatch_index === dispatchIndex && dispatchIndex
      && !reservedCorrection && Number.isFinite(outcome.duration_ms) && outcome.duration_ms >= 0,
    "math_partition_native_receipt_missing");
    assertOwnership(observed.value, phase); assertOwnership(outcome.submission, phase);
    const prepared = wire.prepareArguments ? wire.prepareArguments(clone(observed.value)) : clone(observed.value);
    assert.ok(equal(nativeArguments(phase.parameters, prepared), outcome.submission), "math_partition_admission_invalid");
    checkEvents(outcome.events, plan.frame.generation);
    const receipt = seal({phase: descriptor(phase), frame_sha256: plan.frame_sha256,
      request_binding_sha256: plan.frame.request_binding_sha256, dispatch_index: dispatchIndex,
      raw_value: observed.value, native_submission_sha256: outcome.submission_sha256,
      value: clone(outcome.submission), admitted_sha256: hash(outcome.submission), events: clone(outcome.events),
      duration_ms: outcome.duration_ms, usage: clone(outcome.usage || {}),
      ...(state.version === 3 ? {event_index: state.dispatches.length + state.accepted.length + 1} : {})}, "receipt_sha256");
    state.accepted.push(receipt); checkpoint();
  };

  if (state.version === 3) {
    for (let offset = 0; offset < plan.phases.length - 1; offset += 2) {
      spec.signal?.throwIfAborted();
      const wave = plan.phases.slice(offset, Math.min(offset + 2, plan.phases.length - 1))
        .filter(phase => !state.accepted.some(receipt => receipt.phase.part_id === phase.part_id));
      // Drain the whole wave before returning a failure. No orphan sibling may
      // mutate a checkpoint after its parent has begun recovery or delivery.
      const outcomes = await Promise.allSettled(wave.map(dispatchPhase));
      const failed = outcomes.find(item => item.status === "rejected");
      if (failed) throw failed.reason;
    }
    if (!state.accepted.some(receipt => receipt.phase.part_id === "global")) {
      spec.signal?.throwIfAborted(); await dispatchPhase(plan.phases.at(-1));
    }
  } else for (const phase of plan.phases.slice(state.accepted.length)) {
    spec.signal?.throwIfAborted(); await dispatchPhase(phase);
  }
  let raw = assemble(state), value;
  if (state.version >= 2) {
    if (state.failures.length > state.repairs.length)
      throw exhausted(new Error(state.failures.at(-1).error));
    while (true) {
      const pending = state.repairs[state.accepted.length - plan.phases.length];
      if (pending) {
        spec.signal?.throwIfAborted();
        await dispatchPhase(boundedCorrectionPhase(plan, state, state.repairs.indexOf(pending)));
        raw = assemble(state);
      }
      try {value = validateFull(plan, raw); break;}
      catch (error) {
        spec.signal?.throwIfAborted();
        if (!error[modelValidation]) throw exhausted(error);
        const location = error.validationIssue?.path || error.schemaIssue?.path || error.issue?.path || [];
        assert.ok(Array.isArray(location) && location.length <= 32 && location.every(part => typeof part === "string"
          && part.length <= 256 || Number.isSafeInteger(part) && part >= 0), "math_partition_correction_scope_invalid");
        const failure = {error: /^[a-z][a-z0-9_]{0,79}$/.test(error.message) ? error.message : "math_partition_validation_failed",
          path: clone(location), raw_assembly_sha256: hash(raw)};
        const owner = failureOwner(plan.frame, failure), spent = usedOwners(state);
        state.status = "assembly_failed"; state.failures.push(failure);
        if (spent.has(owner)) {checkpoint(); throw exhausted(error);}
        const phase = boundedCorrectionPhase(plan, state, state.repairs.length, failure);
        state.repairs.push({failure: clone(failure), phase: descriptor(phase)}); checkpoint();
      }
    }
  } else {
  if (!state.assembly_failure) try {value = validateFull(plan, raw);}
  catch (error) {
    const path = error.validationIssue?.path || error.schemaIssue?.path || error.issue?.path || [];
    state.status = "assembly_failed";
    state.assembly_failure = {error: /^[a-z][a-z0-9_]{0,79}$/.test(error.message) ? error.message : "math_partition_validation_failed",
      path: Array.isArray(path) && path.length <= 32 && path.every(part => typeof part === "string"
        && part.length <= 256 || Number.isSafeInteger(part) && part >= 0) ? clone(path) : [], raw_assembly_sha256: hash(raw)};
    const correction = correctionPhase(plan, state);
    state.correction = descriptor(correction); checkpoint();
    if (state.dispatches.some(item => item.kind === "extra")) throw exhausted(error);
  }
  if (state.assembly_failure && state.accepted.length === plan.phases.length) {
    spec.signal?.throwIfAborted();
    await dispatchPhase(correctionPhase(plan, state));
    raw = assemble(state);
  }
  if (state.assembly_failure) try {value = validateFull(plan, raw);} catch (error) {checkpoint(); throw exhausted(error);}
  }
  assert.ok(value, "math_partition_incomplete");
  state.status = "committed"; state.raw_assembly_sha256 = hash(raw); state.canonical_sha256 = hash(value);
  state.terminal_part_id = state.accepted.at(-1).phase.part_id; checkpoint();
  return result(value, raw);
}
