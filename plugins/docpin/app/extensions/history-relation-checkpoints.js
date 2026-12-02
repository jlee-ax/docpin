import { createHash, randomBytes } from "node:crypto";
import { setTimeout as delay } from "node:timers/promises";
import fs from "node:fs";
import path from "node:path";
import { findPiPackageDir } from "./source-anchored/pi-sdk-loader.js";

export const CHECKPOINT_IDENTITY_VERSION = 1;
export const MAX_CHECKPOINT_RESULT_BYTES = 262_144;
export const HISTORY_RELATION_KERNEL_DIGEST = "04e7cbb8eae33e200cf8bdcf02c9646e1585e345650977a247265a5e002e36cd";
const HEX = /^[0-9a-f]{64}$/;
const ID = /^[A-Za-z0-9._:@|/-]{1,320}$/;
const PHASE = /^[a-z][a-z0-9_:-]{0,79}$/;
const CLAIM = /^[0-9a-f]{32}$/;
const RELATION_ROLES = new Set([
  "knowledge_reconciliation_scout",
  "knowledge_relation_certifier",
  "knowledge_relation_reviewer",
  "knowledge_relation_evidence_scout",
]);

export class HistoryRelationDispatchYield extends Error {
  constructor() { super("history_relation_dispatch_yield"); }
}

// Non-checkpointable enrichment retains the current child/session while foreground work runs.
export function createHistoryEnrichmentProviderRunner({ directRunner, requestSlot, onWaiting }) {
  return async (spec) => {
    const callId = randomBytes(32).toString("hex");
    let stream = 0, mayHoldSlot = false, dispatchError = null;
    const beforeRequest = async (signal) => {
      if (dispatchError) throw dispatchError;
      try {
        if (typeof spec.beforeRequest === "function") await spec.beforeRequest(signal);
        const ordinal = stream + 1;
        while (true) {
          signal?.throwIfAborted();
          mayHoldSlot = true;
          const result = await requestSlot(stream ? "continue_dispatch" : "dispatch", callId, signal, ordinal);
          if (result?.ok !== true || result.continue !== true) throw new Error("history_provider_claim_lost");
          if (result.invalid === true) {
            mayHoldSlot = false;
            throw new Error("history_provider_dispatch_invalid");
          }
          if (result.provider_granted === true) {
            onWaiting?.(false);
            stream = ordinal;
            return;
          }
          if (result.provider_granted !== false) throw new Error("history_provider_dispatch_invalid");
          mayHoldSlot = false;
          if (result.yield === true) throw new HistoryRelationDispatchYield();
          onWaiting?.(true);
          await delay(1000, undefined, signal ? {signal} : undefined);
        }
      } catch (error) {
        dispatchError = error;
        throw error;
      }
    };
    let failure = null;
    try {
      const result = await directRunner({...spec, beforeRequest});
      if (dispatchError) throw dispatchError;
      return result;
    } catch (error) {
      failure = error;
      throw error;
    } finally {
      onWaiting?.(false);
      if (mayHoldSlot) {
        try {
          const released = await requestSlot("release", callId);
          if (released?.ok !== true || released.provider_granted !== true) throw new Error("history_provider_release_failed");
        } catch (error) { if (!failure) throw error; }
      }
    }
  };
}

function sha256(value) {
  return createHash("sha256").update(value).digest("hex");
}

function bytes(value, code) {
  if (typeof value !== "string") throw new Error(code);
  return Buffer.from(value, "utf8");
}

function digest(value, code) {
  if (typeof value !== "string" || !HEX.test(value)) throw new Error(code);
  return value;
}

function identifier(value, code, empty = false) {
  if (typeof value !== "string" || (!value && !empty) || (value && !ID.test(value))) throw new Error(code);
  return value;
}

function imageDigest(image) {
  if (
    !image || typeof image !== "object" || image.type !== "image"
    || typeof image.mimeType !== "string" || typeof image.data !== "string"
  ) throw new Error("checkpoint_image_invalid");
  return sha256(Buffer.from(JSON.stringify([image.type, image.mimeType, image.data]), "utf8"));
}

