// Public, coordinate-only format. No Markdown discovery, source ids or DOM.
const bodyLimit = 65536;
const empty = () => ({version: 2, unit: "utf16", spans: [], tables: [], escapes: []});
const bad = () => { throw Error("answer_layout_invalid"); };
const isData = (obj, key) => {
  const descriptor = Object.getOwnPropertyDescriptor(obj, key);
  return descriptor?.enumerable && Object.hasOwn(descriptor, "value");
};
const record = (obj, ...keys) => obj !== null && typeof obj === "object"
  && [Object.prototype, null].includes(Object.getPrototypeOf(obj))
  && Reflect.ownKeys(obj).length === keys.length && keys.every(key => isData(obj, key));
const list = (obj, limit) => {
  if (!Array.isArray(obj) || Object.getPrototypeOf(obj) !== Array.prototype || obj.length > limit
    || Reflect.ownKeys(obj).length !== obj.length + 1) return false;
  for (let i = 0; i < obj.length; i++) if (!isData(obj, i)) return false;
  return true;
};
const legal = (text, n) => Number.isSafeInteger(n) && n >= 0 && n <= text.length
  && !(text.charCodeAt(n - 1) >= 0xd800 && text.charCodeAt(n - 1) <= 0xdbff
    && text.charCodeAt(n) >= 0xdc00 && text.charCodeAt(n) <= 0xdfff);
const validBody = text => typeof text === "string" && text.length <= bodyLimit
  && !/[\u0000-\u0008\u000b-\u001f\u007f-\u009f\uD800-\uDFFF]/u.test(text)
  && new TextEncoder().encode(text).length <= bodyLimit;
const tokens = new Map([["inline_math", ["\\(", "\\)"]], ["display_math", ["\\[", "\\]"]],
  ["inline_code", ["`", "`"]]]);
const newline = /[\r\n\u2028\u2029]/u;
// Unknown TeX can be shown literally; rendering never gets trust permissions.
const unsafeMath = /\\(?:href|url|includegraphics|htmlClass|htmlId|htmlStyle|htmlData)\b|\[redacted\]|[\u0000-\u0009\u000b-\u001f\u007f-\u009f]/u;

const layoutRoot = layout => record(layout, "version", "unit", "spans", "tables", "escapes")
  && layout.version === 2 && layout.unit === "utf16" && list(layout.spans, 896)
  && list(layout.tables, 12) && list(layout.escapes, bodyLimit / 2);

export function validateLayout(text, layout) {
  if (!validBody(text) || !layoutShape(layout) || layout.escapes.length > Math.floor(text.length / 2)) return false;
  let previousEnd = 0, cells = [], code = 0, math = 0, mathChars = 0;
  for (const table of layout.tables) {
    if (!legal(text, table.start) || !legal(text, table.end)
      || table.start < previousEnd || table.end <= table.start) return false;
    const width = table.rows[0].length;
    let offset = table.start;
    const take = literal => {
      if (!text.startsWith(literal, offset)) return false;
      offset += literal.length;
      return true;
    };
    for (const [i, row] of table.rows.entries()) {
      if (!take("| ")) return false;
      for (const [j, cell] of row.entries()) {
        if (j && !take(" | ")) return false;
        if (cell.start !== offset || !legal(text, cell.start) || !legal(text, cell.end)
          || cell.end < cell.start || cell.end > table.end) return false;
        const value = text.slice(cell.start, cell.end);
        if (newline.test(value) || (!i && !value.trim())) return false;
        cells.push(cell);
        offset = cell.end;
      }
      if (!take(" |") || (i < table.rows.length - 1 && !take("\n"))) return false;
      if (i === 0 && !take("| " + Array(width).fill("---").join(" | ") + " |\n")) return false;
    }
    if (table.end !== offset) return false;
    previousEnd = table.end;
  }
  // Sorted disjoint ranges let both passes check containment in linear time.
  const within = (ranges, index, start, end) => {
    while (ranges[index]?.end <= start) index++;
    const range = ranges[index];
    return [index, !!range && start >= range.start && end <= range.end,
      !!range && range.start < end];
  };
  previousEnd = 0;
  let ti = 0, ci = 0, nested, overlaps;
  for (const span of layout.spans) {
    if (!legal(text, span.start) || !legal(text, span.end) || !legal(text, span.inner_start) || !legal(text, span.inner_end)
      || span.start < previousEnd || span.inner_end <= span.inner_start) return false;
    const [open, close] = tokens.get(span.type);
    if (span.inner_start !== span.start + open.length || span.end !== span.inner_end + close.length
      || !text.startsWith(open, span.start) || !text.startsWith(close, span.inner_end)) return false;
    const source = text.slice(span.inner_start, span.inner_end);
    if (span.type !== "display_math" && newline.test(source)) return false;
    if (span.type === "inline_code") {
      if (++code > 128 || source.length > 16000) return false;
    } else if (!source.trim() || source.length > 4000 || unsafeMath.test(source)
      || ++math > 768 || (mathChars += source.length) > 16000) return false;
    [ti, , overlaps] = within(layout.tables, ti, span.start, span.end);
    [ci, nested] = within(cells, ci, span.start, span.end);
    if (overlaps && (!nested || span.type === "display_math")) return false;
    previousEnd = span.end;
  }
  let si = 0;
  ci = previousEnd = 0;
  for (const pos of layout.escapes) {
    if (!legal(text, pos) || pos < previousEnd || !text.startsWith("\\|", pos)) return false;
    [ci, nested] = within(cells, ci, pos, pos + 2);
    [si, , overlaps] = within(layout.spans, si, pos, pos + 2);
    if (!nested || overlaps) return false;
    previousEnd = pos + 2;
  }
  return true;
}

