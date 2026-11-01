const sentences = new Intl.Segmenter('en', {granularity:'sentence'});
const graphemes = new Intl.Segmenter('en', {granularity:'grapheme'});
const words = new Intl.Segmenter('en', {granularity:'word'});
const cjk = '[\\u3040-\\u30ff\\u3400-\\u9fff\\uac00-\\ud7af]';

export function quickControlCharacterDisplay(value) {
  return value.replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g,
    char => `[U+${char.charCodeAt(0).toString(16).toUpperCase().padStart(4,'0')}]`);
}

// All source offsets are UTF-16. Search normalization never replaces stored text.
function replaceMapped(value, pattern, replacement) {
  let text = '', starts = [], ends = [], cursor = 0;
  const copy = (first, last) => {
    text += value.text.slice(first, last);
    for (let i = first; i < last; i++) { starts.push(value.starts[i]); ends.push(value.ends[i]); }
  };
  for (const match of value.text.matchAll(pattern)) {
    const start = match.index, end = start + match[0].length;
    copy(cursor, start);
    text += replacement;
    for (let i = 0; i < replacement.length; i++) {
      starts.push(value.starts[start]); ends.push(value.ends[end - 1]);
    }
    cursor = end;
  }
  copy(cursor, value.text.length);
  return { text, starts, ends };
}

function quickFoldGrapheme(segment) {
  // Presentation ligatures/fullwidth ASCII are equivalent; exponents are not.
  return segment.normalize('NFC').replace(/[\uFB00-\uFB06\uFF01-\uFF5E]/gu,
    char => char.normalize('NFKC')).toLowerCase();
}

export function quickSearchMap(value) {
  const raw = String(value || '');
  let mapped = { text: '', starts: [], ends: [] };
  for (const {segment, index} of graphemes.segment(raw)) {
    const text = quickFoldGrapheme(segment);
    mapped.text += text;
    for (let i = 0; i < text.length; i++) {
      mapped.starts.push(index); mapped.ends.push(index + segment.length);
    }
  }
  mapped = replaceMapped(mapped, /(?<=\p{L})-\s*\n\s*(?=\p{L})/gu, '');
  mapped = replaceMapped(mapped, /\s+/gu, ' ');
  mapped = replaceMapped(mapped, new RegExp(`(?<=${cjk}) (?=${cjk}|[,;:!?])`, 'gu'), '');
  return replaceMapped(mapped, /^ +| +$/gu, '');
}

export function quickNormalizeText(value) {
  let text = '';
  for (const {segment} of graphemes.segment(String(value || ''))) text += quickFoldGrapheme(segment);
  return text.replace(/(?<=\p{L})-\s*\n\s*(?=\p{L})/gu, '').replace(/\s+/gu, ' ')
    .replace(new RegExp(`(?<=${cjk}) (?=${cjk}|[,;:!?])`, 'gu'), '').trim();
}

export function quickOriginalRange(index, start, end) {
  if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end <= start || end > index.text.length) {
    throw new Error('Invalid original text range.');
  }
  return { start: index.starts[start], end: index.ends[end - 1] };
}

export function quickPageTextIndex(items) {
  let raw = '';
  const spans = [];
  for (const item of items) {
    if (typeof item.str !== 'string' || !item.str) continue;
    spans.push({start: raw.length, end: raw.length + item.str.length, item});
    raw += item.str + (item.hasEOL ? '\n' : ' ');
  }
  // Preserve the existing cleanPageText cache contract; only add its source map.
  let mapped = {text:raw, starts:Array.from({length:raw.length}, (_,i)=>i), ends:Array.from({length:raw.length}, (_,i)=>i+1)};
  mapped = replaceMapped(mapped, /-\s*\n\s*/gu, '');
  mapped = replaceMapped(mapped, /[ \t]+\n/gu, '\n');
  mapped = replaceMapped(mapped, /\n[ \t]+/gu, '\n');
  mapped = replaceMapped(mapped, /[ \t]{2,}/gu, ' ');
  mapped = replaceMapped(mapped, /^\s+|\s+$/gu, '');
  return { ...mapped, spans };
}

export function quickPageRangeSegments(index, start, end) {
  const raw = quickOriginalRange(index, start, end);
  return index.spans.filter(span => span.end > raw.start && span.start < raw.end)
    .map(span => ({item:span.item, start:Math.max(span.start, raw.start)-span.start,
      end:Math.min(span.end, raw.end)-span.start}));
}

