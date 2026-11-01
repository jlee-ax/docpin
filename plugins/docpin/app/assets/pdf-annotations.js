import { createDocpinGlyph } from "./chat-math.js";
import { quickAnnotationConversion, quickSaveAuthorized, sliceUnicodeText } from "./quick-targets.js";

const COLORS = { yellow: "#ffe94a", green: "#87eb88", pink: "#ff9fcb", blue: "#8cddff", orange: "#ffc16d" };
const opacityOf = item => item?.opacity ?? (item?.kind === "highlight" ? 45 : 100);
const pagesOf = item => [...new Set(item.rects.map(rect => rect.page))].sort((a, b) => a - b).join(", ");

export function pdfAnnotationGlass(width, height, radius = 8) {
  // Thin-glass approximation: rounded-rectangle normals, Snell refraction, and Fresnel reflectance.
  if (![width, height].every((n) => Number.isInteger(n) && n > 0 && n <= 512) || !Number.isFinite(radius) || radius <= 0) throw new RangeError("Invalid glass dimensions.");
  radius = Math.min(radius, width / 2, height / 2);
  const displacement = new Uint8ClampedArray(width * height * 4);
  const reflection = new Uint8ClampedArray(displacement.length);
  const ior = 1.5, thickness = 10, bevel = Math.min(8, radius), scale = 24;
  for (let y = 0; y < height; y += 1) for (let x = 0; x < width; x += 1) {
    const i = (y * width + x) * 4;
    displacement.set([128, 128, 0, 255], i);
    const px = x + .5 - width / 2, py = y + .5 - height / 2;
    const qx = Math.abs(px) - width / 2 + radius, qy = Math.abs(py) - height / 2 + radius;
    const ox = Math.max(qx, 0), oy = Math.max(qy, 0), outside = Math.hypot(ox, oy);
    const depth = radius - outside - Math.min(Math.max(qx, qy), 0);
    if (depth <= 0) continue;
    const gx = Math.sign(px) * (outside ? ox / outside : Number(qx > qy));
    const gy = Math.sign(py) * (outside ? oy / outside : Number(qx <= qy));
    const t = 1 - Math.min(1, depth / bevel), arc = Math.sqrt(1 - t * t);
    const slope = thickness * t / (bevel * arc), normalLength = Math.hypot(slope, 1);
    const nx = slope * gx / normalLength, ny = slope * gy / normalLength, nz = 1 / normalLength;
    const cosT = Math.sqrt(1 - (1 - nz * nz) / (ior * ior));
    const bend = nz / ior - cosT, rayZ = -1 / ior + bend * nz;
    const travel = thickness * arc / -rayZ;
    displacement[i] = 255 * (.5 + bend * nx * travel / scale);
    displacement[i + 1] = 255 * (.5 + bend * ny * travel / scale);
    const rs = (nz - ior * cosT) / (nz + ior * cosT);
    const rp = (ior * nz - cosT) / (ior * nz + cosT);
    const fresnel = (rs * rs + rp * rp) / 2;
    const light = Math.max(0, -.45 * 2 * nz * nx - .55 * 2 * nz * ny + .7 * (2 * nz * nz - 1));
    const luminance = 90 + 165 * light;
    reflection.set([luminance, luminance, luminance, 255 * fresnel * Math.min(1, depth)], i);
  }
  return { displacement, reflection, scale };
}

export function pdfAnnotationRects(rects, pages) {
  if (!rects?.length || rects.length > 128) throw new Error("Select a smaller region (up to 128 text fragments).");
  return rects.map((rect) => {
    const page = pages.get(rect.page);
    if (!page) throw new Error("The selected page is no longer available.");
    const outer = page.pageElement.getBoundingClientRect();
    const canvas = page.canvas.getBoundingClientRect();
    const sx = page.viewport.width / canvas.width, sy = page.viewport.height / canvas.height;
    const x = (rect.x + outer.left - canvas.left) * sx;
    const y = (rect.y + outer.top - canvas.top) * sy;
    const a = page.viewport.convertToPdfPoint(x, y);
    const b = page.viewport.convertToPdfPoint(x + rect.width * sx, y + rect.height * sy);
    return { page: rect.page, box: [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])] };
  });
}