function runtimeDigest(value) {
  if (
    !value || typeof value !== "object" || Array.isArray(value)
    || !Array.isArray(value.capabilities) || value.capabilities.some((item) => typeof item !== "string")
  ) throw new Error("checkpoint_runtime_identity_invalid");
  const fields = ["package", "runtime", "provider", "model", "requested_effort", "effective_effort"];
  if (fields.some((field) => typeof value[field] !== "string" || !value[field])) {
    throw new Error("checkpoint_runtime_identity_invalid");
  }
  return sha256(Buffer.from(JSON.stringify([
    "docpin-pi-runtime", 1, value.package, value.runtime, value.provider, value.model,
    value.capabilities, value.requested_effort, value.effective_effort,
  ]), "utf8"));
}

export function createHistoryRelationCheckpointIdentity(spec, context) {
  if (!spec || typeof spec !== "object" || !context || typeof context !== "object") {
    throw new Error("checkpoint_identity_invalid");
  }
  const role = identifier(spec.role, "checkpoint_spec_invalid");
  const thinkingLevel = identifier(spec.thinkingLevel ?? "high", "checkpoint_spec_invalid");
  const submitName = identifier(spec.submitName, "checkpoint_spec_invalid");
  const systemPrompt = bytes(spec.systemPrompt, "checkpoint_spec_invalid");
  const prompt = bytes(spec.prompt, "checkpoint_spec_invalid");
  const schemaText = JSON.stringify(spec.parameters);
  if (typeof schemaText !== "string") throw new Error("checkpoint_spec_invalid");
  const schema = Buffer.from(schemaText, "utf8");
  const images = Array.isArray(spec.images) ? spec.images : [];
  if (images.length > 12) throw new Error("checkpoint_image_invalid");
  const imageDigests = images.map(imageDigest);
  const systemPromptDigest = sha256(systemPrompt);
  const promptDigest = sha256(prompt);
  const schemaDigest = sha256(schema);
  const validatorDigest = digest(context.validatorDigest, "checkpoint_identity_invalid");
  const kernelDigest = digest(context.kernelDigest, "checkpoint_identity_invalid");
  const resolvedRuntimeDigest = runtimeDigest(context.runtimeIdentity);
  const specDigest = sha256(Buffer.from(JSON.stringify([
    "docpin-structured-child-spec", 1, role, thinkingLevel, systemPromptDigest, systemPrompt.length,
    promptDigest, prompt.length, submitName, schemaDigest, schema.length, imageDigests,
  ]), "utf8"));
  const durable = {
    version: CHECKPOINT_IDENTITY_VERSION,
    job_id: identifier(context.jobId, "checkpoint_identity_invalid"),
    phase: typeof context.phase === "string" && PHASE.test(context.phase) ? context.phase : "",
    peer_identity: identifier(context.peerIdentity ?? "", "checkpoint_identity_invalid", true),
    cursor_identity: identifier(context.cursorIdentity ?? "", "checkpoint_identity_invalid", true),
    call_ordinal: context.callOrdinal,
    relation_input_epoch: context.relationInputEpoch,
    relation_universe_digest: digest(context.relationUniverseDigest, "checkpoint_identity_invalid"),
    authority_digest: digest(context.authorityDigest, "checkpoint_identity_invalid"),
    runtime_digest: resolvedRuntimeDigest,
    kernel_digest: kernelDigest,
    validator_digest: validatorDigest,
    spec_digest: specDigest,
    system_prompt_digest: systemPromptDigest,
    system_prompt_length: systemPrompt.length,
    prompt_digest: promptDigest,
    prompt_length: prompt.length,
    schema_digest: schemaDigest,
    schema_length: schema.length,
    image_digests: imageDigests,
  };
  if (
    !durable.phase
    || [durable.call_ordinal, durable.relation_input_epoch].some((item) => !Number.isSafeInteger(item) || item < 0)
  ) throw new Error("checkpoint_identity_invalid");
  const logical = [
    "docpin-history-relation-checkpoint", CHECKPOINT_IDENTITY_VERSION, durable.job_id, durable.phase,
    durable.peer_identity, durable.cursor_identity, durable.call_ordinal, durable.relation_input_epoch,
    durable.relation_universe_digest, durable.authority_digest, durable.runtime_digest, durable.kernel_digest,
    durable.validator_digest, durable.spec_digest, durable.system_prompt_digest, durable.system_prompt_length,
    durable.prompt_digest, durable.prompt_length, durable.schema_digest, durable.schema_length,
    durable.image_digests,
  ];
  return { ...durable, checkpoint_id: sha256(Buffer.from(JSON.stringify(logical), "utf8")) };
}

