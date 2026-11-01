import fs from "node:fs";
import vm from "node:vm";

const OPTIONS = Object.freeze({throwOnError: true, strict: "error", trust: false, maxExpand: 500, maxSize: 10});
const COMMANDS = new Set(["\\frac", "\\sqrt", "\\left", "\\right", "\\times", "\\cdot", "\\div",
  "\\leq", "\\geq", "\\ln", "\\exp", "\\approx", "\\,", "\\;", "\\!", "\\ "]);
const EXTENDED_COMMANDS = new Set(["\\ln", "\\exp", "\\approx"]);
const RELATIONS = new Map([["=", "="], ["<", "<"], [">", ">"], ["\\leq", "<="], ["\\geq", ">="],
  ["\\approx", "approx"]]);
const OPERATORS = new Map([["+", "+"], ["-", "-"], ["/", "/"], ["*", "*"],
  ["\\times", "*"], ["\\cdot", "*"], ["\\div", "/"]]);
const ROUNDED_DECIMAL = /^[+-]?(?:\d+\.\d+|\.\d+)$/;
const LIMIT = Object.freeze({text: 16_384, formula: 512, spans: 16, relations: 64, nodes: 256, depth: 16, bits: 256});
let katex;

function parse(source, extended) {
  if (source.length > LIMIT.formula || /[%#$@\x00-\x08\x0b\x0c\x0e-\x1f]/.test(source)
    || (source.match(/\\(?:[A-Za-z]+|.)/g) || []).some(command => !COMMANDS.has(command)
      || !extended && EXTENDED_COMMANDS.has(command))) throw new Error("unknown");
  let depth = 0;
  for (const char of source) {
    if ("{([".includes(char) && ++depth > LIMIT.depth) throw new Error("unknown");
    if ("})]".includes(char)) depth--;
  }
  if (!katex) {
    const sandbox = {module: {exports: {}}, exports: {}};
    vm.runInNewContext(fs.readFileSync(new URL("../vendor/katex/katex.min.js", import.meta.url), "utf8"),
      sandbox, {filename: "vendor/katex/katex.min.js", timeout: 1_000});
    katex = sandbox.module.exports;
  }
  return katex.__parse(source, OPTIONS);
}

function rational(numerator, denominator = 1n) {
  if (!denominator) throw new Error("unknown");
  if (denominator < 0n) {numerator = -numerator; denominator = -denominator;}
  let a = numerator < 0n ? -numerator : numerator, b = denominator;
  while (b) [a, b] = [b, a % b];
  const pair = [numerator / a, denominator / a];
  return pair.every(value => (value < 0n ? -value : value).toString(2).length <= LIMIT.bits) ? pair : null;
}

function quantity(value, exact = null, error = 0) {
  if (exact) value = Number(exact[0]) / Number(exact[1]);
  if (!Number.isFinite(value) || value !== 0 && Math.abs(value) < 2 ** -1022
    || !exact && (!Number.isFinite(error) || error < 0)
    || value === 0 && (exact ? exact[0] !== 0n : error > 0)) throw new Error("unknown");
  return {value, exact, error: exact ? 0 : error + Math.abs(value) * Number.EPSILON * 8};
}

function literal(text) {
  if (!/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(text) || text.length > 64) throw new Error("unknown");
  const [whole, fraction = ""] = text.split(".");
  return quantity(Number(text), rational(BigInt((whole || "0") + fraction), 10n ** BigInt(fraction.length)));
}

function binary(op, a, b) {
  let exact = null;
  if (op === "/" && Math.abs(b.value) <= b.error) throw new Error("unknown");
  if (a.exact && b.exact) {
    const [n, d] = a.exact, [m, e] = b.exact;
    exact = op === "+" ? rational(n * e + m * d, d * e) : op === "-" ? rational(n * e - m * d, d * e)
      : op === "*" ? rational(n * m, d * e) : rational(n * e, d * m);
  }
  const value = op === "+" ? a.value + b.value : op === "-" ? a.value - b.value
    : op === "*" ? a.value * b.value : a.value / b.value;
  if (value === 0 && (op === "*" && a.value !== 0 && b.value !== 0 || op === "/" && a.value !== 0)) {
    throw new Error("unknown");
  }
  const error = op === "+" || op === "-" ? a.error + b.error : op === "*"
    ? Math.abs(a.value) * b.error + Math.abs(b.value) * a.error + a.error * b.error
    : (a.error + Math.abs(value) * b.error) / (Math.abs(b.value) - b.error);
  return quantity(value, exact, error);
}

function integerRoot(value, degree) {
  let low = 0n, high = value + 1n;
  while (high - low > 1n) {
    const middle = (low + high) / 2n;
    if (middle ** BigInt(degree) <= value) low = middle; else high = middle;
  }
  return low ** BigInt(degree) === value ? low : null;
}

function root(a, degree) {
  if (!Number.isInteger(degree) || degree < 2 || degree > 16
    || a.value < 0 && degree % 2 === 0 || !a.exact && Math.abs(a.value) <= a.error) throw new Error("unknown");
  let exact = null;
  if (a.exact) {
    const n = integerRoot(a.exact[0] < 0n ? -a.exact[0] : a.exact[0], degree);
    const d = integerRoot(a.exact[1], degree);
    if (n !== null && d !== null) exact = rational(a.value < 0 ? -n : n, d);
  }
  const value = Math.sign(a.value) * Math.abs(a.value) ** (1 / degree);
  const error = a.error ? a.error / (degree * (Math.abs(a.value) - a.error) ** (1 - 1 / degree)) : 0;
  return quantity(value, exact, error);
}

function power(a, exponent) {
  if (!exponent.exact || exponent.exact[1] !== 1n || Math.abs(exponent.value) > 64
    || exponent.value <= 0 && Math.abs(a.value) <= a.error) throw new Error("unknown");
  const count = BigInt(Math.abs(exponent.value));
  let exact = null;
  if (a.exact) exact = exponent.value < 0
    ? rational(a.exact[1] ** count, a.exact[0] ** count) : rational(a.exact[0] ** count, a.exact[1] ** count);
  const value = a.value ** exponent.value;
  if (value === 0 && a.value !== 0) throw new Error("unknown");
  const magnitude = exponent.value < 1 ? Math.abs(a.value) - a.error : Math.abs(a.value) + a.error;
  const error = a.error ? Math.abs(exponent.value) * a.error * magnitude ** (exponent.value - 1) : 0;
  return quantity(value, exact, error);
}

function transcendental(name, a) {
  if (name === "\\ln" && a.exact && a.exact[0] === a.exact[1]) return literal("0");
  if (name === "\\exp" && a.exact && a.exact[0] === 0n) return literal("1");
  // Include conversion uncertainty even for exact rationals before a nonlinear operation.
  const error = a.error + Math.abs(a.value) * Number.EPSILON * 8;
  const low = a.value - error, high = a.value + error;
  if (!Number.isFinite(low) || !Number.isFinite(high)) throw new Error("unknown");
  if (name === "\\ln") {
    if (low <= 0 || low <= 1 && high >= 1) throw new Error("unknown");
    return quantity(Math.log(a.value), null, error / low);
  }
  const lower = Math.exp(low), upper = Math.exp(high), value = Math.exp(a.value);
  if (lower < 2 ** -1022 || !Number.isFinite(upper)) throw new Error("unknown");
  return quantity(value, null, Math.max(value - lower, upper - value) + upper * Number.EPSILON * 8);
}

// Evaluate only KaTeX's admitted AST nodes; no raw-expression parser or eval.
function evaluate(nodes, budget, depth = 0, extended = false) {
  if (depth > LIMIT.depth) throw new Error("unknown");
  const tokens = [];
  let digits = "", end = -1;
  const flush = () => {if (digits) {tokens.push(literal(digits)); digits = "";}};
  const emit = node => {
    if (++budget.nodes > LIMIT.nodes || !node || node.mode !== "math") throw new Error("unknown");
    if (node.type === "textord" && /^[\d.]$/.test(node.text)) {
      if (digits && node.loc?.start !== end) throw new Error("unknown");
      digits += node.text; end = node.loc?.end;
      return;
    }
    if (node.type === "supsub" && !node.sub && node.sup) {
      // Invisible braces do not disambiguate a power on a function argument.
      if (tokens.at(-1)?.fn && node.base?.type === "ordgroup") throw new Error("unknown");
      emit(node.base); flush();
      tokens.push({power: evaluate([node.sup], budget, depth + 1, extended)});
      return;
    }
    flush();
    if (node.type === "ordgroup") tokens.push({...evaluate(node.body, budget, depth + 1, extended), grouped: true});
    else if (node.type === "leftright" && (node.left === "(" && node.right === ")"
      || extended && node.left === "[" && node.right === "]")) {
      tokens.push({...evaluate(node.body, budget, depth + 1, extended), grouped: true});
    } else if (node.type === "genfrac" && node.hasBarLine && !node.continued && !node.leftDelim && !node.rightDelim) {
      tokens.push(binary("/", evaluate([node.numer], budget, depth + 1, extended), evaluate([node.denom], budget, depth + 1, extended)));
    } else if (node.type === "sqrt") {
      const degree = node.index ? evaluate([node.index], budget, depth + 1, extended) : literal("2");
      if (!degree.exact || degree.exact[1] !== 1n) throw new Error("unknown");
      tokens.push(root(evaluate([node.body], budget, depth + 1, extended), degree.value));
    } else if (node.type === "op" && !node.symbol && ["\\ln", "\\exp"].includes(node.name)) {
      tokens.push({fn: node.name});
    } else if (node.type === "atom" && OPERATORS.has(node.text)) tokens.push(OPERATORS.get(node.text));
    else if (node.type === "textord" && OPERATORS.has(node.text)) tokens.push(OPERATORS.get(node.text));
    else if (node.type === "atom" && (extended ? ["(", ")", "[", "]"] : ["(", ")"]).includes(node.text)) tokens.push(node.text);
    else if (node.type !== "spacing" || !["\\,", "\\;", "\\!", "\\ "].includes(node.text)) throw new Error("unknown");
  };
  for (const node of nodes) emit(node);
  flush();
  const values = [], operators = [], priority = {"+": 1, "-": 1, "*": 2, "/": 2, "u+": 3, "u-": 3};
  let expecting = true, pendingFunction = null;
  const reduce = () => {
    const op = operators.pop(), b = values.pop();
    if (!b) throw new Error("unknown");
    if (op === "u+" || op === "u-") values.push(op === "u+" ? b
      : quantity(-b.value, b.exact && [-b.exact[0], b.exact[1]], b.error));
    else {
      const a = values.pop();
      if (!a || !OPERATORS.has(op)) throw new Error("unknown");
      values.push(binary(op, a, b));
    }
  };
  for (const token of tokens) {
    if (token.fn) {
      if (!expecting || pendingFunction) throw new Error("unknown");
      pendingFunction = token.fn;
      continue;
    }
    if (pendingFunction && !token.grouped && token !== "(" && token !== "[") throw new Error("unknown");
    if (typeof token === "object" && Object.hasOwn(token, "power")) {
      if (expecting) throw new Error("unknown");
      values.push(power(values.pop(), token.power));
    } else if (typeof token === "object") {
      if (!expecting) throw new Error("unknown");
      values.push(pendingFunction ? transcendental(pendingFunction, token) : token);
      pendingFunction = null; expecting = false;
    } else if (token === "(" || token === "[") {
      if (!expecting) throw new Error("unknown");
      if (pendingFunction) {operators.push({fn: pendingFunction}); pendingFunction = null;}
      operators.push(token);
    } else if (token === ")" || token === "]") {
      if (expecting) throw new Error("unknown");
      while (operators.length && !["(", "["].includes(operators.at(-1))) reduce();
      if (operators.pop() !== (token === ")" ? "(" : "[")) throw new Error("unknown");
      if (operators.at(-1)?.fn) values.push(transcendental(operators.pop().fn, values.pop()));
    } else if (expecting && ["+", "-"].includes(token)) operators.push("u" + token);
    else {
      if (expecting) throw new Error("unknown");
      while (operators.length && priority[operators.at(-1)] >= priority[token]) reduce();
      operators.push(token); expecting = true;
    }
  }
  if (expecting || pendingFunction) throw new Error("unknown");
  while (operators.length) reduce();
  if (values.length !== 1) throw new Error("unknown");
  return values[0];
}

function compare(a, b, relation, decimal) {
  if (relation === "approx") {
    if (!ROUNDED_DECIMAL.test(decimal)) throw new Error("unknown");
    const band = 0.5 * 10 ** -decimal.split(".")[1].length, distance = Math.abs(a.value - b.value);
    const uncertainty = a.error + b.error
      + Math.max(Math.abs(a.value), Math.abs(b.value), band) * Number.EPSILON * 32;
    if (distance + uncertainty < band) return true;
    if (distance - uncertainty > band) return false;
    throw new Error("unknown");
  }
  let sign;
  if (a.exact && b.exact) {
    const difference = a.exact[0] * b.exact[1] - b.exact[0] * a.exact[1];
    sign = difference < 0n ? -1 : difference > 0n ? 1 : 0;
  }
  const gap = a.value - b.value;
  const tolerance = a.error + b.error + Math.max(Math.abs(a.value), Math.abs(b.value)) * Number.EPSILON * 32;
  if (sign !== 0 && Math.abs(gap) <= tolerance) throw new Error("unknown");
  sign ??= Math.sign(gap);
  return relation === "=" ? sign === 0 : relation === "<" ? sign < 0 : relation === ">" ? sign > 0
    : relation === "<=" ? sign <= 0 : sign >= 0;
}

function plainTex(source) {
  let tex = "";
  const offsets = [], append = (text, offset) => {tex += text; offsets.push(...Array(text.length).fill(offset));};
  const replacements = {"\u2212": "-", "\u00d7": "\\times ", "\u00b7": "\\cdot ", "\u00f7": "\\div ",
    "\u2264": "\\leq ", "\u2265": "\\geq ", "\u2248": "\\approx ", "(": "{", ")": "}"};
  const superscripts = {"\u2070": "0", "\u00b9": "1", "\u00b2": "2", "\u00b3": "3", "\u2074": "4",
    "\u2075": "5", "\u2076": "6", "\u2077": "7", "\u2078": "8", "\u2079": "9", "\u207a": "+", "\u207b": "-"};
  for (let i = 0; i < source.length; i++) {
    const char = source[i];
    if (Object.hasOwn(superscripts, char)) {
      append("^{", i);
      while (Object.hasOwn(superscripts, source[i])) {append(superscripts[source[i]], i); i++;}
      append("}", --i);
    } else if (char === "\u221a") {
      append("\\sqrt", i);
      const number = /^(?:\d+(?:\.\d+)?|\.\d+)/.exec(source.slice(i + 1));
      if (number) {
        append("{", i);
        for (const digit of number[0]) append(digit, ++i);
        append("}", i);
      } else if (source[i + 1] !== "(") throw new Error("unknown");
    } else append(replacements[char] || char, i);
  }
  return {tex, offsets};
}

function candidates(text) {
  const spans = [], masked = text.split(""), delimiters = /\\\(|\\\[|\$\$|\$/g;
  let match;
  while ((match = delimiters.exec(text))) {
    const open = match[0], close = open === "\\(" ? "\\)" : open === "\\[" ? "\\]" : open;
    const end = text.indexOf(close, delimiters.lastIndex);
    const finish = end < 0 ? text.length : end + close.length;
    for (let i = match.index; i < finish; i++) masked[i] = "\0";
    if (end >= 0) spans.push({start: delimiters.lastIndex, end, format: "tex"});
    delimiters.lastIndex = finish;
  }
  const quotes = {"\"": "\"", "'": "'", "`": "`", "\u201c": "\u201d", "\u2018": "\u2019"};
  for (let i = 0; i < text.length; i++) {
    if (masked[i] === "\0" || !Object.hasOwn(quotes, text[i])
      || i > 0 && /[\p{L}\p{N})]/u.test(text[i - 1])) continue;
    const end = text.indexOf(quotes[text[i]], i + 1);
    if (end < 0 || masked.slice(i, end + 1).includes("\0")) continue;
    spans.push({start: i + 1, end, format: "plain"});
    for (let j = i; j <= end; j++) masked[j] = "\0";
    i = end;
  }
  // Bare arithmetic must occupy a complete punctuation/quotation-delimited
  // span. Do not mine a numeric subexpression out of variables, units or prose.
  let start = 0;
  for (let i = 0; i <= text.length; i++) {
    const colon = masked[i] === ":" && /\s/.test(masked[i + 1] || "")
      && /\p{L}{2}/u.test(masked.slice(start, i).join(""));
    if (i < text.length && !colon && !/[;\r\n]/.test(masked[i])
      && !(masked[i] === "." && !/\d/.test(masked[i + 1] || ""))) continue;
    let a = start, z = i;
    while (a < z && /\s/.test(masked[a])) a++;
    while (z > a && /\s/.test(masked[z - 1])) z--;
    if (a < z && !masked.slice(a, z).includes("\0")) spans.push({start: a, end: z, format: "plain"});
    start = i + 1;
  }
  return spans.sort((a, b) => a.start - b.start);
}

/** Arithmetic observations only. Offsets are UTF-16 indices in the unchanged
 * statement. Unknown/ambiguous spans are omitted, never interpreted as true. */
export function closedNumericRightHandSides(text) {
  if (typeof text !== "string" || !text || text.length > LIMIT.text) return [];
  const spans = candidates(text), output = [];
  if (spans.length > LIMIT.spans) return [];
  for (const span of spans) try {
    const source = text.slice(span.start, span.end);
    if (source.length > LIMIT.formula || span.format === "plain" && /[\\{}$]/.test(source)) continue;
    const {tex, offsets} = span.format === "plain" ? plainTex(source)
      : {tex: source, offsets: Array.from({length: source.length}, (_, i) => i)};
    const ast = parse(tex, true), relations = ast.filter(node => node.type === "atom" && node.family === "rel");
    if (relations.length !== 1 || relations[0].text !== "=") continue;
    const relation = relations[0], index = ast.indexOf(relation);
    if (index < 1 || relation.loc?.lexer?.input !== tex) continue;
    evaluate(ast.slice(index + 1), {nodes: ast.length}, 0, true);
    let start = offsets[relation.loc.end - 1] + 1, end = source.length;
    while (start < end && /\s/.test(source[start])) start++;
    while (end > start && /\s/.test(source[end - 1])) end--;
    if (start < end) output.push({start: span.start + start, end: span.start + end,
      text: source.slice(start, end)});
  } catch { /* An unknown full result cannot establish a numerical refutation. */ }
  return output;
}

export function closedNumericRelations(text, {extended = false} = {}) {
  if (typeof text !== "string" || !text || text.length > LIMIT.text) return Object.freeze([]);
  const spans = candidates(text), output = [];
  if (spans.length > LIMIT.spans) return Object.freeze([]);
  for (const span of spans) {
    try {
      const source = text.slice(span.start, span.end);
      if (source.length > LIMIT.formula || span.format === "plain" && /[\\{}$]/.test(source)) continue;
      const {tex, offsets} = span.format === "plain" ? plainTex(source)
        : {tex: source, offsets: Array.from({length: source.length}, (_, i) => i)};
      const ast = parse(tex, extended), relations = ast.filter(node => node.type === "atom" && node.family === "rel");
      if (!relations.length || relations.some((node, i) => !RELATIONS.has(node.text)
        || node.text === "\\approx" && (!extended || i !== relations.length - 1))) continue;
      const values = [], operands = [], budget = {nodes: ast.length};
      let index = 0, cursor = 0;
      for (const node of [...relations, null]) {
        const next = node ? ast.indexOf(node, index) : ast.length;
        values.push(evaluate(ast.slice(index, next), budget, 0, extended));
        const end = node ? offsets[node.loc?.start] : source.length;
        if (node && (node.loc?.lexer?.input !== tex || !Number.isInteger(end))) throw new Error("unknown");
        let a = cursor, z = end;
        while (a < z && /\s/.test(source[a])) a++;
        while (z > a && /\s/.test(source[z - 1])) z--;
        operands.push(Object.freeze({start: span.start + a, end: span.start + z,
          text: source.slice(a, z), value: values.at(-1).value}));
        cursor = node ? offsets[node.loc.end - 1] + 1 : source.length;
        index = next + 1;
      }
      if (relations.at(-1).text === "\\approx" && !ROUNDED_DECIMAL.test(operands.at(-1).text)) continue;
      const rows = relations.flatMap((node, i) => {
        const lhs = operands[i], rhs = operands[i + 1];
        const start = span.start + offsets[node.loc.start], end = span.start + offsets[node.loc.end - 1] + 1;
        let holds;
        try {holds = compare(values[i], values[i + 1], RELATIONS.get(node.text), rhs.text);}
        catch (error) {if (!extended) throw error; return [];}
        // All operands were evaluated; an uncertain link cannot hide another closed comparison.
        return [Object.freeze({calculation_only: true, format: span.format, start: lhs.start, end: rhs.end,
          text: text.slice(lhs.start, rhs.end), lhs, rhs,
          operator: Object.freeze({start, end, text: text.slice(start, end)}), relation: RELATIONS.get(node.text),
          holds})];
      });
      output.push(...rows);
      if (output.length > LIMIT.relations) return Object.freeze([]);
    } catch { /* Unknown syntax or uncertain arithmetic cannot supply a judgment. */ }
  }
  return Object.freeze(output);
}
