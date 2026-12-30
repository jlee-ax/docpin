// Placement for two existing zooms. Work in the local overview's integer pixel space.
function bands(values, extent) {
  const spans = [];
  let start = -1;
  for (let i = 0; i <= values.length; i++) {
    if (i < values.length && values[i] > .36 * extent) {
      if (start < 0) start = i;
    } else if (start >= 0) {
      if (i - start >= 29) spans.push([start, i]);
      start = -1;
    }
  }
  if (spans.length < 2 || spans.length > 18) return;
  const lengths = spans.map(([a, b]) => b - a).sort((a, b) => a - b);
  const center = lengths[Math.floor(lengths.length / 2)];
  if (lengths.filter(x => x >= center * .77 && x <= center * 1.26).length < Math.ceil(.75 * spans.length)) return;
  if (lengths.reduce((s, a) => s + a, 0) >= .55 * values.length) {
    return {spans, narrow: lengths[0] < center * .77};
  }
}

function split(spans, n) {
  const gap = i => Math.round((spans[i - 1][1] + spans[i][0]) / 2);
  const half = Math.ceil(spans.length / 2);
  const start = gap(spans.length - half), end = gap(half);
  if (start > end || start <= 0 || end >= n || Math.max(end, n - start) > .74 * n
    || Math.min(end, n - start) < .33 * n) return;
  return {start, end};
}

export function layout(pixels, rect) {
  const w = rect.right - rect.left, h = rect.bottom - rect.top;
  const halfW = Math.floor(w / 2), halfH = Math.floor(h / 2);
  const scan = w >= h && w >= 300 && h >= 130 && w * h <= 1_800_000;
  const cols = scan ? new Uint32Array(w) : null, rows = scan ? new Uint32Array(h) : null;
  let total = 0, upper = 0, left = 0, corner = 0;
  for (let y = 0; y < h; y++) {
    let filled = 0, before = 0;
    for (let x = 0, i = 4 * y * w; x < w; x++, i += 4) {
      if (pixels[i + 3] < 240 || Math.min(pixels[i], pixels[i + 1], pixels[i + 2]) >= 225) continue;
      filled++;
      if (x < halfW) before++;
      if (cols) cols[x]++;
    }
    if (rows) rows[y] = filled;
    if (y < halfH) {
      corner += before;
      upper += filled;
    }
    left += before;
    total += filled;
  }
  if (total >= .39 * w * h) {
    if (scan && total <= .95 * w * h) {
      const horizontal = bands(rows, w), vertical = bands(cols, h);
      if (horizontal && vertical && horizontal.spans.length * vertical.spans.length >= 6 && split(horizontal.spans, h)) {
        const gap = split(vertical.spans, w);
        if (gap) return {type: "columns", columns: vertical.spans, narrow: vertical.narrow, windows: [
          {...rect, right: rect.left + gap.end}, {...rect, left: rect.left + gap.start},
        ]};
      }
    }
    return {type: "dense"};
  }
  const full = (count, area) => area > 0 && count >= .39 * area;
  const mixed = full(corner, halfW * halfH) || full(upper - corner, (w - halfW) * halfH) ||
    full(left - corner, halfW * (h - halfH)) || full(total - upper - left + corner, (w - halfW) * (h - halfH));
  return {type: mixed ? "mixed" : "sparse"};
}

function dividers(ink, w, h, transpose) {
  const n = transpose ? h : w, length = transpose ? w : h;
  const at = (i, j) => transpose ? ink[i * w + j] : ink[j * w + i];
  const active = new Uint32Array(n);
  let rows = 0;
  for (let j = 0; j < length; j++) {
    let count = 0;
    for (let i = 0; i < n; i++) count += at(i, j);
    if (count < n * .03) continue;
    for (let i = 0; i < n; i++) active[i] += at(i, j);
    rows++;
  }
  const cuts = [0, n], candidates = [], spacing = Math.max(26, Math.round(n * .063));
  if (!rows) return cuts;
  for (let i = 0; i < n;) {
    if (active[i] >= rows * .037) {
      i++;
      continue;
    }
    let end = i + 1;
    while (end < n && active[end] < rows * .037) end++;
    const center = (i + end) >> 1;
    if (i && end < n && Math.min(center, n - center) >= spacing && end - i >= Math.max(1, n * .0016)) {
      const before = Math.max(...active.subarray(Math.max(0, i - 20), i));
      const after = Math.max(...active.subarray(end, Math.min(n, end + 20)));
      const strength = Math.min(before, after) / rows;
      if (strength >= .07) candidates.push([Math.min(end - i, 13) * strength ** .6, center]);
    }
    i = end;
  }
  candidates.sort(([a, x], [b, y]) => b - a || y - x);
  for (const [, point] of candidates) {
    if (cuts.every(x => Math.abs(x - point) >= spacing)) cuts.push(point);
    if (cuts.length === 12) break;
  }
  return cuts.sort((a, b) => a - b);
}