export function quickTextVersion(text) {
  let hash = 2166136261;
  for (let i = 0; i < text.length; i++) hash = Math.imul(hash ^ text.charCodeAt(i), 16777619);
  return (hash >>> 0).toString(16);
}

export function quickSourceAnchor(page, text, start, end, sourceVersion = quickTextVersion(text)) {
  if (!Number.isInteger(page) || page < 1 || page > 100000 || !Number.isInteger(start)
      || !Number.isInteger(end) || start < 0 || end <= start || end > text.length || end-start > 12000
      || !/^[0-9a-f]{1,8}$/.test(sourceVersion)
      || /[\uDC00-\uDFFF]/.test(text[start]) || /[\uDC00-\uDFFF]/.test(text[end] || '')) {
    throw new Error('Invalid source anchor.');
  }
  return {anchor:`p${page}-${sourceVersion}-a${start}-${end}`};
}

export function sliceUnicodeText(text, start = 0, end = text.length) {
  // Keep UTF-16 limits without sending half of a non-BMP character.
  return text.slice(start, end).replace(/^[\uDC00-\uDFFF]|[\uD800-\uDBFF]$/g, '');
}

export function quickTextUnits(page, value) {
  const text = String(value || '');
  let hash = 2166136261 ^ 2;
  for (let i = 0; i < text.length; i++) hash = Math.imul(hash ^ text.charCodeAt(i), 16777619);
  const units = [];
  for (const match of text.matchAll(/[^\n]+/gu)) {
    for (const sentence of sentences.segment(match[0])) {
      let start = match.index + sentence.index;
      const end = start + sentence.segment.trimEnd().length;
      while (start < end) {
        let stop = Math.min(end, start + 600);
        if (stop < end) {
          const space = text.lastIndexOf(' ', stop);
          if (space > start) stop = space;
        }
        if (stop < end && /[\uD800-\uDBFF]/.test(text[stop - 1])) stop--;
        const part = text.slice(start, stop);
        if (part.trim()) units.push({ page, text: part, start, end: stop });
        start = stop;
        while (text[start] === ' ' && start < end) start++;
      }
    }
  }
  for (const unit of units) {
    hash = Math.imul(hash ^ unit.start, 16777619);
    hash = Math.imul(hash ^ unit.end, 16777619);
  }
  const version = (hash >>> 0).toString(16);
  return units.map((unit, index) => ({id: `p${page}-${version}-u${index + 1}`, ...unit}));
}

export function quickRangeText(pages, range) {
  if (range && Object.keys(range).length === 1 && typeof range.anchor === 'string') {
    const parsed = /^p([1-9][0-9]{0,5})-([0-9a-f]{1,8})-a([0-9]{1,7})-([0-9]{1,7})$/.exec(range.anchor);
    if (!parsed) throw new Error('Invalid source anchor.');
    const page = Number(parsed[1]), start = Number(parsed[3]), end = Number(parsed[4]);
    const record = pages.find(item => item.page === page);
    if (!record || quickSourceAnchor(page, record.text, start, end).anchor !== range.anchor) {
      throw new Error('The requested text range is unavailable or changed.');
    }
    return {page, start, end, text:record.text.slice(start,end),
      prefix:sliceUnicodeText(record.text,Math.max(0,start-100),start), suffix:sliceUnicodeText(record.text,end,end+100)};
  }
  const page = Number(/^p(\d+)-[0-9a-f]+-u\d+$/.exec(range?.start)?.[1]);
  const record = pages.find(item => item.page === page);
  const units = record && quickTextUnits(page, record.text);
  const first = units?.find(item => item.id === range.start);
  const last = units?.find(item => item.id === range.end);
  if (!first || !last || last.start < first.start) throw new Error('The requested text range is unavailable or changed.');
  let start = first.start, end = last.end;
  for (const [key, unit] of [['start_text', first], ['end_text', last]]) {
    if (range[key] == null) continue;
    const quote = range[key];
    if (typeof quote !== 'string' || !quote) throw new Error('The requested range boundary is ambiguous.');
    // Exact quotes may narrow a model's unit envelope, but never search beyond it.
    const local = unit.text.includes(quote);
    const text = local ? unit.text : record.text.slice(first.start, last.end);
    const offset = text.indexOf(quote);
    if (offset < 0 || text.indexOf(quote, offset + 1) >= 0) throw new Error('The requested range boundary is ambiguous.');
    const boundary = (local ? unit.start : first.start) + offset;
    if (key === 'start_text') start = boundary;
    else end = boundary + quote.length;
  }
  if (end <= start || end - start > 12000) throw new Error('The requested text range is too large or reversed.');
  return { page, start, end, text: record.text.slice(start, end), prefix: sliceUnicodeText(record.text, Math.max(0, start - 100), start), suffix: sliceUnicodeText(record.text, end, end + 100) };
}

