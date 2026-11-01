// Arithmetic candidates only; independent pixel review still owns every correction.
const MAX_HEIGHT = 4_000_000;
const EVIDENCE_ID = /^(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}$/;
const DECIMAL = "[+-]?(?:\\d+(?:\\.\\d*)?|\\.\\d+)";
const NUMBER = new RegExp(`^${DECIMAL}(?:[eE][+-]?\\d+)?$`);
const POWER = new RegExp(`^(?:(${DECIMAL})\\s*(?:\\u00d7|\\\\times|\\\\cdot)\\s*|([+-]?))10\\s*\\^\\s*(?:\\{([+-]?\\d+)\\}|([+-]?\\d+))$`);
const SUPERSCRIPTS = "\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079\u207b\u207a";
const validHeight = height => Number.isInteger(height) && height > 0 && height <= MAX_HEIGHT;
const text = (value, limit) => typeof value === "string" && value.length <= limit && value.trim().length > 0
  && !/[\x00-\x1f\x7f]/.test(value);
const shape = (value, keys) => value !== null && typeof value === "object" && !Array.isArray(value)
  && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));

function tickLiteral(label) {
  if (!text(label, 64)) return null;
  let literal = label.trim().replace(/[\u2212\ufe63\uff0d]/g, "-");
  literal = literal.replace(new RegExp(`10([${SUPERSCRIPTS}]+)$`), (_match, exponent) =>
    `10^{${[...exponent].map(char => "0123456789-+"[SUPERSCRIPTS.indexOf(char)]).join("")}}`);
  if (!NUMBER.test(literal)) {
    const power = literal.match(POWER);
    if (!power) return null;
    literal = `${power[1] ?? `${power[2]}1`}e${power[3] ?? power[4]}`;
  }
  return literal;
}

export function parseChartTick(label) {
  const literal = tickLiteral(label);
  if (literal === null) return null;
  const value = Number(literal);
  const nonzero = /[1-9]/.test(literal.split(/[eE]/)[0]);
  return Number.isFinite(value) && !(value === 0 && nonzero) ? value : null;
}

