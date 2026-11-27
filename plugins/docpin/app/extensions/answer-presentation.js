import {unsafeString} from "./docpin-client.js";
import {authorMathSource} from "./math-presentation.js";
import {singleDollarMathEnd, splitMarkdownTableRow} from "../assets/chat-math.js";
import {validateLayout} from "../assets/answer-layout.js";

const obj = properties => ({type: "object", properties, required: Object.keys(properties), additionalProperties: false});
const list = (items, minItems, maxItems) => ({type: "array", items, minItems, maxItems});
const tag = (...values) => ({type: "string", enum: values});
const str = maxLength => ({type: "string", minLength: 1, maxLength});
const inline = obj({type: tag("text", "inline_code", "inline_math"), text: str(16000)});
const cell = list(inline, 0, 64);
const cells = list(cell, 2, 12);
export const AUTHOR_PRESENTATION = "Use ordered parts. text contains ordinary prose (include spaces between parts); "
  + "inline_math and display_math put exact KaTeX without delimiters in text, inline_code puts literal code without backticks in text. "
  + "Use a sole table part for a rectangular comparison: header and each row are arrays of cells, each cell an array of inline parts. "
  + "Use null for unused fields and [] for an intentionally empty data cell. "
  + "Use single-line inline_math in cells, e.g. p(y|x), not code, plain text, or a manually escaped pipe. "
  + "Place multiline display_math outside the table. Do not write raw Markdown tables or citation markers; the host owns their syntax.";
// Pi strict sampling does not support unions of objects. Its nullable fields
// describe the same disjoint cases which the host enforces below.
const nullable = schema => ({...schema, type: [schema.type, "null"]});
export const answerPartsSchema = {description: AUTHOR_PRESENTATION,
  ...list({...obj({type: tag("text", "inline_code", "inline_math", "display_math", "table"),
    text: nullable(str(16000)), header: nullable(cells), rows: nullable(list(cells, 1, 60))}),
    required: ["type"]}, 1, 64)};

const exact = (row, ...keys) => row && typeof row === "object" && !Array.isArray(row)
  && Object.keys(row).length === keys.length && keys.every(key => Object.hasOwn(row, key));