function paginationNumber(value) {
  const text = value.normalize('NFKC').trim();
  const arabic = /^(?:([Pp]age|[Pp]\.)\s*)?([1-9][0-9]{0,5})(?:\s*(of|\/)\s*([1-9][0-9]{0,5}))?$/.exec(text);
  if (arabic) {
    if (arabic[4] && Number(arabic[2]) > Number(arabic[4])) return null;
    return {value:Number(arabic[2]), style:`arabic:${arabic[1] || ''}:${arabic[3] || ''}:${arabic[4] || ''}`};
  }
  if (!/^(?:[ivxlcdm]+|[IVXLCDM]+)$/.test(text)) return null;
  const upper = text.toUpperCase();
  if (!/^(?=.)M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})$/.test(upper)) return null;
  const digits = {I:1,V:5,X:10,L:50,C:100,D:500,M:1000};
  const valueNumber = [...upper].reduce((sum, char, i) => sum + (digits[char] < (digits[upper[i+1]] || 0) ? -digits[char] : digits[char]), 0);
  return {value:valueNumber, style:text === upper ? 'roman-upper' : 'roman-lower'};
}

// Optional layout evidence only. Never change the cached source text or its offsets.
export function quickPaginationCandidates(page, view, items, rotation = 0) {
  const empty = {page, text:'', candidates:[]};
  if (rotation % 360 || !Array.isArray(view) || view.length !== 4 || !view.every(Number.isFinite)
      || !Array.isArray(items) || items.length > 20000) return empty;
  const width = view[2]-view[0], height = view[3]-view[1];
  if (width <= 0 || height <= 0) return empty;
  const stack = [], boxes = [];
  for (const item of items) {
    if (item.type === 'beginMarkedContent' || item.type === 'beginMarkedContentProps') stack.push(item.tag);
    else if (item.type === 'endMarkedContent') stack.pop();
    if (typeof item.str !== 'string' || !item.str.trim()) continue;
    const t = item.transform;
    if (!Array.isArray(t) || t.length !== 6 || !t.every(Number.isFinite)
        || !Number.isFinite(item.width) || item.width < 0 || !Number.isFinite(item.height) || item.height <= 0) return empty;
    const length = Math.hypot(t[0],t[1]);
    if (!length) return empty;
    const dy = t[1]/length*item.width, hy = t[0]/length*item.height;
    boxes.push({item, x:t[4]-view[0], y:view[3]-t[5], w:item.width, h:item.height,
      top:view[3]-Math.max(t[5],t[5]+dy,t[5]+hy,t[5]+dy+hy),
      bottom:view[3]-Math.min(t[5],t[5]+dy,t[5]+hy,t[5]+dy+hy),
      horizontal:Math.abs(t[1]) < 0.01 && Math.abs(t[2]) < 0.01 && t[0] > 0 && t[3] > 0,
      tagged:stack.includes('Artifact')});
  }
  const index = quickPageTextIndex(items);
  const result = {page, text:index.text, candidates:[]};
  if (boxes.length < 6 || index.text.length < 200) return result;
  const bodySizes = boxes.filter(box => box.horizontal && box.y > height*0.12 && box.y < height*0.88 && box.item.str.length > 20)
    .map(box => box.h).sort((a,b)=>a-b);
  if (bodySizes.length < 4) return result;
  const bodySize = bodySizes[Math.floor(bodySizes.length/2)];
  const rows = [];
  for (const box of boxes.filter(box=>box.horizontal).sort((a,b)=>a.y-b.y || a.x-b.x)) {
    const last = rows.at(-1);
    if (last && Math.abs(last[0].y-box.y) <= Math.min(last[0].h,box.h)*0.3) last.push(box);
    else rows.push([box]);
  }
  for (const row of rows) {
    row.sort((a,b)=>a.x-b.x);
    const first = row[0], side = first.y < height*0.09 ? 'header' : first.y-first.h > height*0.91 ? 'footer' : '';
    if (!side || row.some(box=>box.h > bodySize*1.15 || box.item.fontName !== first.item.fontName
        || box.x < 0 || box.x+box.w > width || box.y > height || box.y-box.h < 0)) continue;
    const text = row.map((box,i)=>(i && box.x-(row[i-1].x+row[i-1].w) > first.h*0.15 ? ' ' : '')+box.item.str).join('').trim();
    const number = paginationNumber(text);
    if (!number) continue;
    // Even a tagged number must be isolated from body, equations and footnotes.
    if (boxes.some(box=>!row.includes(box) && Math.max(box.top-first.bottom, first.top-box.bottom, 0) < first.h*1.8)) continue;
    const members = new Set(row.map(box=>box.item));
    const spans = index.spans.filter(span=>members.has(span.item));
    const rawStart = Math.min(...spans.map(span=>span.start)), rawEnd = Math.max(...spans.map(span=>span.end));
    const start = index.starts.findIndex(offset=>offset >= rawStart);
    let end = index.ends.findLastIndex(offset=>offset <= rawEnd)+1;
    if (start < 0 || end <= start || index.text.slice(start,end).replace(/\s+/g,' ').trim() !== text.replace(/\s+/g,' ')) continue;
    result.candidates.push({start,end,side,...number,font:first.item.fontName,size:first.h/bodySize,
      x:(first.x+row.at(-1).x+row.at(-1).w)/2/width, y:first.y/height,
      tagged:row.every(box=>box.tagged)});
  }
  return result;
}

