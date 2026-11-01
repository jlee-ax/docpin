import {createHash} from "node:crypto";

const EMPTY = Object.freeze([]);
const MAX_PIXELS = 4_000_000, MAX_COLOR_PIXELS = 65_536, MAX_COMPONENT_PIXELS = 16_384;
const MAX_COMPONENTS = 256, MAX_OUTPUTS = 48, MAX_FRAME_OUTPUTS = 16;
const VISITED = 0x8000, HUE_MASK = 0x7fff;
const shape = (value, keys) => value !== null && typeof value === "object" && !Array.isArray(value)
  && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
const chroma = (rgba, offset) => Math.max(rgba[offset], rgba[offset + 1], rgba[offset + 2])
  - Math.min(rgba[offset], rgba[offset + 1], rgba[offset + 2]);
const colorAt = (rgba, offset) => Object.freeze(Array.from(rgba.subarray(offset, offset + 3)));

function hue(rgba, offset) {
  const r = rgba[offset], g = rgba[offset + 1], b = rgba[offset + 2];
  const high = Math.max(r, g, b), delta = high - Math.min(r, g, b);
  if (rgba[offset + 3] < 240 || delta < 32 || delta * 5 < high) return 0;
  const sector = high === r ? (g - b) / delta : high === g ? 2 + (b - r) / delta : 4 + (r - g) / delta;
  return (Math.round(sector * 600) + 3600) % 3600 + 1;
}