function layoutShape(layout) {
  if (!layoutRoot(layout)) return false;
  const offset = v => Number.isSafeInteger(v) && v >= 0 && v <= bodyLimit;
  let cellCount = 0;
  for (const table of layout.tables) {
    if (!record(table, "start", "end", "rows") || !offset(table.start) || !offset(table.end)
      || !list(table.rows, 61) || table.rows.length < 2) return false;
    for (const row of table.rows) {
      if (!list(row, 12) || row.length < 2 || row.length !== table.rows[0].length
        || (cellCount += row.length) > 512) return false;
      for (const cell of row) if (!record(cell, "start", "end") || !offset(cell.start) || !offset(cell.end)) return false;
    }
  }
  for (const span of layout.spans) {
    if (!record(span, "type", "start", "end", "inner_start", "inner_end") || !tokens.has(span.type)
      || ![span.start, span.end, span.inner_start, span.inner_end].every(offset)) return false;
  }
  return layout.escapes.every(offset);
}

// Layout keys and values are closed, ASCII and integral. Sorted compact JSON is
// therefore identical to Python's sort_keys=True, separators=(",", ":").
export function stableLayoutJson(layout) {
  if (!layoutShape(layout)) bad();
  const encode = v => Array.isArray(v) ? "[" + v.map(encode).join(",") + "]"
    : typeof v !== "object" ? JSON.stringify(v)
    : "{" + Object.keys(v).sort().map(k => JSON.stringify(k) + ":" + encode(v[k])).join(",") + "}";
  return encode(layout);
}

function appendRanges(to, from, delta, start, end) {
  const include = item => item.start >= start && item.end <= end;
  const shifted = item => ({start: item.start + delta, end: item.end + delta});
  for (const span of from.spans.filter(include)) to.spans.push({type: span.type, ...shifted(span),
    inner_start: span.inner_start + delta, inner_end: span.inner_end + delta});
  for (const table of from.tables.filter(include)) to.tables.push({...shifted(table),
    rows: table.rows.map(row => row.map(shifted))});
  for (const pos of from.escapes) if (pos >= start && pos + 2 <= end) to.escapes.push(pos + delta);
}

export function combineLayouts(text, placements) {
  if (!validBody(text) || !list(placements, 4096)) bad();
  const result = empty();
  if (!placements.every(p => record(p, "start", "text", "layout") && legal(text, p.start)
    && typeof p.text === "string")) bad();
  let end = 0;
  for (const p of [...placements].sort((a, b) => a.start - b.start || a.text.length - b.text.length)) {
    if (p.start < end || !text.startsWith(p.text, p.start) || !validateLayout(p.text, p.layout)) bad();
    end = p.start + p.text.length;
    appendRanges(result, p.layout, p.start, 0, p.text.length);
  }
  if (!validateLayout(text, result)) bad();
  return result;
}

export function sliceLayout(text, layout, start, end) {
  if (!validateLayout(text, layout) || !legal(text, start) || !legal(text, end) || end < start) return null;
  const cuts = (a, b) => (a < start && start < b) || (a < end && end < b);
  if ([...layout.tables, ...layout.spans].some(r => cuts(r.start, r.end))
    || layout.escapes.some(pos => cuts(pos, pos + 2))) return null;
  const result = empty();
  appendRanges(result, layout, -start, start, end);
  return result;
}