export function quickConfirmedPagination(target, neighbors) {
  if (!target?.candidates?.length) return [];
  return target.candidates.filter(candidate => {
    if (target.candidates.filter(item=>item.side === candidate.side).length !== 1) return false;
    if (candidate.tagged) return true;
    // Three distinct consecutive pages, consistent layout AND numbering. No guessing from one page.
    const pages = [...new Map([target,...neighbors].filter(Boolean).map(item=>[item.page,item])).values()]
      .sort((a,b)=>a.page-b.page);
    if (pages.length !== 3 || pages[2].page-pages[0].page !== 2) return false;
    return pages.every(page => {
      const peers = page.candidates.filter(item=>item.side === candidate.side);
      if (peers.length !== 1) return false;
      const peer = peers[0];
      return peer.value-candidate.value === page.page-target.page && peer.style === candidate.style
        && peer.font === candidate.font && Math.abs(peer.size-candidate.size) < 0.1
        && Math.abs(peer.y-candidate.y) < 0.004
        && Math.min(Math.abs(peer.x-candidate.x), Math.abs(peer.x-(1-candidate.x))) < 0.012;
    });
  });
}

export function quickTrimPagination(target, range, layout, confirmed) {
  // Exact quotes and explicit boundary refinements are authoritative; only trim a broad envelope.
  if (!layout || layout.text.slice(target.start,target.end) !== target.text || range.start_text != null || range.end_text != null) return target;
  let start = target.start, end = target.end;
  for (const item of confirmed || []) {
    if (item.start < start || item.end > end) continue;
    if (item.side === 'header' && !layout.text.slice(start,item.start).trim()) start = item.end;
    else if (item.side === 'footer' && !layout.text.slice(item.end,end).trim()) end = item.start;
  }
  if (start === target.start && end === target.end) return target;
  while (start < end && /\s/.test(layout.text[start])) start++;
  while (end > start && /\s/.test(layout.text[end-1])) end--;
  const text = layout.text.slice(start,end);
  if (start === target.start && end === target.end || text.length < 80 || !text.includes('\n')) return target;
  return {...target,start,end,text,prefix:sliceUnicodeText(layout.text,Math.max(0,start-100),start),suffix:sliceUnicodeText(layout.text,end,end+100)};
}

