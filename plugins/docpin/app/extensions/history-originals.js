import {createHash} from 'node:crypto';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {requestImage} from './docpin-client.js';
import {findPiPackageDir} from './source-anchored/pi-sdk-loader.js';

const hash = value => createHash('sha256').update(value).digest('hex');
const key = row => JSON.stringify([row.source_id, row.generation, row.evidence_id]);
const pageKey = row => JSON.stringify([row.source_id, row.generation, row.page]);
const sha = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const validBox = box => box && ['l', 't', 'r', 'b'].every(name => Number.isFinite(box[name]))
  && box.l < box.r && box.t !== box.b;
const MAX_IMAGE_BYTES = 2 * 1024 * 1024;
const MAX_IMAGE_PIXELS = 4_000_000;
// Metadata integrity is not source authority; the original hash is checked at fetch.
const projectionHash = manifest => hash(JSON.stringify({version: 2, draft_sha256: manifest.draft_sha256,
  pages: manifest.pages, anchors: manifest.anchors, unavailable: manifest.unavailable}));
const exactKeys = (value, keys) => value && Object.keys(value).length === keys.length
  && keys.every(key => Object.hasOwn(value, key));

function pngDimensions(bytes) {
  if (bytes.length < 45 || bytes.length > MAX_IMAGE_BYTES
    || bytes.subarray(0, 8).toString('hex') !== '89504e470d0a1a0a'
    || bytes.readUInt32BE(8) !== 13 || bytes.subarray(12, 16).toString() !== 'IHDR'
    || bytes.subarray(-12).toString('hex') !== '0000000049454e44ae426082') return null;
  const width = bytes.readUInt32BE(16), height = bytes.readUInt32BE(20);
  return width > 0 && height > 0 && width * height <= MAX_IMAGE_PIXELS ? {width, height} : null;
}

function pixelBox(anchor, page) {
  const {bbox: box, coordinate_origin: origin} = anchor;
  const {width, height, pixel_scale: scale} = page;
  if (!validBox(box) || !Number.isFinite(scale) || scale <= 0
    || !['TOPLEFT', 'BOTTOMLEFT'].includes(origin)) throw Error('history_original_identity_mismatch');
  const left = box.l * scale, right = box.r * scale;
  const top = origin === 'BOTTOMLEFT' ? height - box.t * scale : box.t * scale;
  const bottom = origin === 'BOTTOMLEFT' ? height - box.b * scale : box.b * scale;
  // Rendering may round a fractional page edge by less than one pixel.
  if (box.l < 0 || box.t < 0 || box.b < 0 || left >= width || right > width && right - width >= 1
    || top <= -1 || bottom > height && bottom - height >= 1 || top >= height || bottom <= 0
    || left >= right || top >= bottom) {
    throw Error('history_original_identity_mismatch');
  }
  return {left: Math.floor(left), top: Math.max(0, Math.floor(top)),
    right: Math.min(width, Math.ceil(right)), bottom: Math.min(height, Math.ceil(bottom))};
}

async function projectOriginal(bytes, page, anchors) {
  let original, projected;
  try {
    const {loadPhoton} = await import(pathToFileURL(path.join(findPiPackageDir(), 'dist/utils/photon.js')).href);
    const photon = await loadPhoton();
    if (!photon?.PhotonImage) throw Error();
    original = photon.PhotonImage.new_from_byteslice(bytes);
    if (original.get_width() !== page.width || original.get_height() !== page.height) throw Error();
    const pixels = original.get_raw_pixels();
    if (pixels.length !== page.width * page.height * 4) throw Error();
    const visible = new Uint8Array(pixels.length).fill(255);
    for (const {pixel_bbox: box} of anchors) {
      for (let y = box.top; y < box.bottom; y++) {
        const start = (y * page.width + box.left) * 4, end = (y * page.width + box.right) * 4;
        visible.set(pixels.subarray(start, end), start);
      }
    }
    projected = new photon.PhotonImage(visible, page.width, page.height);
    const result = Buffer.from(projected.get_bytes());
    const dimensions = pngDimensions(result);
    if (!dimensions || dimensions.width !== page.width || dimensions.height !== page.height) throw Error();
    return result;
  } catch { throw Error('history_original_unavailable'); }
  finally {projected?.free(); original?.free();}
}

