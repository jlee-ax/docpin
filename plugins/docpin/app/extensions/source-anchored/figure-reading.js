import {pathToFileURL} from "node:url";
import path from "node:path";
import {findPiPackageDir} from "./pi-sdk-loader.js";
import {colorPattern, filledPatch, hasGridCell, hasRepeatedBands} from "./figure-colors.js";
import {layout, marginPoints} from "./figure-layout.js";
import {marginPlan, placeInMargin} from "./figure-margins.js";

// Use only the pixels of the authorized figure to choose a viewing aid. These
// fixed instructions never interpolate text from a document or its metadata.
const MAX_PIXELS = 4_000_000;
const MAX_SIDE = 4096;
const OBSERVE = "For each requested contrast, keep one short observation per side: identify the panel, condition, and visible result together. Check both against their labels before moving on. On plots follow the legend to the same x position and read the correct axis and units. For a diagram trace the immediate inputs to each operation, distinguishing an earlier stage from a direct wire. In images separate what visibly changes from what the object might be. Do not name an uncertain object. Preserve an unchanged control and report any local gap without discarding visible facts.";
const LOCAL_MARK = "Describe the visible evidence for each requested comparison before its meaning. Identify a distinguishing visual mark and where it occurs, then match it back to the correct item. Check what differs and what is unchanged in the corresponding places. Trace all visible branches to their immediate endpoints. A caption can name an item or explain it, but cannot substitute for a feature in the image. Omit incidental detail and keep any local uncertainty specific to the relevant item.";
const COMPARE = "Compare visible items at one position or condition at a time. Keep each label beside its observed result. For plots, read the axis and record the values for all requested series at the same position together before moving to another position. Check any comparison against those values, including signs and ties. For diagrams, follow the visible branches to their immediate endpoints. Use the original to verify each mark, not the caption alone.";
const MATCH = "For each requested mark, match its shape, fill and color to the original legend. Keep the label, panel and that mark's own horizontal and vertical readings together in one observation. Distinguish nearby marks before comparing them. Report a shared position only when the marks support it. Use approximate readings where the plot permits.";
const RETURN_PATH = "Start at each item named in the request and follow its label to the visible result. Then check in reverse: which label, level or condition actually owns that result? Keep printed quantities separate from shape, spacing and relative size. For a comparison, transcribe what differs and what stays the same in the corresponding places. Supply a number only if requested or needed to distinguish the items. Do not turn visual similarity into a claim of identity.";
const MARGIN = "The blue marks outside the image are alignment aids only. Relate each title to its own result before reading. Check the same position in the overview and zooms. Ignore misleading marks and never use the aids as evidence.";

function cropGuide(crops, firstIndex, ending) {
  if (crops.length < 2) return "";
  const [whole] = crops;
  const width = whole.right - whole.left, height = whole.bottom - whole.top;
  if (!(width > 0 && height > 0)) return "";
  const x = n => Math.round(100 * (n - whole.left) / width);
  const y = n => Math.round(100 * (n - whole.top) / height);
  const tiles = [];
  for (const [i, box] of crops.entries()) {
    if (!i || box.left < whole.left || box.right > whole.right
      || box.top < whole.top || box.bottom > whole.bottom) continue;
    if (!(box.left < box.right && box.top < box.bottom)) return "";
    tiles.push([firstIndex + i, x(box.left), y(box.top), x(box.right), y(box.bottom)]);
  }
  if (!tiles.length) return "";
  return `Locate each panel title in image ${ending ? firstIndex + crops.length - 1 : firstIndex}, the full figure. Zoom locations [image,left,top,right,bottom] as percentages from its top left: ${JSON.stringify(tiles)}. Match a zoom back to the same panel; overlapping parts repeat the same marks. These locations are navigation only, never printed labels or data.`;
}

const width = r => r.right - r.left;
const height = r => r.bottom - r.top;
const zoom = r => Math.min(4, 1600 / width(r), 1600 / height(r));
const size = (r, scale) => [Math.round(width(r) * scale), Math.round(height(r) * scale)];
const crop = (photon, page, r) => photon.crop(page, r.left, r.top, r.right, r.bottom);