const check = (ok, message) => {if (!ok) throw Error("answer_presentation_" + message);};
const reference = /\b(?:(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}|web-[0-9a-f]{12})\b/i;
// Reject unambiguous syntax, not prose about a comparison. No equation is guessed or rewritten.
const untyped = /\\(?:[A-Za-z]+|[()[\]])|\$\$|\b[pP]\s*\([^()\n]{0,100}\|[^()\n]{1,100}\)|(?:^|[\s(])\|[a-zA-Z\p{Script=Greek}]\|(?=$|[\s.,)])|[A-Za-z0-9)\]\p{Script=Greek}]\s*[=≤≥≠≈≡]\s*[(+\-−A-Za-z0-9\p{Script=Greek}]|[\^_]\{|[\p{Script=Greek}][_^]/u;
const scriptedMath = /[∫∬∭∮∑∏]\s*[_^₀-₉⁰¹²³⁴-⁹]|(?:^|[^\p{L}\p{N}_])[A-Za-z\p{Script=Greek}](?:_[A-Za-z0-9]+)?\^(?:[-+]?\d+|\{)/u;
const rawTable = /(?:^|\n)\s*\|[^\n]*\||(?:^|\n)\s*:?-{3,}:?\s*\|/u;
export const presentationBudget = () => ({tables: 0, cells: 0, math: 0, mathChars: 0, code: 0});

export function serializeAnswerParts(parts, budget = presentationBudget(), maxLength = 16000) {
  let size = 0;
  const count = value => {
    size += value.length;
    check(size <= maxLength, "too_large");
    return value;
  };
  const line = (values, inCell) => {
    check(Array.isArray(values) && values.length >= 1 && values.length <= 64, "parts_invalid");
    let result = "", display = false, pending = "";
    const flush = () => {
      if (!pending) return;
      check(!untyped.test(pending) && !scriptedMath.test(pending) && (inCell || !rawTable.test(pending))
        && ![...pending.matchAll(/\$/g)].some(m => singleDollarMathEnd(pending, m.index) >= 0), "use_typed_parts");
      result += count(inCell ? pending.replaceAll("|", "\\|") : pending);
      pending = "";
    };
    for (const supplied of values) {
      const part = !inCell && supplied && (Object.hasOwn(supplied, "header") || Object.hasOwn(supplied, "rows"))
        ? Object.fromEntries(Object.entries(supplied).filter(([key, value]) =>
          !(["header", "rows"].includes(key) && value === null))) : supplied;
      if (part?.type === "text" || part?.type === "inline_code") {
        check(exact(part, "type", "text") && typeof part.text === "string" && part.text.length > 0
          && part.text.length <= maxLength && !unsafeString(part.text) && !reference.test(part.text)
          && !/[\r\u0080-\u009f]/u.test(part.text) && !part.text.includes("\x60")
          && (!(inCell || part.type === "inline_code") || !/[\n\u2028\u2029]/u.test(part.text)), "text_invalid");
      }
      if (display && !part.text?.startsWith("\n")) result += count("\n");
      display = false;
      if (part?.type === "text") {
        pending += part.text;
        check(pending.length <= maxLength, "too_large");
        continue;
      }
      flush();
      if (part?.type === "inline_code") {
        check(++budget.code <= 128, "code_limit");
        result += count("\x60" + part.text + "\x60");
        continue;
      }
      display = part?.type === "display_math";
      check(exact(part, "type", "text") && (part.type === "inline_math" || (display && !inCell))
        && typeof part.text === "string" && part.text.length <= 4000 && !reference.test(part.text)
        && !/[\u0080-\u009f]/u.test(part.text)
        && (!inCell || !/[\r\n\u2028\u2029]/u.test(part.text)), "math_invalid");
      const latex = authorMathSource(part.text, display);
      check(latex && !/\\$/u.test(result), "math_invalid");
      budget.mathChars += latex.length;
      check(++budget.math <= 768 && budget.mathChars <= 16000, "math_limit");
      if (display && result && !result.endsWith("\n")) result += count("\n");
      result += count(display ? "\\[" + latex + "\\]" : "\\(" + latex + "\\)");
    }
    flush();
    check(result.trim() && !reference.test(result) && !unsafeString(result), "text_invalid");
    return result;
  };
  const table = parts?.[0];
  if (table?.type !== "table") return line(parts, false);
  check(Array.isArray(parts) && parts.length === 1 && (exact(table, "type", "header", "rows")
    || exact(table, "type", "text", "header", "rows") && table.text === null)
    && Array.isArray(table.header) && table.header.length >= 2 && table.header.length <= 12
    && Array.isArray(table.rows) && table.rows.length >= 1 && table.rows.length <= 60, "table_invalid");
  const n = table.header.length;
  budget.cells += n * (1 + table.rows.length);
  check(++budget.tables <= 12 && budget.cells <= 512, "table_limit");
  const row = (cells, allowEmpty) => {
    check(Array.isArray(cells) && cells.length === n, "table_invalid");
    return "| " + cells.map(parts => allowEmpty && Array.isArray(parts) && !parts.length ? "" : line(parts, true)).join(" | ") + " |";
  };
  const text = [row(table.header, false), "| " + Array(n).fill("---").join(" | ") + " |", ...table.rows.map(r => row(r, true))].join("\n");
  check(text.length <= maxLength, "too_large");
  return text;
}

// A scoped edit splices canonical bytes into an original. Even individually
// valid patches must leave their combined table shape and reader budgets intact.
export function checkPresentedAssembly(text) {
  const budget = presentationBudget();
  for (const paragraph of text.split(/\n\s*\n/u)) {
    const markers = /\\[()[\]]|\x60/gu;
    let match;
    while ((match = markers.exec(paragraph))) {
      const open = match[0];
      check(open === "\x60" || open === "\\(" || open === "\\[", "assembly_delimiter");
      const close = open === "\x60" ? open : open === "\\(" ? "\\)" : "\\]";
      const end = paragraph.indexOf(close, markers.lastIndex);
      check(end >= 0, "assembly_delimiter");
      if (open === "\x60") check(++budget.code <= 128 && !paragraph.slice(markers.lastIndex, end).includes("\n"), "code_limit");
      else {
        budget.mathChars += end - markers.lastIndex;
        check(++budget.math <= 768 && budget.mathChars <= 16000, "math_limit");
      }
      markers.lastIndex = end + close.length;
    }
    const lines = paragraph.split("\n");
    const divider = lines.findIndex(line => /^\| (?:--- \| ){1,11}--- \|$/u.test(line));
    if (divider < 0) continue;
    check(divider === 1 && lines.length >= 3 && lines.length <= 62, "assembly_table");
    const columns = splitMarkdownTableRow(lines[1])?.length;
    check(columns >= 2 && columns <= 12 && lines.every(line => line.startsWith("| ") && line.endsWith(" |")
      && splitMarkdownTableRow(line)?.length === columns), "assembly_table");
    budget.cells += columns * (lines.length - 1);
    check(++budget.tables <= 12 && budget.cells <= 512, "table_limit");
  }
}

// Emit offsets at the moment bytes are written. Never recover a field's type or
// an inserted escape from the appearance of the completed answer.
export function serializeMappedAnswerParts(parts, budget = presentationBudget(), maxLength = 16000) {
  check(Number.isSafeInteger(maxLength) && maxLength > 0 && maxLength <= 65536, "too_large");
  const used = {...budget};
  check(Object.keys(presentationBudget()).every(k => Number.isSafeInteger(used[k]) && used[k] >= 0), "budget_invalid");
  const layout = {version: 2, unit: "utf16", spans: [], tables: [], escapes: []};
  let text = "";
  const write = value => {
    check(text.length + value.length <= maxLength, "too_large");
    text += value;
  };
  const safe = value => !reference.test(value) && !unsafeString(value)
    && !/[\r\u0080-\u009f\uD800-\uDFFF]/u.test(value);
  const inline = (values, inCell) => {
    check(Array.isArray(values) && values.length > 0 && values.length <= 64, "parts_invalid");
    const initial = text.length;
    let previousDisplay = false, visible = "";
    for (const p of values) {
      check(exact(p, "type", "text") || (!inCell && exact(p, "type", "text", "header", "rows")
        && p.header === null && p.rows === null) || (!inCell && exact(p, "type", "text", "header") && p.header === null)
        || (!inCell && exact(p, "type", "text", "rows") && p.rows === null), "parts_invalid");
      const value = p.text, display = p.type === "display_math", code = p.type === "inline_code";
      check((p.type === "text" || code || p.type === "inline_math" || display && !inCell)
        && typeof value === "string" && value.length && value.length <= 16000 && safe(value)
        && (!(inCell || code || p.type === "inline_math") || !/[\n\u2028\u2029]/u.test(value)), "text_invalid");
      if (previousDisplay && !value.startsWith("\n") || display && text.length > initial && !text.endsWith("\n")) {
        write("\n");
        visible += "\n";
      }
      previousDisplay = display;
      visible += value;
      if (p.type === "text") {
        if (!inCell) write(value);
        else {
          let last = 0;
          for (const match of value.matchAll(/\|/g)) {
            write(value.slice(last, match.index));
            layout.escapes.push(text.length);
            write("\\|");
            last = match.index + 1;
          }
          write(value.slice(last));
        }
        continue;
      }
      if (code) check(++used.code <= 128, "code_limit");
      else {
        check(value.trim() && value.length <= 4000, "math_invalid");
        used.mathChars += value.length;
        check(++used.math <= 768 && used.mathChars <= 16000, "math_limit");
      }
      const start = text.length;
      write(code ? "`" : display ? "\\[" : "\\(");
      const inner_start = text.length;
      write(value);
      const inner_end = text.length;
      write(code ? "`" : display ? "\\]" : "\\)");
      layout.spans.push({type: p.type, start, end: text.length, inner_start, inner_end});
    }
    check(text.slice(initial).trim() && safe(visible), "text_invalid");
  };
  const table = parts?.[0];
  if (table?.type !== "table") inline(parts, false);
  else {
    check(Array.isArray(parts) && parts.length === 1 && (exact(table, "type", "header", "rows")
      || exact(table, "type", "text", "header", "rows") && table.text === null)
      && Array.isArray(table.header) && table.header.length >= 2 && table.header.length <= 12
      && Array.isArray(table.rows) && table.rows.length >= 1 && table.rows.length <= 60, "table_invalid");
    const width = table.header.length, rows = [];
    used.cells += width * (1 + table.rows.length);
    check(++used.tables <= 12 && used.cells <= 512, "table_limit");
    for (const [i, partsRow] of [table.header, ...table.rows].entries()) {
      check(Array.isArray(partsRow) && partsRow.length === width, "table_invalid");
      const row = [];
      write("| ");
      for (const [j, content] of partsRow.entries()) {
        if (j) write(" | ");
        const start = text.length;
        if (!(i && Array.isArray(content) && !content.length)) inline(content, true);
        row.push({start, end: text.length});
      }
      rows.push(row);
      write(" |");
      if (i < table.rows.length) write("\n");
      if (i === 0) write("| " + Array(width).fill("---").join(" | ") + " |\n");
    }
    layout.tables.push({start: 0, end: text.length, rows});
  }
  check(safe(text) && validateLayout(text, layout), "layout_invalid");
  Object.assign(budget, used);
  return {text, layout};
}