// Only exact, fetched, cited anchors enter this transport. Pixels do not add sources.
export function historyOriginalTargets(record) {
  const sources = new Map();
  record.evidence.forEach((row, index) => {
    const content = row.content;
    const page = content?.pages?.[0];
    if (!content?.visual_available || !Number.isSafeInteger(page) || page < 1 || !validBox(content.bbox)) return;
    if (key(row) !== key(record.references[index])) throw Error('history_original_anchor_mismatch');
    if (!sources.has(row.source_id)) sources.set(row.source_id, new Map());
    const pages = sources.get(row.source_id);
    if (!pages.has(page)) pages.set(page, []);
    pages.get(page).push({source_id: row.source_id, generation: row.generation, evidence_id: row.evidence_id,
      page, bbox: {...content.bbox}, coordinate_origin: content.bbox.t > content.bbox.b ? 'BOTTOMLEFT' : 'TOPLEFT',
      anchor_sha256: hash(JSON.stringify(content))});
  });
  // Source-fair page order is structural, not relevance ranking. No text syntax
  // can certify extraction fidelity or exempt a cited anchor from inspection.
  const queues = [...sources.values()].map(pages => [...pages.values()]);
  const targets = [];
  for (let page = 0; queues.some(queue => page < queue.length); page++) {
    for (const queue of queues) if (queue[page]) targets.push(...queue[page]);
  }
  return targets;
}

export async function loadHistoryOriginals(record, context, signal, fetchImage = requestImage) {
  if (!context?.request_id || !context?.claim_id) return null;
  const targets = historyOriginalTargets(record), pages = new Map(), originals = new Map(), attempted = new Map();
  const images = [], anchors = [], unavailable = [];
  for (const target of targets) {
    const pageId = pageKey(target);
    let image = pages.get(pageId);
    if (!image) {
      if (attempted.get(pageId) || attempted.size >= 3) {
        unavailable.push({...target, reason: attempted.get(pageId) || 'page_limit'});
        continue;
      }
      attempted.set(pageId, null);
      const response = await fetchImage('/api/history/answer-original', {signal, historyOriginal: {
        request_id: context.request_id, claim_id: context.claim_id, source_id: target.source_id,
        artifact_generation: target.generation, evidence_id: target.evidence_id, draft_sha256: record.draft_sha256,
      }});
      if (!response.ok) {
        if (response.data?.error === 'history_original_budget_exhausted') {
          attempted.set(pageId, 'request_page_limit');
          unavailable.push({...target, reason: 'request_page_limit'});
          continue;
        }
        throw Error('history_original_unavailable');
      }
      const meta = response.metadata, bytes = Buffer.from(response.data, 'base64');
      const dimensions = pngDimensions(bytes);
      const box = String(meta?.bbox || '').split(',').map(Number);
      if (response.mimeType !== 'image/png' || !meta || meta.source_id !== target.source_id
        || meta.artifact_generation !== target.generation || meta.evidence_id !== target.evidence_id
        || meta.page !== target.page || !sha(meta.pdf_sha256) || !sha(meta.png_sha256)
        || hash(bytes) !== meta.png_sha256 || bytes.length !== meta.bytes || !dimensions
        || !Number.isFinite(meta.pixel_scale) || meta.pixel_scale <= 0
        || box.length !== 4 || box.some((value, i) => !Number.isFinite(value)
          || Math.abs(value - target.bbox[['l', 't', 'r', 'b'][i]]) > 0.011)) {
        throw Error('history_original_identity_mismatch');
      }
      image = {image_index: pages.size + 1, source_id: target.source_id, generation: target.generation,
        page: target.page, pdf_sha256: meta.pdf_sha256, png_sha256: meta.png_sha256,
        pixel_scale: meta.pixel_scale, bytes: bytes.length, ...dimensions};
      pages.set(pageId, image);
      originals.set(pageId, bytes);
    }
    anchors.push({...target, image_index: image.image_index, pixel_bbox: pixelBox(target, image)});
  }
  // Collect every cited anchor before masking. Preserve their union exactly;
  // every pixel outside that geometric union becomes opaque white.
  for (const [pageId, page] of pages) {
    const projected = await projectOriginal(originals.get(pageId), page,
      anchors.filter(anchor => anchor.image_index === page.image_index));
    originals.delete(pageId);
    page.projected_png_sha256 = hash(projected);
    page.projected_bytes = projected.length;
    images.push({type: 'image', mimeType: 'image/png', data: projected.toString('base64')});
  }
  const manifest = {version: 2, draft_sha256: record.draft_sha256, pages: [...pages.values()], anchors, unavailable};
  manifest.projection_sha256 = projectionHash(manifest);
  return {manifest, images};
}

