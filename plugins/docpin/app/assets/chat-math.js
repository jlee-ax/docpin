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

function renderMathToken(loadKatex, node, source, displayMode, fallbackText = source, onLoadFailure = () => {}, onRendered = () => {}, exact = false) {
  node.textContent = fallbackText;
  node.dataset.mathOriginal = fallbackText;
  if (!source || source.length > MAX_SOURCE_CHARS || TRUST_REQUIRED_COMMAND_PATTERN.test(source)) {
    node.dataset.mathStatus = "failed";
    return false;
  }
  node.dataset.mathStatus = "loading";
  return loadKatex().then((katex) => {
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
          if (exact || repairs >= MAX_STAR_ESCAPE_REPAIRS || error?.rawMessage !== "Undefined control sequence: \\*"
            || error?.length !== 2 || !Number.isInteger(start) || start < 0
            || latex.slice(start, start + 2) !== "\\*") throw error;
          latex = `${latex.slice(0, start)}*${latex.slice(start + 2)}`;
        }
      }
      node.dataset.mathStatus = "rendered";
      onRendered(node);
      return true;
    } catch {
      node.textContent = fallbackText;
      node.dataset.mathStatus = "failed";
      return false;
    }
  }, () => {
    node.textContent = fallbackText;
    node.dataset.mathStatus = "failed";
    onLoadFailure();
    return false;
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
  // A prose currency pair must not enclose a separately authored equation.
  const body = text.slice(start + 1, end);
  if (/\\[()[\]]|\$\$/.test(body)) return -1;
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
  function append(parent, value, { displayBlocks = true, literalCode = false, sourceNotation = false, tableCell = false, onRendered = () => {} } = {}) {
    const text = String(value || "");
    let cursor = 0;
    let plainStart = 0;
    let mathTokens = 0;
    let mathCharacters = 0;
    const appendPlain = (value, reservedTokens = 0, reservedCharacters = 0) => {
      if (tableCell) value = value.replaceAll("\\|", "|");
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

// Presentation only. Never feed inferred spans back into stored text, reviews or citation offsets.
// Recognize whole, compact mathematical fields; do not search substrings of URLs, code or prose.
function legacyFormulaSpans(text, isolatedCell = false) {
  const spans = [];
  const fields = /(?:\\mid[ \t]+|[^\s\p{Script=Hangul}\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}。，；：！？])+/gu;
  for (const field of text.matchAll(fields)) {
    const original = field[0].replace(/[.,;:!?]+$/u, "");
    if (original.length < 3 || original.length > 512
      || !/^[A-Za-z0-9\p{Script=Greek}∑∏−(|]/u.test(original)
      || !/^[A-Za-z0-9\p{Script=Greek}′∑∏∈≤≥≠≈±−·×÷=+*/_^\\(),.{}|<>\- \t]+$/u.test(original)
      || /\/\/|(?:^|\D)\.|\.(?!\d)|==|=>|<=|>=|<<|>>|\|\||&&|--|\/\*|\*\*/.test(original)) continue;
    if (!(/[=≤≥≠≈]/u.test(original) && /[\p{Script=Greek}∑∏∈≤≥≠≈−±′]|\\mid\b/u.test(original))
      && !(isolatedCell && text.trim() === original
        && /^(?:[pPqQ](?:_[a-zA-Z0-9])?\([^()|]+\|[^()|]+\)|\|[A-Za-z\p{Script=Greek}](?:_[A-Za-z0-9])?\|)$/u.test(original))) continue;
    // Only a literal conditional bar command and named operators in call position.
    // An identifier, URL or path is never evidence of mathematical notation.
    if ([...original.matchAll(/\\[a-zA-Z]+|\\|[A-Za-z]{2,}/g)]
      .some(match => match[0].startsWith("\\") ? match[0] !== "\\mid"
        : original[match.index + match[0].length] !== "(")) continue;
    const closers = [];
    let balanced = true;
    for (const character of original) {
      if (character === "(" || character === "{") closers.push(character === "(" ? ")" : "}");
      else if ((character === ")" || character === "}") && closers.pop() !== character) { balanced = false; break; }
    }
    if (!balanced || closers.length || /[=\/^_]$/.test(original)) continue;
    spans.push({start: field.index, end: field.index + original.length,
      original, latex: original.replaceAll("′", "'")});
  }
  return spans;
}

const passageKey = use => JSON.stringify([use.page_start ?? null, use.page_end ?? null, use.quote]);

// Only extend the clicked passage with uses validated against this same answer and source.
function withRelatedUses(detail, siblings) {
  const passages = new Set(detail.uses.map(passageKey));
  const key = u => JSON.stringify([passageKey(u), u.kind, u.assertion, u.reason]);
  const seen = new Set(detail.uses.map(key)), uses = [...detail.uses];
  for (const row of siblings) {
    if (row.evidence_id !== detail.evidence_id || row.occurrence === detail.occurrence) continue;
    for (const u of row.uses) {
      if (!passages.has(passageKey(u)) || seen.has(key(u))) continue;
      seen.add(key(u)); uses.push({...u, related: true});
    }
  }
  return {...detail, uses};
}

export function groupCitationDetailUses(detail) {
  const groups = new Map();
  for (const use of detail.uses) {
    const key = JSON.stringify([passageKey(use), use.passageType]);
    let group = groups.get(key);
    if (!group) {
      group = { quote: use.quote, page_start: use.page_start, page_end: use.page_end, roles: [],
        ...(use.passageType ? {passageType: use.passageType} : {}) };
      groups.set(key, group);
    }
    let role = group.roles.find(item => item.kind === use.kind);
    if (!role) {
      role = { kind: use.kind, assertions: [] };
      group.roles.push(role);
    }
    if (use.assertion && !role.assertions.includes(use.assertion)) {
      role.assertions.push(use.assertion);
      if (use.related) (role.elsewhere ||= []).push(use.assertion);
    }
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
export function isRetainedHistoryTrace(trace) {
  const retained = status => ["unreviewed", "source_extract", "navigation_summary"].includes(status);
  return trace?.mode === "history" && (trace.retention != null || trace.semantic_review?.accepted === false
    || retained(trace.delivery_status) || retained(trace.answer_record?.delivery_status));
}

export async function historyCitationDetailUses(turn, sourceId, evidenceId, generation, occurrence, sourceText, related = false) {
  try {
    const trace = turn?.evidenceTrace, record = trace?.answer_record, presentation = trace?.citation_explanations;
    if (trace?.mode !== 'history' || isRetainedHistoryTrace(trace) || presentation?.version !== 1 || !record
      || !['reviewed_complete', 'reviewed_limited'].includes(record.delivery_status)
      || presentation.body_sha256 !== record.body_sha256
      || !Array.isArray(presentation.items) || presentation.items.length > 32
      || new TextEncoder().encode(JSON.stringify(presentation)).length > 48 * 1024) return [];
    const hash = async value => [...new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(value)))]
      .map(byte => byte.toString(16).padStart(2, '0')).join('');
    if (await hash(turn.text) !== presentation.body_sha256) return [];
    const bindings = record.blocks.flatMap(block => block.references.map(ref => ({block, ref})));
    if (record.source_generations[sourceId] !== generation) return [];
    const digest = await hash(sourceText), characters = [...turn.text];
    const readUses = index => {
      const matches = presentation.items.filter(row => row.occurrence === index);
      const item = matches.length === 1 ? matches[0] : null, binding = bindings[index];
      if (!item || !binding || binding.ref.source_id !== sourceId || binding.ref.evidence_id !== evidenceId
        || item.source_id !== sourceId || item.evidence_id !== evidenceId || item.generation !== generation
        || digest !== item.source_text_sha256
        || !Array.isArray(item.uses) || item.uses.length > 4) return [];
      const result = [];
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
    };
    const current = readUses(occurrence);
    if (!related || !current.length) return current;
    return withRelatedUses({occurrence, evidence_id: evidenceId, uses: current}, presentation.items
      .filter(row => row.occurrence !== occurrence && row.evidence_id === evidenceId && row.source_id === sourceId)
      .map(row => ({...row, uses: readUses(row.occurrence)}))).uses;
  } catch { return []; }
}

export function splitMarkdownTableRow(value, recoverPipes = false) {
  let text = String(value || "").trim();
  if (!text.includes("|")) return null;
  if (text.startsWith("|")) text = text.slice(1);
  if (text.endsWith("|") && !text.endsWith("\\|")) text = text.slice(0, -1);
  // The normal, explicit Markdown parse always wins. Only retry a width mismatch,
  // protecting literal bars inside an entire recognized expression, never a whole cell.
  const protectedPipes = new Set();
  if (recoverPipes) {
    for (const span of legacyFormulaSpans(text)) {
      for (let i = span.start; i < span.end; i++) if (text[i] === "|") protectedPipes.add(i);
    }
    // Also recognize a whole standalone cell in unpadded Markdown. Never join
    // neighbors merely because a word happens to sit between two separators.
    const atomic = /(?:^|\|)[ \t]*([pPqQ](?:_[A-Za-z0-9])?\([^()|\\\n]{1,64}\|[^()|\\\n]{1,64}\)|\|[A-Za-z\p{Script=Greek}](?:_[A-Za-z0-9])?\|)[ \t]*(?=\||$)/gu;
    for (const match of text.matchAll(atomic)) {
      const start = match.index + match[0].lastIndexOf(match[1]);
      for (let i = 0; i < match[1].length; i++) if (match[1][i] === "|") protectedPipes.add(start + i);
    }
  }
  const cells = [];
  let cell = "";
  let code = false;
  let closedCode = false, literalTick = false;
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
    if (!code && !math && text.startsWith("\\(", index) && !delimiterIsEscaped(text, index)) {
      math = "\\)";
      cell += "\\(";
      index += 1;
      continue;
    }
    if (!code && !math && text.startsWith("\\[", index) && !delimiterIsEscaped(text, index)) {
      math = "\\]";
      cell += "\\[";
      index += 1;
      continue;
    }
    if (!code && !math && text.startsWith("$$", index) && !delimiterIsEscaped(text, index)) {
      math = "$$";
      cell += "$$";
      index += 1;
      continue;
    }
    if (math && text.startsWith(math, index) && !delimiterIsEscaped(text, index)) {
      cell += math;
      index += math.length - 1;
      math = "";
      continue;
    }
    const character = text[index];
    if (!math && character === "`") {
      // An unmatched backtick is literal Markdown text, not a fence extending through later cells.
      if (code) { code = false; closedCode = true; }
      else if (text.indexOf(character, index + 1) >= 0) code = true;
      else literalTick = true;
      cell += character;
      continue;
    }
    // Existing archives escape a literal pipe by appending one backslash, even after a literal backslash.
    if (!code && !math && character === "\\" && text[index + 1] === "|") {
      cell += "\\|";
      index += 1;
      continue;
    }
    if (!code && !math && character === "|" && !protectedPipes.has(index)) {
      cells.push(cell.trim());
      cell = "";
      continue;
    }
    cell += character;
  }
  if (math || (closedCode && literalTick)) return null;
  cells.push(cell.trim());
  return cells.length >= 2 ? cells : null;
}

// Match the entire saved quotation. An embedded literal sentence never authenticates its surrounding prose.
export function classifyPdfPassages(value, record, pageTexts) {
  const normalize = text => typeof text === "string" ? text.replace(/\s+/gu, " ").trim() : "";
  const startsWord = /^[\p{Letter}\p{Mark}\p{Number}_]/u, endsWord = /[\p{Letter}\p{Mark}\p{Number}_]$/u;
  const containsPassage = (text, quote) => {
    for (let at = text.indexOf(quote); at !== -1; at = text.indexOf(quote, at + 1)) {
      const end = at + quote.length;
      if (!(startsWord.test(quote) && endsWord.test(text.slice(Math.max(0, at - 2), at)))
        && !(endsWord.test(quote) && startsWord.test(text.slice(end, end + 2)))) return true;
    }
    return false;
  };
  const source = normalize(record?.text);
  const sourcePages = record?.pages ?? [record?.page];
  const pages = Array.isArray(sourcePages) ? sourcePages.filter(n => Number.isSafeInteger(n) && n > 0) : [];
  const normalizedPages = new Map(pages.map(n => [n, normalize(pageTexts?.get(n))]));
  const types = new Map();
  return {...value, uses: value.uses.map(use => {
    const key = passageKey(use);
    if (types.has(key)) return {...use, passageType: types.get(key)};
    const quote = normalize(use.quote);
    const within = pages.filter(n => (use.page_start == null || n >= use.page_start)
      && (use.page_end == null || n <= use.page_end));
    const checked = within.map(n => normalizedPages.get(n));
    const known = record?.id === value.evidence_id && quote && source && checked.some(Boolean);
    const inSource = known && containsPassage(source, quote);
    const inPdf = known && checked.some(text => containsPassage(text, quote));
    const passageType = inSource && inPdf ? "pdf"
      : known && checked.every(Boolean) && !source.includes(quote) && !checked.some(text => text.includes(quote))
        ? "note" : "unverified";
    types.set(key, passageType);
    return {...use, passageType};
  })};
}

export function createChatMathRenderer({ document, loadKatex, loadPdfPassages }) {
  const finalAnswerNodeCache = new Map();
  const mappedNavigation = new WeakMap();
  const assertionLayouts = new WeakMap();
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
        const detailText = (target, text, options, body = "") => button.dataset.retainedCitation !== undefined
          ? target.append(document.createTextNode(text)) : appendCardText(target, text, options, body, body && assertionLayouts.get(button));
        if (value.sourceName) {
          const name = document.createElement("p");
          name.className = "chat-citation-assertion";
          name.textContent = value.sourceName;
          surface.append(name);
        }
        if (value.tableRows?.length) {
          const extract = document.createElement("section");
          const label = document.createElement("strong");
          label.className = "chat-citation-role-title";
          label.textContent = "Source table extract";
          extract.append(label);
          appendChatTable(extract, null, value.tableRows, [], (cell, text) => cell.append(document.createTextNode(text)));
          surface.append(extract);
        }
        const sets = new Map();
        for (const group of groupCitationDetailUses(value)) {
          const key = JSON.stringify(group.roles.map(role => JSON.stringify([role.kind,
            [...role.assertions].sort(), [...(role.elsewhere || [])].sort(),
            (role.explanations || []).map(e => JSON.stringify([e.assertion, e.reason])).sort()])).sort());
          if (!sets.has(key)) sets.set(key, []);
          sets.get(key).push(group);
        }
        for (const groups of sets.values()) {
          const set = document.createElement("section");
          set.className = "chat-citation-binding-set";
          for (const group of groups) {
            const entry = document.createElement("div");
            entry.className = "chat-citation-use";
            const type = group.passageType || (sourceUrl ? "external" : "unverified");
            entry.dataset.passageType = type;
            const heading = document.createElement("strong");
            heading.className = "chat-citation-role-title";
            heading.textContent = type === "pdf" ? "Direct source"
              : type === "note" ? "Commentary or visual reading"
              : type === "external" ? "External source" : "Unverified excerpt";
            entry.append(heading);
            if (group.page_start != null) {
              const pages = document.createElement("span");
              pages.className = "chat-citation-pages";
              pages.textContent = group.page_start === group.page_end ? `p. ${group.page_start}` : `pp. ${group.page_start}-${group.page_end}`;
              entry.append(pages);
            }
            if (group.quote.trim()) {
              const passage = document.createElement(type === "pdf" || type === "external" ? "blockquote" : "div");
              passage.className = "chat-citation-passage";
              detailText(passage, group.quote, {literalCode: true, sourceNotation: type === "pdf", onRendered: positionMath});
              entry.append(passage);
            }
            set.append(entry);
          }
          for (const role of groups[0].roles) {
            if (!role.assertions.length && !role.explanations?.length) continue;
            const binding = document.createElement("div");
            binding.className = "chat-citation-role";
            const label = document.createElement("strong");
            label.className = "chat-citation-role-title";
            const title = document.createElement("span");
            title.textContent = role.kind === "derivation_premise" ? "Derivation premise" : "Answer statement";
            label.append(createCitationRoleGlyph(document, role.kind), title);
            binding.append(label);
            for (const text of role.assertions) {
              const assertion = document.createElement("div");
              assertion.className = "chat-citation-assertion";
              if (role.elsewhere?.includes(text)) {
                const origin = document.createElement("small");
                origin.className = "chat-citation-other-use";
                origin.textContent = "Elsewhere in this answer";
                binding.append(origin);
              }
              detailText(assertion, text, {literalCode: true, onRendered: positionMath,
                related: role.elsewhere?.includes(text)}, value.answerText);
              binding.append(assertion);
              for (const item of (role.explanations || []).filter(e => e.assertion === text)) {
                const reason = document.createElement('div');
                reason.className = 'chat-citation-reason';
                detailText(reason, item.reason, {literalCode: true, onRendered: positionMath});
                binding.append(reason);
              }
            }
            set.append(binding);
          }
          surface.append(set);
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
  function attachEvidenceDetail(button, detail, permissions) {
    const trace = permissions.trace;
    const url = citationSourceUrl(trace, detail.evidence_id);
    const local = DOCUMENT_CITATION_ID_PATTERN.test(detail.evidence_id);
    const load = async () => {
      const bytes = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(permissions.body)));
      if ([...bytes].map(b => b.toString(16).padStart(2, "0")).join("") !== trace.citation_details_body_sha256)
        return {...detail, uses: [], notice: "Citation details do not match this answer."};
      const value = {...withRelatedUses(detail, permissions.details.values()), answerText: permissions.body};
      if (local && loadPdfPassages && trace.source_id && trace.artifact_generation)
        return loadPdfPassages(value, trace.source_id, trace.artifact_generation).catch(() => value);
      return value;
    };
    attachCitationDetail(button, detail, url, load);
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
      deferredLegacyMath: [],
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
    const appendResearchText = (target, value, infer) => {
      if (permissions.tableText && value.includes("\\|")) {
        target.append(document.createTextNode(value.replaceAll("\\|", "|")));
        return;
      }
      let offset = 0;
      if (infer && budget.deferredLegacyMath.length < MAX_TOKENS_PER_MATH_TEXT) {
        for (const span of legacyFormulaSpans(value, permissions.tableText)) {
          if (budget.deferredLegacyMath.length >= MAX_TOKENS_PER_MATH_TEXT) break;
          if (span.start > offset) target.append(document.createTextNode(value.slice(offset, span.start)));
          const node = document.createElement("span");
          node.textContent = span.original;
          budget.deferredLegacyMath.push({node, span});
          target.append(node);
          offset = span.end;
        }
      }
      if (offset < value.length) target.append(document.createTextNode(value.slice(offset)));
    };
    const appendLiteralText = (value, target = parent) => {
      const infer = permissions.legacyMath && !permissions.verbatimTable
        && !/[`$]|\\[()[\]]/u.test(value);
      if (permissions.retainedHistory) {
        appendResearchText(target, value, infer);
        return;
      }
      let index = 0;
      for (const match of value.matchAll(CITATION_TOKEN_PATTERN)) {
        const occurrence = budget.citationOccurrence++;
        if (budget.citationTokens >= MAX_CITATION_TOKENS_PER_ANSWER) continue;
        const citationId = match[0].slice(1, -1);
        const authorized = permissions.authorizedIds.has(citationId);
        if (!authorized && budget.unverifiedCitationTokens >= MAX_UNVERIFIED_CITATION_TOKENS_PER_ANSWER) continue;
        if (match.index > index) appendResearchText(target, value.slice(index, match.index), infer);
        const detail = permissions.details.get(occurrence);
        const interactive = permissions.interactiveIds.has(citationId) || (authorized && Boolean(detail));
        const citation = createEvidenceReference(document, citationId, {
          interactive,
          className: "chat-citation-id",
        });
        if (detail && interactive) attachEvidenceDetail(citation, detail, permissions);
        target.append(citation);
        budget.citationTokens += 1;
        if (!authorized) budget.unverifiedCitationTokens += 1;
        index = match.index + match[0].length;
      }
      if (index < value.length) appendResearchText(target, value.slice(index), infer);
    };
    if (permissions.verbatimTable) {
      // An ambiguous row has no reliable cells or inline-code boundaries. Preserve
      // its bytes, binding only the host's trailing citation suffix after a row.
      const lines = text.split("\n");
      for (const [i, line] of lines.entries()) {
        if (i) parent.append(document.createTextNode("\n"));
        const afterPipe = line.lastIndexOf("|") + 1;
        const suffix = line.slice(afterPipe);
        const boundSuffix = afterPipe > 0 && suffix.trim() && !suffix.replace(CITATION_TOKEN_PATTERN, "").trim();
        const literal = boundSuffix ? line.slice(0, afterPipe) : line;
        budget.citationOccurrence += [...literal.matchAll(CITATION_TOKEN_PATTERN)].length;
        parent.append(document.createTextNode(literal));
        if (boundSuffix) appendLiteralText(suffix);
      }
      return;
    }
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

  function markdownTableRow(value, columns, recoverPipes = false) {
    const cells = splitMarkdownTableRow(value, recoverPipes);
    if (!cells) return null;
    if (cells.length === columns) return cells;
    if (
      cells.length === columns + 1
      && cells.at(-1).trim() !== "" && cells.at(-1).replace(CITATION_TOKEN_PATTERN, "").trim() === ""
    ) {
      cells[columns - 1] = `${cells[columns - 1]} ${cells.pop()}`.trim();
      return cells;
    }
    return null;
  }

  function appendMarkdownTable(parent, header, rows, alignments, onLoadFailure, budget, permissions) {
    const cellPermissions = {...permissions, tableText: true};
    return appendChatTable(parent, header, rows, alignments, (cell, value) =>
      appendFormattedText(cell, value, onLoadFailure, budget, cellPermissions));
  }

  // A partial TeX selection must be a self-contained top-level term. Do not split
  // control words, arguments, text groups, or a context that can redefine TeX.
  function completeMathTerm(source, from, to) {
    if (!from && to === source.length) return true;
    const separator = c => /^[=+,;<>-]$/.test(c);
    const leftEdge = source.slice(0,from).trimEnd().length;
    const rightEdge = source.length - source.slice(to).trimStart().length;
    let left = leftEdge === 0, right = rightEdge === source.length, depth = 0;
    for (const {0: token, index} of source.matchAll(/\\(?:[A-Za-z]+|[\s\S])|[\s\S]/gu)) {
      if (token === "%") return false;
      if (token.startsWith("\\") && (index < from || index >= to)
        && !/^\\(?:frac|dfrac|tfrac|sqrt|mathrm|mathbf|text|mid|vert|lvert|rvert|cdot|times|[,;!% ])$/.test(token)) return false;
      if (token === "{") depth++;
      if (token === "}" && --depth < 0) return false;
      if (!depth && separator(token)) {
        if (index + 1 === leftEdge) left = true;
        if (index === rightEdge) right = true;
      }
    }
    return !depth && left && right;
  }

  function appendCardFormula(parent, tex, original, options, display) {
    const node = document.createElement(display ? "div" : "span");
    node.className = display ? "arxiv-math-block" : "arxiv-math-inline";
    parent.append(node);
    renderMathToken(loadKatex, node, tex, display, original, undefined, options.onRendered, true);
  }

  function appendOmittedCell(cell) {
    cell.classList.add("chat-citation-omitted-cell");
    cell.textContent = "…";
    cell.setAttribute("aria-label","Outside the cited passage");
    cell.title = "Outside the cited passage";
  }

  function appendMappedAssertion(parent, text, options, body, {layout, markerStart}) {
    const literal = () => parent.append(document.createTextNode(text));
    const at = body.indexOf(text), end = at + text.length;
    if (at < 0 || !text) return literal();
    const another = body.indexOf(text, at + 1);
    const formula = (span, start, stop) => {
      if (!span || span.type === "inline_code" || start < span.start || stop > span.end) return null;
      const lo = start === span.start ? span.inner_start : start;
      const hi = stop === span.end ? span.inner_end : stop;
      if (lo < span.inner_start || hi > span.inner_end || hi <= lo) return null;
      const source = body.slice(span.inner_start, span.inner_end);
      return completeMathTerm(source, lo-span.inner_start, hi-span.inner_start) ? body.slice(lo, hi) : null;
    };
    let si = 0;
    while (layout.spans[si]?.end <= at) si++;
    const span = layout.spans[si], tex = formula(span, at, end);
    if (tex !== null) {
      // Include overlapping hits; an equal-looking plain/code occurrence is not math authority.
      const matches = [{at, span}];
      for (let p = another; p >= 0; p = body.indexOf(text, p + 1)) {
        while (layout.spans[si]?.end <= p) si++;
        const s = layout.spans[si];
        if (matches.length >= 64 || s?.type !== span.type || formula(s, p, p + text.length) !== tex) return literal();
        matches.push({at:p, span:s});
      }
      // The host binds the detail to a citation occurrence in one paragraph.
      // A packed assertion_range may instead point at the first copy in the answer.
      let candidates = matches;
      if (matches.length > 1 && !options.related) {
        let lo = 0, hi = body.length;
        for (const gap of body.matchAll(/\n\s*\n/g)) {
          if (gap.index > markerStart) { hi = gap.index; break; }
          lo = gap.index + gap[0].length;
        }
        const local = matches.filter(hit => hit.at >= lo && hit.at + text.length <= hi);
        if (local.length) candidates = local;
      }
      // A term and a full equation can have identical TeX. Never promote an ambiguous term.
      const display = span.type === "display_math" && candidates.every(({span:s}) =>
        tex === body.slice(s.inner_start, s.inner_end));
      return appendCardFormula(parent, tex, text, options, display);
    }
    function appendRange(target, lo, hi) {
      let cursor = lo, ei = 0;
      while (layout.escapes[ei] < lo) ei++;
      const plain = stop => {
        while (layout.escapes[ei] < stop) {
          const pos = layout.escapes[ei++];
          target.append(document.createTextNode(body.slice(cursor, pos)));
          cursor = pos + 1;
        }
        target.append(document.createTextNode(body.slice(cursor, stop)));
      };
      for (const s of layout.spans) {
        if (s.end <= lo) continue;
        if (s.start >= hi) break;
        plain(s.start);
        const content = body.slice(s.inner_start, s.inner_end);
        if (s.type === "inline_code") {
          const code = document.createElement("code");
          code.textContent = content;
          target.append(code);
        } else appendCardFormula(target, content, body.slice(s.start,s.end), options, s.type === "display_math");
        cursor = s.end;
      }
      plain(hi);
    }
    if (text.startsWith("| ")) {
      if (another >= 0) return literal();
      for (const table of layout.tables) {
        if (at < table.start || end > table.end) continue;
        const [header, ...rows] = table.rows;
        const row = rows.find(r => r[0].start - 2 === at);
        const last = row?.findIndex(c => end === c.end || (end === c.end+2 && body.slice(c.end,end) === " |"));
        if (last == null || last < 0) break;
        appendChatTable(parent, header, [row.map((c,i) => i <= last ? c : null)], header.map(() => "left"),
          (cell,c) => c ? appendRange(cell,c.start,c.end) : appendOmittedCell(cell));
        parent.lastElementChild.querySelector("thead").title = "Column headings from the answer";
        return;
      }
      return literal();
    }
    // Equal prose can contain different authored spans. Compare every complete
    // range in its own coordinates, including host-inserted pipe escapes.
    let firstSpan = 0, firstEscape = 0;
    function rangeSignature(lo) {
      const hi = lo + text.length, marks = [];
      if (layout.tables.some(t => t.start < hi && t.end > lo
        && !t.rows.some(r => r.some(c => c.start <= lo && hi <= c.end)))) return null;
      while (layout.spans[firstSpan]?.end <= lo) firstSpan++;
      for (let i = firstSpan; layout.spans[i]?.start < hi; i++) {
        const s = layout.spans[i];
        if (s.start < lo || s.end > hi) return null;
        marks.push([s.type,s.start-lo,s.inner_start-lo,s.inner_end-lo,s.end-lo]);
      }
      while (layout.escapes[firstEscape] + 2 <= lo) firstEscape++;
      for (let i = firstEscape; layout.escapes[i] < hi; i++) {
        const pos = layout.escapes[i];
        if (pos < lo || pos + 2 > hi) return null;
        marks.push(pos-lo);
      }
      return marks.length ? JSON.stringify(marks) : null;
    }
    const signature = rangeSignature(at);
    if (signature === null) return literal();
    let hits = 1;
    for (let p = another; p >= 0; p = body.indexOf(text,p+1)) {
      if (++hits > 64 || rangeSignature(p) !== signature) return literal();
    }
    appendRange(parent,at,end);
  }

  function appendCardText(parent, text, options, body = "", verified = null) {
    if (verified?.body === body && !text.includes("\n")) {
      appendMappedAssertion(parent,text,options,body,verified);
      return;
    }
    const lines = text.split("\n");
    const plain = s => detailMath.append(parent, s, options);
    // A reviewed selection may consist solely of rows. Take only their column labels
    // from the uniquely matching answer table, not neighboring values or their citations.
    if (body && lines.length <= MAX_TABLE_ROWS && lines.every(l => /^\s*\|/.test(l))) {
      const at = body.indexOf(text), before = body.slice(0, at);
      if (at >= 0 && body.indexOf(text, at+1) < 0 && before.endsWith("\n")
        && before.split("\n").filter(l => l.trimStart().startsWith("```")).length % 2 === 0
        && /^(?:[ \t]*\[(?:txt|tbl|pg|eq|sec|fig|cap|doc|ref|unk|web)-[^\]\n]+\])*[ \t]*(?:\n|$)/.test(body.slice(at+text.length))) {
        const prior = before.trimEnd().split("\n");
        for (let j=prior.length-1; j>0 && prior.length-j<=MAX_TABLE_ROWS; j--) {
          if (!prior[j].includes("|")) break;
          const header = splitMarkdownTableRow(prior[j-1]);
          const align = header && header.length<=MAX_TABLE_COLUMNS && tableAlignments(prior[j], header.length);
          if (!align) continue;
          const rows = lines.map(l=>splitMarkdownTableRow(l));
          if (before.endsWith(prior.at(-1)+"\n") && rows.every(r=>r?.length===header.length)
            && rows.length*header.length<=MAX_TABLE_CELLS_PER_ANSWER
            && prior.slice(j+1).every(l=>markdownTableRow(l,header.length))) {
            appendChatTable(parent,header,rows,align,(cell,v)=>detailMath.append(cell,v,{...options,tableCell:true}));
            const head = parent.lastElementChild.querySelector("thead");
            head.title = "Column headings from the answer";
            return;
          }
          break;
        }
      }
    }
    let start = 0, fenced = false;
    for (let i = 0; i + 2 < lines.length; i++) {
      if (lines[i].trimStart().startsWith("```")) { fenced = !fenced; continue; }
      if (fenced) continue;
      const header = splitMarkdownTableRow(lines[i]);
      const align = header && header.length <= MAX_TABLE_COLUMNS && tableAlignments(lines[i+1], header.length);
      if (!align) continue;
      let j = i+2, valid = true;
      const rows = [];
      for (; j < lines.length && lines[j].includes("|") && lines[j].trim(); j++) {
        let cells = markdownTableRow(lines[j], header.length);
        // A reviewed assertion can end at a cell boundary inside the last row.
        // Confirm the full row against the bound answer; never copy its uncited cells.
        if (body && j === lines.length-1) {
          const at = body.indexOf(text);
          if (at >= 0 && body.indexOf(text, at+1) < 0) {
            const rest = body.slice(at+text.length).split("\n",1)[0];
            if (rest.trim() && !/^\s*\[(?:txt|tbl|pg|eq|sec|fig|cap|doc|ref|unk|web)-/.test(rest)) {
              const prefix = splitMarkdownTableRow(lines[j]);
              const full = markdownTableRow(lines[j]+rest, header.length);
              if (prefix && full && prefix.length < header.length && /\|\s*$/.test(lines[j])
                && prefix.every((v,k) => v === full[k])) cells = [...prefix, ...Array(header.length-prefix.length).fill(null)];
              else cells = null;
            }
          }
        }
        if (!cells || rows.length >= MAX_TABLE_ROWS || header.length*(rows.length+2)>MAX_TABLE_CELLS_PER_ANSWER)
          valid = false;
        if (valid) rows.push(cells);
      }
      if (!valid || !rows.length) { i = j-1; continue; }
      if (i>start) plain(lines.slice(start,i).join("\n")+"\n");
      appendChatTable(parent,header,rows,align,(cell,value)=>{
        if (value !== null) detailMath.append(cell,value,{...options,tableCell:true});
        else appendOmittedCell(cell);
      });
      start = j; i = j-1;
    }
    if (start < lines.length) plain(lines.slice(start).join("\n"));
  }

  function appendChatTable(parent, header, rows, alignments, appendCell) {
    const wrapper = document.createElement("div");
    wrapper.className = "chat-table-wrap";
    wrapper.dataset.testid = "chat-table-wrap";
    const table = document.createElement("table");
    table.className = "chat-table";
    table.dataset.testid = "chat-markdown-table";
    const head = document.createElement("thead");
    const headRow = document.createElement("tr");
    header?.forEach((value, index) => {
      const cell = document.createElement("th");
      cell.scope = "col";
      cell.className = `chat-table-align-${alignments[index]}`;
      appendCell(cell, value);
      headRow.append(cell);
    });
    const labels = [...headRow.children].map((cell) => cell.textContent.trim());
    head.append(headRow);
    const body = document.createElement("tbody");
    rows.forEach((row) => {
      const rowNode = document.createElement("tr");
      row.forEach((value, index) => {
        const cell = document.createElement("td");
        cell.className = `chat-table-align-${alignments[index] || "left"}`;
        cell.dataset.label = labels[index] || `Column ${index + 1}`;
        const content = document.createElement("div");
        content.className = "chat-table-cell-content";
        appendCell(content, value);
        cell.append(content);
        rowNode.append(cell);
      });
      body.append(rowNode);
    });
    if (header) table.append(head);
    table.append(body);
    wrapper.append(table);
    parent.append(wrapper);
    return body.lastElementChild?.lastElementChild?.firstElementChild;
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
        const row = markdownTableRow(lines[end], header.length)
          || (permissions.legacyMath && markdownTableRow(lines[end], header.length, true));
        if (!row) break;
        rows.push(row);
        end += 1;
      }
      const cellCount = header.length * (rows.length + 1);
      if (
        !rows.length || (end < lines.length && /(?:^\s*\||[ \t]\|[ \t]|\|\s*$)/.test(lines[end]))
        || budget.tables >= MAX_TABLES_PER_ANSWER
        || budget.tableCells + cellCount > MAX_TABLE_CELLS_PER_ANSWER
        || (end < lines.length && rows.length === MAX_TABLE_ROWS && splitMarkdownTableRow(lines[end]))
      ) {
        if (index > plainStart) {
          appendFormattedText(parent, lines.slice(plainStart, index).join("\n") + "\n", onLoadFailure, budget, permissions);
        }
        while (end < lines.length && lines[end].trim()) end += 1;
        appendFormattedText(parent, lines.slice(index, end).join("\n"), onLoadFailure, budget,
          {...permissions, verbatimTable: true});
        if (end < lines.length) parent.append(document.createTextNode("\n"));
        plainStart = index = end;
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
    // Explicit author notation always has first use of the existing render budget.
    for (const {node, span} of budget.deferredLegacyMath) {
      if (budget.mathTokens >= MAX_TOKENS_PER_ANSWER
        || budget.mathCharacters + span.latex.length > MAX_CHARACTERS_PER_ANSWER) continue;
      budget.mathTokens += 1;
      budget.mathCharacters += span.latex.length;
      node.className = "chat-math-inline";
      node.dataset.mathOrigin = "legacy-text";
      renderMathToken(loadKatex, node, span.latex, false, span.original, onLoadFailure, observeMath);
    }
  }

  function evidenceAnchorStarts(turn, permissions) {
    const trace = turn.evidenceTrace, anchors = trace?.citation_anchors;
    // Host-produced navigation only. The digest here is verified against the body in renderMapped.
    if (trace?.mode !== "evidence" || trace.answer_presentation_version !== 2
      || (turn.chatMode != null && turn.chatMode !== "evidence")
      || trace.semantic_review?.performed !== true || trace.semantic_review.evidence_supported !== true
      || !anchors || Object.keys(anchors).sort().join(",") !== "body_sha256,occurrences"
      || typeof anchors.body_sha256 !== "string" || !/^[0-9a-f]{64}$/.test(anchors.body_sha256)
      || !Array.isArray(anchors.occurrences) || anchors.occurrences.length > 512) return new Map();
    const starts = new Map();
    let last = -1;
    for (const row of anchors.occurrences) {
      if (!row || Object.keys(row).sort().join(",") !== "evidence_id,start"
        || !Number.isSafeInteger(row.start) || row.start <= last
        || !permissions.interactiveIds.has(row.evidence_id)
        || !turn.text.startsWith("[" + row.evidence_id + "]", row.start)) return new Map();
      last = row.start;
      starts.set(last, row.evidence_id);
    }
    return starts;
  }

  function showRetained(node, text, citations = []) {
    const notice = document.createElement("p");
    notice.className = "chat-review-notice";
    notice.dataset.presentationNotice = "";
    notice.setAttribute("role", "note");
    notice.textContent = "Answer formatting could not be verified. Showing the original text.";
    const body = document.createElement("span");
    body.dataset.retainedBody = "";
    let cursor = 0;
    for (const citation of citations) {
      body.append(document.createTextNode(text.slice(cursor, citation.start)));
      const button = citation.make();
      button.dataset.retainedCitation = "";
      button.classList.remove("docpin-evidence-reference");
      button.textContent = text.slice(citation.start, citation.end);
      body.append(button);
      cursor = citation.end;
    }
    body.append(document.createTextNode(text.slice(cursor)));
    node.replaceChildren(notice, body);
    node.dataset.presentationStatus = "unavailable";
  }

  async function renderMapped(node, text, supported, envelope, permissions, history, active) {
    const invalid = () => { throw Error("answer_presentation_invalid"); };
    if (!supported || (envelope != null && envelope.version !== 2)
      || (envelope?.layout && Object.hasOwn(envelope.layout, "version") && envelope.layout.version !== 2)
      || typeof text !== "string" || text.length > 65536 || /[\uD800-\uDFFF]/u.test(text)
      || new TextEncoder().encode(text).length > 65536) invalid();
    const hash = async value => [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value)))]
      .map(b => b.toString(16).padStart(2, "0")).join("");
    const bodyHash = await hash(text), trace = permissions.trace;
    if ((envelope && Object.hasOwn(envelope, "body_sha256") && envelope.body_sha256 !== bodyHash)
      || (trace.mode === "history" && trace.answer_record.body_sha256 !== bodyHash)) invalid();
    if (!active()) return;
    const layout = envelope?.layout;
    let rich = false;
    if (envelope?.body_sha256 === bodyHash && /^[0-9a-f]{64}$/.test(envelope.layout_sha256)
      && Object.keys(envelope).sort().join(",") === "body_sha256,layout,layout_sha256,version") {
      const {validateLayout, stableLayoutJson} = await import("./answer-layout.js");
      rich = validateLayout(text, layout) && await hash(stableLayoutJson(layout)) === envelope.layout_sha256;
    }
    if (!active()) return;
    if (!rich && !permissions.reviewedForFallback) invalid();
    // The presentation map grants no citation rights. Only the checked History suffix or
    // the host's body-bound Evidence occurrence can replace an otherwise literal token.
    const detailButtons = [];
    const citations = [];
    const navigation = new Map();
    if (trace.mode === "history" && !permissions.retainedHistory && permissions.historyMode) {
      for (const [occurrence, ref] of (history?.bindings || []).entries()) {
        const token = "[" + ref.evidence_id + "]";
        if (permissions.authorizedIds.has(ref.evidence_id) && text.startsWith(token, ref.start)) {
          citations.push({start: ref.start, end: ref.start + token.length,
            make() { navigation.set(occurrence, ref.evidence_id); return history.makeCitation(ref, occurrence); }});
        }
      }
    } else if (trace.mode === "evidence" && permissions.evidenceMode) {
      for (const [occurrence, match] of [...text.matchAll(CITATION_TOKEN_PATTERN)].entries()) {
        const id = match[0].slice(1, -1);
        const detail = trace.citation_details_body_sha256 === bodyHash ? permissions.details.get(occurrence) : null;
        const url = id.startsWith("web-") ? citationSourceUrl(trace, id) : "";
        const navigable = permissions.interactiveIds.has(id) && typeof trace.source_id === "string"
          && /^[A-Za-z0-9._-]{1,120}$/.test(trace.source_id);
        if (detail?.evidence_id !== id && (!navigable || trace.citation_anchors?.body_sha256 !== bodyHash
          || permissions.anchorStarts.get(match.index) !== id)) continue;
        if (!rich && !navigable && !url) continue;
        citations.push({start: match.index, end: match.index + match[0].length, make() {
          const button = createEvidenceReference(document, id, {interactive: true, className: "chat-citation-id"});
          button.dataset.citationOccurrence = String(occurrence);
          if (detail?.evidence_id === id) {
            attachEvidenceDetail(button, detail, permissions);
            detailButtons.push({button, markerStart:match.index});
          }
          if (navigable) navigation.set(occurrence, id);
          return button;
        }});
      }
    }

    if (!rich) {
      if (trace.mode === "history" && citations.length) {
        const chars = [...text];
        for (const block of trace.answer_record.blocks) {
          if (await hash(chars.slice(block.start, block.end).join("")) !== block.text_sha256) invalid();
        }
        if (!active()) return;
      }
      showRetained(node, text, citations);
      mappedNavigation.set(node, navigation);
      return;
    }

    const spans = layout.spans, escapes = layout.escapes;
    const pendingMath = [], mathNodes = [];
    let si = 0, ei = 0, ci = 0;
    function appendRange(parent, start, end) {
      let cursor = start;
      while (cursor < end) {
        while (citations[ci]?.start < cursor) ci++;
        const span = spans[si], citation = citations[ci];
        const next = Math.min(end, span?.start ?? end, escapes[ei] ?? end, citation?.start ?? end);
        if (next < cursor) invalid();
        if (next > cursor) parent.append(document.createTextNode(text.slice(cursor, next)));
        if (next === end) break;
        if (span?.start === next) {
          if (span.end > end) invalid();
          const code = span.type === "inline_code", display = span.type === "display_math";
          const element = document.createElement(code ? "code" : display ? "div" : "span");
          element.className = code ? "chat-code-inline" : display ? "chat-math-block" : "chat-math-inline";
          const source = text.slice(span.inner_start, span.inner_end);
          if (code) element.textContent = source;
          else {
            pendingMath.push(renderMathToken(loadKatex, element, source, display, text.slice(next, span.end),
              undefined, undefined, true));
            mathNodes.push(element);
          }
          parent.append(element);
          cursor = span.end;
          si++;
        } else if (escapes[ei] === next) {
          cursor = next + 1;
          ei++;
        } else {
          // Do not bind a marker crossing a cell, code/math or escape boundary.
          if (citation.end <= end && citation.end <= (span?.start ?? end)
            && citation.end <= (escapes[ei] ?? end)) {
            parent.append(citation.make());
            cursor = citation.end;
          } else cursor = next;
          ci++;
        }
      }
    }
    const content = document.createDocumentFragment();
    let cursor = 0;
    for (const table of layout.tables) {
      appendRange(content, cursor, table.start);
      const [header, ...rows] = table.rows;
      const lastCell = appendChatTable(content, header, rows, header.map(() => "left"),
        (cell, range) => appendRange(cell, range.start, range.end));
      cursor = table.end;
      while (citations[ci]?.start < cursor) ci++;
      // The host may append an exact, space-separated citation suffix after a table.
      while (citations[ci]?.start === cursor + 1 && text[cursor] === " ") {
        const citation = citations[ci];
        if (citation.end > (spans[si]?.start ?? text.length)) break;
        lastCell.append(document.createTextNode(" "), citation.make());
        cursor = citation.end;
        ci++;
      }
    }
    appendRange(content, cursor, text.length);
    if (!(await Promise.all(pendingMath)).every(Boolean)) invalid();
    if (!active()) return;
    for (const {button, markerStart} of detailButtons) assertionLayouts.set(button, {body:text, layout, markerStart});
    node.replaceChildren(content);
    mappedNavigation.set(node, navigation);
    node.dataset.presentationStatus = "verified";
    mathNodes.forEach(observeMath);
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

  function renderTurn(turn, mappedHistory) {
    if (!isFinalAssistantTurn(turn)) return null;
    const permissions = citationPermissions(turn);
    permissions.body = turn.text;
    permissions.legacyMath = ["evidence", "history"].includes(turn.evidenceTrace?.mode);
    permissions.details = citationDetails(turn, permissions);
    permissions.trace = turn.evidenceTrace;
    const trace = permissions.trace;
    permissions.retainedHistory = isRetainedHistoryTrace(trace);
    permissions.evidenceMode = !turn.chatMode || turn.chatMode === "evidence";
    permissions.historyMode = !turn.chatMode || turn.chatMode === "history";
    permissions.anchorStarts = evidenceAnchorStarts(turn, permissions);
    const history = trace?.mode === "history";
    const record = history ? trace.answer_record : null;
    const reviewedStatus = ["reviewed_complete", "reviewed_limited"].includes(trace?.delivery_status);
    permissions.reviewedForFallback = trace?.semantic_review?.performed === true
      && trace.semantic_review.evidence_supported === true && trace.semantic_review.accepted !== false && trace.retention == null
      && (history ? reviewedStatus && trace.semantic_review.accepted === true && record?.delivery_status === trace.delivery_status
        : trace.finalization_observed === true && (
          (trace.sufficiency === "sufficient" && (trace.delivery_status == null || trace.delivery_status === "reviewed_complete"))
          || (trace.sufficiency === "insufficient" && trace.delivery_status === "reviewed_limited")));
    const marked = permissions.legacyMath && (Object.hasOwn(trace, "answer_presentation")
      || (!history && Object.hasOwn(trace, "citation_anchors"))
      || (Object.hasOwn(trace, "answer_presentation_version") && trace.answer_presentation_version !== 1)
      || (record && (Object.hasOwn(record, "answer_presentation") || ![1, 2].includes(record.version))));
    const citationKey = JSON.stringify([permissions.legacyMath, permissions.retainedHistory, [...permissions.authorizedIds], [...permissions.interactiveIds],
      [...permissions.details], turn.evidenceTrace?.citation_details_body_sha256,
      turn.evidenceTrace?.citation_detail_quotes,
      turn.evidenceTrace?.external_sources, marked ? [trace.answer_presentation_version,
        trace.answer_presentation, record, trace.citation_map, trace.citation_explanations, trace.source_id,
        trace.artifact_generation, permissions.evidenceMode, permissions.historyMode, permissions.reviewedForFallback,
        trace.citation_anchors?.body_sha256, [...permissions.anchorStarts]] : [trace?.source_id, trace?.artifact_generation]]);
    const cached = finalAnswerNodeCache.get(turn.id);
    if (cached?.source === turn.text && cached.citationKey === citationKey) return cached.node;
    if (openCitationDetail && cached?.node.contains(openCitationDetail.button)) openCitationDetail.close();
    releaseMath(cached?.node);
    const node = document.createElement("div");
    node.className = "chat-final-answer";
    node.dataset.testid = "chat-final-answer";
    if (marked) {
      const text = turn.text;
      const envelope = structuredClone(history ? record?.answer_presentation : trace.answer_presentation);
      const supported = history ? record?.version === 3
        && (!Object.hasOwn(trace, "answer_presentation_version") || trace.answer_presentation_version === 2)
        && (trace.answer_presentation == null || trace.answer_presentation.version === 2)
        : trace.answer_presentation_version === 2;
      node.dataset.presentationStatus = "pending";
      node.textContent = text;
      const active = () => finalAnswerNodeCache.get(turn.id)?.node === node;
      void renderMapped(node, text, supported, envelope, permissions, mappedHistory, active).catch(() => {
        if (!active()) return;
        showRetained(node, text);
      });
    } else appendAnswerContent(node, turn.text, () => {
      const current = finalAnswerNodeCache.get(turn.id);
      if (current?.node === node) finalAnswerNodeCache.delete(turn.id);
    }, permissions);
    finalAnswerNodeCache.set(turn.id, { source: turn.text, citationKey, node });
    return node;
  }

  function hasMappedOccurrence(node, id, occurrence) {
    return Number.isSafeInteger(occurrence) && occurrence >= 0 && mappedNavigation.get(node)?.get(occurrence) === id;
  }

  return Object.freeze({ prune, renderTurn, attachCitationDetail, hasMappedOccurrence });
}
