// Source samples only. Hue is a navigation cue, never a legend or object identity.
function hue(red, green, blue, high, delta) {
  const sector = high === red ? (green - blue) / delta
    : high === green ? 2 + (blue - red) / delta : 4 + (red - green) / delta;
  return (Math.round(60 * sector) + 360) % 360;
}

// Bin boundaries pass through the least occupied part of a 30-degree hue interval.
// Both alternating sets must span at least a third of the figure horizontally.
function distributed(colors, columns, histogram) {
  let cut = 0;
  let min = Infinity;
  for (let i = 0; i < 30; i++) {
    let mass = 0;
    for (let k = -3; k <= 3; k++) mass += (4 - Math.abs(k)) * histogram[(i + k + 30) % 30];
    if (mass < min) {
      min = mass;
      cut = i;
    }
  }
  const coverage = new Uint8Array(columns);
  for (let i = 0; i < colors.length; i += 2) {
    const group = Math.floor((colors[i + 1] + 360 - cut) / 30) % 2;
    coverage[colors[i]] |= 1 << group;
  }
  let first = 0, second = 0;
  for (const v of coverage) {
    if (v & 1) first++;
    if (v & 2) second++;
  }
  return 3 * Math.min(first, second) >= columns;
}

export function colorPattern(pixels, width, box) {
  const {left, right, top, bottom} = box;
  const cols = right - left, rows = bottom - top, size = cols * rows;
  if (cols < 96 || rows < 64) return;
  let white = 0, gray = 0, ink = 0, strong = 0;
  const histogram = new Uint32Array(30);
  const colors = new Uint32Array(2 * Math.floor(size * .12));
  for (let y = top; y < bottom; y++) {
    for (let x = left, i = 4 * (y * width + left); x < right; x++, i += 4) {
      if (pixels[i + 3] < 240) continue;
      const red = pixels[i], green = pixels[i + 1], blue = pixels[i + 2];
      const high = Math.max(red, green, blue), low = Math.min(red, green, blue);
      const delta = high - low;
      if (low >= 238) white++;
      if (high > 120 && delta < 16) gray++;
      if (delta < 32 || 5 * delta < high) continue;
      // No operation in this family applies to color-heavy photographs.
      if (ink >= colors.length / 2) return;
      const angle = hue(red, green, blue, high, delta);
      colors[2 * ink] = x - left;
      colors[2 * ink + 1] = angle;
      histogram[angle % 30]++;
      ink++;
      if (5 * delta >= 4 * high) strong++;
    }
  }
  if (ink < .003 * size) return;
  if (white >= .70 * size && distributed(colors.subarray(0, ink * 2), cols, histogram)) return "distributed";
  if (gray >= .75 * size && ink <= .05 * size && strong >= .0003 * size && strong <= .02 * size) return "sparse";
}

function popcount(n) {
  n -= (n >>> 1) & 0x55555555;
  n = (n & 0x33333333) + ((n >>> 2) & 0x33333333);
  return Math.imul((n + (n >>> 4)) & 0x0f0f0f0f, 0x01010101) >>> 24;
}

// Horizontal overlap divided by the combined mass of the two overlapping windows.
// Each row ends in a zero word. The shifted window must never use the next row.
function profile(points, width, box) {
  const cols = box.right - box.left;
  const words = Math.ceil(cols / 32), stride = words + 1;
  const packed = new Uint32Array((box.bottom - box.top) * stride);
  const counts = new Uint32Array(cols + 1);
  const occupied = [];
  for (const p of points) {
    const x = p % width - box.left;
    const i = (Math.floor(p / width) - box.top) * stride + (x >>> 5);
    if (!packed[i]) occupied.push(i);
    packed[i] |= 1 << (x & 31);
    counts[x + 1]++;
  }
  for (let x = 1; x <= cols; x++) counts[x] += counts[x - 1];
  const scores = new Float64Array(cols + 1);
  const pairs = new Uint32Array(cols + 1);
  let best = Math.ceil(cols / 8);
  for (let k = best; k <= Math.floor(cols * .55); k++) {
    const a = counts[cols - k], b = points.length - counts[k];
    if (a < 32 || b < 32) continue;
    const skip = k >>> 5, shift = k & 31;
    let total = 0;
    for (const i of occupied) {
      if (i % stride + skip >= words) continue;
      const next = i + skip;
      const aligned = shift ? (packed[next] >>> shift) | (packed[next + 1] << (32 - shift)) : packed[next];
      total += popcount(packed[i] & aligned);
    }
    pairs[k] = total;
    scores[k] = 2 * total / (a + b);
    if (scores[k] > scores[best]) best = k;
  }
  return {best, scores, pairs};
}