export function chartCorrectionSpanIsAtomic(original, start, end) {
  if (typeof original !== "string" || !Number.isInteger(start) || !Number.isInteger(end)
    || start < 0 || end <= start || end > original.length) return false;
  const span = original.slice(start, end).trim();
  const quantity = span.replace(/^(?:a few|several|a couple of)\s*(?:\u00d7|\\times|\\cdot|times)\s*/i, "");
  if (parseChartTick(quantity) === null) return false;
  // Replacing only a factor or exponent would silently change the measured value.
  const left = original.slice(0, start).trimEnd();
  const right = original.slice(end).trimStart();
  return !/(?:[\d.\u2070\u00b9\u00b2\u00b3\u2074-\u2079+\-\u2212*/^\u00d7]|\^\s*[{(]|\\times|\\cdot|\btimes)\s*$/i.test(left)
    && !/^(?:[\d\u2070\u00b9\u00b2\u00b3\u2074-\u2079*/^\u00d7]|\.\d|\\times|\\cdot|\btimes\b|[eE][+\-]?\d)/.test(right);
}

export function chartQuantities(original) {
  if (typeof original !== "string" || original.length > 10000) return [];
  const quantityNumber = "[+-]?(?:\\d+(?:\\.\\d+)?|\\.\\d+)";
  const multiplier = "(?:\\u00d7|\\\\times|\\\\cdot|times)";
  const exponent = "(?:\\{[+-]?\\d+\\}|[+-]?\\d+)";
  const power = `(?:${quantityNumber}\\s*${multiplier}\\s*)?10(?:\\s*\\^\\s*${exponent}|[${SUPERSCRIPTS}]+)`;
  const scalar = `(?:${power}|${quantityNumber}(?:[eE][+-]?\\d+)?)`;
  const pattern = new RegExp(`(?:(?:a few|several|a couple of)\\s*${multiplier}\\s*)?${scalar}`, "gi");
  const found = [];
  for (const match of original.matchAll(pattern)) {
    const start = match.index, end = start + match[0].length;
    if (!chartCorrectionSpanIsAtomic(original, start, end)) continue;
    found.push(Object.freeze({start, end, text: match[0]}));
    if (found.length === 128) break;
  }
  return Object.freeze(found);
}

// The source reviewer supplies context/identity; code only compares the bound
// quantity and assembles an exact-span numeric correction, never a new fact.
function chartSeriesWitness(original, quantity, value, witness, evidenceId, values, components) {
  if (witness === null || witness === undefined) return false;
  const keys = ["subject", "subject_series", "legend_label", "visible_mark", "evidence_id", "panel", "image_index", "component_id"];
  if (!witness || typeof witness !== "object" || Array.isArray(witness)
    || Object.keys(witness).some(key => !keys.includes(key))) return null;
  for (const [key, limit] of [["subject_series", 80], ["legend_label", 80], ["visible_mark", 160], ["panel", 160]]) {
    if (Object.hasOwn(witness, key) && (typeof witness[key] !== "string" || witness[key].length > limit
      || /[\x00-\x1f\x7f]/.test(witness[key]))) return null;
  }
  if (Object.hasOwn(witness, "evidence_id") && (typeof witness.evidence_id !== "string"
    || !EVIDENCE_ID.test(witness.evidence_id) || witness.evidence_id !== value.evidence_id
    || evidenceId !== null && witness.evidence_id !== evidenceId)) return null;
  if (Object.hasOwn(witness, "image_index") && witness.image_index !== 1) return null;
  let component;
  if (Object.hasOwn(witness, "component_id") && witness.component_id !== null) {
    if (typeof witness.component_id !== "string" || !witness.component_id || witness.component_id.length > 160) return null;
    component = [...components, ...values.filter(item => item.evidence_id === value.evidence_id)
      .flatMap(item => item.pixel_component ? [item.pixel_component] : [])]
      .find(item => item?.id === witness.component_id);
    if (!component) return null;
    const frame = value.pixel_component?.rect;
    if (frame && component.rect && ["left", "top", "right", "bottom"].some(key => frame[key] !== component.rect[key])) return null;
  }
  const subject = witness.subject;
  if (subject !== undefined) {
    if (!subject || typeof subject !== "object" || Array.isArray(subject)
      || Object.keys(subject).some(key => !["start", "end", "text"].includes(key))) return null;
    for (const key of ["start", "end"]) if (Object.hasOwn(subject, key)
      && (!Number.isInteger(subject[key]) || subject[key] < 0 || subject[key] > original.length)) return null;
    if (Object.hasOwn(subject, "text") && (typeof subject.text !== "string" || subject.text.length > 240
      || /[\x00-\x1f\x7f]/.test(subject.text))) return null;
    if (Number.isInteger(subject.start) && Number.isInteger(subject.end)
      && (subject.start >= subject.end || subject.start < quantity.end && subject.end > quantity.start
        || subject.text?.trim() && original.slice(subject.start, subject.end) !== subject.text)) return null;
  }
  // Missing identity is a local source gap; a forged source/span/component is not.
  if (!keys.every(key => Object.hasOwn(witness, key)) || !subject
    || !shape(subject, ["start", "end", "text"]) || !text(subject.text, 240)
    || !["subject_series", "legend_label", "visible_mark", "panel"].every(key => text(witness[key], key === "visible_mark" || key === "panel" ? 160 : 80))
    || value.pixel_component && witness.component_id === null) return false;
  if (component && component.id !== value.pixel_component?.id) return false;
  return witness.subject_series === value.series && witness.legend_label === witness.subject_series
    && witness.panel === value.panel;
}

export function chartQuantityBindings(original, quantities, values, checks, evidenceId = null, components = []) {
  if (typeof original !== "string" || !Array.isArray(quantities) || quantities.length > 128
    || !Array.isArray(values) || values.length > 192 || !Array.isArray(checks)
    || checks.length !== quantities.length || evidenceId !== null && !EVIDENCE_ID.test(evidenceId)
    || !Array.isArray(components) || components.length > 48) return null;
  const byId = new Map(quantities.map(item => [item.id, item]));
  if (byId.size !== quantities.length || new Set(checks.map(item => item?.quantity_id)).size !== checks.length) return null;
  const spans = [];
  let unverified = false;
  for (const check of checks) {
    if (!shape(check, ["quantity_id", "use", "calibration_id", "relation", "basis",
      ...(Object.hasOwn(check || {}, "series_witness") ? ["series_witness"] : [])])
      || !["plotted_point", "printed_tick", "not_chart_value", "unverified"].includes(check.use)
      || !text(check.basis, 240) || check.use !== "plotted_point" && check.series_witness != null) return null;
    const quantity = byId.get(check.quantity_id);
    if (!quantity || !Number.isInteger(quantity.start) || !Number.isInteger(quantity.end)
      || quantity.start < 0 || quantity.end > original.length || quantity.start >= quantity.end
      || original.slice(quantity.start, quantity.end) !== quantity.text) return null;
    if (["not_chart_value", "unverified"].includes(check.use)) {
      if (check.calibration_id !== null || check.relation !== null) return null;
      unverified ||= check.use === "unverified";
      continue;
    }
    const value = values.find(item => item.id === check.calibration_id);
    if (!value || value.kind !== check.use
      || evidenceId !== null && value.evidence_id !== evidenceId
      || !Array.isArray(value.range) || value.range.length !== 2
      || !value.range.every(Number.isFinite) || value.range[0] > value.range[1]
      || parseChartTick(value.value_text) === null) return null;
    if (!["equal", "approximate", "lt", "le", "gt", "ge"].includes(check.relation)
      || check.use === "printed_tick" && check.relation !== "equal") return null;
    if (check.use === "plotted_point") {
      const witnessed = chartSeriesWitness(original, quantity, value, check.series_witness, evidenceId, values, components);
      if (witnessed === null) return null;
      if (!witnessed) {unverified = true; continue;}
    }
    const number = parseChartTick(quantity.text);
    const tolerance = Math.max(...value.range.map(Math.abs)) * Number.EPSILON * 8;
    if (["lt", "le", "gt", "ge"].includes(check.relation)) {
      const holds = number !== null && (check.relation === "lt" ? value.range[1] < number
        : check.relation === "le" ? value.range[1] <= number : check.relation === "gt"
          ? value.range[0] > number : value.range[0] >= number);
      // A plotted estimate is not a replacement for an asserted upper/lower bound.
      // Preserve a valid bound, and leave an unsupported one unverified.
      unverified ||= !holds;
      continue;
    }
    if (number !== null && number >= value.range[0] - tolerance && number <= value.range[1] + tolerance) continue;
    if (quantity.text === value.value_text) continue;
    spans.push({start: quantity.start, end: quantity.end, text: value.value_text});
  }
  spans.sort((a, b) => a.start - b.start);
  if (spans.some((span, index) => index && span.start < spans[index - 1].end)) return null;
  return {spans, unverified};
}

export function chartReadingParameters(height, strokes = []) {
  const strokeIds = Array.isArray(strokes) ? strokes.map(item => item.id) : [];
  const y = {type: "number", minimum: 0, maximum: validHeight(height) ? height : 0,
    description: "Original PNG y coordinate from its top, never resized/detail-image coordinates."};
  return {type: "array", maxItems: validHeight(height) ? 6 : 0, items: {
    type: "object", additionalProperties: false, required: ["panel", "scale", "ticks", "points"], properties: {
      panel: {type: "string", minLength: 1, maxLength: 160},
      scale: {type: "string", enum: ["linear", "log10"]},
      ticks: {type: "array", minItems: 2, maxItems: 20,
        description: "All legible printed y-axis numeric ticks, not a two-tick sample when more are visible.",
        items: {type: "object", additionalProperties: false,
        required: ["label", "y"], properties: {label: {type: "string", minLength: 1, maxLength: 64,
          description: "Exact literal printed numeric tick label, including signs and exponents."}, y: {...y}}}},
      points: {type: "array", maxItems: 12, items: {type: "object", additionalProperties: false,
        required: ["series", "y", ...(strokeIds.length ? ["stroke_id"] : [])],
        properties: {series: {type: "string", minLength: 1, maxLength: 80}, y: {...y},
          ...(strokeIds.length ? {stroke_id: {type: ["string", "null"], enum: [null, ...strokeIds],
            description: "Exact original-pixel connected component for this series endpoint, not a legend sample. Null only when no supplied component represents that endpoint."}} : {})}}},
    },
  }};
}

function anchorBounds(height, bbox, pixelScale) {
  if (!validHeight(height) || !Number.isFinite(pixelScale) || pixelScale < 0.5 || pixelScale > 2) return null;
  if (bbox === "full-page") return [0, height];
  if (typeof bbox === "string") {
    const values = bbox.split(",");
    if (values.length !== 4 || values.some(value => !value.trim() || !NUMBER.test(value.trim()))) return null;
    bbox = Object.fromEntries(["l", "t", "r", "b"].map((key, index) => [key, Number(values[index])]));
  }
  if (!bbox || typeof bbox !== "object" || Array.isArray(bbox)
    || Object.keys(bbox).some(key => !["l", "t", "r", "b", "coord_origin"].includes(key))
    || ![bbox.l, bbox.t, bbox.r, bbox.b].every(value => Number.isFinite(value) && value >= 0 && value <= 1_000_000)
    || bbox.r <= bbox.l) return null;
  const origin = bbox.coord_origin ?? (bbox.t > bbox.b ? "BOTTOMLEFT" : "TOPLEFT");
  if (!["TOPLEFT", "BOTTOMLEFT"].includes(origin)) return null;
  const top = origin === "BOTTOMLEFT" ? height - bbox.t * pixelScale : bbox.t * pixelScale;
  const bottom = origin === "BOTTOMLEFT" ? height - bbox.b * pixelScale : bbox.b * pixelScale;
  if (top < 0 || bottom > height || top >= bottom) return null;
  const margin = 8 * pixelScale;
  return [Math.max(0, Math.floor(top - margin)), Math.min(height, Math.ceil(bottom + margin))];
}

export function chartCalibrationValues(raw, context = {}) {
  const {evidenceId, height, bbox, pixelScale} = context ?? {};
  const bounds = anchorBounds(height, bbox, pixelScale);
  if (!bounds || typeof evidenceId !== "string" || !EVIDENCE_ID.test(evidenceId)
    || !Array.isArray(raw) || raw.length > 6) return Object.freeze([]);
  const inBounds = y => Number.isFinite(y) && y >= bounds[0] && y <= bounds[1];
  const records = [];
  raw.forEach((chart, chartIndex) => {
    if (!shape(chart, ["panel", "scale", "ticks", "points"]) || !text(chart.panel, 160)
      || !["linear", "log10"].includes(chart.scale) || !Array.isArray(chart.ticks)
      || chart.ticks.length < 2 || chart.ticks.length > 20
      || !Array.isArray(chart.points) || chart.points.length > 12) return;
    const values = Array.from(chart.ticks, tick => shape(tick, ["label", "y"]) && inBounds(tick.y)
      ? parseChartTick(tick.label) : null);
    if (values.some(value => value === null || chart.scale === "log10" && value <= 0)) return;
    const ticks = Object.freeze(chart.ticks.map(tick => Object.freeze({label: tick.label, y: tick.y})));
    const ordered = ticks.map((tick, index) => ({y: tick.y, index})).sort((a, b) => a.y - b.y);
    if (ordered.some((tick, index) => index > 0 && tick.y - ordered[index - 1].y < 8)) return;
    // A clearly corresponding measured frame can disprove invented grid coordinates,
    // but cannot establish a label, scale, panel identity or numerical source fact.
    const grids = Array.isArray(context.pixelGrids) ? context.pixelGrids.filter(grid => {
      const rect = grid?.rect, rows = grid?.grid_rows;
      if (!(rect && [rect.left, rect.top, rect.right, rect.bottom].every(Number.isFinite)
        && rect.left < rect.right && rect.top < rect.bottom && inBounds(rect.top) && inBounds(rect.bottom)
        && Array.isArray(rows) && rows.length >= 2 && rows.length <= 20
        && rows.every(y => Number.isFinite(y) && y > rect.top && y < rect.bottom)
        && ordered[0].y >= rect.top - 3 && ordered.at(-1).y <= rect.bottom + 3
        && ordered.at(-1).y - ordered[0].y >= (rect.bottom - rect.top) * 0.5
        && (Math.abs(ordered[0].y - rect.top) <= 3 || Math.abs(ordered.at(-1).y - rect.bottom) <= 3))) return false;
      const measured = [rect.top, ...rows, rect.bottom];
      const gap = (rect.bottom - rect.top) / (measured.length - 1);
      // Occlusion or a broken/nonuniform grid is inconclusive, never a negative reading.
      return gap >= 8 && measured.every((y, index) => !index
        || y - measured[index - 1] >= 8 && Math.abs(y - measured[index - 1] - gap) <= 3);
    }) : [];
    if (grids.length === 1) {
      const grid = grids[0], rows = [grid.rect.top, ...grid.grid_rows, grid.rect.bottom];
      if (ticks.some(tick => rows.every(y => Math.abs(y - tick.y) > 3))) return;
    }
    const first = ordered[0].index, last = ordered.at(-1).index;
    const axisScale = chart.scale === "linear" ? Math.max(...values.map(Math.abs)) : 1;
    if (axisScale === 0) return;
    const axis = chart.scale === "log10" ? values.map(Math.log10) : values.map(value => value / axisScale);
    const delta = axis[last] - axis[first], span = ticks[last].y - ticks[first].y;
    if (!Number.isFinite(delta) || delta === 0 || ticks.some((tick, index) => {
      const expectedY = ticks[first].y + (axis[index] - axis[first]) / delta * span;
      return !Number.isFinite(expectedY) || Math.abs(tick.y - expectedY) > 3;
    })) return;
    const at = y => {
      const weight = (y - ticks[first].y) / span;
      if (weight === 0) return values[first];
      if (weight === 1) return values[last];
      const interpolated = axis[first] + weight * delta;
      if (chart.scale === "log10") return 10 ** interpolated;
      const literalDelta = values[last] - values[first];
      const linear = Number.isFinite(literalDelta) ? values[first] + weight * literalDelta : interpolated * axisScale;
      return linear === 0 && interpolated !== 0 ? NaN : linear;
    };
    const rows = Array.from(chart.points, (point, pointIndex) => {
      if (!(shape(point, ["series", "y"]) || shape(point, ["series", "y", "stroke_id"]))
        || !text(point.series, 80) || !inBounds(point.y)) return null;
      const stroke = point.stroke_id === null || point.stroke_id === undefined || !Array.isArray(context.pixelStrokes) ? null
        : context.pixelStrokes.find(item => item.id === point.stroke_id);
      if (point.stroke_id !== null && point.stroke_id !== undefined && (!stroke
        || !stroke.rect || ![stroke.rect.left, stroke.rect.top, stroke.rect.right, stroke.rect.bottom].every(Number.isFinite)
        || stroke.rect.left >= stroke.rect.right || stroke.rect.top >= stroke.rect.bottom
        || !stroke.endpoint || !inBounds(stroke.endpoint.y)
        || !Number.isFinite(stroke.endpoint.x) || stroke.endpoint.x < stroke.rect.left
        || stroke.endpoint.x > stroke.rect.right || stroke.endpoint.y < stroke.rect.top
        || stroke.endpoint.y > stroke.rect.bottom
        || ordered[0].y < stroke.rect.top - 3 || ordered.at(-1).y > stroke.rect.bottom + 3
        || ordered.at(-1).y - ordered[0].y < (stroke.rect.bottom - stroke.rect.top) * 0.5)) return null;
      const pointY = stroke?.endpoint.y ?? point.y;
      const value = at(pointY);
      const range = [at(Math.max(bounds[0], pointY - 2)), at(Math.min(bounds[1], pointY + 2))].sort((a, b) => a - b);
      if (![value, ...range].every(Number.isFinite) || chart.scale === "log10" && [value, ...range].some(n => n <= 0)) return null;
      const valueText = value.toPrecision(2);
      if (parseChartTick(valueText) === null) return null;
      return Object.freeze({id: `plot-value-${evidenceId}-${chartIndex}-${pointIndex}`, kind: "plotted_point", evidence_id: evidenceId,
        panel: chart.panel, series: point.series, scale: chart.scale, ticks,
        point_y: pointY, ...(stroke ? {pixel_component: stroke} : {}),
        value, value_text: valueText, range: Object.freeze(range)});
    });
    if (rows.every(row => row !== null)) {
      const printed = ticks.map((tick, tickIndex) => Object.freeze({
        id: `plot-tick-${evidenceId}-${chartIndex}-${tickIndex}`, kind: "printed_tick", evidence_id: evidenceId,
        panel: chart.panel, series: "", scale: chart.scale, ticks, point_y: tick.y,
        value: values[tickIndex], value_text: tickLiteral(tick.label), range: Object.freeze([values[tickIndex], values[tickIndex]]),
      }));
      records.push(...printed, ...rows);
    }
  });
  return Object.freeze(records);
}