function paragraphRanges(page, units) {
  if (!Array.isArray(page.paragraphs) || !page.paragraphs.length) return [];
  const fold = text => text.normalize('NFKC').replace(/\s/gu, '');
  let text = '';
  const starts = new Map(), ends = new Map();
  for (const {segment, index} of graphemes.segment(page.text)) {
    const part = fold(segment);
    if (!part) continue;
    starts.set(text.length, index);
    text += part;
    ends.set(text.length, index + segment.length);
  }
  const ranges = [];
  for (const paragraph of page.paragraphs.slice(0, 80)) {
    if (typeof paragraph !== 'string' || paragraph.length > 12000) continue;
    const quote = fold(paragraph);
    const cuts = [0];
    for (const {segment} of words.segment(paragraph)) cuts.push(cuts.at(-1) + fold(segment).length);
    const parts = [];
    let consumed = 0, cursor = 0, previousConsumed = 0;
    while (consumed < quote.length && parts.length < 16) {
      let lo = 0, hi = quote.length - consumed;
      while (lo < hi) {
        const mid = Math.ceil((lo + hi) / 2);
        if (text.indexOf(quote.slice(consumed, consumed + mid), cursor) < 0) hi = mid - 1;
        else lo = mid;
      }
      const stop = cuts.findLast(cut => cut <= consumed + lo);
      const part = quote.slice(consumed, stop);
      // Short fragments cannot reliably bridge inserted figures or captions.
      if (!part || (part.length < 16 && part !== quote)) break;
      const offset = text.indexOf(part, cursor);
      if (offset < 0 || text.indexOf(part) !== offset || text.indexOf(part, offset + 1) >= 0) break;
      if (parts.length && cuts.some(cut => cut >= previousConsumed + 16 && cut < consumed
          && text.slice(offset - (consumed - cut), offset) === quote.slice(cut, consumed))) break;
      const start = starts.get(offset), end = ends.get(offset + part.length);
      const first = units.find(unit => unit.start <= start && start < unit.end);
      const last = units.find(unit => unit.start < end && end <= unit.end);
      if (!first || !last || end - start > 12000) break;
      const range = {start: first.id, end: last.id};
      if (start !== first.start) range.start_text = page.text.slice(start, first.end);
      if (end !== last.end) range.end_text = page.text.slice(last.start, end);
      try {
        if (fold(quickRangeText([page], range).text) !== part) break;
      } catch { break; }
      parts.push(range);
      previousConsumed = consumed;
      consumed = stop;
      cursor = offset + part.length;
    }
    if (quote && consumed === quote.length) ranges.push(parts.length === 1 ? parts[0] : {ranges: parts});
  }
  return ranges;
}

export function quickViewerReadSnapshot(document, saved, pages) {
  const reading = quickReadSnapshot(document, {annotations: []}, {pages}, 5000);
  const catalog = quickReadSnapshot({pages: []}, saved, {annotations: true});
  for (const key of ['annotations', 'annotation_count', 'annotations_truncated']) reading[key] = catalog[key];
  return reading;
}

export function quickAnnotationConversion(saved, ids) {
  if (!Array.isArray(ids) || !ids.length || ids.length > 16 || new Set(ids).size !== ids.length) throw new Error('Invalid annotation targets.');
  return ids.map(id => {
    const item = saved.annotations.find(item => item.id === id);
    if (!item || !['highlight', 'underline'].includes(item.kind)) throw new Error('Only existing highlights and underlines can become temporary highlights. Notes were kept.');
    return structuredClone(item);
  });
}

export function quickSaveAuthorized(action, task) {
  if (action.type !== 'save_highlight') return true;
  const auth = action.authorization;
  return Boolean(auth && ['color', 'save'].includes(auth.kind) && typeof auth.quote === 'string'
    && auth.quote.trim() && auth.quote.length <= 300 && typeof task === 'string' && task.includes(auth.quote));
}

