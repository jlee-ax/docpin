import { createHash } from "node:crypto";

export const PROVIDER_AUTHOR_TERMINAL_BOUNDS = Object.freeze({
  events: 64, contentBlocks: 128, agentMessages: 256, publicTextBytes: 65536,
});

const stopReasons = new Set(["pending", "stop", "length", "toolUse", "error", "aborted", "deferred"]);
const rawStopReasons = new Set([...stopReasons, "completed", "incomplete", "max_output_tokens",
  "content_filter", "end_turn", "max_tokens", "stop_sequence", "tool_calls", "function_call",
  "refusal", "pause_turn", "tool_use", "failed", "cancelled", "queued", "in_progress",
  "incomplete.max_output_tokens", "incomplete.content_filter"]);
const eventTypes = new Set([
  "agent_start", "turn_start", "message_start", "message_update", "message_end",
  "turn_end", "agent_end", "agent_settled", "tool_execution_start", "tool_execution_end",
  "auto_retry_start", "auto_retry_end",
]);

function assistantReceipt(message, sourceEvent, sequence) {
  if (message?.role !== "assistant") return null;
  const blocks = Array.isArray(message.content) ? message.content : [];
  let contentValid = Array.isArray(message.content) && blocks.length <= PROVIDER_AUTHOR_TERMINAL_BOUNDS.contentBlocks;
  let textBytes = 0, nonempty = false, textBlocks = 0, thinkingBlocks = 0, toolCalls = 0;
  let parts = [];
  for (const block of blocks.slice(0, PROVIDER_AUTHOR_TERMINAL_BOUNDS.contentBlocks)) {
    if (block?.type === "text" && typeof block.text === "string") {
      textBlocks++;
      textBytes += Buffer.byteLength(block.text, "utf8");
      nonempty ||= /\S/u.test(block.text);
      if (textBytes <= PROVIDER_AUTHOR_TERMINAL_BOUNDS.publicTextBytes) parts.push(block.text);
      else parts = [];
    } else if (block?.type === "thinking" && typeof block.thinking === "string") {
      thinkingBlocks++;
    } else if (block?.type === "toolCall") {
      toolCalls++;
    } else {
      contentValid = false;
    }
  }
  const withinBound = textBytes <= PROVIDER_AUTHOR_TERMINAL_BOUNDS.publicTextBytes;
  const text = contentValid && withinBound ? parts.join("") : null;
  // Unknown reasons and every nonempty error are redacted, not copied or hashed.
  const errorMessage = message.errorMessage === undefined ? null : message.errorMessage === "" ? "" : "[redacted]";
  return { text, metadata: {
    source_event: sourceEvent, sequence,
    timestamp: Number.isSafeInteger(message.timestamp) && message.timestamp >= 0 ? message.timestamp : null,
    stopReason: stopReasons.has(message.stopReason) ? message.stopReason : message.stopReason === undefined ? null : "unknown",
    rawStopReason: rawStopReasons.has(message.rawStopReason) ? message.rawStopReason
      : message.rawStopReason === undefined ? null : "unknown",
    errorMessage, content_valid: contentValid,
    content_blocks: Math.min(blocks.length, PROVIDER_AUTHOR_TERMINAL_BOUNDS.contentBlocks),
    content_blocks_exceeded: blocks.length > PROVIDER_AUTHOR_TERMINAL_BOUNDS.contentBlocks,
    text_blocks: textBlocks, thinking_blocks: thinkingBlocks, tool_calls: toolCalls,
    public_text_nonempty: nonempty, public_text_bytes: textBytes, public_text_exceeded: !withinBound,
    public_text_sha256: text === null ? null : createHash("sha256").update(text, "utf8").digest("hex"),
    output_truncated: message.stopReason === "length",
  } };
}

function classification(receipt, toolsSeen) {
  const m = receipt?.metadata;
  if (m?.stopReason === "error") return "provider_error";
  if (m?.stopReason === "aborted") return "aborted";
  if (m?.stopReason === "toolUse" || m?.tool_calls > 0) return "tool_only_nonfinal";
  if (m?.content_valid && m.errorMessage !== "[redacted]" && ["stop", "length"].includes(m.stopReason)) {
    return m.public_text_nonempty ? "terminal_text" : "completed_empty";
  }
  return !m && toolsSeen ? "tool_only_nonfinal" : "missing_terminal";
}

/**
 * One accumulator per subscribed author prompt; feed only that session's SDK events.
 * SDK 0.80.6/0.87.1: turn_end.message and the last assistant in agent_end.messages
 * are finalized snapshots, not text deltas. Bare end events prove no empty body.
 * Classification describes observed events, not prompt settlement or review approval.
 * completed_empty means no non-whitespace public text, not zero thinking tokens.
 * Pi can synthesize error/abort messages; their underlying origin is not inferable.
 */