export function mountPdfAnnotations(host) {
  const button = document.querySelector("#pdf-annotate");
  const panel = document.querySelector("#pdf-annotation-tools");
  const editor = document.querySelector("#pdf-note-editor");
  const text = document.querySelector("#pdf-note-text");
  const content = document.querySelector("#pdf-note-content");
  const saveButton = editor.querySelector('[data-action="save"]');
  const status = document.querySelector("#pdf-annotation-status");
  const noteStatus = document.querySelector("#pdf-note-status");
  const clearDialog = document.querySelector("#pdf-annotation-clear-dialog");
  const undoButton = panel.querySelector('[data-action="undo"]');
  const opacitySlider = panel.querySelector('#pdf-annotation-opacity');
  const opacityValue = panel.querySelector('#pdf-annotation-opacity-value');
  const selectionLabel = panel.querySelector('#pdf-annotation-selection');
  const candidates = panel.querySelector('#pdf-annotation-candidates');
  let data = null;
  let tool = "";
  let regionEditing = false;
  let color = "yellow";
  let opacity = 100;
  let opacityGesture = null;
  let opacityKey = false;
  let selectedId = "";
  let choiceVersion = 0;
  let draft = null;
  let noteVersion = 0;
  let dirty = false;
  let timer = 0;
  let epoch = 0;
  let loading = null;
  let closing = null;
  let queue = Promise.resolve();
  let pending = 0;
  let selectionBusy = false;
  let requestFrame = 0;
  let visiblePages = new Set();
  let glassSize = "";
  let filmTarget = "";
  let noteMoved = false;
  let notePointer = null;
  const observer = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      const page = Number(entry.target.dataset.page);
      if (entry.isIntersecting) visiblePages.add(page);
      else visiblePages.delete(page);
    }
    scheduleRender();
  }, { root: host.surface, rootMargin: "240px" });

  const available = () => Boolean(data && data.source_id === host.sourceId() && host.enabled() && host.ready());
  const identity = () => data && ({ source_id: data.source_id, research_scope_id: data.research_scope_id, fingerprint: data.fingerprint });
  const sameIdentity = (a, b) => a && b && ["source_id", "research_scope_id", "fingerprint"].every((key) => a[key] === b[key]);
  const snapshot = () => {
    if (!available()) return null;
    let selection = null;
    try { selection = selectionAnchor(); } catch { /* Oversized selections remain valid for ordinary chat. */ }
    const note = draft && { ...draft, text: text.value };
    if (!selection && note) selection = { rects: note.rects, quote: note.quote };
    return { ...identity(), revision: data.revision, selected_id: selectedId, selection, note, noteVersion };
  };
  const selectedItem = () => data?.annotations.find((item) => item.id === selectedId) || null;
  const message = (value, error = false) => {
    status.textContent = error ? value : "";
    status.dataset.error = String(error);
    if (!editor.hidden) noteStatus.textContent = error ? value : "";
    if (error) host.status(value, "error");
  };

  function sync() {
    // Relayout suspends actions, not intent; changing reader context clears intent.
    if (!host.enabled() || (data && data.source_id !== host.sourceId())) {
      panel.hidden = true;
      if (!draft) editor.hidden = true;
      tool = "";
    }
    if (editor.hidden) endNotePointer();
    if (panel.hidden) regionEditing = false;
    const current = draft || selectedItem();
    panel.style.setProperty("--annotation-tool-color", COLORS[current?.color || color]);
    panel.style.setProperty('--annotation-swatch-opacity', (opacityGesture?.value ?? (current ? opacityOf(current) : opacity)) / 100);
    button.disabled = !available();
    button.setAttribute("aria-pressed", String(Boolean(tool)));
    button.setAttribute("aria-expanded", String(!panel.hidden));
    host.document.dataset.annotating = String(!panel.hidden && available());
    undoButton.disabled = !available() || !data.can_undo || pending > 0;
    panel.querySelector('[data-action="clear"]').disabled = !available() || !data.annotations.length || pending > 0;
    panel.querySelector('[data-action="delete"]').disabled = !available() || !current || pending > 0;
    editor.setAttribute("aria-busy", String(pending > 0));
    saveButton.disabled = pending > 0;
    editor.querySelector('[data-action="delete"]').disabled = pending > 0;
    for (const control of panel.querySelectorAll('[data-tool], [data-color]')) control.disabled = !available() || pending > 0 || (!current && candidates.childElementCount > 0 && Boolean(control.dataset.color));
    for (const control of [opacitySlider, opacityValue]) {
      control.disabled = !available() || pending > 0 || candidates.childElementCount > 0;
      if (!opacityGesture) control.value = current ? opacityOf(current) : opacity;
    }
    selectionLabel.textContent = current ? `${current.kind[0].toUpperCase() + current.kind.slice(1)} · Page ${pagesOf(current)}` : candidates.childElementCount ? 'Choose an annotation' : '';
    for (const swatch of panel.querySelectorAll("[data-color]")) {
      swatch.setAttribute("aria-pressed", String(swatch.dataset.color === (current?.color || color)));
    }
    for (const control of panel.querySelectorAll("[data-tool]")) {
      control.setAttribute("aria-pressed", String(control.dataset.tool === tool));
    }
    for (const mark of host.document.querySelectorAll(".pdf-annotation-mark")) {
      mark.dataset.selected = String(mark.dataset.annotationId === selectedId);
      if (mark.tagName === 'BUTTON') {
        mark.tabIndex = !available() || tool || mark.dataset.primary !== 'true' ? -1 : 0;
        mark.setAttribute('aria-pressed', mark.dataset.selected);
      }
    }
    syncFilm();
    if (!panel.hidden) position(panel, button.getBoundingClientRect());
  }

  function syncFilm(id = draft?.id || selectedId, animate = true) {
    if (!available() || (panel.hidden && editor.hidden)) id = '';
    const target = `${id}:${id === (draft?.id || selectedId) ? 'edit' : 'preview'}`;
    const entering = animate && Boolean(id) && filmTarget !== target;
    filmTarget = target;
    for (const page of host.pages().values()) {
      let film = page.pageElement.querySelector('.pdf-annotation-film');
      const marks = id ? [...page.pageElement.querySelectorAll('.pdf-annotation-mark')].filter(mark => mark.dataset.annotationId === id) : [];
      if (!marks.length) { film?.remove(); continue; }
      const rects = marks.map(mark => ['left', 'top', 'width', 'height'].map(key => parseFloat(mark.style[key])));
      const key = `${id}:${JSON.stringify(rects)}`;
      const tint = marks[0].style.getPropertyValue('--annotation-color');
      if (film?.dataset.geometry === key && !entering) { film.style.setProperty('--annotation-color', tint); continue; }
      film?.remove();
      const left = Math.min(...rects.map(r => r[0])) - 5, top = Math.min(...rects.map(r => r[1])) - 5;
      const width = Math.max(...rects.map(r => r[0] + r[2])) - left + 5;
      const height = Math.max(...rects.map(r => r[1] + r[3])) - top + 5;
      const shape = [...new Set(rects.map(([x,y,w,h]) => `M${x-left} ${y-top}h${w}v${h}h${-w}Z`))].join('');
      const svg = (parent, name, attrs = {}) => {
        const el = document.createElementNS('http://www.w3.org/2000/svg', name);
        for (const [name, value] of Object.entries(attrs)) el.setAttribute(name, value);
        parent?.append(el); return el;
      };
      const uid = `annotation-film-${crypto.randomUUID()}`;
      film = document.createElement('div');
      film.className = 'pdf-annotation-film'; film.setAttribute('aria-hidden', 'true');
      film.dataset.annotationId = id; film.dataset.geometry = key;
      Object.assign(film.style, { left: `${left}px`, top: `${top}px`, width: `${width}px`, height: `${height}px` });
      film.style.setProperty('--annotation-color', tint);
      const shadowSurface = svg(film, 'svg', { viewBox: `0 0 ${width} ${height}`, focusable: 'false' });
      const defs = svg(shadowSurface, 'defs');
      const clip = svg(defs, 'clipPath', { id: `${uid}-clip` });
      svg(clip, 'path', { d: shape });
      // Filter the union's alpha once, then subtract the ink area: no inner seams or darkened text.
      const shadow = svg(defs, 'filter', { id: `${uid}-shadow`, filterUnits: 'userSpaceOnUse', x: 0, y: 0, width, height, 'color-interpolation-filters': 'sRGB' });
      svg(shadow, 'feGaussianBlur', { in: 'SourceAlpha', stdDeviation: 1.1 });
      svg(shadow, 'feOffset', { dy: 1.4 });
      svg(shadow, 'feComposite', { in2: 'SourceAlpha', operator: 'out', result: 'edge' });
      svg(shadow, 'feFlood', { 'flood-color': 'var(--ink)', 'flood-opacity': .22 });
      svg(shadow, 'feComposite', { in2: 'edge', operator: 'in' });
      svg(shadowSurface, 'path', { d: shape, fill: 'var(--surface)', filter: `url(#${uid}-shadow)` });
      const reflection = svg(film, 'svg', { viewBox: `0 0 ${width} ${height}`, class: 'pdf-annotation-film-surface', focusable: 'false' });
      const surface = svg(reflection, 'g', { 'clip-path': `url(#${uid}-clip)` });
      svg(surface, 'path', { d: shape, fill: 'var(--surface)', opacity: .12 });
      if (entering) {
        const gradient = svg(defs, 'linearGradient', { id: `${uid}-light` });
        for (const [offset, color, alpha] of [[0,'var(--annotation-color)',0],[.36,'var(--annotation-color)',.32],[.48,'var(--surface)',.8],[.64,'var(--surface)',.14],[1,'var(--surface)',0]]) {
          svg(gradient, 'stop', { offset, 'stop-color': color, 'stop-opacity': alpha });
        }
        const lightWidth = Math.min(110, Math.max(28, width * .3));
        const light = svg(surface, 'rect', { x: -lightWidth, y: 0, width: lightWidth, height, fill: `url(#${uid}-light)`, class: 'pdf-annotation-film-sheen' });
        light.style.setProperty('--film-travel', `${width + lightWidth}px`);
        light.addEventListener('animationend', () => light.remove(), { once: true });
      }
      page.pageElement.append(film);
    }
  }

  function position(element, anchor) {
    const surface = host.surface.getBoundingClientRect();
    element.style.maxWidth = `${Math.max(180, Math.min(340, surface.width - 24))}px`;
    const box = element.getBoundingClientRect();
    const anchorLeft = element === panel ? anchor.left + (anchor.width - box.width) / 2 : anchor.left;
    const left = Math.max(surface.left + 12, Math.min(anchorLeft, surface.right - box.width - 12));
    const top = Math.max(surface.top + 8, Math.min(anchor.bottom + 8, surface.bottom - box.height - 12));
    element.style.left = `${Math.max(8, left)}px`;
    element.style.top = `${Math.max(8, top)}px`;
    if (element === panel) paintGlass(box);
  }

  function paintGlass(box) {
    const width = Math.ceil(box.width), height = Math.ceil(box.height);
    const radius = parseFloat(getComputedStyle(panel).borderTopLeftRadius);
    const key = `${width}:${height}:${radius}`;
    if (key === glassSize || width < 1 || height < 1 || width > 512 || height > 512 || !CSS.supports("backdrop-filter", 'url("#pdf-annotation-optics")')) return;
    const canvas = document.createElement("canvas");
    canvas.width = width; canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const maps = pdfAnnotationGlass(width, height, radius);
    ctx.putImageData(new ImageData(maps.displacement, width, height), 0, 0);
    document.querySelector("#pdf-annotation-optics-map").setAttribute("href", canvas.toDataURL());
    document.querySelector("#pdf-annotation-optics-displacement").setAttribute("scale", maps.scale);
    ctx.putImageData(new ImageData(maps.reflection, width, height), 0, 0);
    panel.style.setProperty("--glass-reflection", `url("${canvas.toDataURL()}")`);
    panel.dataset.glass = "ready";
    glassSize = key;
  }

  function openTools() {
    if (!available()) return;
    panel.hidden = false;
    sync();
  }

  async function clearEditing(preserveSelection = false) {
    cancelOpacity();
    const token = epoch, choice = ++choiceVersion;
    if (!await closeNote() || token !== epoch || choice !== choiceVersion) return;
    selectedId = ''; candidates.replaceChildren();
    if (preserveSelection) panel.hidden = true;
    else host.resetSelection();
    sync();
  }

  async function chooseItem(id, toggle = true) {
    if (toggle && id === selectedId && !candidates.childElementCount) { await clearEditing(); return; }
    cancelOpacity();
    const token = epoch, choice = ++choiceVersion;
    if (!await closeNote() || token !== epoch || choice !== choiceVersion || !available()) return;
    const item = data.annotations.find(item => item.id === id);
    if (!item) return;
    tool = '';
    selectedId = id;
    candidates.replaceChildren();
    host.resetSelection();
    if (item.kind === 'note' && !await openNote(item, () => choice === choiceVersion)) return;
    if (choice !== choiceVersion) return;
    openTools();
  }

  function chooseCandidates(items, toggle = false) {
    if (!items.length) return false;
    const candidateIds = new Set([...candidates.children].map(row => row.dataset.candidateId));
    if (toggle && (items.some(item => item.id === selectedId)
        || (items.length === candidateIds.size && items.every(item => candidateIds.has(item.id))))) {
      void clearEditing(); return true;
    }
    if (pending) return true;
    if (items.length === 1) { void chooseItem(items[0].id, toggle); return true; }
    cancelOpacity();
    const token = epoch, choice = ++choiceVersion;
    void closeNote().then(closed => {
      if (!closed || token !== epoch || choice !== choiceVersion || !available()) return;
      tool = ''; selectedId = ''; candidates.replaceChildren();
      for (const item of items) {
        const row = document.createElement('button');
        row.type = 'button'; row.dataset.candidateId = item.id;
        const swatch = document.createElement('i');
        swatch.className = 'annotation-candidate-color';
        swatch.style.setProperty('--swatch', COLORS[item.color]); swatch.setAttribute('aria-hidden', 'true');
        const label = document.createElement('span');
        label.className = 'annotation-candidate-copy';
        label.textContent = `${item.kind} · ${item.color} · p. ${pagesOf(item)}`;
        const excerpt = document.createElement('small');
        excerpt.textContent = (item.text || item.quote || 'Selected region').slice(0, 120);
        label.append(excerpt);
        row.append(swatch, label);
        row.addEventListener('click', () => void chooseItem(item.id));
        const preview = on => {
          for (const mark of host.document.querySelectorAll('.pdf-annotation-mark')) mark.dataset.selected = String(on && mark.dataset.annotationId === item.id);
          syncFilm(on ? item.id : '', false);
        };
        row.addEventListener('pointerenter', () => preview(true));
        row.addEventListener('pointerleave', () => preview(false));
        row.addEventListener('focus', () => preview(true));
        row.addEventListener('blur', () => preview(false));
        candidates.append(row);
      }
      host.resetSelection(); openTools();
    });
    return true;
  }

  function selectExisting() {
    if (panel.hidden || !regionEditing || tool || !available() || pending) return false;
    let selection;
    try { selection = selectionAnchor(); } catch { return false; }
    if (!selection) return false;
    return chooseCandidates(data.annotations.filter(item => item.rects.some(a => selection.rects.some(b => a.page === b.page
      && Math.min(a.box[2], b.box[2]) > Math.max(a.box[0], b.box[0])
      && Math.min(a.box[3], b.box[3]) > Math.max(a.box[1], b.box[1])))));
  }

  function previewOpacity(id, value) {
    panel.style.setProperty('--annotation-swatch-opacity', value / 100);
    for (const ink of host.document.querySelectorAll('.pdf-annotation-ink')) {
      if (ink.dataset.annotationId === id) ink.style.opacity = value / 100;
    }
  }

  function cancelOpacity() {
    if (!opacityGesture) return;
    const { id, original } = opacityGesture;
    opacityGesture = null; opacityKey = false;
    previewOpacity(id, original); sync();
  }

  async function changeAppearance(patch, expected = snapshot(), id = selectedId) {
    if (!expected || !sameIdentity(expected, identity()) || expected.revision !== data.revision) throw new Error('Annotations changed. Select the annotation again.');
    const version = noteVersion;
    if (!await flushNote() || version !== noteVersion || !sameIdentity(expected, identity()) || id !== selectedId) throw new Error('The note changed. Your edits were kept.');
    const item = draft?.id === id ? { ...draft, text: text.value } : selectedItem();
    if (!item) return;
    const updated = { ...item, ...patch };
    if (draft?.id === id && !data.annotations.some(item => item.id === id)) {
      draft = updated; noteVersion += 1; render(); sync(); return;
    }
    if (await mutate({ type: 'put', annotation: updated }, crypto.randomUUID(), { ...expected, revision: data.revision }, () => version === noteVersion && id === selectedId)) {
      if (draft?.id === id) { draft = updated; noteVersion += 1; }
    }
    sync();
  }

  async function commitOpacity() {
    const gesture = opacityGesture;
    if (!gesture) return;
    opacityGesture = null; opacityKey = false;
    if (!gesture.id) { opacity = gesture.value; sync(); return; }
    try {
      if (gesture.value !== gesture.original) await changeAppearance({ opacity: gesture.value }, gesture.expected, gesture.id);
    } finally { previewOpacity(gesture.id, opacityOf(draft?.id === gesture.id ? draft : data?.annotations.find(item => item.id === gesture.id))); sync(); }
  }

  for (const control of [opacitySlider, opacityValue]) {
    control.addEventListener('input', () => {
      const value = Number(control.value);
      if (!Number.isInteger(value) || value < 10 || value > 100) { control.setAttribute('aria-invalid', 'true'); return; }
      control.removeAttribute('aria-invalid');
      const current = draft || selectedItem();
      opacityGesture ||= { id: current?.id || '', original: current ? opacityOf(current) : opacity, expected: snapshot() };
      opacityGesture.value = value;
      opacitySlider.value = opacityValue.value = value;
      previewOpacity(opacityGesture.id, value);
    });
    control.addEventListener('change', () => {
      if (control.getAttribute('aria-invalid') === 'true') { control.removeAttribute('aria-invalid'); cancelOpacity(); sync(); return; }
      if (!opacityKey) void commitOpacity().catch(error => message(error.message, true));
    });
    control.addEventListener('keydown', event => { if (control === opacitySlider && ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End', 'PageUp', 'PageDown'].includes(event.key)) opacityKey = true; });
    control.addEventListener('keyup', () => { if (opacityKey) void commitOpacity().catch(error => message(error.message, true)); });
    control.addEventListener('pointercancel', cancelOpacity);
    control.addEventListener('blur', () => { if (!control.matches(':invalid')) void commitOpacity().catch(error => message(error.message, true)); else { cancelOpacity(); sync(); } });
  }

  function selectionAnchor() {
    const selection = host.selection();
    if (!selection?.rects?.length) return null;
    return { rects: pdfAnnotationRects(selection.rects, host.pages()), quote: sliceUnicodeText(String(selection.text || ""), 0, 4000) };
  }

  async function load() {
    const sourceId = host.sourceId();
    if (data && data.source_id !== sourceId) reset();
    if (!sourceId || !host.enabled()) { sync(); return; }
    if (loading) return loading;
    const token = epoch;
    loading = (async () => {
      const result = await host.api(`/api/annotations?source_id=${encodeURIComponent(sourceId)}`);
      if (token !== epoch || sourceId !== host.sourceId()) return;
      if (sameIdentity(result, data) && result.revision < data.revision) return;
      data = result;
      host.annotationsChanged?.(data);
      observePages();
      message("");
      sync();
      scheduleRender();
    })().catch((error) => {
      if (token === epoch) message(error.message, true);
    }).finally(() => { if (token === epoch) loading = null; });
    return loading;
  }

  function mutate(change, operationId = crypto.randomUUID(), expected = identity(), isCurrent = () => true) {
    const token = epoch;
    pending += 1;
    sync();
    const run = queue.then(async () => {
      if (!isCurrent() || token !== epoch || data?.source_id !== host.sourceId() || !sameIdentity(expected, identity())
          || (expected.revision != null && expected.revision !== data.revision)) throw new Error("The document or annotations changed. No annotation was saved.");
      message("");
      const result = await host.api("/api/annotations", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ source_id: expected.source_id, research_scope_id: expected.research_scope_id, fingerprint: expected.fingerprint, revision: data.revision, operation_id: operationId, change }),
      });
      if (token !== epoch || !sameIdentity(expected, identity())) return false;
      data = result;
      host.annotationsChanged?.(data);
      message("");
      scheduleRender();
      return true;
    });
    queue = run.catch(() => {});
    return run.catch(async (error) => {
      if (token === epoch) {
        message(error.message, true);
        await load();
        message(error.message, true);
      }
      throw error;
    }).finally(() => { pending -= 1; sync(); });
  }

  function itemBox(item) {
    const visible = host.surface.getBoundingClientRect();
    const boxes = [];
    for (const rect of item.rects) {
      const page = host.pages().get(rect.page);
      if (!page) continue;
      const [x1, y1, x2, y2] = page.viewport.convertToViewportRectangle(rect.box);
      const box = page.canvas.getBoundingClientRect();
      const sx = box.width / page.viewport.width, sy = box.height / page.viewport.height;
      const left = Math.max(visible.left, box.left + Math.min(x1, x2) * sx);
      const right = Math.min(visible.right, box.left + Math.max(x1, x2) * sx);
      const top = Math.max(visible.top, box.top + Math.min(y1, y2) * sy);
      const bottom = Math.min(visible.bottom, box.top + Math.max(y1, y2) * sy);
      if (right > left && bottom > top) boxes.push({ left, right, top, bottom });
    }
    return boxes.length ? { left: Math.min(...boxes.map(b => b.left)), right: Math.max(...boxes.map(b => b.right)), top: Math.min(...boxes.map(b => b.top)), bottom: Math.max(...boxes.map(b => b.bottom)) } : button.getBoundingClientRect();
  }

  function noteBounds() {
    const view = window.visualViewport;
    return { left: (view?.offsetLeft || 0) + 8, top: (view?.offsetTop || 0) + 8,
      right: (view?.offsetLeft || 0) + (view?.width || innerWidth) - 8,
      bottom: (view?.offsetTop || 0) + (view?.height || innerHeight) - 8 };
  }

  function positionNote() {
    if (editor.hidden || !draft || notePointer) return;
    const bounds = noteBounds();
    editor.style.maxWidth = `${bounds.right - bounds.left}px`;
    editor.style.maxHeight = `${bounds.bottom - bounds.top}px`;
    const box = editor.getBoundingClientRect();
    const clamp = (x, y, b = bounds) => ({ left: Math.max(b.left, Math.min(x, b.right - box.width)), top: Math.max(b.top, Math.min(y, b.bottom - box.height)) });
    let point = clamp(box.left, box.top);
    if (!noteMoved) {
      const anchor = itemBox(draft), surface = host.surface.getBoundingClientRect();
      const reader = { left: Math.max(bounds.left, surface.left + 12), right: Math.min(bounds.right, surface.right - 12), top: Math.max(bounds.top, surface.top + 8), bottom: Math.min(bounds.bottom, surface.bottom - 12) };
      const candidates = [];
      for (const b of [reader, bounds]) {
        if (b.right - b.left < box.width || b.bottom - b.top < box.height) continue;
        for (const [x, y] of [[anchor.left, anchor.bottom + 12], [anchor.right + 12, anchor.top], [anchor.left - box.width - 12, anchor.top], [anchor.left, anchor.top - box.height - 12]]) {
          const p = clamp(x, y, b);
          const overlap = Math.max(0, Math.min(p.left + box.width, anchor.right + 6) - Math.max(p.left, anchor.left - 6)) * Math.max(0, Math.min(p.top + box.height, anchor.bottom + 6) - Math.max(p.top, anchor.top - 6));
          candidates.push({ ...p, overlap });
        }
      }
      // Reader-first on ties; a viewport-sized target may leave no nonoverlapping space.
      candidates.sort((a, b) => a.overlap - b.overlap);
      point = candidates[0] || point;
    }
    editor.style.left = `${point.left}px`;
    editor.style.top = `${point.top}px`;
  }

  async function flushNote() {
    clearTimeout(timer);
    if (!dirty || !draft) return true;
    const item = { ...draft, text: text.value };
    if (!item.text.trim() && !selectedItem()) { dirty = false; return true; }
    const token = epoch;
    const saved = await mutate({ type: "put", annotation: item });
    if (saved && token === epoch && draft?.id === item.id && text.value === item.text) {
      draft = item;
      dirty = false;
      sync();
    }
    return saved;
  }

  function closeNote() {
    if (closing) return closing;
    closing = (async () => {
      const token = epoch;
      const noteId = draft?.id;
      const value = text.value;
      try {
        if (!await flushNote() || token !== epoch || draft?.id !== noteId || text.value !== value) return false;
        editor.hidden = true;
        draft = null;
        noteVersion += 1;
        dirty = false;
        scheduleRender();
        return true;
      } catch { return false; }
    })().finally(() => { closing = null; });
    return closing;
  }

  async function openNote(item, isCurrent = () => true) {
    const token = epoch;
    if (!await closeNote() || token !== epoch || !available() || !isCurrent()) return false;
    await host.ensurePage?.(item.rects[0]?.page);
    if (token !== epoch || !available() || !isCurrent()) return false;
    const anchor = item.rects[0], page = host.pages().get(anchor?.page);
    if (page) {
      const canvas = page.canvas.getBoundingClientRect(), surface = host.surface.getBoundingClientRect();
      const edges = item.rects.filter(rect => rect.page === anchor.page).flatMap(rect => {
        const viewport = page.viewport.convertToViewportRectangle(rect.box);
        return [viewport[1], viewport[3]].map(y => canvas.top + y * canvas.height / page.viewport.height);
      });
      const top = Math.min(...edges), bottom = Math.max(...edges);
      if (top < surface.top + 12 || bottom > surface.bottom - 16) host.surface.scrollTo({top: Math.max(0, host.surface.scrollTop + top - surface.top - surface.height / 4), behavior:"auto"});
    }
    selectedId = item.id;
    draft = { ...item };
    noteVersion += 1;
    text.value = item.text;
    dirty = false;
    noteStatus.textContent = "";
    noteMoved = false;
    editor.hidden = false;
    positionNote();
    scheduleRender();
    setNoteEditing(!item.text.trim());
    sync();
    return true;
  }

  function setNoteEditing(editing, focus = true) {
    text.hidden = !editing;
    content.hidden = editing;
    saveButton.setAttribute("aria-label", editing ? "Save note" : "Edit note");
    saveButton.dataset.tooltip = editing ? "Save note" : "Edit note";
    saveButton.querySelector("path").setAttribute("d", editing ? "m5 12 4 4L19 6" : "m16 3 5 5M4 20l4-1L20 7a2.1 2.1 0 0 0-3-3L5 16l-1 4Z");
    if (editing) { if (focus) text.focus({ preventScroll: true }); }
    else {
      content.replaceChildren();
      host.renderText(content, text.value);
      if (focus) content.focus({ preventScroll: true });
    }
  }

  function scheduleRender() {
    if (requestFrame) return;
    requestFrame = requestAnimationFrame(() => { requestFrame = 0; render(); });
  }

  function render() {
    for (const [number, page] of host.pages()) {
      let layer = page.pageElement.querySelector(".pdf-annotation-layer");
      if (!available() || !visiblePages.has(number)) { layer?.remove(); continue; }
      const version = `${data.research_scope_id}:${data.fingerprint}:${data.revision}:${draft?.id || ""}:${draft?.color || ""}:${draft?.opacity ?? ''}`;
      if (layer?.dataset.version === version) continue;
      if (!layer) {
        layer = document.createElement("div");
        layer.className = "pdf-annotation-layer";
        page.pageElement.append(layer);
      }
      layer.dataset.version = version;
      layer.replaceChildren();
      const items = draft && !data.annotations.some(item => item.id === draft.id) ? [...data.annotations, draft] : data.annotations;
      for (const item of items) {
        let marked = false;
        let primary = true;
        const ink = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        ink.classList.add('pdf-annotation-ink'); ink.dataset.annotationId = item.id;
        ink.setAttribute('viewBox', `0 0 ${page.viewport.width} ${page.viewport.height}`);
        ink.setAttribute('aria-hidden', 'true');
        ink.style.opacity = (opacityGesture?.id === item.id ? opacityGesture.value : opacityOf(item)) / 100;
        const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
        path.setAttribute('fill', COLORS[item.color]);
        const shapes = [];
        for (const rect of item.rects.filter((rect) => rect.page === number)) {
          const [a, b, c, d] = page.viewport.convertToViewportRectangle(rect.box);
          const left = Math.min(a, c), top = Math.min(b, d), width = Math.abs(c - a), height = Math.abs(d - b);
          if (left < -1 || top < -1 || left + width > page.viewport.width + 1 || top + height > page.viewport.height + 1) continue;
          const inkTop = item.kind === 'highlight' ? top : top + height - 2;
          const inkHeight = item.kind === 'highlight' ? height : 2;
          shapes.push(`M${left} ${inkTop}h${width}v${inkHeight}h${-width}Z`);
          const mark = document.createElement(item.kind === "note" ? "span" : "button");
          mark.className = `pdf-annotation-mark ${item.kind}`;
          mark.dataset.annotationId = item.id;
          mark.dataset.editing = String(item.id === draft?.id);
          mark.dataset.selected = String(item.id === selectedId);
          mark.dataset.primary = String(primary);
          Object.assign(mark.style, { left: `${left}px`, top: `${top}px`, width: `${width}px`, height: `${height}px` });
          mark.style.setProperty("--annotation-color", COLORS[item.color]);
          if (item.kind !== "note") {
            mark.type = "button";
            mark.setAttribute("aria-label", `${item.color} ${item.kind}: ${item.quote.slice(0, 100) || "Selected region"}`);
            mark.setAttribute('aria-pressed', String(item.id === selectedId));
            mark.tabIndex = tool || !primary ? -1 : 0;
            mark.addEventListener("click", event => { if (event.detail === 0 && !tool) void chooseItem(item.id); });
          }
          primary = false;
          layer.append(mark);
          if (item.kind === "note" && !marked && item !== draft) {
            const pin = document.createElement("button");
            pin.type = "button";
            pin.className = "pdf-note-pin";
            pin.dataset.annotationId = item.id;
            pin.setAttribute("aria-label", `Open note: ${item.text.slice(0, 100)}`);
            pin.setAttribute("data-tooltip", "Open note");
            pin.append(createDocpinGlyph(document));
            Object.assign(pin.style, { left: `${Math.min(page.viewport.width - 26, Math.max(0, left + width - 12))}px`, top: `${Math.max(0, top - 12)}px` });
            pin.style.setProperty("--annotation-color", COLORS[item.color]);
            pin.addEventListener("click", () => {
              if (draft?.id === item.id) { void clearEditing(); return; }
              const choice = ++choiceVersion; tool = ''; cancelOpacity(); candidates.replaceChildren();
              void openNote(item, () => choice === choiceVersion);
            });
            layer.append(pin);
            marked = true;
          }
        }
        if (shapes.length) { path.setAttribute('d', shapes.join('')); ink.append(path); layer.prepend(ink); }
      }
    }
    syncFilm(undefined, false);
  }

  function observePages() {
    observer.disconnect();
    visiblePages = new Set();
    for (const page of host.pages().values()) observer.observe(page.pageElement);
    positionNote();
  }

  async function selectionCompleted() {
    if (!tool || !available()) return false;
    if (selectionBusy) return true;
    const selection = host.selection();
    const token = epoch;
    selectionBusy = true;
    try {
      const anchor = selectionAnchor();
      if (!anchor) return false;
      const item = { id: crypto.randomUUID(), kind: tool, color, opacity, text: "", ...anchor };
      if (tool === "note") { if (!await openNote(item, () => tool === 'note')) return true; }
      else await mutate({ type: "put", annotation: item });
      if (token === epoch && host.selection() === selection) host.resetSelection();
    } catch (error) { message(error.message, true); }
    finally { selectionBusy = false; }
    return true;
  }

  function reset() {
    choiceVersion += 1;
    cancelOpacity(); candidates.replaceChildren();
    epoch += 1;
    noteVersion += 1;
    loading = null;
    data = null;
    selectedId = "";
    tool = "";
    clearTimeout(timer);
    draft = null;
    dirty = false;
    editor.hidden = true;
    endNotePointer();
    panel.hidden = true;
    if (clearDialog.open) clearDialog.close();
    observer.disconnect();
    visiblePages.clear();
    sync();
    scheduleRender();
  }

  function confirmRemoval(items, expected, isCurrent, all = false) {
    if (clearDialog.open) throw new Error('Finish the open confirmation first.');
    const label = all ? 'Clear PDF annotations' : 'Delete selected annotations';
    clearDialog.setAttribute('aria-label', label);
    clearDialog.querySelector('p').textContent = all ? 'Clear all saved highlights, underlines, and notes in this PDF? You can undo this change.'
      : `Delete ${items.length === 1 ? 'this entire ' + items[0].kind : 'these ' + items.length + ' annotations'}, including parts outside the current view? Page ${[...new Set(items.flatMap(item => item.rects.map(rect => rect.page)))].sort((a,b) => a-b).join(', ')}. You can undo this change.`;
    clearDialog.querySelector('[data-result="clear"]').textContent = all ? 'Clear all' : 'Delete';
    clearDialog.returnValue = "";
    clearDialog.showModal();
    return new Promise((resolve, reject) => {
      clearDialog.addEventListener("close", () => {
        if (clearDialog.returnValue !== "clear") { resolve(false); return; }
        try {
          if (!isCurrent() || !sameIdentity(expected, identity()) || expected.revision !== data.revision) throw new Error("Annotations changed. Review them before deleting.");
          resolve(true);
        } catch (error) { message(error.message, true); reject(error); }
      }, { once: true });
    });
  }

  function outsideView(item) {
    const view = host.surface.getBoundingClientRect();
    return item.rects.some(rect => {
      const page = host.pages().get(rect.page);
      if (!page) return true;
      const [x1, y1, x2, y2] = page.viewport.convertToViewportRectangle(rect.box), canvas = page.canvas.getBoundingClientRect();
      const sx = canvas.width / page.viewport.width, sy = canvas.height / page.viewport.height;
      return canvas.left + Math.min(x1,x2)*sx < view.left || canvas.left + Math.max(x1,x2)*sx > view.right
        || canvas.top + Math.min(y1,y2)*sy < view.top || canvas.top + Math.max(y1,y2)*sy > view.bottom;
    });
  }

  async function clearAll(expected = snapshot(), isCurrent = () => true) {
    if (!expected || !available()) return false;
    if (!await closeNote()) throw new Error("Save the note before clearing annotations.");
    expected = { ...expected, revision: data.revision };
    if (!await confirmRemoval(data.annotations, expected, isCurrent, true)) return false;
    const saved = await mutate({ type: 'clear' }, crypto.randomUUID(), expected, isCurrent);
    if (saved) { selectedId = ''; candidates.replaceChildren(); sync(); }
    return saved;
  }

  async function deleteSelected() {
    cancelOpacity();
    const id = selectedId, token = epoch;
    await queue;
    if (!await flushNote() || token !== epoch || id !== selectedId) return;
    const item = selectedItem(), expected = snapshot();
    if (item && outsideView(item) && !await confirmRemoval([item], expected, () => token === epoch && id === selectedId)) return;
    const version = noteVersion;
    if (item && !await mutate({ type: 'delete', id }, crypto.randomUUID(), expected, () => token === epoch && id === selectedId && version === noteVersion)) return;
    if (token !== epoch || id !== selectedId || version !== noteVersion) return;
    clearTimeout(timer);
    draft = null; dirty = false; selectedId = ''; editor.hidden = true; candidates.replaceChildren();
    noteVersion += 1; sync(); scheduleRender();
  }

  async function execute(actions, requestSnapshot, operationId, isCurrent = () => true) {
    if (!isCurrent() || !available() || !sameIdentity(requestSnapshot, identity()) || requestSnapshot.revision !== data.revision) {
      throw new Error("Annotations changed while answering. Review the current document before trying again.");
    }
    if (!Array.isArray(actions) || !actions.length || actions.length > 4) throw new Error("Invalid annotation actions.");
    const noteCurrent = () => !requestSnapshot.note || (requestSnapshot.noteVersion === noteVersion
      && draft?.id === requestSnapshot.note.id && text.value === requestSnapshot.note.text);
    if (!noteCurrent()) throw new Error("The open note changed while answering. Your changes were kept.");
    if (actions.some(action => action.type === "clear_annotations")) {
      if (actions.length !== 1) throw new Error("Clear saved annotations separately from other changes.");
      if (await clearAll(requestSnapshot, isCurrent)) return true;
      throw new Error("Annotation reset was canceled. Saved highlights and notes were not cleared.");
    }
    if (dirty) throw new Error("Finish editing this note before applying a chat change.");
    if (actions.some(action => !quickSaveAuthorized(action, requestSnapshot.task))) throw new Error('Saving a highlight requires an explicit color or save request. No annotations were changed.');
    if (actions.some(action => action.type === 'convert_annotations')) {
      if (actions.length !== 1) throw new Error('Convert existing marks separately from other annotation changes.');
      const items = quickAnnotationConversion(data, actions[0].ids);
      const display = await host.prepareTemporaryHighlights(items, isCurrent);
      if (!isCurrent() || !noteCurrent()) throw new Error('The document changed. No annotations were changed.');
      const saved = await mutate({type: 'batch', changes: items.map(item => ({type: 'delete', id: item.id}))}, operationId, requestSnapshot, () => isCurrent() && noteCurrent());
      if (!saved || !isCurrent()) return false;
      requestSnapshot.revision = data.revision;
      if (items.some(item => item.id === selectedId)) selectedId = '';
      candidates.replaceChildren(); sync();
      display();
      return true;
    }
    const working = new Map(data.annotations.map(item => [item.id, item]));
    if (requestSnapshot.note && !working.has(requestSnapshot.note.id)) working.set(requestSnapshot.note.id, requestSnapshot.note);
    const changes = new Map();
    let showNote = null;
    for (const [index, action] of actions.entries()) {
      const actionType = action.type;
      if (action.color != null && !Object.hasOwn(COLORS, action.color)) throw new Error("Invalid annotation color.");
      if (action.opacity != null && (!Number.isInteger(action.opacity) || action.opacity < 10 || action.opacity > 100)) throw new Error('Invalid annotation opacity.');
      if (["save_highlight", "save_underline", "add_note"].includes(actionType)) {
        let anchor = action.target === "selection" ? requestSnapshot.selection : null;
        if (action.target !== "selection") {
          const matches = action.target === "ranges" ? host.rangeMatches(action.ranges) : host.matches(action.query, action.page);
          if (!matches.length || (action.target !== "ranges" && matches.length !== 1)) throw new Error(matches.length ? "More than one location matches. Specify the region more precisely." : "The exact text could not be located. No annotation was saved.");
          anchor = { quote: sliceUnicodeText(action.target === "ranges" ? matches.map(match => match.text).join("\n") : action.query, 0, 4000),
            rects: pdfAnnotationRects(matches.flatMap(match => match.rects.map(rect => ({ page: match.page, x: rect.left, y: rect.top, width: rect.width, height: rect.height }))), host.pages()) };
        }
        if (!anchor) throw new Error("Select a text or area target first. No annotation was saved.");
        const draftTarget = actionType === "add_note" && requestSnapshot.note
          && !data.annotations.some(item => item.id === requestSnapshot.note.id) && anchor.rects === requestSnapshot.note.rects;
        const item = { id: draftTarget ? requestSnapshot.note.id : `${operationId}-${index}`, kind: actionType === "add_note" ? "note" : actionType === "save_underline" ? "underline" : "highlight", color: action.color, opacity: action.opacity ?? 100, text: action.text || "", ...anchor };
        working.set(item.id, item);
        changes.set(item.id, { type: "put", annotation: item });
        if (item.kind === "note") showNote = item.id;
        continue;
      }
      const id = action.id === "selected" ? requestSnapshot.selected_id : action.id;
      const item = working.get(id);
      if (!item) throw new Error("The requested annotation is no longer available.");
      if (actionType === "open_note") { if (item.kind !== "note") throw new Error("This annotation is not a note."); showNote = id; continue; }
      if (actionType === "close_note") { if (draft?.id === id || showNote === id) showNote = ""; continue; }
      let change;
      if (actionType === "remove_annotation") change = { type: "delete", id };
      else if (actionType === "edit_note" && item.kind === "note") {
        if ((id !== requestSnapshot.selected_id || action.before_text != null) && action.before_text !== item.text) throw new Error("The complete original note was not verified. No annotations were changed.");
        change = { type: "put", annotation: { ...item, text: action.text } };
      }
      else if (actionType === "color_annotation") change = { type: "put", annotation: { ...item, color: action.color } };
      else if (actionType === "opacity_annotation" && Number.isInteger(action.opacity)) change = { type: "put", annotation: { ...item, opacity: action.opacity } };
      else throw new Error("This annotation action is not applicable.");
      if (change.type === "delete") working.delete(id);
      else working.set(id, change.annotation);
      changes.set(id, change);
    }
    const removed = data.annotations.filter(item => changes.get(item.id)?.type === 'delete');
    if (removed.some(outsideView) && !await confirmRemoval(removed, requestSnapshot, () => isCurrent() && noteCurrent())) throw new Error('Deletion was canceled. Annotations were not changed.');
    const saved = !changes.size || await mutate({ type: "batch", changes: [...changes.values()] }, operationId, requestSnapshot, () => isCurrent() && noteCurrent());
    requestSnapshot.revision = data.revision;
    if (saved && isCurrent() && noteCurrent()) {
      if (draft && changes.has(draft.id)) {
        const updated = working.get(draft.id);
        draft = updated ? { ...updated } : null;
        dirty = false;
        noteVersion += 1;
        if (draft) { text.value = draft.text; setNoteEditing(false, false); }
        else editor.hidden = true;
        scheduleRender();
      }
      if (showNote && working.has(showNote) && draft?.id !== showNote) await openNote(working.get(showNote), isCurrent);
      else if (showNote === "") await closeNote();
      if (selectedId && !working.has(selectedId)) selectedId = '';
      candidates.replaceChildren(); sync();
    }
    return saved;
  }

  // Highlights stay below native hit testing; only an unmoved click edits a mark.
  let markPointer = null;
  host.surface.addEventListener("pointerdown", (event) => {
    markPointer = event.button === 0 && event.isPrimary && !event.shiftKey && !event.ctrlKey && !event.metaKey && !event.altKey
      ? { x: event.clientX, y: event.clientY, onPage: Boolean(event.target.closest('.page')) } : null;
    if (markPointer?.onPage && !regionEditing && !tool) choiceVersion += 1;
    if (markPointer && host.document.contains(event.target) && !event.target.closest("button") && host.document.dataset.selectionMode !== "area") {
      host.document.dataset.annotationTextDrag = "true";
    }
  });
  document.addEventListener("pointerup", () => { delete host.document.dataset.annotationTextDrag; });
  document.addEventListener("pointercancel", () => { markPointer = null; delete host.document.dataset.annotationTextDrag; });
  document.addEventListener('pointermove', event => {
    if (markPointer && Math.hypot(event.clientX - markPointer.x, event.clientY - markPointer.y) > 4) {
      if (markPointer.onPage && !regionEditing && !tool && !panel.hidden) void clearEditing(true);
      markPointer = null;
    }
  });
  host.surface.addEventListener("click", (event) => {
    const start = markPointer;
    markPointer = null;
    if (!start || event.detail === 0 || tool || !available()) return;
    if (event.detail > 1) { if (!regionEditing && !panel.hidden) void clearEditing(true); return; }
    if (Math.hypot(event.clientX - start.x, event.clientY - start.y) > 4
        || !window.getSelection()?.isCollapsed || event.target.closest('button, a, input, textarea')) return;
    const surface = host.surface.getBoundingClientRect();
    if (event.clientX >= surface.left + host.surface.clientWidth || event.clientY >= surface.top + host.surface.clientHeight) return;
    const page = event.target.closest(".page");
    const ids = new Set();
    for (const mark of page?.querySelectorAll(".pdf-annotation-mark") || []) {
      const box = mark.getBoundingClientRect();
      if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) continue;
      ids.add(mark.dataset.annotationId);
    }
    if (ids.size) chooseCandidates(data.annotations.filter(item => ids.has(item.id)), true);
    else if (selectedId || draft || candidates.childElementCount) void clearEditing();
  });

  button.addEventListener("click", async () => {
    const token = epoch, choice = ++choiceVersion;
    cancelOpacity(); candidates.replaceChildren();
    if (!panel.hidden) { if (!await closeNote() || token !== epoch || choice !== choiceVersion) return; tool = ""; selectedId = ''; panel.hidden = true; host.resetSelection(); sync(); return; }
    tool = "";
    selectedId = "";
    regionEditing = true;
    openTools();
  });
  panel.addEventListener("click", async (event) => {
    const control = event.target.closest("button");
    if (!control) return;
    try {
      if (control.dataset.tool) {
        const choice = ++choiceVersion;
        cancelOpacity(); candidates.replaceChildren();
        const token = epoch;
        if (!await closeNote() || token !== epoch || choice !== choiceVersion || !available()) return;
        tool = tool === control.dataset.tool ? "" : control.dataset.tool;
        selectedId = "";
        if (tool) host.ensureSelectionMode();
        sync();
        if (tool && host.selection()?.rects?.length) await selectionCompleted();
      } else if (control.dataset.color) {
        cancelOpacity();
        if (draft || selectedItem()) await changeAppearance({ color: control.dataset.color });
        else color = control.dataset.color;
      } else if (control.dataset.action === "undo") { cancelOpacity(); if (await closeNote()) { await mutate({ type: "undo" }); selectedId = ''; candidates.replaceChildren(); } }
      else if (control.dataset.action === "clear") await clearAll();
      else if (control.dataset.action === "delete" && (draft || selectedItem())) await deleteSelected();
      else if (control.dataset.action === "close") { const token = epoch, choice = ++choiceVersion; cancelOpacity(); if (await closeNote() && token === epoch && choice === choiceVersion) { tool = ""; selectedId = ''; candidates.replaceChildren(); panel.hidden = true; host.resetSelection(); } }
      sync();
    } catch (error) { message(error.message, true); }
  });
  text.addEventListener("input", () => {
    noteVersion += 1;
    dirty = true;
    sync();
    clearTimeout(timer);
    timer = setTimeout(() => void flushNote().catch(() => {}), 600);
  });
  saveButton.addEventListener("click", async () => {
    if (text.hidden) { setNoteEditing(true); return; }
    const token = epoch, noteId = draft?.id;
    try {
      if (await flushNote() && !dirty && token === epoch && draft?.id === noteId && !editor.hidden) setNoteEditing(false);
    } catch { /* A failed save retains the editable draft and existing error. */ }
  });
  content.addEventListener("dblclick", () => setNoteEditing(true));
  content.addEventListener("keydown", event => {
    if (event.key === "Enter" || event.key === "F2") { event.preventDefault(); setNoteEditing(true); }
  });
  editor.querySelector('[data-action="close"]').addEventListener("click", () => void closeNote());
  editor.querySelector('[data-action="delete"]').addEventListener("click", async () => {
    if (!draft) return;
    try { await deleteSelected(); } catch (error) { message(error.message, true); }
  });
  clearDialog.querySelectorAll("[data-result]").forEach((control) => control.addEventListener("click", () => clearDialog.close(control.dataset.result)));
  window.addEventListener("beforeunload", (event) => {
    if (dirty || pending) { event.preventDefault(); event.returnValue = ""; }
  });
  document.addEventListener("pointerdown", (event) => {
    if (!editor.hidden && event.target.closest("#chat-rail")) return;
    if (event.target.closest("#pdf-annotation-tools, #pdf-note-editor, .modebar, #chat-resize-handle, .pdf-annotation-layer, #pdf-annotation-clear-dialog") || host.surface.contains(event.target)) return;
    if (!panel.hidden || !editor.hidden) { const token = epoch, choice = ++choiceVersion; void closeNote().then((closed) => {
      if (closed && token === epoch && choice === choiceVersion) { cancelOpacity(); tool = ""; selectedId = ''; candidates.replaceChildren(); panel.hidden = true; sync(); }
    }); }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || clearDialog.open || (panel.hidden && editor.hidden && !tool)) return;
    event.preventDefault(); event.stopImmediatePropagation();
    if (opacityGesture) { cancelOpacity(); return; }
    const token = epoch, choice = ++choiceVersion;
    void closeNote().then((closed) => { if (closed && token === epoch && choice === choiceVersion) { tool = ""; selectedId = ''; candidates.replaceChildren(); panel.hidden = true; host.resetSelection(); sync(); button.focus({ preventScroll: true }); } });
  }, true);
  window.addEventListener("resize", () => {
    if (!panel.hidden) position(panel, button.getBoundingClientRect());
    positionNote();
  });
  const noteObserver = new ResizeObserver(positionNote);
  noteObserver.observe(editor);
  noteObserver.observe(host.surface);
  window.visualViewport?.addEventListener("resize", positionNote);
  window.visualViewport?.addEventListener("scroll", positionNote);

  function adjustNote(box, edge, dx, dy) {
    const b = noteBounds();
    let { left, top, right, bottom } = box;
    if (!edge) {
      left = Math.max(b.left, Math.min(left + dx, b.right - box.width));
      top = Math.max(b.top, Math.min(top + dy, b.bottom - box.height));
      right = left + box.width; bottom = top + box.height;
    } else {
      const minWidth = Math.min(240, b.right - b.left), minHeight = Math.min(144, b.bottom - b.top);
      if (edge.includes("e")) right = Math.max(left + minWidth, Math.min(b.right, right + dx));
      if (edge.includes("s")) bottom = Math.max(top + minHeight, Math.min(b.bottom, bottom + dy));
      if (edge.includes("w")) left = Math.min(right - minWidth, Math.max(b.left, left + dx));
      if (edge.includes("n")) top = Math.min(bottom - minHeight, Math.max(b.top, top + dy));
    }
    Object.assign(editor.style, { left: `${left}px`, top: `${top}px`, width: `${right - left}px`, height: `${bottom - top}px` });
    noteMoved = true;
  }
  function endNotePointer() {
    if (!notePointer) return;
    const { id } = notePointer;
    notePointer = null;
    if (editor.hasPointerCapture(id)) editor.releasePointerCapture(id);
    delete editor.dataset.moving;
    positionNote();
  }
  for (const edge of ["n", "e", "s", "w", "ne", "se", "sw", "nw"]) {
    const handle = document.createElement("div");
    handle.className = "pdf-note-edge";
    handle.dataset.edge = edge;
    if (edge === "se") {
      handle.tabIndex = 0;
      handle.setAttribute("role", "button");
      handle.setAttribute("aria-label", "Resize note");
    }
    editor.append(handle);
  }
  editor.addEventListener("pointerdown", event => {
    const edge = event.target.closest(".pdf-note-edge")?.dataset.edge;
    if (event.button !== 0 || !event.isPrimary || (edge == null && (!event.target.closest("header") || event.target.closest("button")))) return;
    event.preventDefault();
    notePointer = { id: event.pointerId, edge, x: event.clientX, y: event.clientY, box: editor.getBoundingClientRect() };
    editor.setPointerCapture(event.pointerId);
    editor.dataset.moving = "true";
  });
  editor.addEventListener("pointermove", event => {
    if (event.pointerId !== notePointer?.id) return;
    adjustNote(notePointer.box, notePointer.edge, event.clientX - notePointer.x, event.clientY - notePointer.y);
  });
  for (const name of ["pointerup", "pointercancel", "lostpointercapture"]) editor.addEventListener(name, endNotePointer);
  window.addEventListener("blur", endNotePointer);
  editor.addEventListener("keydown", event => {
    if (!event.target.matches("header strong, .pdf-note-edge") || !["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) return;
    event.preventDefault();
    const step = event.shiftKey ? 1 : 10;
    adjustNote(editor.getBoundingClientRect(), event.target.dataset.edge, event.key === "ArrowLeft" ? -step : event.key === "ArrowRight" ? step : 0, event.key === "ArrowUp" ? -step : event.key === "ArrowDown" ? step : 0);
  });
  sync();
  return {
    load, reset, sync, observePages, snapshot, execute, selectionCompleted, selectExisting,
    readingData: () => available() ? { ...data, annotations: draft
      ? [{ ...draft, text: text.value }, ...data.annotations.filter(item => item.id !== draft.id)] : data.annotations } : { annotations: [] },
    deactivate() { choiceVersion += 1; cancelOpacity(); candidates.replaceChildren(); tool = ""; selectedId = ''; panel.hidden = true; sync(); void closeNote(); },
    get active() { return Boolean(tool) && available(); },
    contains: (node) => Boolean(node?.closest?.("#pdf-annotation-tools, #pdf-note-editor, #pdf-annotate, .pdf-annotation-layer, #pdf-annotation-clear-dialog")),
    async beforeTransition() { await commitOpacity(); if (!await closeNote()) throw new Error("Save or discard the note before changing documents."); await queue; },
    async beforeQuickRequest() {
      // The composer may become ready before the first annotation identity read.
      // Read-only Quick tools need the same source identity even with no saved marks.
      if (!data || data.source_id !== host.sourceId()) await load();
      await commitOpacity();
      const token = epoch, version = noteVersion;
      await queue;
      if (token !== epoch || version !== noteVersion || !await flushNote() || token !== epoch || version !== noteVersion || dirty) {
        throw new Error("The note changed while preparing your question. Review it and send again.");
      }
    },
    context() {
      if (!available()) return null;
      const item = draft ? { ...draft, text: text.value } : selectedItem();
      return { selected_id: item?.id || "", kind: item?.kind || "", color: item?.color || "", opacity: item ? opacityOf(item) : opacity, text: item?.text || "", has_selection: Boolean(draft || host.selection()?.rects?.length) };
    },
  };
}