export function quickReadSnapshot(document, saved, params = {}, maxChars = 12000, sourceAnchors = false) {
  const {pages = [], query = '', annotations = false, color, kind} = params;
  if (!Array.isArray(pages) || pages.length > 4 || pages.some(p => !Number.isInteger(p) || p < 1 || p > 100000)
      || typeof query !== 'string' || query.length > 160 || typeof annotations !== 'boolean'
      || (color != null && !['yellow','green','pink','blue','orange'].includes(color))
      || (kind != null && !['note','highlight','underline'].includes(kind))) throw new Error('Invalid Quick read request.');
  const fold = value => String(value || '').normalize('NFKC').toLowerCase();
  const needle = fold(query).trim();
  const candidates = (document.pages || []).filter(p => (!pages.length || pages.includes(p.page)) && (pages.length || !needle || fold(p.text).includes(needle)));
  const units = [];
  const pageUnitsById = new Map();
  let remaining = maxChars, truncated = false;
  for (const page of candidates) {
    const all = quickTextUnits(page.page, page.text);
    pageUnitsById.set(page.page, all);
    const center = needle ? Math.max(0, all.findIndex(unit => fold(unit.text).includes(needle)) - 12) : 0;
    let pageBudget = Math.floor(maxChars / Math.max(1, candidates.length));
    let pageUnits = Math.floor(180 / Math.max(1, candidates.length));
    for (const unit of all.slice(center)) {
      if (unit.text.length > Math.min(remaining, pageBudget) || !pageUnits) { truncated = true; break; }
      units.push({id:unit.id, page:unit.page, text:unit.text,
        ...(sourceAnchors && page.text_truncated ? {range:quickSourceAnchor(page.page,page.text,unit.start,unit.end,page.source_text_version)} : {})});
      remaining -= unit.text.length;
      pageBudget -= unit.text.length;
      pageUnits -= 1;
    }
    truncated ||= Boolean(page.text_truncated) || center > 0;
  }
  const notes = annotations ? (saved.annotations || []).filter(item => (!pages.length || item.rects.some(r => pages.includes(r.page)))
    && (!color || item.color === color) && (!kind || item.kind === kind)
    && (!needle || fold(`${item.text} ${item.quote}`).includes(needle))) : [];
  const catalog = [];
  let noteBudget = 6000;
  for (const item of notes) {
    if (catalog.length >= 16 || noteBudget <= 0 || item.text.length > noteBudget) break;
    const quote = sliceUnicodeText(item.quote, 0, Math.min(4000, noteBudget - item.text.length));
    catalog.push({id:item.id, kind:item.kind, color:item.color, opacity:item.opacity ?? (item.kind === 'highlight' ? 45 : 100), page:item.rects[0].page,
      pages:[...new Set(item.rects.map(r=>r.page))].sort((a,b)=>a-b), quote, text:item.text,
      quote_truncated:quote.length < item.quote.length || item.quote.length >= 4000});
    noteBudget -= quote.length + item.text.length;
  }
  const result = {
    units, paragraph_ranges: [], matched_pages: document.search?.page_counts?.map(p => p.page) || candidates.map(p => p.page).slice(0, 100), truncated,
    annotations: catalog,
    annotation_count: notes.length, annotations_truncated: notes.length > catalog.length || catalog.some(item=>item.quote_truncated),
  };
  if (document.search) result.search = structuredClone(document.search);
  if (Array.isArray(document.section_index) && document.section_index.length) {
    result.section_index = structuredClone(document.section_index);
    if (JSON.stringify(result).length > 23000) delete result.section_index;
  }
  while (JSON.stringify(result).length > 23000 && units.length) {
    const counts = new Map();
    for (const unit of units) counts.set(unit.page, (counts.get(unit.page) || 0) + 1);
    const page = [...counts].sort((a,b) => b[1] - a[1])[0][0];
    units.splice(units.findLastIndex(unit => unit.page === page), 1);
    result.truncated = true;
  }
  while (JSON.stringify(result).length > 23000 && result.search?.snippets?.length) {
    result.search.snippets.pop();
    result.search.snippets_truncated = true;
  }
  while (JSON.stringify(result).length > 23000 && catalog.length) {
    catalog.pop();
    result.annotations_truncated = true;
  }
  const visible = new Set(units.map(unit => unit.id));
  result.paragraph_ranges = candidates.flatMap(page => paragraphRanges(page,
    pageUnitsById.get(page.page).filter(unit => visible.has(unit.id))));
  while (JSON.stringify(result).length > 23000 && result.paragraph_ranges.length) result.paragraph_ranges.pop();
  if (!result.paragraph_ranges.length) delete result.paragraph_ranges;
  if (sourceAnchors) {
    result.sentence_ranges = [];
    for (const page of candidates) {
      const visibleUnits = pageUnitsById.get(page.page).filter(unit => visible.has(unit.id));
      // Line wrapping is layout, not a sentence boundary. Keep original offsets.
      const layout = page.text.replace(/[\r\n]/g, ' ');
      for (const sentence of sentences.segment(layout)) {
        const start = sentence.index + sentence.segment.length - sentence.segment.trimStart().length;
        const end = sentence.index + sentence.segment.trimEnd().length;
        if (end <= start || end-start > 12000 || !/[.!?。！？]["'\u2019\u201d)]*$/.test(layout.slice(start,end))) continue;
        if (!visibleUnits.some(unit => unit.start <= start && unit.end > start)
            || !visibleUnits.some(unit => unit.start < end && unit.end >= end)) continue;
        result.sentence_ranges.push({page:page.page, range:quickSourceAnchor(page.page,page.text,start,end,page.source_text_version),
          start_unit:visibleUnits.find(unit => unit.start <= start && unit.end > start).id,
          end_unit:visibleUnits.find(unit => unit.start < end && unit.end >= end).id});
      }
    }
    while (JSON.stringify(result).length > 23000 && result.sentence_ranges.length) result.sentence_ranges.pop();
    if (!result.sentence_ranges.length) delete result.sentence_ranges;
  }
  return result;
}