// Consistent pitch in two independent masks is the prerequisite for checking the label
// at both ends of the comparison. No target is picked and no new evidence is created.
export function hasRepeatedBands(pixels, width, height, box) {
  const cols = box.right - box.left, rows = box.bottom - box.top;
  if (width < height || cols > 2048 || rows > 2048 || cols * rows > 1_500_000) return false;
  const shifts = Math.floor(cols * .55) - Math.ceil(cols / 8) + 1;
  if (2 * Math.ceil(cols / 32) * rows * shifts > 50_000_000) return false;
  const color = [], gray = [], active = [];
  for (let y = box.top; y < box.bottom; y++) {
    const before = color.length;
    for (let x = box.left; x < box.right; x++) {
      const k = y * width + x, i = 4 * k;
      if (pixels[i + 3] < 240) continue;
      const high = Math.max(pixels[i], pixels[i + 1], pixels[i + 2]);
      const delta = high - Math.min(pixels[i], pixels[i + 1], pixels[i + 2]);
      if (delta >= 32 && 5 * delta >= high) color.push(k);
      else if (delta < 16 && high >= 48 && high < 228) gray.push(k);
    }
    if (color.length + gray.length > 200_000) return false;
    if (color.length > before) active.push(y);
  }
  if (color.length < 64 || gray.length < 64) return false;
  const a = profile(color, width, box), b = profile(gray, width, box);
  let step = 0;
  for (let k = 1; k <= cols; k++) {
    if (a.scores[k] * b.scores[k] > a.scores[step] * b.scores[step]) step = k;
  }
  if (!step || Math.max(Math.abs(step - a.best), Math.abs(step - b.best)) > .01 * cols ||
    a.scores[step] < .2 || b.scores[step] < .2 || a.pairs[step] < 64 || b.pairs[step] < 64) return false;
  const count = Math.round(cols / step);
  if (count < 2 || count > 8 || Math.abs(count * step - cols) > .15 * cols) return false;

  const bands = [];
  let start = active[0], end = start;
  for (const row of active.slice(1)) {
    if (row - end - 1 >= .05 * step) {
      if (end - start + 1 >= .1 * step) bands.push([start, end + 1]);
      start = row;
    }
    end = row;
  }
  if (end - start + 1 >= .1 * step) bands.push([start, end + 1]);
  const n = bands.length, mid = Math.floor(n / 2);
  if (n < 2 || n > 6 || n * count > 24) return false;
  const gap = i => Math.floor((bands[i - 1][1] + bands[i][0]) / 2);
  const low = gap(mid), high = gap(n - mid);
  return low <= high && low >= height * .2 && high <= height * .8
    && !bands.some(([a, b]) => b > high && a < low);
}

// A compact patch of filled pixels can carry information that a line or
// hue comparison discards. Its presence is not an object classification.
export function filledPatch(pixels, stride, box) {
  const side = 24;
  const w = box.right - box.left, h = box.bottom - box.top;
  if (w < side || h < side) return false;
  const next = (i, span) => Math.min(i + side / 2, span - side);
  const counts = new Uint16Array(w);
  let first = 0;
  function add(y, step) {
    let p = 4 * ((box.top + y) * stride + box.left);
    for (let x = 0; x < w; x++, p += 4) {
      if (pixels[p + 3] >= 240 && Math.min(pixels[p], pixels[p + 1], pixels[p + 2]) < 225) counts[x] += step;
    }
  }
  for (let y = 0; y < side; y++) add(y, 1);
  for (;;) {
    let n = 0;
    for (let x = 0; x < side; x++) n += counts[x];
    for (let x = 0;;) {
      if (100 * n >= 70 * side * side) return true;
      if (x + side === w) break;
      const end = next(x, w);
      while (x < end) {
        n += counts[x + side] - counts[x];
        x++;
      }
    }
    if (first + side === h) return false;
    const y = next(first, h);
    while (first < y) {
      add(first, -1);
      add(first + side, 1);
      first++;
    }
  }
}