// Recheck the envelope at the independent reviewer boundary, not just at fetch time.
export function validateHistoryOriginals(envelope, record) {
  if (!envelope) return;
  const {manifest, images} = envelope;
  if (!manifest || ![1, 2].includes(manifest.version) || manifest.draft_sha256 !== record.draft_sha256
    || !Array.isArray(images) || images.length > 3 || !Array.isArray(manifest.pages)
    || manifest.pages.length !== images.length || !Array.isArray(manifest.anchors)
    || !Array.isArray(manifest.unavailable)) throw Error('history_original_manifest_invalid');
  const projected = manifest.version === 2;
  if (projected && (!exactKeys(envelope, ['manifest', 'images'])
    || !exactKeys(manifest, ['version', 'draft_sha256', 'pages', 'anchors', 'unavailable', 'projection_sha256'])
    || !sha(manifest.projection_sha256) || projectionHash(manifest) !== manifest.projection_sha256)) {
    throw Error('history_original_manifest_invalid');
  }
  const targets = new Map(historyOriginalTargets(record).map(row => [key(row), row])), seen = new Set();
  const pages = new Set();
  for (const [index, page] of manifest.pages.entries()) {
    if (page.image_index !== index + 1 || pages.has(pageKey(page)) || !sha(page.pdf_sha256)
      || !sha(page.png_sha256) || images[index]?.type !== 'image' || images[index]?.mimeType !== 'image/png'
      || typeof images[index]?.data !== 'string') throw Error('history_original_manifest_invalid');
    const bytes = Buffer.from(images[index].data, 'base64');
    if (hash(bytes) !== (projected ? page.projected_png_sha256 : page.png_sha256)
      || bytes.length !== (projected ? page.projected_bytes : page.bytes) || bytes.length > MAX_IMAGE_BYTES) {
      throw Error('history_original_manifest_invalid');
    }
    if (projected) {
      const dimensions = pngDimensions(bytes);
      if (!exactKeys(page, ['image_index', 'source_id', 'generation', 'page', 'pdf_sha256', 'png_sha256',
        'pixel_scale', 'bytes', 'width', 'height', 'projected_png_sha256', 'projected_bytes'])
        || !exactKeys(images[index], ['type', 'mimeType', 'data']) || !sha(page.projected_png_sha256)
        || !Number.isSafeInteger(page.bytes) || page.bytes < 1 || page.bytes > MAX_IMAGE_BYTES
        || !dimensions || dimensions.width !== page.width || dimensions.height !== page.height
        || !Number.isFinite(page.pixel_scale) || page.pixel_scale <= 0) throw Error('history_original_manifest_invalid');
    }
    pages.add(pageKey(page));
  }
  for (const anchor of [...manifest.anchors, ...manifest.unavailable]) {
    const expected = targets.get(key(anchor));
    if (!expected || seen.has(key(anchor)) || Object.keys(expected).some(name =>
      JSON.stringify(anchor[name]) !== JSON.stringify(expected[name]))) throw Error('history_original_manifest_invalid');
    seen.add(key(anchor));
    if (projected && !exactKeys(anchor, [...Object.keys(expected),
      ...(Object.hasOwn(anchor, 'reason') ? ['reason'] : ['image_index', 'pixel_bbox'])])) {
      throw Error('history_original_manifest_invalid');
    }
    if (Object.hasOwn(anchor, 'reason')) {
      if (!['page_limit', 'request_page_limit'].includes(anchor.reason) || Object.hasOwn(anchor, 'image_index')) {
        throw Error('history_original_manifest_invalid');
      }
    } else if (pageKey(manifest.pages[anchor.image_index - 1] || {}) !== pageKey(anchor)) {
      throw Error('history_original_manifest_invalid');
    } else if (projected) {
      let expectedBox;
      try { expectedBox = pixelBox(expected, manifest.pages[anchor.image_index - 1]); }
      catch { throw Error('history_original_manifest_invalid'); }
      if (!exactKeys(anchor.pixel_bbox, ['left', 'top', 'right', 'bottom'])
        || Object.keys(expectedBox).some(name => anchor.pixel_bbox[name] !== expectedBox[name])) {
        throw Error('history_original_manifest_invalid');
      }
    }
  }
  if (seen.size !== targets.size || manifest.pages.some(page =>
    !manifest.anchors.some(anchor => anchor.image_index === page.image_index))) throw Error('history_original_manifest_invalid');
}