function centers(cells, axis) {
  const median = a => (a[(a.length - 1) >> 1] + a[a.length >> 1]) / 2;
  const widths = cells.map(r => r[axis + 2] - r[axis]).sort((a, b) => a - b);
  const points = cells.map(r => (r[axis + 2] + r[axis]) / 2).sort((a, b) => a - b);
  const groups = [], gap = Math.max(9, .28 * median(widths));
  for (const p of points) {
    const last = groups.at(-1);
    if (last && p - median(last) < gap) last.push(p);
    else groups.push([p]);
  }
  return groups.map(group => Math.round(median(group)));
}

function gridLines(low, neutral, n, length, dx, dy) {
  const peaks = [];
  for (let i = 2; i < n - 2; i++) {
    let support = 0;
    for (let j = 0; j < length; j++) {
      const k = dx * i + dy * j;
      if (!neutral[k]) continue;
      for (let d = dx; d <= 2 * dx; d += dx) {
        if (low[k] >= 7 + Math.max(low[k - d], low[k + d]) || low[k] + 7 <= Math.min(low[k - d], low[k + d])) {
          support++;
          break;
        }
      }
    }
    if (support < .24 * length) continue;
    const prev = peaks.at(-1);
    if (!prev || i - prev.end > 2) peaks.push({i, support, end: i});
    else {
      prev.end = i;
      if (prev.support < support) Object.assign(prev, {i, support});
    }
  }
  return peaks.filter(p => p.support >= .48 * length).map(p => p.i);
}

// Prefer detectable gutters in filled comparisons. Sparse plots require a grid on both axes.
export function marginPoints(pixels, width, box, grid) {
  const w = box.right - box.left, h = box.bottom - box.top;
  if (w < 40 || h < 40 || w * h > 2_000_000) return;
  const low = new Uint8Array(w * h), mask = new Uint8Array(w * h);
  let light = 0;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const k = ((y + box.top) * width + x + box.left) * 4;
      if (pixels[k + 3] < 252) return;
      const v = Math.min(pixels[k], pixels[k + 1], pixels[k + 2]);
      low[y * w + x] = v;
      if (grid) {
        const spread = Math.max(pixels[k], pixels[k + 1], pixels[k + 2]) - v;
        mask[y * w + x] = Number(spread <= 12 && v >= 118);
        if (spread < 16 && v >= 215) light++;
      } else mask[y * w + x] = Number(v < 232);
    }
  }
  if (grid) {
    if (light <= .7 * w * h) return;
    const axes = [gridLines(low, mask, w, h, 1, w), gridLines(low, mask, h, w, w, 1)];
    if (axes.every(a => a.length >= 4 && a.length <= 11)) return axes;
    return;
  }
  const xs = dividers(mask, w, h, false), ys = dividers(mask, w, h, true);
  const cells = [];
  for (let a = 1; a < xs.length; a++) {
    for (let b = 1; b < ys.length; b++) {
      let count = 0;
      for (let y = ys[b - 1]; y < ys[b]; y++) {
        for (let x = xs[a - 1]; x < xs[a]; x++) if (low[y * w + x] < 225) count++;
      }
      if (count > .012 * (xs[a] - xs[a - 1]) * (ys[b] - ys[b - 1])) cells.push([xs[a - 1], ys[b - 1], xs[a], ys[b]]);
    }
  }
  if (cells.length >= 2) return [centers(cells, 0), centers(cells, 1)];
}