// Only consider thin lines with support across distinct parts of the crop.
// Bound the search even on meshes with hundreds of nearly parallel lines.
function thinLines(counts, bins, span) {
  const lines = [];
  let start;
  for (let i = 0; i <= counts.length; i++) {
    let covered = 0;
    if (counts[i] >= Math.max(24, span / 4)) {
      for (let k = 0; k < 8; k++) {
        const size = Math.ceil((k + 1) * span / 8) - Math.ceil(k * span / 8);
        if (bins[8 * i + k] * 5 >= size) covered++;
      }
    }
    if (covered >= 4) {
      start ??= i;
    } else if (start !== undefined) {
      if (i - start <= 4) lines.push((start + i - 1) / 2);
      if (lines.length > 96) return [];
      start = undefined;
    }
  }
  return lines.map(Math.round).filter(x => x >= 6 && x < counts.length - 6);
}

// Faint grid intersections, not just frames around adjacent panels, must
// surround a cell. Only then can we mute gray in the two auxiliary views.
export function hasGridCell(pixels, stride, box) {
  const w = box.right - box.left, h = box.bottom - box.top;
  if (w < 24 || h < 24) return false;
  const rows = new Uint16Array(h), cols = new Uint16Array(w);
  const across = new Uint16Array(8 * h), down = new Uint16Array(8 * w);
  for (let y = 0; y < h; y++) {
    let p = 4 * ((box.top + y) * stride + box.left);
    for (let x = 0; x < w; x++, p += 4) {
      if (pixels[p + 3] < 240) continue;
      const high = Math.max(pixels[p], pixels[p + 1], pixels[p + 2]);
      if (high > 248 || high - Math.min(pixels[p], pixels[p + 1], pixels[p + 2]) > 12) continue;
      rows[y]++;
      cols[x]++;
      across[y * 8 + Math.floor(x * 8 / w)]++;
      down[x * 8 + Math.floor(y * 8 / h)]++;
    }
  }
  const X = thinLines(cols, down, h);
  const Y = thinLines(rows, across, w);
  if (X.length < 2 || Y.length < 2) return false;
  function gray(x, y) {
    const i = 4 * ((box.top + y) * stride + box.left + x);
    const high = Math.max(pixels[i], pixels[i + 1], pixels[i + 2]);
    return pixels[i + 3] >= 240 && high > 120 && high <= 248 && high - Math.min(pixels[i], pixels[i + 1], pixels[i + 2]) <= 12;
  }
  function crossing(x, y, dx, dy) {
    for (let offset = -1; offset <= 1; offset++) {
      let left = 0, right = 0;
      for (let k = 1; k <= 6; k++) {
        if (gray(x + offset * dy - dx * k, y + offset * dx - dy * k)) left++;
        if (gray(x + offset * dy + dx * k, y + offset * dx + dy * k)) right++;
      }
      if (left >= 5 && right >= 5) return true;
    }
    return false;
  }
  const linked = Y.map(y => X.map(x => crossing(x, y, 1, 0) && crossing(x, y, 0, 1)));
  for (let i = 0; i < Y.length; i++) {
    for (let j = i + 1; j < Y.length; j++) {
      if (Y[j] - Y[i] < 12) continue;
      let first;
      for (let k = 0; k < X.length; k++) {
        if (linked[i][k] && linked[j][k]) {
          first ??= X[k];
          if (X[k] - first >= 12) return true;
        }
      }
    }
  }
  return false;
}
