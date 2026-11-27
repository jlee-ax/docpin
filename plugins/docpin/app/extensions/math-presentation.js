import fs from "node:fs";
import vm from "node:vm";
import {createHash} from "node:crypto";
import { unsafeString } from "./docpin-client.js";
import {singleDollarMathEnd} from "../assets/chat-math.js";
import {reviewPresentationLayout} from "./review-presentation.js";

const MATH_OPTIONS = Object.freeze({
  output: "htmlAndMathml",
  throwOnError: true,
  strict: "error",
  trust: false,
  maxExpand: 500,
  maxSize: 10,
});
const NOTATION_OPTIONS = Object.freeze({...MATH_OPTIONS, output: "mathml"});
const NOTATION_LIMITS = Object.freeze({statements: 256, spans: 64, bytes: 65_536, body_utf16: 256_000});
const NOTATION_PURPOSE = "Glyph/syntax observation only; no truth, source, citation or completeness approval. "
  + "Missing, rejected or truncated readings do not imply mathematical invalidity.";
const sha256 = value => createHash("sha256").update(value).digest("hex");

const MAX_COMPOSER_PARTS = 64;
export const MAX_COMPOSER_BLOCK_CHARS = 1_200;
const MAX_TEXT_PART_CHARS = MAX_COMPOSER_BLOCK_CHARS;
const MAX_MATH_SOURCE_CHARS = 4_000;
const TRUST_REQUIRED_COMMAND_PATTERN = /\\(?:href|url|includegraphics|htmlClass|htmlId|htmlStyle|htmlData)\b/;
const NESTED_DELIMITER_PATTERN = /(?:\\\(|\\\)|\\\[|\\\]|\$\$)/;
const RAW_RENDER_DELIMITER_PATTERN = /(?:\\\(|\\\[|\$\$)/;

let cachedKatex = null;
let cachedKatexSha256 = null;

function loadKatex() {
  if (cachedKatex) return cachedKatex;
  const source = fs.readFileSync(new URL("../vendor/katex/katex.min.js", import.meta.url), "utf8");
  const sandbox = { module: { exports: {} }, exports: {} };
  vm.runInNewContext(source, sandbox, { filename: "vendor/katex/katex.min.js" });
  if (typeof sandbox.module.exports?.renderToString !== "function") {
    throw new Error("composer_math_validator_unavailable");
  }
  cachedKatexSha256 = sha256(source);
  cachedKatex = sandbox.module.exports;
  return cachedKatex;
}

function validTextPart(part) {
  return (
    part
    && typeof part === "object"
    && !Array.isArray(part)
    && Object.keys(part).length === 2
    && part.type === "text"
    && typeof part.text === "string"
    && part.text.length > 0
    && part.text.length <= MAX_TEXT_PART_CHARS
    && !RAW_RENDER_DELIMITER_PATTERN.test(part.text)
  );
}

function validMathPartShape(part) {
  return (
    part
    && typeof part === "object"
    && !Array.isArray(part)
    && Object.keys(part).length === 2
    && (part.type === "inline_math" || part.type === "display_math")
    && typeof part.latex === "string"
  );
}

function renderMathSource(source, options = MATH_OPTIONS) {
  const latex = source.trim();
  if (
    !latex
    || latex.length > MAX_MATH_SOURCE_CHARS
    || TRUST_REQUIRED_COMMAND_PATTERN.test(latex)
    || NESTED_DELIMITER_PATTERN.test(latex)
  ) return null;
  try {
    return {latex, rendered: loadKatex().renderToString(latex, options)};
  } catch {
    return null;
  }
}

function validMathSource(source) {
  return renderMathSource(source)?.latex ?? null;
}

// New answer authors use the same pinned renderer and trust limits as the reader.
export function authorMathSource(source, displayMode) {
  if (typeof source !== "string" || unsafeString(source) || source.includes("[redacted]")
    || /[\r\t]/u.test(source) || (!displayMode && source.includes("\n"))
    || /\\$/u.test(source.trimEnd()) || /\n\s*\n/u.test(source)) return null;
  return renderMathSource(source, {...MATH_OPTIONS, displayMode})?.latex ?? null;
}

function needsTextBoundarySpace(result, text) {
  if (!result || !text || /\s$/u.test(result) || /^\s/u.test(text)) return false;
  if (/^[,.;:!?%)\]}…]/u.test(text)) return false;
  if (/[([{/"'“‘]$/u.test(result)) return false;
  return true;
}

function mathBoundary(result, type) {
  if (!result) return "";
  if (type === "display_math") return /\n$/u.test(result) ? "" : "\n";
  if (/\s$/u.test(result)) return "";
  return /[([{/"'“‘]$/u.test(result) ? "" : " ";
}

function* mathTextSpans(text) {
  let cursor = 0;
  while (cursor < text.length) {
    let opener = "";
    let closer = "";
    if (text.startsWith("```", cursor)) {
      const end = text.indexOf("```", cursor + 3);
      if (end < 0) break;
      cursor = end + 3;
      continue;
    }
    if (text.startsWith("$$", cursor)) {
      opener = "$$";
      closer = "$$";
    } else if (text.startsWith("\\[", cursor)) {
      opener = "\\[";
      closer = "\\]";
    } else if (text.startsWith("`", cursor)) {
      const end = text.indexOf("`", cursor + 1);
      if (end < 0 || text.slice(cursor + 1, end).includes("\n")) {
        cursor += 1;
      } else {
        cursor = end + 1;
      }
      continue;
    } else if (text.startsWith("\\(", cursor)) {
      opener = "\\(";
      closer = "\\)";
    } else if (text[cursor] === "$" && singleDollarMathEnd(text, cursor) >= 0) {
      opener = "$";
      closer = "$";
    } else {
      cursor += 1;
      continue;
    }
    const end = opener === "$" ? singleDollarMathEnd(text, cursor)
      : text.indexOf(closer, cursor + opener.length);
    yield {start: cursor + opener.length, end: end < 0 ? null : end};
    if (end < 0) return;
    cursor = end + closer.length;
  }
}

export function renderedMathTextStatus(text) {
  if (typeof text !== "string") return { valid: false, hasMath: false };
  let hasMath = false;
  for (const span of mathTextSpans(text)) {
    if (span.end === null) break;
    if (!validMathSource(text.slice(span.start, span.end))) return {valid: false, hasMath};
    hasMath = true;
  }
  return { valid: true, hasMath };
}

export function mathNotationReadings({body, statements, answerPresentationVersion, answerPresentation}) {
  if (typeof body !== "string" || !Array.isArray(statements)) {
    throw new Error("math_notation_input_invalid");
  }
  loadKatex();
  const layout = reviewPresentationLayout({body, answerPresentationVersion, answerPresentation});
  const mapped = layout !== undefined;
  const result = {version: 1, purpose: NOTATION_PURPOSE, body_sha256: sha256(body), renderer_sha256: cachedKatexSha256,
    options_sha256: sha256(JSON.stringify(mapped ? {...NOTATION_OPTIONS, displayMode: "mapped_span_type"} : NOTATION_OPTIONS)),
    limits: {...NOTATION_LIMITS},
    spans: [], rejected: [], truncated: false, truncation_reason: null};
  if (statements.length > NOTATION_LIMITS.statements) {
    return {...result, truncated: true, truncation_reason: "statement_limit"};
  }
  if (body.length > NOTATION_LIMITS.body_utf16) {
    return {...result, truncated: true, truncation_reason: "body_limit"};
  }
  let previousEnd = 0;
  const ids = new Set();
  for (const statement of statements) {
    if (!statement || typeof statement.id !== "string" || !/^[A-Za-z0-9:._-]{1,160}$/.test(statement.id)
      || unsafeString(statement.id) || ids.has(statement.id)
      || !Number.isSafeInteger(statement.start) || !Number.isSafeInteger(statement.end)
      || statement.start < previousEnd || statement.end <= statement.start || statement.end > body.length
      || typeof statement.text !== "string" || body.slice(statement.start, statement.end) !== statement.text) {
      throw new Error("math_notation_statement_invalid");
    }
    ids.add(statement.id);
    previousEnd = statement.end;
  }
  let count = 0;
  const mathSpans = mapped ? (layout?.spans ?? []).filter(row => row.type !== "inline_code")
    .map(row => ({start: row.inner_start, end: row.inner_end, outerStart: row.start, outerEnd: row.end,
      displayMode: row.type === "display_math"})) : mathTextSpans(body);
  for (const span of mathSpans) {
    if (count++ >= NOTATION_LIMITS.spans) {
      result.truncated = true;
      result.truncation_reason = "span_limit";
      break;
    }
    const end = span.end ?? body.length;
    const statement = statements.find(row => row.start <= (span.outerStart ?? span.start) && (span.outerEnd ?? end) <= row.end);
    const binding = {statement_id: statement?.id ?? null, start_utf16: span.start, end_utf16: end};
    let reason = !statement ? "statement_binding_missing" : span.end === null ? "unclosed_delimiter" : null;
    const latex = body.slice(span.start, end);
    let presentation = null;
    if (!reason && unsafeString(latex)) reason = "private_math";
    if (!reason) {
      let rendered;
      if (mapped) {
        // The verified map bounds and screens the exact TeX. No delimiter repair or trimming.
        try {rendered = loadKatex().renderToString(latex, {...NOTATION_OPTIONS, displayMode: span.displayMode});}
        catch { /* Keep the negative syntax observation. */ }
      } else rendered = renderMathSource(latex, NOTATION_OPTIONS)?.rendered;
      if (!rendered) reason = "math_invalid";
      else {
        // The pinned public renderer escapes content; omit its raw-TeX annotation, not presentation nodes.
        const open = "<semantics>", close = '<annotation encoding="application/x-tex">';
        const start = rendered.indexOf(open), end = rendered.lastIndexOf(close);
        if (start < 0 || end < start + open.length) reason = "renderer_output_invalid";
        else {
          presentation = rendered.slice(start + open.length, end);
          if (unsafeString(presentation)) reason = "private_math";
        }
      }
    }
    const rows = reason ? result.rejected : result.spans;
    rows.push(reason ? {...binding, reason} : {...binding, latex, presentation_mathml: presentation});
    if (Buffer.byteLength(JSON.stringify(result), "utf8") > NOTATION_LIMITS.bytes - 128) {
      rows.pop();
      result.truncated = true;
      result.truncation_reason = "byte_limit";
      break;
    }
  }
  return result;
}

export function composerPartParameters({maxBlockChars = MAX_COMPOSER_BLOCK_CHARS} = {}) {
  if (!Number.isSafeInteger(maxBlockChars) || maxBlockChars < 1
    || maxBlockChars > MAX_COMPOSER_PARTS * (MAX_MATH_SOURCE_CHARS + 6)) {
    throw new Error("composer_block_text_limit_invalid");
  }
  return {
    type: "array",
    description: `One block, at most ${maxBlockChars} characters after joining ALL parts, spaces and math delimiters. Split longer explanations into multiple complete blocks; do not omit requested detail. Text parts contain prose only; use typed math parts for every expression.`,
    minItems: 1,
    maxItems: MAX_COMPOSER_PARTS,
    items: {
      anyOf: [
        {
          type: "object",
          properties: {
            type: { type: "string", enum: ["text"] },
            text: { type: "string", description: "Prose only, without LaTeX delimiters. Put expressions in separate inline_math or display_math parts.", minLength: 1, maxLength: MAX_TEXT_PART_CHARS },
          },
          required: ["type", "text"],
          additionalProperties: false,
        },
        {
          type: "object",
          properties: {
            type: { type: "string", enum: ["inline_math", "display_math"] },
            latex: { type: "string", description: "Exact TeX expression only, without wrapping math delimiters; the host adds them.", minLength: 1, maxLength: MAX_MATH_SOURCE_CHARS },
          },
          required: ["type", "latex"],
          additionalProperties: false,
        },
      ],
    },
  };
}

export function normalizeComposerParts(parts) {
  if (!Array.isArray(parts) || parts.length > MAX_COMPOSER_PARTS) return parts;
  return parts.flatMap((part) => {
    if (part?.type !== "text" || typeof part.text !== "string"
      || Object.keys(part).length !== 2 || part.text.length > MAX_TEXT_PART_CHARS
      || !RAW_RENDER_DELIMITER_PATTERN.test(part.text)) return [part];
    const text = part.text;
    if (text.includes("`")) throw new Error("composer_text_contains_math_delimiters");
    const tokens = /\\\(|\\\)|\\\[|\\\]|\$\$/g;
    const result = [];
    let cursor = 0;
    let match;
    while ((match = tokens.exec(text))) {
      const opener = match[0];
      const closer = opener === "\\(" ? "\\)" : opener === "\\[" ? "\\]" : "$$";
      if (opener === "\\)" || opener === "\\]" || text[match.index - 1] === "\\") {
        throw new Error("composer_text_contains_math_delimiters");
      }
      const end = text.indexOf(closer, tokens.lastIndex);
      if (end < 0 || text[end - 1] === "\\") throw new Error("composer_text_contains_math_delimiters");
      if (match.index > cursor) result.push({ type: "text", text: text.slice(cursor, match.index) });
      result.push({ type: opener === "\\(" ? "inline_math" : "display_math",
        latex: text.slice(tokens.lastIndex, end) });
      cursor = end + closer.length;
      tokens.lastIndex = cursor;
    }
    if (cursor < text.length) result.push({ type: "text", text: text.slice(cursor) });
    return result;
  });
}

export function serializeComposerParts(parts, {maxBlockChars = MAX_COMPOSER_BLOCK_CHARS} = {}) {
  if (!Number.isSafeInteger(maxBlockChars) || maxBlockChars < 1
    || maxBlockChars > MAX_COMPOSER_PARTS * (MAX_MATH_SOURCE_CHARS + 6)) {
    throw new Error("composer_block_text_limit_invalid");
  }
  if (!Array.isArray(parts) || parts.length < 1 || parts.length > MAX_COMPOSER_PARTS) {
    throw new Error("composer_math_parts_invalid");
  }
  let result = "";
  for (const part of parts) {
    if (part?.type === "text" && typeof part.text === "string" && RAW_RENDER_DELIMITER_PATTERN.test(part.text)) {
      throw new Error("composer_text_contains_math_delimiters");
    }
    if (validTextPart(part)) {
      if (needsTextBoundarySpace(result, part.text)) result += " ";
      result += part.text;
      continue;
    }
    if (!validMathPartShape(part)) throw new Error("composer_math_parts_invalid");
    if (/[\u0000-\u001F\u007F]/.test(part.latex) || unsafeString(part.latex)
      || part.latex.includes("[redacted]")) throw new Error("composer_math_invalid");
    const latex = validMathSource(part.latex);
    if (!latex) throw new Error("composer_math_invalid");
    if (part.type === "display_math") result = result.replace(/[ \t]+$/u, "");
    result += mathBoundary(result, part.type);
    result += part.type === "display_math" ? `\\[${latex}\\]` : `\\(${latex}\\)`;
  }
  const text = result.trim();
  if (!text) throw new Error("composer_math_parts_invalid");
  if (text.length > maxBlockChars) throw new Error("composer_block_text_too_long");
  return text;
}