// Observable readings precede the verdict; they never become source authority.
export function historyOriginalReadingWire(wire, envelope, record) {
  validateHistoryOriginals(envelope, record);
  if (!envelope?.manifest.anchors.length) return wire;
  const anchors = envelope.manifest.anchors.map((_, index) => String(index));
  const passages = record.blocks.map((_, index) => String(index));
  const maxReadingLength = Math.min(500, Math.floor(16_384 / (anchors.length + passages.length)));
  const slots = keys => ({type: 'object', properties: Object.fromEntries(keys.map(key =>
    [key, {type: 'string', minLength: 1, maxLength: maxReadingLength}])), required: keys, additionalProperties: false});
  const parameters = structuredClone(wire.parameters);
  parameters.properties = {source_readings: slots(anchors), passage_support: slots(passages), ...parameters.properties};
  parameters.required = ['source_readings', 'passage_support', ...parameters.required];
  return {parameters, instruction: 'Before the verdict, record brief observable evidence, not hidden reasoning. source_readings keys correspond in order to manifest.anchors: identify the material fact, expression or condition directly from that anchor in its original pixels, or say unreadable. Transcribe mathematical expressions exactly; extracted text is not a pixel reading. passage_support keys are the existing block indices: state the exact source passage/condition or checkable calculation that supports or contradicts its material claims. Include the scope of quantitative/experimental claims. Acknowledging a caveat does not fill missing requested explanation. These notes are fallible, non-citable diagnostics, not new evidence or approval. Derive the existing verdict fields from the actual sources; do not approve simply because notes exist. Do not add optional answer requirements.',
    decode(value) {
      if (!value || typeof value !== 'object' || Array.isArray(value)) throw Error('history_original_reading_invalid');
      const {source_readings: readings, passage_support: support, ...certificate} = value;
      for (const [rows, keys] of [[readings, anchors], [support, passages]]) {
        if (!rows || typeof rows !== 'object' || Array.isArray(rows)
          || Object.keys(rows).length !== keys.length || keys.some(key => !Object.hasOwn(rows, key)
            || typeof rows[key] !== 'string' || !rows[key].trim() || rows[key].length > maxReadingLength)) {
          throw Error('history_original_reading_invalid');
        }
      }
      // Keep the existing canonical certificate and every negative finding intact.
      return wire.decode(certificate);
    }};
}
