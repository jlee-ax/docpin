const MATH_OPTIONS = Object.freeze({
  output: "htmlAndMathml",
  throwOnError: true,
  strict: "error",
  trust: false,
  maxExpand: 500,
  maxSize: 10,
});

const MAX_SOURCE_CHARS = 4000;
const MAX_STAR_ESCAPE_REPAIRS = 32;
// Evidence composition permits 12 blocks of up to 64 typed parts each.
const MAX_TOKENS_PER_ANSWER = 12 * 64;
const MAX_CHARACTERS_PER_ANSWER = 16000;
const MAX_TOKENS_PER_MATH_TEXT = 32;
const MAX_CHARACTERS_PER_MATH_TEXT = 8000;
const MAX_FORMATTED_TOKENS_PER_ANSWER = 128;
// A 64 KiB accepted body holds at most 3640 citation tokens (18 bytes each).
const MAX_CITATION_TOKENS_PER_ANSWER = 4096;
const MAX_UNVERIFIED_CITATION_TOKENS_PER_ANSWER = 128;
const MAX_DOCUMENT_CITATION_IDS = 192;
const MAX_CITATION_DETAIL_BYTES = 8 * 1024 * 1024;
let citationDetailSerial = 0;
const MAX_HISTORY_CITATION_SOURCES = 8;
const MAX_EMPHASIS_TOKENS_PER_ANSWER = 128;
const MAX_TABLES_PER_ANSWER = 12;
const MAX_TABLE_COLUMNS = 12;
const MAX_TABLE_ROWS = 60;
const MAX_TABLE_CELLS_PER_ANSWER = 512;
const TRUST_REQUIRED_COMMAND_PATTERN = /\\(?:href|url|includegraphics|htmlClass|htmlId|htmlStyle|htmlData)\b/;
const CITATION_TOKEN_PATTERN = /\[(?:(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}|web-[0-9a-f]{12})\]/g;
const DOCUMENT_CITATION_ID_PATTERN = /^(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}$/;
const EVIDENCE_ID_PATTERN = /^(?:(doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-(\d{4,8})-[0-9a-f]{8}|(web)-([0-9a-f]{12}))$/;
const EVIDENCE_REFERENCE_PATTERN = /\[((?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}|web-[0-9a-f]{12})\]|((?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}|web-[0-9a-f]{12})/g;
const SVG_NAMESPACE = "http://www.w3.org/2000/svg";
const EVIDENCE_KIND_LABELS = Object.freeze({
  doc: "Document",
  pg: "Page",
  sec: "Section",
  txt: "Passage",
  tbl: "Table",
  fig: "Figure",
  cap: "Caption",
  eq: "Equation",
  ref: "Reference",
  web: "Web source",
  unk: "Evidence",
});
const EVIDENCE_KIND_TAGS = Object.freeze({
  doc: "DOC",
  pg: "PG",
  sec: "SEC",
  txt: "TXT",
  tbl: "TBL",
  fig: "FIG",
  cap: "CAP",
  eq: "EQ",
  ref: "REF",
  web: "WEB",
  unk: "?",
});

function appendSvgNode(document, parent, tagName, attributes) {
  const node = document.createElementNS(SVG_NAMESPACE, tagName);
  Object.entries(attributes).forEach(([name, value]) => node.setAttribute(name, value));
  parent.append(node);
  return node;
}

function evidenceReferenceParts(citationId) {
  const value = String(citationId || "");
  const match = EVIDENCE_ID_PATTERN.exec(value);
  if (!match) return null;
  const kind = match[1] || match[3];
  const key = kind === "web" ? match[4] : value.slice(kind.length + 1);
  return { kind, key, label: EVIDENCE_KIND_LABELS[kind] };
}

export function createDocpinGlyph(document) {
  const svg = document.createElementNS(SVG_NAMESPACE, "svg");
  svg.setAttribute("class", "docpin-evidence-glyph");
  svg.setAttribute("viewBox", "0 0 24 18");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  appendSvgNode(document, svg, "path", { class: "docpin-mark-horn", d: "M6.3 5.1 2.7 1.4l5 2.2Z" });
  appendSvgNode(document, svg, "path", { class: "docpin-mark-body", d: "M5.7 4.5h6.8c4.7 0 8 2.3 8 6s-3.3 6-8 6H8.2c-3.6 0-6.5-2.4-6.5-5.8 0-2.4 1.5-4.7 4-6.2Z" });
  appendSvgNode(document, svg, "path", { class: "docpin-mark-fin", d: "M9.3 15.8c1.3-2.7 3.3-3.7 5.8-3.3-1.2 2.6-3.2 4-5.8 3.3Z" });
  appendSvgNode(document, svg, "circle", { class: "docpin-mark-eye", cx: "6.2", cy: "8.1", r: "1" });
  return svg;
}

export function createCitationRoleGlyph(document, role) {
  const svg = createDocpinGlyph(document);
  const marks = role === "derivation_premise" ? [
    ["path", { d: "m11.6 8.3 2.7 1.6" }],
    ["circle", { cx: "10.6", cy: "7.7", r: "1.15" }],
    ["circle", { cx: "15.3", cy: "10.5", r: "1.15" }],
  ] : [
    ["path", { d: "M10.1 6.7h5.8v6.2h-5.8Zm1.4 2h3m-3 2h2" }],
  ];
  marks.forEach(([tagName, attributes]) => {
    appendSvgNode(document, svg, tagName, { class: "docpin-mark-symbol", ...attributes });
  });
  return svg;
}

function appendEvidenceGlyph(document, parent, kind) {
  const svg = createDocpinGlyph(document);
  const marks = {
    doc: [["path", { d: "M10.2 6.7h5.2v6.5h-5.2Zm1.2 2h2.8m-2.8 2h2.8" }]],
    pg: [["path", { d: "M10.2 6.7h4.1l1.3 1.3v5.2h-5.4Zm4.1 0V8h1.3" }]],
    sec: [["path", { d: "M10.1 7.4h5.6m-5.6 2.7h4.2m-4.2 2.7h5.6" }]],
    txt: [["path", { d: "M9.8 7.1h6.2v4.2h-3.2l-2.2 1.7.5-1.7H9.8Z" }]],
    tbl: [["path", { d: "M9.8 6.8h6.1v6.2H9.8Zm0 2.1h6.1m-4 0V13" }]],
    fig: [["path", { d: "M9.7 7h6.4v6H9.7Zm.9 5 1.7-1.8 1.1 1 1.2-1.5 1.5 2.3", }], ["circle", { cx: "14.5", cy: "8.5", r: ".55" }]],
    cap: [["path", { d: "M10.1 7.2h5.6M10.9 9.6h4m-3.1 2.7h2.2" }]],
    eq: [["path", { d: "M9.6 8.1h2.2m-1.1-1.1v2.2m2 .7h3.2m-3.2 2h3.2" }]],
    ref: [["path", { d: "M11.9 8.2 13 7.1a2 2 0 0 1 2.8 2.8L14.7 11m-1.9.7-1.1 1.1A2 2 0 0 1 8.9 10l1.1-1.1m1.1 2.1 2.5-2.5" }]],
    web: [["circle", { cx: "12.9", cy: "10", r: "3.3" }], ["path", { d: "M9.6 10h6.6m-3.3-3.3c1.5 1.8 1.5 4.8 0 6.6m0-6.6c-1.5 1.8-1.5 4.8 0 6.6" }]],
    unk: [["path", { d: "m12.8 6.8.8 2.1 2.1.8-2.1.8-.8 2.1-.8-2.1-2.1-.8 2.1-.8Z" }]],
  };
  (marks[kind] || marks.unk).forEach(([tagName, attributes]) => {
    appendSvgNode(document, svg, tagName, { class: "docpin-mark-symbol", ...attributes });
  });
  parent.append(svg);
  const tag = document.createElement("span");
  tag.className = "docpin-evidence-kind-tag";
  tag.setAttribute("aria-hidden", "true");
  tag.textContent = EVIDENCE_KIND_TAGS[kind] || EVIDENCE_KIND_TAGS.unk;
  parent.append(tag);
}

export function createEvidenceReference(document, citationId, { interactive = false, className = "" } = {}) {
  const parts = evidenceReferenceParts(citationId);
  if (!parts) return null;
  const node = document.createElement(interactive ? "button" : "span");
  node.className = `${className} docpin-evidence-reference`.trim();
  node.dataset.citationId = citationId;
  node.dataset.citationKind = parts.kind;
  const tooltip = `${parts.label} · ${citationId}`;
  if (interactive) node.dataset.tooltip = tooltip;
  else node.title = tooltip;
  node.setAttribute("aria-label", `${parts.label} evidence, ${citationId}`);
  if (interactive) node.type = "button";
  appendEvidenceGlyph(document, node, parts.kind);
  const key = document.createElement("span");
  key.className = "docpin-evidence-key";
  key.setAttribute("aria-hidden", "true");
  key.textContent = parts.key;
  node.append(key);
  return node;
}

export function appendEvidenceRichText(document, parent, value) {
  const text = String(value || "");
  let cursor = 0;
  for (const match of text.matchAll(EVIDENCE_REFERENCE_PATTERN)) {
    if (match.index > cursor) parent.append(document.createTextNode(text.slice(cursor, match.index)));
    const citationId = match[1] || match[2];
    parent.append(createEvidenceReference(document, citationId));
    cursor = match.index + match[0].length;
  }
  if (cursor < text.length) parent.append(document.createTextNode(text.slice(cursor)));
}

function renderMathToken(loadKatex, node, source, displayMode, fallbackText = source, onLoadFailure = () => {}, onRendered = () => {}) {
  node.textContent = fallbackText;
  node.dataset.mathOriginal = fallbackText;
  if (!source || source.length > MAX_SOURCE_CHARS || TRUST_REQUIRED_COMMAND_PATTERN.test(source)) {
    node.dataset.mathStatus = "failed";
    return;
  }
  node.dataset.mathStatus = "loading";
  loadKatex().then((katex) => {
    try {
      const options = { ...MATH_OPTIONS, displayMode };
      let latex = source;
      for (let repairs = 0; ; repairs += 1) {
        try {
          katex.render(latex, node, options);
          break;
        } catch (error) {
          // Repair only the exact unsupported star; verbatim, comments and valid macros stay intact.
          const start = error?.position;
          if (repairs >= MAX_STAR_ESCAPE_REPAIRS || error?.rawMessage !== "Undefined control sequence: \\*"
            || error?.length !== 2 || !Number.isInteger(start) || start < 0
            || latex.slice(start, start + 2) !== "\\*") throw error;
          latex = `${latex.slice(0, start)}*${latex.slice(start + 2)}`;
        }
      }
      node.dataset.mathStatus = "rendered";
      onRendered(node);
    } catch {
      node.textContent = fallbackText;
      node.dataset.mathStatus = "failed";
    }
  }, () => {
    node.textContent = fallbackText;
    node.dataset.mathStatus = "failed";
    onLoadFailure();
  });
}

function delimiterIsEscaped(text, index) {
  let slashes = 0;
  for (let cursor = index - 1; cursor >= 0 && text[cursor] === "\\"; cursor -= 1) slashes += 1;
  return slashes % 2 === 1;
}

function closingMathDelimiter(text, start, delimiter) {
  let index = text.indexOf(delimiter, start);
  while (index !== -1) {
    const isSingleDollar = delimiter === "$";
    if (!delimiterIsEscaped(text, index) && (!isSingleDollar || (text[index - 1] !== "$" && text[index + 1] !== "$"))) {
      return index;
    }
    index = text.indexOf(delimiter, index + delimiter.length);
  }
  return -1;
}

export function singleDollarMathEnd(text, start) {
  if (text[start] !== "$" || text[start - 1] === "$" || text[start + 1] === "$"
    || delimiterIsEscaped(text, start) || !text[start + 1] || /\s/.test(text[start + 1])) return -1;
  const end = closingMathDelimiter(text, start + 1, "$");
  // Tight inline boundaries avoid pairing ordinary prices; code and lines stay independent.
  if (end <= start + 1 || /\s/.test(text[end - 1]) || /[0-9]/.test(text[end + 1] || "")
    || /[\r\n`]/.test(text.slice(start + 1, end))) return -1;
  return end;
}

// Source-only typography, not equation recovery: KaTeX parses the original
// Unicode symbols. Only explicit script groups acquire TeX grouping braces.
function sourceNotationLatex(source) {
  // Bare ASCII ^ may be XOR, and _ may belong to an identifier. Require
  // mathematical Unicode or explicit TeX script braces before inferring math.
  if (!/[\u0370-\u03ff\u1d2c-\u1d6a\u2070-\u209f\u00b2\u00b3\u00b9\u2200-\u22ff]|[\^_]\{/u.test(source)
    || !/^[A-Za-z0-9\u0370-\u03ff(\[=]/u.test(source)
      && !/^[\u2200-\u22ff]/u.test(source)
    || /[=+\-\u2212\u00b7\u00d7^_]$/.test(source)) return null;
  const stack = [];
  const closers = {"(": ")", "[": "]", "{": "}"};
  for (let i = 0; i < source.length; i += 1) {
    const char = source[i];
    if (closers[char]) {
      if (char === "{" && !"^_".includes(source[i - 1] || " ")) return null;
      stack.push(closers[char]);
      if (stack.length > 16) return null;
    } else if (")]}".includes(char) && stack.pop() !== char) return null;
  }
  if (stack.length) return null;
  let latex = "";
  for (let i = 0; i < source.length; i += 1) {
    const char = source[i];
    latex += char;
    if (!"^_".includes(char)) continue;
    if (!i || /\s/.test(source[i - 1]) || !source[i + 1] || /\s/.test(source[i + 1])) return null;
    if (source[i + 1] === "{") continue;
    if (source[i + 1] === "(") {
      let end = i + 2, depth = 1;
      while (end < source.length && depth) {
        if (source[end] === "(") depth += 1;
        if (source[end] === ")") depth -= 1;
        end += 1;
      }
      const group = source.slice(i + 1, end);
      // Nested script syntax is ambiguous in undelimited text; do not guess.
      if (depth || /[\^_{}]/.test(group) || group === "()") return null;
      latex += `{${group}}`;
      i = end - 1;
    } else {
      const atom = /^(?:\d+(?:\.\d+)?|[A-Za-z\u0370-\u03ff])/u.exec(source.slice(i + 1));
      if (!atom || /[A-Za-z0-9\u0370-\u03ff]/u.test(source[i + 1 + atom[0].length] || "")) return null;
      latex += `{${atom[0]}}`;
      i += atom[0].length;
    }
  }
  return latex;
}

export function sourceNotationSpans(value) {
  const text = String(value || "");
  if (text.length > MAX_CHARACTERS_PER_MATH_TEXT) return [];
  const spans = [];
  // Words, URLs, paths, markup and code terminate a math run. Never search
  // inside a rejected token (e.g. file_x^2.txt or a bitwise code sample).
  const tokens = /`+[^`]*(?:`+|$)|<[^>\n]*(?:>|$)|[^\S\r\n]+|[\r\n]|[^\s`<]+/gu;
  const symbol = /^[\u0370-\u03ff\u1d2c-\u1d6a\u2070-\u209f\u00b2\u00b3\u00b9\u2200-\u22ff\u00b7\u00d7\u00f7=+\-^_()[\]{}]$/u;
  let start = -1, end = 0;
  const flush = () => {
    if (start < 0) return;
    const original = text.slice(start, end).trimEnd();
    const latex = sourceNotationLatex(original);
    if (latex && original.length <= MAX_SOURCE_CHARS) spans.push({start, end: start + original.length, original, latex});
    start = -1;
  };
  for (const token of text.matchAll(tokens)) {
    const raw = token[0];
    if (/^[`<]|[:/@\\#]|\.[A-Za-z]|\p{Script=Greek}{2,}/u.test(raw)) { flush(); continue; }
    for (const part of raw.matchAll(/[A-Za-z]+|\d+(?:\.\d+)?|[^\S\r\n]+|[\s\S]/gu)) {
      const value = part[0];
      const space = /^[^\S\r\n]+$/u.test(value);
      if (/^(?:[A-Za-z]|\d+(?:\.\d+)?)$/.test(value) || symbol.test(value) || space) {
        if (start < 0 && !space) start = token.index + part.index;
        end = token.index + part.index + value.length;
      } else flush();
    }
  }
  flush();
  return spans;
}

export function createMathTextRenderer({ document, loadKatex }) {
  function append(parent, value, { displayBlocks = true, literalCode = false, sourceNotation = false, onRendered = () => {} } = {}) {
    const text = String(value || "");
    let cursor = 0;
    let plainStart = 0;
    let mathTokens = 0;
    let mathCharacters = 0;
    const appendPlain = (value, reservedTokens = 0, reservedCharacters = 0) => {
      let offset = 0;
      for (const span of sourceNotation ? sourceNotationSpans(value) : []) {
        if (mathTokens >= MAX_TOKENS_PER_MATH_TEXT - reservedTokens
          || mathCharacters + span.latex.length > MAX_CHARACTERS_PER_MATH_TEXT - reservedCharacters) break;
        parent.append(document.createTextNode(value.slice(offset, span.start)));
        const node = document.createElement("span");
        node.className = "arxiv-math-inline";
        node.style.whiteSpace = "nowrap";
        node.dataset.sourceNotation = span.original;
        renderMathToken(loadKatex, node, span.latex, false, span.original, () => {}, onRendered);
        parent.append(node);
        mathTokens += 1;
        mathCharacters += span.latex.length;
        offset = span.end;
      }
      if (offset < value.length) parent.append(document.createTextNode(value.slice(offset)));
    };
    while (cursor < text.length) {
      if (literalCode && text[cursor] === "`") {
        const delimiter = /^`+/.exec(text.slice(cursor))[0];
        const end = text.indexOf(delimiter, cursor + delimiter.length);
        const codeEnd = end < 0 ? text.length : end + delimiter.length;
        appendPlain(text.slice(plainStart, cursor));
        parent.append(document.createTextNode(text.slice(cursor, codeEnd)));
        cursor = codeEnd;
        plainStart = cursor;
        continue;
      }
      let token = null;
      if (!delimiterIsEscaped(text, cursor)) {
        if (text.startsWith("$$", cursor)) token = { open: "$$", close: "$$", display: true };
        else if (text.startsWith("\\[", cursor)) token = { open: "\\[", close: "\\]", display: true };
        else if (text.startsWith("\\(", cursor)) token = { open: "\\(", close: "\\)", display: false };
        else if (text[cursor] === "$" && text[cursor + 1] !== "$" && text[cursor - 1] !== "$") {
          token = { open: "$", close: "$", display: false };
        }
      }
      if (!token) {
        cursor += 1;
        continue;
      }
      const end = literalCode && token.open === "$" ? singleDollarMathEnd(text, cursor)
        : closingMathDelimiter(text, cursor + token.open.length, token.close);
      if (end === -1) {
        cursor += token.open.length;
        continue;
      }
      const source = text.slice(cursor + token.open.length, end).trim();
      const tokenEnd = end + token.close.length;
      if (
        !source
        || mathTokens >= MAX_TOKENS_PER_MATH_TEXT
        || mathCharacters + source.length > MAX_CHARACTERS_PER_MATH_TEXT
      ) {
        cursor = tokenEnd;
        continue;
      }
      if (cursor > plainStart) appendPlain(text.slice(plainStart, cursor), 1, source.length);
      const displayMode = displayBlocks && token.display;
      const node = document.createElement(displayMode ? "div" : "span");
      node.className = displayMode ? "arxiv-math-block" : "arxiv-math-inline";
      renderMathToken(loadKatex, node, source, displayMode, text.slice(cursor, tokenEnd), () => {}, onRendered);
      parent.append(node);
      mathTokens += 1;
      mathCharacters += source.length;
      cursor = tokenEnd;
      plainStart = cursor;
    }
    if (plainStart < text.length) appendPlain(text.slice(plainStart));
  }

  return Object.freeze({ append });
}

function isFinalAssistantTurn(turn) {
  return turn?.role === "assistant" && turn.kind !== "pending" && turn.kind !== "error";
}

// Display-only grouping within one validated citation occurrence, never across sources.
export function groupCitationDetailUses(detail) {
  const groups = new Map();
  for (const use of detail.uses) {
    const key = JSON.stringify([detail.evidence_id, use.page_start ?? null, use.page_end ?? null, use.quote]);
    let group = groups.get(key);
    if (!group) {
      group = { quote: use.quote, page_start: use.page_start, page_end: use.page_end, roles: [] };
      groups.set(key, group);
    }
    let role = group.roles.find(item => item.kind === use.kind);
    if (!role) {
      role = { kind: use.kind, assertions: [] };
      group.roles.push(role);
    }
    if (use.assertion && !role.assertions.includes(use.assertion)) role.assertions.push(use.assertion);
    if (use.reason) {
      role.reasons ||= [];
      if (!role.reasons.includes(use.reason)) role.reasons.push(use.reason);
      role.explanations ||= [];
      if (!role.explanations.some(item => item.assertion === use.assertion && item.reason === use.reason)) {
        role.explanations.push({assertion: use.assertion, reason: use.reason});
      }
    }
  }
  return [...groups.values()];
}

// Read only exact final-body/source-bound presentation. No UI inference or upgrade
// of legacy source-only cards, and no additional model/provider calls.
export async function historyCitationDetailUses(turn, sourceId, evidenceId, generation, occurrence, sourceText) {
  try {
    const trace = turn?.evidenceTrace, record = trace?.answer_record, presentation = trace?.citation_explanations;
    if (trace?.mode !== 'history' || presentation?.version !== 1 || !record
      || !['reviewed_complete', 'reviewed_limited'].includes(record.delivery_status)
      || presentation.body_sha256 !== record.body_sha256
      || !Array.isArray(presentation.items) || presentation.items.length > 32
      || new TextEncoder().encode(JSON.stringify(presentation)).length > 48 * 1024) return [];
    const hash = async value => [...new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(value)))]
      .map(byte => byte.toString(16).padStart(2, '0')).join('');
    if (await hash(turn.text) !== presentation.body_sha256) return [];
    const matches = presentation.items.filter(row => row.occurrence === occurrence);
    const item = matches.length === 1 ? matches[0] : null;
    const bindings = record.blocks.flatMap(block => block.references.map(ref => ({block, ref})));
    const binding = bindings[occurrence];
    if (!item || !binding || binding.ref.source_id !== sourceId || binding.ref.evidence_id !== evidenceId
      || item.source_id !== sourceId || item.evidence_id !== evidenceId || item.generation !== generation
      || record.source_generations[sourceId] !== generation || await hash(sourceText) !== item.source_text_sha256
      || !Array.isArray(item.uses) || item.uses.length > 4) return [];
    const characters = [...turn.text], result = [];
    for (const use of item.uses) {
      const span = use.assertion_range;
      if (!['direct_fact', 'derivation_premise'].includes(use.kind)
        || !Array.isArray(span) || span.length !== 2 || !span.every(Number.isSafeInteger)
        || span[0] < binding.block.start || span[1] < 1 || span[1] > 1200
        || span[0] + span[1] > binding.block.end
        || typeof use.quote !== 'string' || !use.quote.trim() || [...use.quote].length > 1600
        || !sourceText.includes(use.quote) || typeof use.reason !== 'string' || !use.reason.trim()
        || [...use.reason].length > 240) continue;
      result.push({kind: use.kind, quote: use.quote, reason: use.reason,
        assertion: characters.slice(span[0], span[0] + span[1]).join('')});
    }
    return result;
  } catch { return []; }
}

export function createChatMathRenderer({ document, loadKatex }) {
  const finalAnswerNodeCache = new Map();
  const detailMath = createMathTextRenderer({ document, loadKatex });
  let openCitationDetail = null;

  function citationDetails(turn, permissions) {
    const trace = turn?.evidenceTrace;
    const result = new Map();
    if (trace?.mode !== "evidence" || !/^[0-9a-f]{64}$/.test(trace.citation_details_body_sha256 || "")
      || !Array.isArray(trace.citation_details)) return result;
    const markers = [...String(turn.text || "").matchAll(CITATION_TOKEN_PATTERN)].map(match => match[0].slice(1, -1));
    const quotes = trace.citation_detail_quotes || [];
    if (!Array.isArray(quotes) || quotes.length > MAX_DOCUMENT_CITATION_IDS * 4
      || new TextEncoder().encode(JSON.stringify({citation_details: trace.citation_details,
        citation_detail_quotes: quotes})).length > MAX_CITATION_DETAIL_BYTES) return result;
    const characters = [...String(turn.text || "")];
    for (const item of trace.citation_details.slice(0, MAX_DOCUMENT_CITATION_IDS)) {
      if (!Number.isSafeInteger(item?.occurrence) || item.occurrence < 0 || result.has(item.occurrence)
        || markers[item.occurrence] !== item.evidence_id || !permissions.authorizedIds.has(item.evidence_id)
        || !Array.isArray(item.uses)) continue;
      const detail = { occurrence: item.occurrence, evidence_id: item.evidence_id, uses: [] };
      for (const rawUse of item.uses.slice(0, 4)) {
        if (!rawUse || typeof rawUse !== "object") continue;
        const use = { ...rawUse };
        if (Object.hasOwn(use, "quote_ref")) {
          if (Object.hasOwn(use, "quote") || !Number.isSafeInteger(use.quote_ref)
            || use.quote_ref < 0 || use.quote_ref >= quotes.length) continue;
          use.quote = quotes[use.quote_ref];
        }
        if (Object.hasOwn(use, "assertion_range")) {
          const span = use.assertion_range;
          if (Object.hasOwn(use, "assertion") || !Array.isArray(span) || span.length !== 2
            || !span.every(Number.isSafeInteger) || span[0] < 0 || span[1] <= 0 || span[1] > 1600
            || span[0] + span[1] > characters.length) continue;
          use.assertion = characters.slice(span[0], span[0] + span[1]).join("");
        }
        if (!["direct_fact", "derivation_premise"].includes(use?.kind) || typeof use.quote !== "string"
          || !use.quote.trim() || [...use.quote].length > 1600) continue;
        const selected = { kind: use.kind, quote: use.quote };
        if (use.assertion != null) {
          if (typeof use.assertion !== "string" || !use.assertion.trim() || [...use.assertion].length > 1600
            || !String(turn.text || "").includes(use.assertion)) continue;
          selected.assertion = use.assertion;
        }
        if (use.page_start != null || use.page_end != null) {
          if (!Number.isInteger(use.page_start) || !Number.isInteger(use.page_end)
            || use.page_start < 1 || use.page_start > use.page_end || use.page_end > 10000) continue;
          selected.page_start = use.page_start;
          selected.page_end = use.page_end;
        }
        detail.uses.push(selected);
      }
      if (!detail.uses.length) continue;
      result.set(item.occurrence, detail);
    }
    return result;
  }

  function citationSourceUrl(trace, id) {
    const source = Array.isArray(trace?.external_sources) ? trace.external_sources.slice(0, 3).find(item => item?.id === id) : null;
    if (!source || !Array.isArray(trace.external_citation_ids) || !trace.external_citation_ids.includes(id)) return "";
    try {
      const url = new URL(source.url);
      return ["http:", "https:"].includes(url.protocol) && !url.username && !url.password && !url.search && !url.hash
        ? url.href : "";
    } catch { return ""; }
  }

  function attachCitationDetail(button, detail, sourceUrl, loadDetail) {
    let restoringFocus = false;
    let hoverTimer = null;
    let leaveTimer = null;
    const cancelLeave = () => { clearTimeout(leaveTimer); leaveTimer = null; };
    const cancelHover = () => { clearTimeout(hoverTimer); hoverTimer = null; };
    const scheduleLeave = () => {
      cancelHover();
      cancelLeave();
      // Bridge the gap between the citation and its scrollable source card.
      leaveTimer = setTimeout(() => {
        const opened = openCitationDetail;
        if (opened?.button !== button) return;
        const popup = opened.popup, active = document.activeElement;
        const selection = document.defaultView.getSelection?.();
        if (button.matches(":hover") || popup.matches(":hover")
          || button === active || popup.contains(active)
          || (selection && !selection.isCollapsed && popup.contains(selection.anchorNode))) return;
        opened.close();
      }, 250);
    };
    button.removeAttribute("data-tooltip");
    button.dataset.citationOccurrence = String(detail.occurrence);
    button.setAttribute("aria-expanded", "false");
    const show = () => {
      cancelHover();
      cancelLeave();
      if (restoringFocus || !button.isConnected) return;
      if (openCitationDetail?.button === button) return;
      openCitationDetail?.close();
      const popup = document.createElement("div");
      popup.className = "chat-citation-detail";
      popup.dataset.citationKind = button.dataset.citationKind;
      popup.id = `docpin-citation-detail-${++citationDetailSerial}`;
      popup.setAttribute("popover", "manual");
      popup.setAttribute("role", "region");
      popup.setAttribute("aria-label", "Citation detail");
      const surface = document.createElement("div");
      surface.className = "chat-citation-detail-surface";
      surface.tabIndex = 0;
      popup.append(surface);
      const positionMath = node => {
        // KaTeX italic corrections protrude beyond a shrink-wrapped inline box.
        node.style.paddingInlineEnd = "0.25em";
        node.style.boxSizing = "border-box";
        position();
      };
      const renderDetail = value => {
        surface.replaceChildren();
        if (value.sourceName) {
          const name = document.createElement("p");
          name.className = "chat-citation-assertion";
          name.textContent = value.sourceName;
          surface.append(name);
        }
        for (const group of groupCitationDetailUses(value)) {
          const entry = document.createElement("div");
          entry.className = "chat-citation-use";
          for (const role of group.roles) {
            const binding = document.createElement("div");
            binding.className = "chat-citation-role";
            const label = document.createElement("strong");
            label.className = "chat-citation-role-title";
            const title = document.createElement("span");
            title.textContent = role.kind === "source_excerpt" ? "Source excerpt"
              : role.kind === "derivation_premise" ? "Derivation premise" : "Direct source";
            label.append(createCitationRoleGlyph(document, role.kind), title);
            binding.append(label);
            const explanations = role.explanations || role.assertions.map(assertion => ({assertion}));
            for (const item of explanations) {
              const assertion = document.createElement("p");
              assertion.className = "chat-citation-assertion";
              detailMath.append(assertion, item.assertion || '', {literalCode: true, onRendered: positionMath});
              binding.append(assertion);
              if (item.reason) {
                const reason = document.createElement('p');
                reason.className = 'chat-citation-reason';
                detailMath.append(reason, item.reason, {literalCode: true, onRendered: positionMath});
                binding.append(reason);
              }
            }
            entry.append(binding);
          }
          if (group.page_start != null) {
            const pages = document.createElement("span");
            pages.className = "chat-citation-pages";
            pages.textContent = group.page_start === group.page_end ? `p. ${group.page_start}` : `pp. ${group.page_start}-${group.page_end}`;
            entry.append(pages);
          }
          if (group.quote.trim()) {
            const quote = document.createElement("blockquote");
            detailMath.append(quote, group.quote, {literalCode: true, sourceNotation: true, onRendered: positionMath});
            entry.append(quote);
          }
          surface.append(entry);
        }
        if (value.notice) {
          const notice = document.createElement("p");
          notice.textContent = value.notice;
          surface.append(notice);
        }
        if (sourceUrl) {
          const link = document.createElement("a");
          link.href = sourceUrl;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          link.referrerPolicy = "no-referrer";
          link.textContent = "Open source";
          surface.append(link);
        }
      };
      const view = document.defaultView;
      let placement = null;
      const position = () => {
        if (!button.isConnected) { close(); return; }
        const anchor = button.getBoundingClientRect();
        if (!anchor.width || !anchor.height) { close(); return; }
        const below = Math.max(0, view.innerHeight - anchor.bottom - 18);
        const above = Math.max(0, anchor.top - 18);
        const desiredHeight = popup.hasAttribute("aria-busy") ? 480 : Math.min(480, surface.scrollHeight + 2);
        let placeBelow = below >= desiredHeight || below >= above;
        // Loading text must not choose a side that flips when its source arrives.
        if (placement) {
          const available = placement === "below" ? below : above;
          const opposite = placement === "below" ? above : below;
          if (available >= desiredHeight || available >= opposite) placeBelow = placement === "below";
        }
        placement = placeBelow ? "below" : "above";
        popup.dataset.placement = placeBelow ? "below" : "above";
        // Keep the trigger exposed so a tall hover card cannot trap citation switching.
        popup.style.maxHeight = `${Math.min(480, placeBelow ? below : above)}px`;
        const bounds = popup.getBoundingClientRect();
        const viewportWidth = document.documentElement?.clientWidth || view.innerWidth;
        popup.style.left = `${Math.max(12, Math.min(anchor.left, viewportWidth - bounds.width - 12))}px`;
        const top = placeBelow ? anchor.bottom + 6 : anchor.top - bounds.height - 6;
        popup.style.top = `${Math.max(12, Math.min(top, view.innerHeight - bounds.height - 12))}px`;
      };
      const outside = event => {
        if (!button.contains(event.target) && !popup.contains(event.target)) close();
      };
      const escape = event => {
        if (event.key !== "Escape") return;
        event.preventDefault();
        const returnFocus = popup.contains(document.activeElement);
        close();
        if (returnFocus) {
          restoringFocus = true;
          button.focus({ preventScroll: true });
          restoringFocus = false;
        }
      };
      const copy = event => {
        const selection = view.getSelection?.();
        if (!event.clipboardData || !selection?.rangeCount || selection.isCollapsed) return;
        const range = selection.getRangeAt(0).cloneRange();
        if (!popup.contains(range.startContainer) || !popup.contains(range.endContainer)) return;
        const parent = node => node.nodeType === 1 ? node : node.parentElement;
        const quote = parent(range.startContainer)?.closest?.("blockquote");
        if (!quote || quote !== parent(range.endContainer)?.closest?.("blockquote")) return;
        // A selected equation is atomic. Copy its exact source, not KaTeX's
        // duplicated visual/MathML text or our display-only grouping braces.
        const mathOwner = node => parent(node)?.closest?.("[data-math-original]");
        const startMath = mathOwner(range.startContainer), endMath = mathOwner(range.endContainer);
        if (startMath) range.setStartBefore(startMath);
        if (endMath) range.setEndAfter(endMath);
        const fragment = range.cloneContents();
        const html = document.createElement("div");
        html.append(fragment.cloneNode(true));
        fragment.querySelectorAll("[data-math-original]").forEach(node => {
          node.replaceWith(document.createTextNode(node.dataset.mathOriginal));
        });
        event.clipboardData.setData("text/plain", fragment.textContent);
        event.clipboardData.setData("text/html", html.innerHTML);
        event.preventDefault();
      };
      const close = () => {
        cancelHover();
        cancelLeave();
        popup.remove();
        button.setAttribute("aria-expanded", "false");
        button.removeAttribute("aria-controls");
        button.removeAttribute("aria-describedby");
        document.removeEventListener("pointerdown", outside, true);
        document.removeEventListener("focusin", outside);
        document.removeEventListener("keydown", escape);
        document.removeEventListener("copy", copy);
        document.removeEventListener("scroll", position, true);
        view.removeEventListener("resize", position);
        if (openCitationDetail?.button === button) openCitationDetail = null;
      };
      openCitationDetail = { button, popup, close };
      popup.addEventListener("pointerenter", cancelLeave);
      popup.addEventListener("pointerleave", scheduleLeave);
      popup.addEventListener("focusin", cancelLeave);
      popup.addEventListener("focusout", scheduleLeave);
      document.body.append(popup);
      popup.showPopover?.();
      button.setAttribute("aria-expanded", "true");
      button.setAttribute("aria-controls", popup.id);
      button.setAttribute("aria-describedby", popup.id);
      document.addEventListener("pointerdown", outside, true);
      document.addEventListener("focusin", outside);
      document.addEventListener("keydown", escape);
      document.addEventListener("copy", copy);
      document.addEventListener("scroll", position, true);
      view.addEventListener("resize", position);
      if (loadDetail) {
        surface.textContent = "Loading source...";
        popup.setAttribute("aria-busy", "true");
        position();
        Promise.resolve().then(loadDetail).then(value => {
          if (openCitationDetail?.button !== button || !popup.isConnected) return;
          popup.removeAttribute("aria-busy");
          renderDetail(value);
          position();
        }).catch(() => {
          if (openCitationDetail?.button !== button || !popup.isConnected) return;
          popup.removeAttribute("aria-busy");
          surface.textContent = "This source excerpt is unavailable. Reopen the citation to retry.";
          position();
        });
      } else {
        renderDetail(detail);
        position();
      }
    };
    button.addEventListener("pointerenter", event => {
      if (event.pointerType === "touch") return;
      cancelLeave();
      cancelHover();
      hoverTimer = setTimeout(show, 200);
    });
    button.addEventListener("pointerleave", scheduleLeave);
    button.addEventListener("focusout", scheduleLeave);
    button.addEventListener("keydown", event => {
      if (event.key === "Escape") cancelHover();
    });
    button.addEventListener("focus", show);
    button.addEventListener("click", show);
  }
  const releasedMath = new WeakSet();
  const mathScrollOwners = new WeakMap();
  const updateMathScroll = node => {
    const overflowing = node.clientWidth > 0 && node.scrollWidth > node.clientWidth + 1;
    node.dataset.mathOverflow = String(overflowing);
    if (overflowing) {
      node.setAttribute("tabindex", "0");
      node.setAttribute("role", "group");
      node.setAttribute("aria-label", "Scrollable equation");
    } else {
      node.removeAttribute("tabindex");
      node.removeAttribute("role");
      node.removeAttribute("aria-label");
    }
  };
  const ResizeObserver = document.defaultView?.ResizeObserver;
  const mathResizeObserver = ResizeObserver
    ? new ResizeObserver(entries => entries.forEach(({target}) => {
      const node = mathScrollOwners.get(target);
      if (node?.isConnected && !releasedMath.has(node)) updateMathScroll(node);
    })) : null;
  const observeMath = node => {
    if (!mathResizeObserver || releasedMath.has(node)) return;
    // Font loading can resize the formula content without resizing its wrapper.
    [node, ...node.querySelectorAll(".base,.tag")].forEach(target => {
      mathScrollOwners.set(target, node);
      mathResizeObserver.observe(target);
    });
    updateMathScroll(node);
  };
  const releaseMath = node => node?.querySelectorAll(".chat-math-inline,.chat-math-block")
    .forEach(math => {
      releasedMath.add(math);
      [math, ...math.querySelectorAll(".base,.tag")].forEach(target => {
        mathResizeObserver?.unobserve(target);
        mathScrollOwners.delete(target);
      });
    });

  function citationPermissions(turn) {
    const trace = turn?.evidenceTrace;
    if (!['evidence', 'history'].includes(trace?.mode) || !Array.isArray(trace.citation_ids)) {
      return { authorizedIds: new Set(), interactiveIds: new Set() };
    }
    const documentLimit = MAX_DOCUMENT_CITATION_IDS * (trace.mode === 'history' ? MAX_HISTORY_CITATION_SOURCES : 1);
    const external = Array.isArray(trace.external_citation_ids) ? trace.external_citation_ids : [];
    const historyMap = Array.isArray(trace.citation_map) ? trace.citation_map : [];
    if (trace.citation_ids.length > documentLimit || external.length > 3
      || (trace.mode === 'history' && (historyMap.length > MAX_HISTORY_CITATION_SOURCES
        || historyMap.some(entry => Array.isArray(entry?.evidence_ids) && entry.evidence_ids.length > MAX_DOCUMENT_CITATION_IDS)))) {
      return { authorizedIds: new Set(), interactiveIds: new Set() };
    }
    const documentIds = trace.citation_ids.slice(0, documentLimit)
      .filter(id => typeof id === "string" && DOCUMENT_CITATION_ID_PATTERN.test(id));
    const externalIds = external.filter(id => typeof id === "string" && /^web-[0-9a-f]{12}$/.test(id));
    const historySourcesById = new Map();
    if (trace.mode === 'history') {
      for (const entry of historyMap) {
        if (typeof entry?.source_id !== 'string') continue;
        for (const id of (Array.isArray(entry.evidence_ids) ? entry.evidence_ids : []).slice(0, MAX_DOCUMENT_CITATION_IDS)) {
          if (!historySourcesById.has(id)) historySourcesById.set(id, new Set());
          historySourcesById.get(id).add(entry.source_id);
        }
      }
    }
    return {
      authorizedIds: new Set([...documentIds, ...externalIds]),
      interactiveIds: new Set(documentIds.filter(id => trace.mode !== 'history' || historySourcesById.get(id)?.size === 1)),
    };
  }

  function createFormatBudget() {
    return {
      mathTokens: 0,
      mathCharacters: 0,
      formattedTokens: 0,
      citationTokens: 0,
      // Count every raw marker, including markers inside code and math.
      citationOccurrence: 0,
      unverifiedCitationTokens: 0,
      emphasisTokens: 0,
      tables: 0,
      tableCells: 0,
    };
  }

  function findStrongEnd(text, start) {
    const marker = text.slice(start, start + 2);
    let cursor = start + 2;
    while (cursor < text.length) {
      if (text[cursor] === "\n" || text[cursor] === "\r"
        || text.startsWith("```", cursor) || text.startsWith("$$", cursor)
        || text.startsWith("\\[", cursor)) return -1;
      if (text.startsWith(marker, cursor)) return cursor > start + 2 ? cursor : -1;
      if (text[cursor] === "$") {
        const end = singleDollarMathEnd(text, cursor);
        if (end !== -1) {cursor = end + 1; continue;}
      }
      const close = text[cursor] === "`" ? "`" : text.startsWith("\\(", cursor) ? "\\)" : "";
      if (close) {
        const end = text.indexOf(close, cursor + close.length);
        if (end === -1 || /[\r\n]/.test(text.slice(cursor, end))) return -1;
        cursor = end + close.length;
      } else {
        cursor += 1;
      }
    }
    return -1;
  }

  function appendFormattedText(parent, value, onLoadFailure, budget, permissions, allowStrong = true) {
    const text = String(value || "");
    let cursor = 0;
    let plainStart = 0;
    const appendLiteralText = (value, target = parent) => {
      let index = 0;
      for (const match of value.matchAll(CITATION_TOKEN_PATTERN)) {
        const occurrence = budget.citationOccurrence++;
        if (budget.citationTokens >= MAX_CITATION_TOKENS_PER_ANSWER) continue;
        const citationId = match[0].slice(1, -1);
        const authorized = permissions.authorizedIds.has(citationId);
        if (!authorized && budget.unverifiedCitationTokens >= MAX_UNVERIFIED_CITATION_TOKENS_PER_ANSWER) continue;
        if (match.index > index) target.append(document.createTextNode(value.slice(index, match.index)));
        const detail = permissions.details.get(occurrence);
        const interactive = permissions.interactiveIds.has(citationId) || (authorized && Boolean(detail));
        const citation = createEvidenceReference(document, citationId, {
          interactive,
          className: "chat-citation-id",
        });
        if (detail && interactive) attachCitationDetail(citation, detail, citationSourceUrl(permissions.trace, citationId));
        target.append(citation);
        budget.citationTokens += 1;
        if (!authorized) budget.unverifiedCitationTokens += 1;
        index = match.index + match[0].length;
      }
      if (index < value.length) target.append(document.createTextNode(value.slice(index)));
    };
    const appendPlain = (nextIndex) => {
      if (nextIndex > plainStart) appendLiteralText(text.slice(plainStart, nextIndex));
      plainStart = nextIndex;
    };
    const appendToken = (className, content, fallbackText = content) => {
      const isMath = className.startsWith("chat-math-");
      if (isMath && (
        budget.mathTokens >= MAX_TOKENS_PER_ANSWER
        || budget.mathCharacters + content.length > MAX_CHARACTERS_PER_ANSWER
      )) {
        parent.append(document.createTextNode(fallbackText));
        return;
      }
      const node = document.createElement(className.endsWith("-block") ? "div" : "span");
      node.className = className;
      if (isMath) {
        budget.mathTokens += 1;
        budget.mathCharacters += content.length;
        renderMathToken(loadKatex, node, content, className.endsWith("-block"), fallbackText, onLoadFailure, observeMath);
      } else {
        node.textContent = content;
      }
      parent.append(node);
    };
    const appendFormattedToken = (tokenStart, className, content, fallbackText = content) => {
      const isMath = className.startsWith("chat-math-");
      if (isMath && (
        budget.mathTokens >= MAX_TOKENS_PER_ANSWER
        || budget.mathCharacters + content.length > MAX_CHARACTERS_PER_ANSWER
      )) return "literal";
      if (!isMath && budget.formattedTokens >= MAX_FORMATTED_TOKENS_PER_ANSWER) return "literal";
      appendPlain(tokenStart);
      budget.citationOccurrence += [...fallbackText.matchAll(CITATION_TOKEN_PATTERN)].length;
      if (!isMath) budget.formattedTokens += 1;
      appendToken(className, content, fallbackText);
      return "rendered";
    };
    while (cursor < text.length) {
      if (text.startsWith("```", cursor)) {
        const end = text.indexOf("```", cursor + 3);
        if (end === -1) break;
        const outcome = appendFormattedToken(cursor, "chat-code-block", text.slice(cursor + 3, end).replace(/^\n|\n$/g, ""));
        cursor = end + 3;
        if (outcome === "rendered") plainStart = cursor;
      } else if (text.startsWith("$$", cursor) && !delimiterIsEscaped(text, cursor)) {
        const end = closingMathDelimiter(text, cursor + 2, "$$");
        if (end === -1) break;
        const outcome = appendFormattedToken(cursor, "chat-math-block", text.slice(cursor + 2, end).trim(), text.slice(cursor, end + 2));
        cursor = end + 2;
        if (outcome === "rendered") plainStart = cursor;
      } else if (text.startsWith("\\[", cursor) && !delimiterIsEscaped(text, cursor)) {
        const end = closingMathDelimiter(text, cursor + 2, "\\]");
        if (end === -1) break;
        const outcome = appendFormattedToken(cursor, "chat-math-block", text.slice(cursor + 2, end).trim(), text.slice(cursor, end + 2));
        cursor = end + 2;
        if (outcome === "rendered") plainStart = cursor;
      } else if (text.startsWith("`", cursor)) {
        const end = text.indexOf("`", cursor + 1);
        if (end === -1 || text.slice(cursor + 1, end).includes("\n")) {
          cursor += 1;
          continue;
        }
        const outcome = appendFormattedToken(cursor, "chat-code-inline", text.slice(cursor + 1, end));
        cursor = end + 1;
        if (outcome === "rendered") plainStart = cursor;
      } else if (text.startsWith("\\(", cursor) && !delimiterIsEscaped(text, cursor)) {
        const end = closingMathDelimiter(text, cursor + 2, "\\)");
        if (end === -1) break;
        const outcome = appendFormattedToken(cursor, "chat-math-inline", text.slice(cursor + 2, end).trim(), text.slice(cursor, end + 2));
        cursor = end + 2;
        if (outcome === "rendered") plainStart = cursor;
      } else if (text[cursor] === "$") {
        const end = singleDollarMathEnd(text, cursor);
        if (end === -1) {cursor += 1; continue;}
        const outcome = appendFormattedToken(cursor, "chat-math-inline", text.slice(cursor + 1, end), text.slice(cursor, end + 1));
        cursor = end + 1;
        if (outcome === "rendered") plainStart = cursor;
      } else if (allowStrong && budget.emphasisTokens < MAX_EMPHASIS_TOKENS_PER_ANSWER
        && (text.startsWith("**", cursor) || text.startsWith("__", cursor))) {
        const end = findStrongEnd(text, cursor);
        if (end === -1) {
          cursor += 2;
          continue;
        }
        appendPlain(cursor);
        const strong = document.createElement("strong");
        strong.className = "chat-strong";
        budget.emphasisTokens += 1;
        // One inline level shares the answer's budgets; nested emphasis stays literal.
        appendFormattedText(strong, text.slice(cursor + 2, end), onLoadFailure, budget, permissions, false);
        parent.append(strong);
        cursor = end + 2;
        plainStart = cursor;
      } else {
        cursor += 1;
      }
    }
    appendPlain(text.length);
  }

  function splitMarkdownTableRow(value) {
    let text = String(value || "").trim();
    if (!text.includes("|")) return null;
    if (text.startsWith("|")) text = text.slice(1);
    if (text.endsWith("|") && !text.endsWith("\\|")) text = text.slice(0, -1);
    const cells = [];
    let cell = "";
    let code = false;
    let math = "";
    for (let index = 0; index < text.length; index += 1) {
      if (!code && !math && text[index] === "$") {
        const end = singleDollarMathEnd(text, index);
        if (end !== -1) {
          cell += text.slice(index, end + 1);
          index = end;
          continue;
        }
      }
      if (!code && !math && text.startsWith("\\(", index)) {
        math = "\\)";
        cell += "\\(";
        index += 1;
        continue;
      }
      if (!code && !math && text.startsWith("\\[", index)) {
        math = "\\]";
        cell += "\\[";
        index += 1;
        continue;
      }
      if (!code && !math && text.startsWith("$$", index)) {
        math = "$$";
        cell += "$$";
        index += 1;
        continue;
      }
      if (math && text.startsWith(math, index)) {
        cell += math;
        index += math.length - 1;
        math = "";
        continue;
      }
      const character = text[index];
      if (!math && character === "`") {
        code = !code;
        cell += character;
        continue;
      }
      if (!code && !math && character === "\\" && text[index + 1] === "|") {
        cell += "|";
        index += 1;
        continue;
      }
      if (!code && !math && character === "|") {
        cells.push(cell.trim());
        cell = "";
        continue;
      }
      cell += character;
    }
    cells.push(cell.trim());
    return cells.length >= 2 ? cells : null;
  }

  function tableAlignments(value, columns) {
    const cells = splitMarkdownTableRow(value);
    if (!cells || cells.length !== columns) return null;
    const alignments = [];
    for (const cell of cells) {
      const marker = cell.replace(/\s+/g, "");
      if (!/^:?-{3,}:?$/.test(marker)) return null;
      alignments.push(marker.startsWith(":") && marker.endsWith(":")
        ? "center"
        : marker.endsWith(":") ? "right" : "left");
    }
    return alignments;
  }

  function markdownTableRow(value, columns) {
    const cells = splitMarkdownTableRow(value);
    if (!cells) return null;
    if (cells.length === columns) return cells;
    if (
      cells.length === columns + 1
      && cells.at(-1).replace(CITATION_TOKEN_PATTERN, "").trim() === ""
    ) {
      cells[columns - 1] = `${cells[columns - 1]} ${cells.pop()}`.trim();
      return cells;
    }
    return null;
  }

  function appendMarkdownTable(parent, header, rows, alignments, onLoadFailure, budget, permissions) {
    const wrapper = document.createElement("div");
    wrapper.className = "chat-table-wrap";
    wrapper.dataset.testid = "chat-table-wrap";
    const table = document.createElement("table");
    table.className = "chat-table";
    table.dataset.testid = "chat-markdown-table";
    const head = document.createElement("thead");
    const headRow = document.createElement("tr");
    header.forEach((value, index) => {
      const cell = document.createElement("th");
      cell.scope = "col";
      cell.className = `chat-table-align-${alignments[index]}`;
      appendFormattedText(cell, value, onLoadFailure, budget, permissions);
      headRow.append(cell);
    });
    const labels = [...headRow.children].map((cell) => cell.textContent.trim());
    head.append(headRow);
    const body = document.createElement("tbody");
    rows.forEach((row) => {
      const rowNode = document.createElement("tr");
      row.forEach((value, index) => {
        const cell = document.createElement("td");
        cell.className = `chat-table-align-${alignments[index]}`;
        cell.dataset.label = labels[index] || `Column ${index + 1}`;
        const content = document.createElement("div");
        content.className = "chat-table-cell-content";
        appendFormattedText(content, value, onLoadFailure, budget, permissions);
        cell.append(content);
        rowNode.append(cell);
      });
      body.append(rowNode);
    });
    table.append(head, body);
    wrapper.append(table);
    parent.append(wrapper);
  }

  function appendAnswerContent(parent, value, onLoadFailure, permissions) {
    const text = String(value || "");
    const lines = text.split("\n");
    const budget = createFormatBudget();
    let plainStart = 0;
    let index = 0;
    let inFence = false;
    while (index + 1 < lines.length) {
      if (lines[index].trimStart().startsWith("```")) {
        inFence = !inFence;
        index += 1;
        continue;
      }
      if (inFence) {
        index += 1;
        continue;
      }
      const header = splitMarkdownTableRow(lines[index]);
      const alignments = header
        && header.length <= MAX_TABLE_COLUMNS
        ? tableAlignments(lines[index + 1], header.length)
        : null;
      if (!header || !alignments) {
        index += 1;
        continue;
      }
      const rows = [];
      let end = index + 2;
      while (end < lines.length && rows.length < MAX_TABLE_ROWS) {
        if (!lines[end].trim()) break;
        const row = markdownTableRow(lines[end], header.length);
        if (!row) break;
        rows.push(row);
        end += 1;
      }
      const cellCount = header.length * (rows.length + 1);
      if (
        budget.tables >= MAX_TABLES_PER_ANSWER
        || budget.tableCells + cellCount > MAX_TABLE_CELLS_PER_ANSWER
        || (end < lines.length && rows.length === MAX_TABLE_ROWS && splitMarkdownTableRow(lines[end]))
      ) {
        index += 1;
        continue;
      }
      if (index > plainStart) {
        appendFormattedText(parent, lines.slice(plainStart, index).join("\n"), onLoadFailure, budget, permissions);
      }
      appendMarkdownTable(parent, header, rows, alignments, onLoadFailure, budget, permissions);
      budget.tables += 1;
      budget.tableCells += cellCount;
      index = end;
      plainStart = end;
    }
    if (plainStart < lines.length) {
      appendFormattedText(parent, lines.slice(plainStart).join("\n"), onLoadFailure, budget, permissions);
    }
  }

  function prune(turns) {
    const currentIds = new Set(turns.filter(isFinalAssistantTurn).map((turn) => turn.id));
    finalAnswerNodeCache.forEach((value, turnId) => {
      if (!currentIds.has(turnId)) {
        if (openCitationDetail && value.node.contains(openCitationDetail.button)) openCitationDetail.close();
        releaseMath(value.node);
        finalAnswerNodeCache.delete(turnId);
      }
    });
  }

  function renderTurn(turn) {
    if (!isFinalAssistantTurn(turn)) return null;
    const permissions = citationPermissions(turn);
    permissions.details = citationDetails(turn, permissions);
    permissions.trace = turn.evidenceTrace;
    const citationKey = JSON.stringify([[...permissions.authorizedIds], [...permissions.interactiveIds],
      [...permissions.details], turn.evidenceTrace?.citation_details_body_sha256,
      turn.evidenceTrace?.citation_detail_quotes,
      turn.evidenceTrace?.external_sources]);
    const cached = finalAnswerNodeCache.get(turn.id);
    if (cached?.source === turn.text && cached.citationKey === citationKey) return cached.node;
    if (openCitationDetail && cached?.node.contains(openCitationDetail.button)) openCitationDetail.close();
    releaseMath(cached?.node);
    const node = document.createElement("div");
    node.className = "chat-final-answer";
    node.dataset.testid = "chat-final-answer";
    appendAnswerContent(node, turn.text, () => {
      const current = finalAnswerNodeCache.get(turn.id);
      if (current?.node === node) finalAnswerNodeCache.delete(turn.id);
    }, permissions);
    finalAnswerNodeCache.set(turn.id, { source: turn.text, citationKey, node });
    return node;
  }

  return Object.freeze({ prune, renderTurn, attachCitationDetail });
}