export class ProviderAuthorTerminal {
  #sequence = 0;
  #events = [];
  #dropped = 0;
  #counts = Object.fromEntries([...eventTypes].map(type => [type, 0]));
  #latest = null;
  #lastMessageEnd = null;
  #lastPublic = null;
  #toolsSeen = false;
  #willRetry = null;

  #record(metadata) {
    if (this.#events.length === PROVIDER_AUTHOR_TERMINAL_BOUNDS.events) {
      this.#events.shift();
      this.#dropped++;
    }
    this.#events.push(metadata);
  }

  #accept(message, sourceEvent) {
    const receipt = assistantReceipt(message, sourceEvent, this.#sequence);
    if (!receipt) return null;
    this.#latest = receipt;
    if (classification(receipt, false) === "terminal_text") {
      // Keep the first event provenance when later boundaries repeat this message.
      const prior = this.#lastPublic?.metadata;
      const next = receipt.metadata;
      if (sourceEvent === "message_end" || !prior || prior.public_text_sha256 !== next.public_text_sha256
        || prior.timestamp !== next.timestamp || prior.stopReason !== next.stopReason) this.#lastPublic = receipt;
    }
    return receipt.metadata;
  }

  /** Returns true for a relevant observation; never retains the input event. */
  observe(event) {
    this.#sequence++;
    const type = event?.type;
    if (!eventTypes.has(type)) return false;
    this.#counts[type]++;
    const row = { sequence: this.#sequence, event: type };
    if (type === "agent_start" || type === "turn_start") {
      this.#latest = null;
      this.#willRetry = null;
      if (type === "agent_start") this.#toolsSeen = false;
    } else if (type === "message_start" || type === "message_update") {
      if (event.message?.role !== "assistant") return false;
      this.#latest = null;
      // Partial events may still carry a default stopReason of "stop".
      if (type === "message_update") return true;
    } else if (type === "message_end") {
      const assistant = this.#accept(event.message, type);
      if (!assistant) return false;
      this.#lastMessageEnd = assistant;
      row.assistant = assistant;
    } else if (type === "turn_end") {
      row.shape_valid = Array.isArray(event.toolResults);
      row.tool_results = row.shape_valid ? event.toolResults.length : null;
      if (row.shape_valid) row.assistant = this.#accept(event.message, type);
    } else if (type === "agent_end") {
      row.shape_valid = Array.isArray(event.messages);
      row.messages = row.shape_valid ? event.messages.length : null;
      row.scan_exceeded = row.shape_valid && event.messages.length > PROVIDER_AUTHOR_TERMINAL_BOUNDS.agentMessages;
      this.#willRetry = typeof event.willRetry === "boolean" ? event.willRetry : null;
      row.will_retry = this.#willRetry;
      if (row.shape_valid) {
        const start = Math.max(0, event.messages.length - PROVIDER_AUTHOR_TERMINAL_BOUNDS.agentMessages);
        for (let i = event.messages.length - 1; i >= start; i--) {
          if (event.messages[i]?.role === "assistant") {
            row.assistant = this.#accept(event.messages[i], type);
            break;
          }
        }
      }
    } else if (type === "tool_execution_start" || type === "tool_execution_end") {
      this.#toolsSeen = true;
      if (type === "tool_execution_end") row.is_error = event.isError === true;
    }
    this.#record(row);
    return true;
  }

  /** Bounded JSON-safe metadata for caller persistence, with no raw event content. */
  snapshot() {
    return structuredClone({
      version: 1, classification: classification(this.#latest, this.#toolsSeen),
      events_seen: this.#sequence, dropped_event_metadata: this.#dropped,
      counts: this.#counts, tools_seen: this.#toolsSeen, will_retry: this.#willRetry,
      latest_assistant: this.#latest?.metadata ?? null,
      last_message_end: this.#lastMessageEnd,
      last_nonempty_terminal: this.#lastPublic?.metadata ?? null,
      events: this.#events,
    });
  }

  /** Exact last nonempty terminal body, even after a late error; null if absent/oversized. */
  publicText() {
    return this.#lastPublic?.text ?? null;
  }
}

/** Offline convenience; the result is the same log-safe snapshot, never raw text. */
export function classifyProviderAuthorEvents(events) {
  const accumulator = new ProviderAuthorTerminal();
  for (const event of events) accumulator.observe(event);
  return accumulator.snapshot();
}
