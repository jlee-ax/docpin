import assert from "node:assert/strict";

const SPECIAL = new Set(["__proto__", "prototype", "constructor"]);
const record = value => value !== null && typeof value === "object" && !Array.isArray(value);

const ENTRY_NAMES = new Set(["managed", "observed", "fault"]);
const FAILURE_CODES = new Set(["ERR_ASSERTION", "EPIPE", "ERR_STREAM_DESTROYED",
  "ERR_STREAM_PREMATURE_CLOSE", "ERR_STREAM_WRITE_AFTER_END"]);
const FAILURE_LOCATIONS = ["scripts/pi_evidence_answer.mjs", "extensions/evidence-checkpoint-transport.js",
  "extensions/math-review-transport.js", "extensions/fixed-local-review.js", "extensions/answer-quality.js",
  "qa/evidence-final-quality-2026-10-14/observed_entry.mjs",
  "qa/evidence-final-quality-2026-10-14/fault_entry.mjs"]
  .map(module => [module, new URL("../" + module, import.meta.url).href]);

function entryFailure(error, entry) {
  const diagnostic = {event: "evidence_entry_failure", version: 1, entry,
    code: "evidence_entry_failed", error_type: "Error", location: null};
  try {
    const code = error?.code, stack = error?.stack;
    if (FAILURE_CODES.has(code)) diagnostic.code = code;
    for (const type of [assert.AssertionError, TypeError, SyntaxError, RangeError])
      if (error instanceof type) {diagnostic.error_type = type.name; break;}
    // Only static repository module names and coordinates may leave a private stack.
    const lines = typeof stack === "string" ? stack.slice(0, 8192).split("\n").slice(1, 33) : [];
    for (const line of lines) {
      for (const [module, url] of FAILURE_LOCATIONS) {
        const start = line.indexOf(url);
        const match = start >= 0 && /^:(\d{1,7}):(\d{1,7})\)?$/.exec(line.slice(start + url.length));
        if (match && Number(match[1]) > 0 && Number(match[2]) > 0) {
          diagnostic.location = {module, line: Number(match[1]), column: Number(match[2])};
          return diagnostic;
        }
      }
    }
  } catch { /* An unavailable private stack cannot replace the original failure. */ }
  return diagnostic;
}

export async function withEvidenceJsonlOutput(run, {entry = "managed", stdout = process.stdout,
  stderr = process.stderr} = {}) {
  assert.ok(typeof run === "function" && ENTRY_NAMES.has(entry), "evidence_output_arguments_invalid");
  let writeError = null;
  const rememberError = error => {if (error && writeError === null) writeError = error;};
  // Keep the handler through shutdown: write callbacks can precede the error event.
  stdout.on("error", rememberError);
  const emit = value => {
    if (writeError) throw writeError;
    stdout.write(JSON.stringify(value) + "\n", rememberError);
  };
  const flush = () => new Promise((resolve, reject) => {
    if (writeError) {reject(writeError); return;}
    stdout.write("", error => {
      rememberError(error);
      if (writeError) reject(writeError); else resolve();
    });
  });
  const reportFailure = error => {
    try {
      stderr.on("error", () => {});
      stderr.write(JSON.stringify(entryFailure(error, entry)) + "\n", () => {});
    } catch { /* Diagnostics must not replace the first failure. */ }
  };
  let failed = false, failure, value;
  try {value = await run({emit, flush});}
  catch (error) {failed = true; failure = error; reportFailure(error);}
  finally {
    try {await flush();}
    catch (error) {if (!failed) {failed = true; failure = error; reportFailure(error);}}
  }
  if (failed) throw failure;
  return value;
}

function snapshot(value) {
  const text = JSON.stringify(value, (key, item) => {
    assert.ok(!SPECIAL.has(key), "checkpoint_key_invalid");
    return item;
  });
  const result = JSON.parse(text);
  assert.ok(record(result), "checkpoint_object_required");
  return result;
}

// Private wire transport only; the receiver still owns identity and job validation.
export function createCheckpointEmitter(spec, emit) {
  assert.ok(record(spec?.identity) && typeof spec.input_receipt === "string"
    && typeof emit === "function", "checkpoint_emitter_arguments_invalid");
  const identity = JSON.stringify(snapshot(spec.identity)), inputReceipt = spec.input_receipt;
  let previous = new Map(), previousOrder = "", sequence = 0, emitting = false;
  return function onCheckpoint(value) {
    assert.ok(!emitting, "checkpoint_emit_reentrant");
    // Match the existing full-checkpoint JSON wire, including undefined and -0.
    value = snapshot(value);
    const order = Object.keys(value), orderText = JSON.stringify(order);
    const current = new Map(), set = Object.create(null);
    for (const key of order) {
      const text = JSON.stringify(value[key]);
      current.set(key, text);
      if (previous.get(key) !== text) set[key] = JSON.parse(text);
    }
    const remove = [...previous.keys()].filter(key => !current.has(key));
    if (sequence && !Object.keys(set).length && !remove.length && orderText === previousOrder) return;
    assert.ok(Number.isSafeInteger(sequence + 1), "checkpoint_sequence_exhausted");
    const frame = {type: "checkpoint_delta", identity: JSON.parse(identity), input_receipt: inputReceipt,
      sequence: sequence + 1, base_sequence: sequence, set, remove, order};
    emitting = true;
    try {
      const result = emit(frame);
      assert.ok(!result || typeof result.then !== "function", "checkpoint_emit_must_be_synchronous");
      previous = current; previousOrder = orderText; sequence++;
    } finally {emitting = false;}
  };
}