export function planFigure(pixels, regions, box) {
  if (!Array.isArray(regions) || (regions.length !== 2 && regions.length !== 4) || !regions[0] || !box) return;
  const [frame] = regions;
  const w = width(frame), h = height(frame);
  if (!(pixels instanceof Uint8Array || pixels instanceof Uint8ClampedArray) ||
    (typeof SharedArrayBuffer !== "undefined" && pixels.buffer instanceof SharedArrayBuffer) ||
    ![w, h, frame.left, frame.top, box.left, box.top, box.right, box.bottom].every(Number.isSafeInteger) ||
    w <= 0 || h <= 0 || w * h > MAX_PIXELS || Math.max(w, h) > MAX_SIDE || pixels.length !== w * h * 4 ||
    width(box) <= 0 || height(box) <= 0 || box.left < frame.left || box.top < frame.top ||
    box.right > frame.right || box.bottom > frame.bottom) return;
  const inner = {left: box.left - frame.left, top: box.top - frame.top,
    right: box.right - frame.left, bottom: box.bottom - frame.top};
  const pair = regions.length === 4;
  const cue = pair ? colorPattern(pixels, w, inner) : undefined;
  if (cue === "distributed") {
    // Filled pixels can encode a photograph, sequence or inset. Preserve
    // the feature comparison there, even when a colored trace spans the plot.
    if (filledPatch(pixels, w, inner)) return {regions, instruction: LOCAL_MARK};
    return {regions, instruction: COMPARE, overviewLast: true};
  }
  if (cue === "sparse") {
    if (hasRepeatedBands(pixels, w, h, inner)) return {regions, instruction: LOCAL_MARK, overviewLast: true};
    if (!hasGridCell(pixels, w, inner)) return;
    return {regions, marksOnly: true};
  }
  const {type, windows, columns, narrow} = layout(pixels, frame);
  let keepReference = false;
  if (windows && pair) {
    // Keep the original prompt and pixels if both zooms already end
    // between panels. A shared middle column is not a new observation.
    const cuts = [regions[1].right - frame.left, regions[2].left - frame.left];
    if (!columns.some(([l, r]) => cuts.some(x => l < x && x < r))) return;
    // A narrow reference panel should keep its size relative to the overview.
    if (!narrow) return {regions: [frame, ...windows, regions[3]]};
    keepReference = true;
  }
  if (type === "mixed") {
    if (pair && zoom(frame) < 4 && zoom(regions[1]) === 4 && zoom(regions[2]) === 4) {
      return {regions, sharedFrame: true};
    }
    return {regions, instruction: OBSERVE};
  }
  const grid = type === "sparse";
  if (pair) {
    const points = marginPoints(pixels, w, inner, grid);
    if (points) {
      const padding = regions.slice(0, 3).map(r => marginPlan(...size(r, zoom(frame)), points, r, box));
      if (padding.every(Boolean)) {
        // Keep a narrow reference at the same scale without implying that
        // its column lines up with a regular grid of lettered results.
        if (keepReference) return {regions, sameScale: true, padding: padding.map(p => ({...p, marks: []}))};
        return {regions, padding, instruction: MARGIN};
      }
    }
  }
  return grid ? {regions, instruction: RETURN_PATH} : {regions, sameScale: true};
}

function encode(view) {
  return {type: "image", mimeType: "image/png", data: Buffer.from(view.get_bytes()).toString("base64")};
}

function detail(photon, image, region, scale, margin) {
  if (scale === 1 && !margin) return encode(image);
  const [w, h] = margin ? [margin.w, margin.h] : size(region, scale);
  const resized = photon.resize(image, w, h, photon.SamplingFilter.Lanczos3);
  try {
    if (!margin) return encode(resized);
    const framed = new photon.PhotonImage(placeInMargin(resized.get_raw_pixels(), margin), margin.width, margin.height);
    try {
      return encode(framed);
    } finally {
      framed.free();
    }
  } finally {
    resized.free();
  }
}

// Reject changed rendering contracts instead of matching by prompt text or by guessed positions.
function png(image) {
  if (image?.type !== "image" || image.mimeType !== "image/png" || typeof image.data !== "string") return;
  const header = Buffer.from(image.data.slice(0, 32), "base64");
  if (header.length !== 24 || header.readUInt32BE(0) !== 0x89504e47 || header.readUInt32BE(4) !== 0x0d0a1a0a
    || header.readUInt32BE(8) !== 13 || header.readUInt32BE(12) !== 0x49484452) return;
  return [header.readUInt32BE(16), header.readUInt32BE(20)];
}

