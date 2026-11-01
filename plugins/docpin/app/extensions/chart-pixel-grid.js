const EMPTY = Object.freeze([]);
const rounded = value => Math.round(value * 100) / 100;

// Original RGBA coordinates; anchor right/bottom are exclusive, returned frame edges are pixel centers.
export function chartPixelGrids(rgba, context = {}) {
  const {width, height, anchor} = context ?? {};
  if (!(rgba instanceof Uint8Array || rgba instanceof Uint8ClampedArray)
    || !Number.isInteger(width) || !Number.isInteger(height) || width <= 0 || height <= 0
    || width * height > 4_000_000 || rgba.length !== width * height * 4
    || !anchor || ![anchor.left, anchor.top, anchor.right, anchor.bottom].every(Number.isInteger)
    || anchor.left < 0 || anchor.top < 0 || anchor.right > width || anchor.bottom > height
    || anchor.right - anchor.left < 40 || anchor.bottom - anchor.top < 40) return EMPTY;
  const {left, top, right, bottom} = anchor;
  const w = right - left, h = bottom - top;
  const ink = new Uint8Array(w * h), dark = new Uint8Array(w * h);
  for (let y = 0; y < h; y += 1) for (let x = 0; x < w; x += 1) {
    const offset = ((top + y) * width + left + x) * 4;
    const high = Math.max(rgba[offset], rgba[offset + 1], rgba[offset + 2]);
    const low = Math.min(rgba[offset], rgba[offset + 1], rgba[offset + 2]);
    if (rgba[offset + 3] >= 240 && high - low <= 12 && high < 245) {
      ink[y * w + x] = 255 - high;
      dark[y * w + x] = high < 160 ? 1 : 0;
    }
  }
  // Only dark enclosed frames and light neutral grids; unsupported styling stays unidentified.
  const axes = [];
  let segments = 0;
  for (let x = 0; x < w; x += 1) {
    let start = -1, last = -1, count = 0;
    const finish = () => {
      if (last - start + 1 >= 40 && count >= (last - start + 1) * 0.8) {
        segments += 1;
        const axis = axes.find(item => x - item.lastX <= 2 && Math.abs(start - item.top) <= 3
          && Math.abs(last - item.bottom) <= 3);
        if (axis) {
          axis.x = (axis.x * axis.count + x) / (axis.count + 1);
          axis.top = (axis.top * axis.count + start) / (axis.count + 1);
          axis.bottom = (axis.bottom * axis.count + last) / (axis.count + 1);
          axis.count += 1;
          axis.lastX = x;
        } else axes.push({x, top: start, bottom: last, lastX: x, count: 1});
      }
      start = -1; last = -1; count = 0;
    };
    for (let y = 0; y < h; y += 1) {
      if (dark[y * w + x]) {
        if (start < 0) start = y;
        last = y; count += 1;
      } else if (start >= 0 && y - last > 8) finish();
    }
    if (start >= 0) finish();
    if (segments > 128 || axes.length > 64) return EMPTY;
  }
  axes.sort((a, b) => a.x - b.x);
  const row = (y, x0, x1) => {
    let hits = 0, blacks = 0, weight = 0;
    const bins = new Uint16Array(8), sizes = new Uint16Array(8), blackBins = new Uint16Array(8);
    const weights = new Float64Array(8);
    for (let x = x0; x <= x1; x += 1) {
      const index = y * w + x, bin = Math.min(7, Math.floor((x - x0) * 8 / (x1 - x0 + 1)));
      sizes[bin] += 1;
      if (ink[index]) {hits += 1; weight += ink[index]; bins[bin] += 1; weights[bin] += ink[index];}
      blacks += dark[index];
      blackBins[bin] += dark[index];
    }
    return {hits, blacks, weight, span: x1 - x0 + 1, bins, sizes, blackBins, weights};
  };
  const enclosedEdge = (center, x0, x1) => {
    const lo = Math.max(0, Math.floor(center) - 3), hi = Math.min(h - 1, Math.ceil(center) + 3);
    let peak = -1, score = 0;
    for (let y = lo; y <= hi; y += 1) {
      const sample = row(y, x0, x1);
      if (sample.blacks >= sample.span * 0.8 && sample.blacks > score) {peak = y; score = sample.blacks;}
    }
    if (peak < 0) return null;
    let first = peak, last = peak;
    while (first > lo && row(first - 1, x0, x1).hits >= (x1 - x0 + 1) * 0.85) first -= 1;
    while (last < hi && row(last + 1, x0, x1).hits >= (x1 - x0 + 1) * 0.85) last += 1;
    if (last - first > 3) return null;
    let sum = 0, weight = 0;
    for (let y = first; y <= last; y += 1) {
      const sample = row(y, x0, x1);
      sum += y * sample.weight; weight += sample.weight;
    }
    return {y: sum / weight, peak};
  };
  const result = [];
  let pairs = 0, examinedArea = 0;
  for (let i = 0; i < axes.length; i += 1) for (let j = i + 1; j < axes.length; j += 1) {
    const a = axes[i], b = axes[j];
    if (b.x - a.x < 40 || Math.abs(a.top - b.top) > 3 || Math.abs(a.bottom - b.bottom) > 3) continue;
    if (++pairs > 64) return EMPTY;
    const x0 = Math.ceil(a.x), x1 = Math.floor(b.x);
    const upper = enclosedEdge((a.top + b.top) / 2, x0, x1);
    const lower = enclosedEdge((a.bottom + b.bottom) / 2, x0, x1);
    if (!upper || !lower || lower.y - upper.y < 40) continue;
    // Connected extra full-height rules identify a subdivided enclosure, not a unique plot frame.
    if (axes.some((axis, index) => {
      if (index === i || index === j || Math.abs(axis.top - a.top) > 3 || Math.abs(axis.bottom - a.bottom) > 3) return false;
      if (axis.x > a.x && axis.x < b.x) return true;
      const from = Math.ceil(Math.min(axis.x, axis.x < a.x ? a.x : b.x));
      const to = Math.floor(Math.max(axis.x, axis.x < a.x ? a.x : b.x));
      return [upper.peak, lower.peak].every(y => row(y, from, to).blacks >= (to - from + 1) * 0.8);
    })) continue;
    const first = Math.ceil(upper.y) + 2, last = Math.floor(lower.y) - 2;
    examinedArea += (x1 - x0 + 1) * (last - first + 1);
    if (examinedArea > w * h * 8) return EMPTY;
    const bands = [];
    let band = null;
    for (let y = first; y <= last; y += 1) {
      const sample = row(y, x0 + 2, x1 - 2);
      const nearRule = [y - 2, y - 1, y + 1, y + 2].some(other => other >= 0 && other < h
        && row(other, x0 + 2, x1 - 2).blacks >= sample.span * 0.75);
      const visible = [...sample.bins].map((hits, index) => hits >= sample.sizes[index] * 0.4
        && sample.blackBins[index] <= sample.sizes[index] * 0.08);
      let consecutive = 0, longest = 0;
      for (const part of visible) {consecutive = part ? consecutive + 1 : 0; longest = Math.max(longest, consecutive);}
      const horizontal = !nearRule && sample.hits >= sample.span * 0.4 && longest >= 5;
      if (horizontal) {
        if (!band) {band = {first: y, last: y, sum: 0, weight: 0}; bands.push(band);}
        const weight = sample.weights.reduce((sum, value, index) => sum + (visible[index] ? value : 0), 0);
        band.last = y; band.sum += y * weight; band.weight += weight;
      } else band = null;
    }
    if (!bands.length || bands.length > 20 || bands.some(item => item.last - item.first > 3)) continue;
    result.push(Object.freeze({rect: Object.freeze({left: rounded(left + a.x), top: rounded(top + upper.y),
      right: rounded(left + b.x), bottom: rounded(top + lower.y)}),
    grid_rows: Object.freeze(bands.map(item => rounded(top + item.sum / item.weight)))}));
    if (result.length > 12) return EMPTY;
  }
  result.sort((a, b) => a.rect.top - b.rect.top || a.rect.left - b.rect.left);
  return Object.freeze(result);
}