// Measured original-PNG pixel centers only. No interpolation, gap filling, labels or series identity.
export function chartPixelStrokes(rgba, context = {}) {
  const {width, height, frames} = context ?? {};
  if (!(rgba instanceof Uint8Array || rgba instanceof Uint8ClampedArray)
    || typeof SharedArrayBuffer !== "undefined" && rgba.buffer instanceof SharedArrayBuffer
    || !Number.isInteger(width) || !Number.isInteger(height) || width <= 0 || height <= 0
    || width * height > MAX_PIXELS || rgba.length !== width * height * 4
    || !Array.isArray(frames) || frames.length === 0 || frames.length > 12) return EMPTY;
  const measured = [];
  let area = 0;
  for (const frame of frames) {
    if (!shape(frame, ["rect", "grid_rows"]) || !shape(frame.rect, ["left", "top", "right", "bottom"])) return EMPTY;
    const {left, top, right, bottom} = frame.rect;
    if (![left, top, right, bottom].every(Number.isFinite) || left < 0 || top < 0 || right >= width || bottom >= height
      || right - left < 40 || bottom - top < 40 || !Array.isArray(frame.grid_rows)
      || frame.grid_rows.length === 0 || frame.grid_rows.length > 20
      || Array.from(frame.grid_rows).some((y, index) => !Number.isFinite(y) || y <= top || y >= bottom
        || index > 0 && y <= frame.grid_rows[index - 1])) return EMPTY;
    if (measured.some(other => left < other.rect.right && right > other.rect.left
      && top < other.rect.bottom && bottom > other.rect.top)) return EMPTY;
    const x0 = Math.ceil(left), y0 = Math.ceil(top), w = Math.floor(right) - x0 + 1, h = Math.floor(bottom) - y0 + 1;
    area += w * h;
    if (area > MAX_PIXELS) return EMPTY;
    measured.push({rect: Object.freeze({left, top, right, bottom}), grid_rows: [...frame.grid_rows], x0, y0, w, h});
  }
  const queue = new Uint32Array(MAX_COMPONENT_PIXELS), found = [];
  let colored = 0, components = 0;
  for (let frameIndex = 0; frameIndex < measured.length; frameIndex += 1) {
    const {rect, x0, y0, w, h} = measured[frameIndex], mask = new Uint16Array(w * h);
    for (let y = 0; y < h; y += 1) for (let x = 0; x < w; x += 1) {
      const value = hue(rgba, ((y0 + y) * width + x0 + x) * 4);
      mask[y * w + x] = value;
      if (value && ++colored > MAX_COLOR_PIXELS) return EMPTY;
    }
    let frameOutputs = 0;
    for (let start = 0; start < mask.length; start += 1) {
      if (!mask[start] || mask[start] & VISITED) continue;
      if (++components > MAX_COMPONENTS) return EMPTY;
      const seed = mask[start];
      let count = 1, strong = 0, bestChroma = -1, bestOffset = 0;
      let left = w, top = h, right = 0, bottom = 0;
      queue[0] = start; mask[start] |= VISITED;
      for (let head = 0; head < count; head += 1) {
        const index = queue[head], x = index % w, y = Math.floor(index / w);
        left = Math.min(left, x); right = Math.max(right, x); top = Math.min(top, y); bottom = Math.max(bottom, y);
        const offset = ((y0 + y) * width + x0 + x) * 4, strength = chroma(rgba, offset);
        if (strength >= 64) strong += 1;
        if (strength > bestChroma) {bestChroma = strength; bestOffset = offset;}
        for (let dy = -1; dy <= 1; dy += 1) for (let dx = -1; dx <= 1; dx += 1) {
          const nx = x + dx, ny = y + dy;
          if (nx < 0 || nx >= w || ny < 0 || ny >= h) continue;
          const next = ny * w + nx, value = mask[next];
          if (!value || value & VISITED) continue;
          const distance = Math.abs((value & HUE_MASK) - seed);
          // Hue survives white antialiasing; fixed-seed tolerance prevents color-drift bridging.
          if (Math.min(distance, 3600 - distance) > 150) continue;
          if (count === MAX_COMPONENT_PIXELS) return EMPTY;
          mask[next] |= VISITED; queue[count++] = next;
        }
      }
      const span = right - left + 1;
      if (count < 8 || span < 8 || strong < 2) continue;
      const lo = new Int32Array(span).fill(h), hi = new Int32Array(span), counts = new Uint16Array(span);
      for (let i = 0; i < count; i += 1) {
        const x = queue[i] % w - left, y = Math.floor(queue[i] / w);
        lo[x] = Math.min(lo[x], y); hi[x] = Math.max(hi[x], y); counts[x] += 1;
      }
      // Multiple separated bands or a broad fill cannot supply one unambiguous rightmost stroke sample.
      if (counts.some((size, x) => !size || hi[x] - lo[x] + 1 !== size || size > 12)) continue;
      const endLow = lo[span - 1], endHigh = hi[span - 1], middle = (endLow + endHigh) / 2;
      let endpointY = endLow, endpointStrength = -1;
      for (let y = endLow; y <= endHigh; y += 1) {
        const strength = chroma(rgba, ((y0 + y) * width + x0 + right) * 4);
        if (strength > endpointStrength || strength === endpointStrength && Math.abs(y - middle) < Math.abs(endpointY - middle)) {
          endpointStrength = strength; endpointY = y;
        }
      }
      const endpointOffset = ((y0 + endpointY) * width + x0 + right) * 4;
      found.push({frame_index: frameIndex, rect, bbox: Object.freeze({left: x0 + left, top: y0 + top,
        right: x0 + right, bottom: y0 + bottom}), pixel_count: count, color: colorAt(rgba, bestOffset),
      endpoint: Object.freeze({x: x0 + right, y: y0 + endpointY, color: colorAt(rgba, endpointOffset),
        y_range: Object.freeze([y0 + endLow, y0 + endHigh])})});
      if (++frameOutputs > MAX_FRAME_OUTPUTS || found.length > MAX_OUTPUTS) return EMPTY;
    }
  }
  if (!found.length) return EMPTY;
  const prefix = createHash("sha256").update("chart-pixel-strokes-v1\n")
    .update(JSON.stringify({width, height, frames: measured.map(({rect, grid_rows}) => ({rect, grid_rows}))}))
    .update(rgba).digest("hex").slice(0, 24);
  // These are visible component boundaries, including legends/occluded fragments, not semantic curve endpoints.
  return Object.freeze(found.map((item, index) => Object.freeze({id: `stroke-${prefix}-${index}`, ...item})));
}