export function encodeValidatedCheckpointResult(submission, validateSubmission) {
  if (typeof validateSubmission !== "function" || validateSubmission(submission) !== true) {
    throw new Error("checkpoint_result_not_validated");
  }
  if (!submission || typeof submission !== "object" || Array.isArray(submission)) {
    throw new Error("checkpoint_result_invalid");
  }
  const raw = Buffer.from(JSON.stringify(submission), "utf8");
  if (raw.length > MAX_CHECKPOINT_RESULT_BYTES) throw new Error("checkpoint_result_too_large");
  return {
    result_bytes: raw.toString("base64"),
    result_digest: sha256(raw),
    result_length: raw.length,
  };
}

export function decodeValidatedCheckpointResult(result, validateSubmission) {
  if (
    !result || typeof result !== "object" || typeof result.result_bytes !== "string"
    || !HEX.test(result.result_digest) || !Number.isSafeInteger(result.result_length)
  ) throw new Error("checkpoint_result_invalid");
  const raw = Buffer.from(result.result_bytes, "base64");
  if (
    raw.toString("base64") !== result.result_bytes || raw.length !== result.result_length
    || raw.length > MAX_CHECKPOINT_RESULT_BYTES || sha256(raw) !== result.result_digest
  ) {
    throw new Error("checkpoint_result_invalid");
  }
  let submission;
  try {
    submission = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(raw));
  } catch {
    throw new Error("checkpoint_result_invalid");
  }
  if (typeof validateSubmission !== "function" || validateSubmission(submission) !== true) {
    throw new Error("checkpoint_result_not_validated");
  }
  return submission;
}

function childResultValid(value, spec) {
  const usageKeys = value?.usage && typeof value.usage === "object" && !Array.isArray(value.usage)
    ? Object.keys(value.usage).sort()
    : [];
  const modelUsage = value?.usage?.model_usage;
  const usageValid = usageKeys.length === 0 || (
    JSON.stringify(usageKeys) === JSON.stringify(["context_usage", "model_usage"])
    && modelUsage && typeof modelUsage === "object" && !Array.isArray(modelUsage)
    && JSON.stringify(Object.keys(modelUsage).sort()) === JSON.stringify(["cache_read", "input", "output"])
    && [value.usage.context_usage, modelUsage.input, modelUsage.output, modelUsage.cache_read]
      .every((item) => Number.isSafeInteger(item) && item >= 0)
  );
  if (
    !value || typeof value !== "object" || Array.isArray(value)
    || JSON.stringify(Object.keys(value).sort()) !== JSON.stringify(["duration_ms", "events", "submission", "usage"])
    || !value.submission || typeof value.submission !== "object" || Array.isArray(value.submission)
    || !Array.isArray(value.events) || value.events.length > 12
    || !usageValid
    || !Number.isSafeInteger(value.duration_ms) || value.duration_ms < 0
    || value.events.some((event) => (
      !event || typeof event !== "object" || event.role !== spec.role
      || Object.keys(event).some((key) => !["event", "generation", "role", "sequence", "status", "tool"].includes(key))
      || !Number.isSafeInteger(event.generation) || !Number.isSafeInteger(event.sequence)
      || !["tool_execution_start", "tool_execution_end"].includes(event.event)
      || event.tool !== spec.submitName
      || (event.status !== undefined && !["complete", "error"].includes(event.status))
    ))
  ) return false;
  return typeof spec.validateSubmission !== "function" || spec.validateSubmission(value.submission) === true;
}

function runtimeIdentity(spec) {
  const input = Array.isArray(spec.ctx?.model?.input) ? spec.ctx.model.input : [spec.ctx?.model?.input || "unknown"];
  const effort = typeof spec.thinkingLevel === "string" && spec.thinkingLevel ? spec.thinkingLevel : "high";
  return {
    package: (() => {
      try {
        const directory = findPiPackageDir();
        return `@earendil-works/pi-coding-agent@${JSON.parse(fs.readFileSync(path.join(directory, "package.json"), "utf8")).version}`;
      } catch { return "@earendil-works/pi-coding-agent@0.80.6"; }
    })(),
    runtime: process.version,
    provider: String(spec.ctx?.model?.provider || "unknown"),
    model: String(spec.ctx?.model?.id || "unknown"),
    capabilities: input.map(String).sort(),
    requested_effort: effort,
    effective_effort: effort,
  };
}

function replayGeneration(result, generation) {
  return {
    ...result,
    events: result.events.map((event) => ({ ...event, generation })),
  };
}

