// A–K for columns, M–W for rows. These 5×7 marks are written only into a white border.
const letters = [
  [14,17,17,31,17,17,17],[30,17,17,30,17,17,30],[14,17,16,16,16,17,14],
  [30,17,17,17,17,17,30],[31,16,16,30,16,16,31],[31,16,16,30,16,16,16],
  [14,17,16,23,17,17,14],[17,17,17,31,17,17,17],[14,4,4,4,4,4,14],
  [7,2,2,2,2,18,12],[17,18,20,24,20,18,17],[16,16,16,16,16,16,31],
  [17,27,21,21,17,17,17],[17,25,25,21,19,19,17],[14,17,17,17,17,17,14],
  [30,17,17,30,16,16,16],[14,17,17,17,21,18,13],[30,17,17,30,20,18,17],
  [15,16,16,14,1,1,30],[31,4,4,4,4,4,4],[17,17,17,17,17,17,14],
  [17,17,17,17,17,10,4],[17,17,17,21,21,21,10],
];

export function marginPlan(width, height, axes, rect, source) {
  if (!axes || Math.min(width, height) < 140 || Math.max(width, height) > 1600) return;
  const pad = Math.min(24, Math.max(18, Math.floor(Math.min(width, height) * .03)));
  const scale = 1 - 2 * pad / Math.min(width, height);
  const w = Math.round(width * scale), h = Math.round(height * scale);
  const x = (width - w) >> 1, y = (height - h) >> 1;
  const marks = [];
  for (const [axis, points] of axes.entries()) {
    const start = axis ? rect.top : rect.left, end = axis ? rect.bottom : rect.right;
    let prior = -100;
    for (const [i, p] of points.entries()) {
      const point = (axis ? source.top : source.left) + p + .5;
      if (point < start || point >= end) continue;
      const z = Math.round((axis ? y : x) + (point - start) * (axis ? h : w) / (end - start) - .5);
      if (i >= 11 || z - prior < 16 || z < 10 || z >= (axis ? height : width) - 10) return;
      prior = z;
      if (axis) marks.push([x - 10, z, 12 + i], [x + w + 9, z, 12 + i]);
      else marks.push([z, y - 10, i], [z, y + h + 9, i]);
    }
  }
  if (marks.length) return {x, y, w, h, width, height, marks};
}

export function placeInMargin(raw, plan) {
  const {x, y, w, h, width, height, marks} = plan;
  if (raw.length !== w * h * 4) throw new Error("unexpected_figure_dimensions");
  const out = new Uint8Array(width * height * 4).fill(255);
  for (let row = 0; row < h; row++) {
    out.set(raw.subarray(row * w * 4, (row + 1) * w * 4), ((row + y) * width + x) * 4);
  }
  for (const [u, v, index] of marks) {
    const glyph = letters[index];
    for (let j = 0; j < 14; j++) {
      for (let i = 0; i < 10; i++) {
        if (!(glyph[j >> 1] & (16 >> (i >> 1)))) continue;
        const a = u + i - 5, b = v + j - 7;
        if (a < 0 || b < 0 || a >= width || b >= height || (a >= x && a < x + w && b >= y && b < y + h)) {
          throw new Error("figure_guide_out_of_margin");
        }
        const p = (b * width + a) * 4;
        out[p] = 11;
        out[p + 1] = 61;
        out[p + 2] = 141;
      }
    }
  }
  return out;
}