// Mirror visualPageDetailImages' one-anchor tiling contract. Reject missing,
// deduplicated or differently sized views before deriving any coordinates.
export function originalRegions(anchor, images) {
  if (anchor?.kind !== "figure" || !Array.isArray(images) || ![3, 5].includes(images.length)) return;
  const [w, h] = png(images[0]) || [];
  const {bbox: box, pixel_scale: scale} = anchor;
  if (!w || !h || w * h > MAX_PIXELS || Math.max(w, h) > MAX_SIDE || !Number.isFinite(scale)
    || scale < .5 || scale > 2 || !box || ![box.l, box.t, box.r, box.b].every(Number.isFinite)
    || box.r <= box.l || box.t === box.b) return;
  const origin = box.t > box.b ? "BOTTOMLEFT" : "TOPLEFT";
  if (box.coord_origin !== undefined && box.coord_origin !== origin) return;
  const left = box.l * scale, right = box.r * scale;
  const top = box.t > box.b ? h - box.t * scale : box.t * scale;
  const bottom = box.t > box.b ? h - box.b * scale : box.b * scale;
  if (left < 0 || top < 0 || right > w || bottom > h) return;
  const source = {left: Math.floor(left), top: Math.floor(top), right: Math.ceil(right), bottom: Math.ceil(bottom)};
  const margin = 8 * scale;
  const frame = {left: Math.max(0, Math.floor(left - margin)), top: Math.max(0, Math.floor(top - margin)),
    right: Math.min(w, Math.ceil(right + margin)), bottom: Math.min(h, Math.ceil(bottom + margin))};
  const context = {left: 0, right: w, top: Math.max(0, Math.floor(top - 128 * scale)),
    bottom: Math.min(h, Math.ceil(bottom + 128 * scale))};
  if (width(frame) === w && height(frame) === height(context)) return;
  const regions = [frame];
  const span = Math.max(width(frame), height(frame));
  if (span > 400) {
    const length = Math.ceil(.6 * span);
    if (width(frame) >= height(frame)) {
      regions.push({...frame, right: frame.left + length}, {...frame, left: frame.right - length});
    } else {
      regions.push({...frame, bottom: frame.top + length}, {...frame, top: frame.bottom - length});
    }
  }
  regions.push(context);
  if (regions.length + 1 !== images.length) return;
  for (const [i, region] of regions.entries()) {
    const [x, y] = size(region, zoom(region));
    const [a, b] = png(images[i + 1]) || [];
    if (x !== a || y !== b) return;
  }
  return {regions, source, w, h};
}

// At the zoom ceiling, take both overlapping views from the same rendered
// overview. Rounding each outer edge inwards can otherwise lose a pixel.
function overviewTiles(photon, image, regions) {
  const [frame, first, second] = regions;
  const scale = zoom(frame);
  const [w, h] = size(frame, scale);
  const overview = photon.PhotonImage.new_from_byteslice(Buffer.from(image.data, "base64"));
  try {
    if (overview.get_width() !== w || overview.get_height() !== h) throw new Error("figure_overview_size");
    return [first, second].map(r => {
      const [tw, th] = size(r, scale);
      const left = r.right === frame.right ? w - tw : 0;
      const top = r.bottom === frame.bottom ? h - th : 0;
      if (left < 0 || top < 0 || tw < 1 || th < 1 || tw > w || th > h) throw new Error("figure_tile_size");
      const tile = photon.crop(overview, left, top, left + tw, top + th);
      try {
        return encode(tile);
      } finally {
        tile.free();
      }
    });
  } finally {
    overview.free();
  }
}

function revise(photon, page, view, pixels, images, bounds) {
  const {regions, source} = bounds;
  const [frame] = regions;
  const plan = planFigure(pixels, regions, source);
  if (!plan) return;
  if (plan.marksOnly) return {guide: MATCH, images};
  const location = cropGuide(plan.regions, 2, plan.overviewLast);
  const guide = [location, plan.instruction].filter(Boolean).join("\n");
  if (!guide) return;
  const copy = [...images];
  if (plan.overviewLast) [copy[1], copy[4]] = [copy[4], copy[1]];
  if (plan.sharedFrame) {
    [copy[2], copy[3]] = overviewTiles(photon, images[1], regions);
  } else if (regions.length === 4) {
    if (plan.padding) copy[1] = detail(photon, view, frame, zoom(frame), plan.padding[0]);
    for (const i of [1, 2]) {
      const r = plan.regions[i];
      const scale = plan.sameScale ? Math.min(zoom(frame), zoom(r)) : zoom(r);
      if (!plan.padding && r === regions[i] && scale === zoom(r)) continue;
      const tile = crop(photon, page, r);
      try {
        copy[i + 1] = detail(photon, tile, r, scale, plan.padding?.[i]);
      } finally {
        tile.free();
      }
    }
  }
  return {guide, images: copy};
}

export async function figureDetails(anchor, images, signal) {
  if (signal?.aborted) return;
  const bounds = originalRegions(anchor, images);
  if (!bounds) return;
  const module = pathToFileURL(path.join(findPiPackageDir(), "dist", "utils", "photon.js"));
  const {loadPhoton} = await import(module.href);
  const photon = await loadPhoton();
  if (!photon || signal?.aborted) return;
  const page = photon.PhotonImage.new_from_byteslice(Buffer.from(images[0].data, "base64"));
  try {
    if (page.get_width() !== bounds.w || page.get_height() !== bounds.h) return;
    const view = crop(photon, page, bounds.regions[0]);
    try {
      if (view.get_width() !== width(bounds.regions[0]) || view.get_height() !== height(bounds.regions[0])) return;
      return revise(photon, page, view, view.get_raw_pixels(), images, bounds);
    } finally {
      view.free();
    }
  } finally {
    page.free();
  }
}