export function createHistoryRelationCheckpointRunner({ directRunner, requestCheckpoint }) {
  if (typeof directRunner !== "function" || typeof requestCheckpoint !== "function") {
    throw new Error("checkpoint_runner_invalid");
  }
  let active = null;
  return {
    begin(context) {
      if (active || !context || typeof context !== "object" || !CLAIM.test(context.claimId || "")) {
        throw new Error("checkpoint_runner_context_invalid");
      }
      active = { ...context, checkpoints: new Map() };
      return active;
    },
    end(context) {
      if (active === context) active = null;
    },
    snapshot(context) {
      if (!context || active !== context || !(context.checkpoints instanceof Map)) {
        throw new Error("checkpoint_runner_context_invalid");
      }
      const checkpointIds = [...context.checkpoints.keys()].sort();
      if (!checkpointIds.length) return null;
      return {
        identity: context.checkpoints.get(checkpointIds[0]),
        checkpoint_ids: checkpointIds,
      };
    },
    async runner(spec) {
      const context = active;
      if (!context || !RELATION_ROLES.has(spec?.role)) return directRunner(spec);
      const validateResult = (value) => childResultValid(value, spec);
      const validatorSource = typeof spec.validateSubmission === "function"
        ? Function.prototype.toString.call(spec.validateSubmission)
        : "no-validator";
      const identityContext = {
        ...context,
        validatorDigest: sha256(Buffer.from(validatorSource, "utf8")),
        kernelDigest: HISTORY_RELATION_KERNEL_DIGEST,
        runtimeIdentity: runtimeIdentity(spec),
      };
      const provisional = createHistoryRelationCheckpointIdentity(spec, { ...identityContext, callOrdinal: 0 });
      const callOrdinal = Number.parseInt(provisional.spec_digest.slice(0, 13), 16);
      const identity = createHistoryRelationCheckpointIdentity(spec, { ...identityContext, callOrdinal });
      const replay = await requestCheckpoint({ operation: "read", claim_id: context.claimId, identity }, spec.signal);
      if (!replay || replay.ok !== true || typeof replay.hit !== "boolean") throw new Error("checkpoint_read_failed");
      if (replay.hit) {
        if (replay.checkpoint_id !== identity.checkpoint_id) throw new Error("checkpoint_read_failed");
        context.checkpoints.set(identity.checkpoint_id, identity);
        return replayGeneration(decodeValidatedCheckpointResult(replay.result, validateResult), spec.generation);
      }
      let stream = 0;
      let dispatchError = null;
      const beforeRequest = async (signal) => {
        if (dispatchError) throw dispatchError;
        try {
          if (typeof spec.beforeRequest === "function") await spec.beforeRequest(signal);
          const ordinal = stream + 1;
          while (true) {
            signal?.throwIfAborted();
            const decision = await requestCheckpoint({
              operation: stream ? "continue_dispatch" : "dispatch",
              claim_id: context.claimId, identity, stream: ordinal,
            }, signal);
            if (decision?.ok !== true || decision.hit !== false) throw new Error("checkpoint_dispatch_failed");
            if (decision.invalid === true) throw new Error("checkpoint_dispatch_failed");
            if (decision.yield === true && decision.wait === undefined) throw new HistoryRelationDispatchYield();
            if (decision.yield !== undefined) throw new Error("checkpoint_dispatch_failed");
            if (decision.wait === undefined) {
              stream = ordinal;
              return;
            }
            if (decision.wait !== true || !stream) throw new Error("checkpoint_dispatch_failed");
            context.onWaiting?.(true);
            await delay(1000, undefined, signal ? {signal} : undefined);
          }
        } catch (error) {
          // A native transport retry cannot clear a denied or unconfirmed dispatch.
          dispatchError = error;
          throw error;
        } finally {
          context.onWaiting?.(false);
        }
      };
      const child = await directRunner({ ...spec, beforeRequest });
      if (dispatchError) throw dispatchError;
      // Diagnostics are process-local. Preserve the exact validated four-field wire on replay.
      const { terminal_diagnostic, ...result } = child;
      const encoded = encodeValidatedCheckpointResult(result, validateResult);
      const acknowledged = await requestCheckpoint({
        operation: "acknowledge",
        claim_id: context.claimId,
        identity,
        result: encoded,
      }, spec.signal);
      if (!acknowledged || acknowledged.ok !== true || acknowledged.checkpoint_id !== identity.checkpoint_id) {
        throw new Error("checkpoint_acknowledgment_failed");
      }
      context.checkpoints.set(identity.checkpoint_id, identity);
      return result;
    },
  };
}
