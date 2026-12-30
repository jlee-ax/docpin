// These fixtures exercise the production boundary without a model, Pi install or PDF.
import assert from "node:assert/strict";
import test from "node:test";
import {createAgentOrchestrator} from "../plugins/docpin/app/extensions/pi-agent-orchestrator.js";
import {initialFigureReader} from "../plugins/docpin/app/extensions/source-anchored/initial-figure.js";
import {createRuntimeVisualEvidence} from "../plugins/docpin/app/extensions/source-anchored/runtime-visual-evidence.js";
import {originalRegions, planFigure} from "../plugins/docpin/app/extensions/source-anchored/figure-reading.js";
import {marginPlan, placeInMargin} from "../plugins/docpin/app/extensions/source-anchored/figure-margins.js";
import {colorPattern, filledPatch, hasGridCell, hasRepeatedBands} from "../plugins/docpin/app/extensions/source-anchored/figure-colors.js";

const id = "fig-0001-aa761f99";
const other = "fig-0002-b214b229";
const page = Object.freeze({type: "image", mimeType: "image/png", data: "AAAA"});
const bbox = {l: 100, r: 600, t: 200, b: 400};
const figure = (key = id, kind = "figure") => ({
  image: page, evidence_id: key, context: {kind, page: 1, evidence_id: key, pixel_scale: 1, bbox},
});
function spec(item, ids = [item.evidence_id]) {
  return {role: "visual_scout", submitName: "docpin_submit_visual_scout", prompt: "original",
    images: [item.image, {detail: true}], parameters: {properties: {items: {items: {
      properties: {evidence_id: {enum: ids}},
    }}}}};
}
function scout(reader, items, inspect) {
  return reader.inspect({visualScout: (_, signal, request) => inspect(request.items)}, {}, undefined, {items});
}

test("the real orchestrator applies the guide only to the authorized first child and still validates its answer", async () => {
  const ctx = {model: {input: ["image"]}};
  const signal = new AbortController().signal;
  const obligation = "unit-0-obligation-0";
  const item = figure();
  item.context.obligation_ids = [obligation];
  // Small valid page. No SDK, crop generation, model or source server is required.
  item.image = {...page, data: "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="};
  delete item.context.pixel_scale;
  const input = {items: [item], obligations: [{id: obligation, description: "Compare the panels."}]};
  const answer = {evidence_id: id, supported_obligation_ids: [obligation], unresolved_obligation_ids: [],
    observations: [{text: "Two panels", obligation_ids: [obligation]}], missing_evidence: []};
  const calls = [];
  const reader = initialFigureReader(request => {
    calls.push(request);
    const evidence_id = calls.length === 3 ? other : id;
    return {submission: {items: [{...answer, evidence_id}]}};
  }, (anchor, images) => ({guide: "Fixture guide", images}));
  const core = createAgentOrchestrator({structuredChildRunner: reader.run});
  const first = await reader.inspect(core, ctx, signal, input);
  const second = await core.visualScout(ctx, signal, input);
  assert.deepEqual(first.result, second.result);
  assert.equal(first.result.items[0].evidence_id, id);
  assert.equal(calls[0].prompt, calls[1].prompt + "\n\nFixture guide");
  assert.deepEqual(calls[0].images, calls[1].images);
  assert.deepEqual(calls[0].parameters, calls[1].parameters);
  await assert.rejects(reader.inspect(core, ctx, signal, input), /visual_scout_result_invalid/);
  assert.equal(calls.length, 3);
});

test("overlapping inspections of the same source use only their own one-shot figure context", async () => {
  const reader = initialFigureReader((request, token) => ({request, token}),
    async (context, [image]) => ({guide: context.evidence_id, images: [image, {detail: "adjusted"}]}));
  const token = {};
  await Promise.all([id, other].map(key => scout(reader, [figure(key)], async ([item]) => {
    const request = spec(item);
    await Promise.resolve();
    assert.deepEqual(item.image, page);
    assert.notEqual(item.image, page);
    const unrelated = {...request, role: "visual_source_reviewer"};
    assert.equal((await reader.run(unrelated)).request, unrelated);
    const result = await reader.run(request, token);
    assert.equal(result.token, token);
    assert.equal(result.request.images[0], item.image);
    assert.deepEqual(result.request.images[1], {detail: "adjusted"});
    assert.equal(result.request.prompt, "original\n\n" + key);
    assert.equal(result.request.parameters, request.parameters);
    assert.deepEqual(request, spec(figure(key)));
    assert.equal((await reader.run(request)).request, request);
  })));
});

test("no scope survives failure or applies to another anchor, a batch, prose, tables or a recheck", async () => {
  let calls = 0;
  const reader = initialFigureReader(s => s, () => { calls++; });
  for (const items of [[figure(), figure(other)], ...["text", "table", "equation", "caption", "page"].map(kind => [figure(id, kind)])]) {
    await scout(reader, items, async ([item]) => {
      const s = spec(item);
      assert.equal(await reader.run(s), s);
    });
  }
  for (const ids of [[other], [id, other], []]) {
    await scout(reader, [figure()], async ([item]) => {
      const s = spec(item, ids);
      assert.equal(await reader.run(s), s);
    });
  }
  let abandoned;
  await assert.rejects(scout(reader, [figure()], ([item]) => {
    abandoned = spec(item);
    throw new Error("before dispatch");
  }), /before dispatch/);
  assert.equal(await reader.run(abandoned), abandoned);
  assert.equal(calls, 0);
});

test("auxiliary failures fall back without swallowing or retrying the original child failure", async () => {
  for (const details of [
    () => { throw new Error("decoder unavailable"); },
    () => undefined,
    (_, [source]) => ({images: [source], guide: "dropped a view"}),
    (_, images) => ({images: [...images, page], guide: "extra view"}),
    () => ({images: [page, page], guide: "substituted a page"}),
  ]) {
    let sent;
    let count = 0;
    const reader = initialFigureReader(request => {
      sent = request;
      count++;
      throw new Error("dispatch failed");
    }, details);
    let original;
    await assert.rejects(scout(reader, [figure()], ([item]) => reader.run(original = spec(item))), /dispatch failed/);
    assert.equal(sent, original);
    assert.equal(count, 1);
  }
});

test("a different tool or copied image cannot claim the pending figure", async () => {
  let prepared = 0;
  const reader = initialFigureReader(s => s, (_, images) => {
    prepared++;
    return {images, guide: "authorized"};
  });
  await scout(reader, [figure()], async ([item]) => {
    const s = spec(item);
    for (const call of [{...s, submitName: "other"}, {...s, images: structuredClone(s.images)}]) {
      assert.equal(await reader.run(call), call);
    }
    assert.equal(prepared, 0);
    assert.equal((await reader.run(s)).prompt, "original\n\nauthorized");
    assert.equal(prepared, 1);
  });
});

test("cancellation before and during preparation reaches the original runner unchanged", async () => {
  for (const early of [true, false]) {
    const controller = new AbortController();
    if (early) controller.abort();
    let calls = 0;
    const reader = initialFigureReader(s => {
      assert.equal(s.prompt, "original");
      s.signal.throwIfAborted();
    }, (_, images) => {
      calls++;
      controller.abort();
      return {images, guide: "unused"};
    });
    await assert.rejects(scout(reader, [figure()], ([item]) =>
      reader.run({...spec(item), signal: controller.signal})), {name: "AbortError"});
    assert.equal(calls, Number(!early));
  }
});

test("the runtime keeps source checks on original pixels and skips the guide on a pending retry", async () => {
  const obligation = "unit-1-obligation-1";
  const args = {evidence_id: id, obligation_ids: [obligation]};
  const item = {id, kind: "figure", pages: [1], bbox, visual_available: true};
  const visuals = [], pages = new Map(), scouts = [], checks = [];
  let prepared = 0, fetches = 0;
  const orchestration = {
    visualScout: async (_, signal, {items}) => {
      scouts.push(items[0].image);
      if (scouts.length === 1) throw new Error("interrupted");
      return {result: {items: [{evidence_id: id, status: "resolved", supported_obligation_ids: [obligation],
        unresolved_obligation_ids: [], observations: [{text: "Two panels", obligation_ids: [obligation]}],
        missing_evidence: []}]}};
    },
    checkVisualSources: async (_, signal, {visualEvidence, visualCertificates}) => {
      checks.push(visualEvidence[0].image);
      return {visualCertificates};
    },
  };
  const runtime = createRuntimeVisualEvidence({
    orchestration, ctx: {model: {input: ["image"]}}, sourceId: "doc", generation: "gen",
    ledger: {[id]: item}, visuals, pages,
    scopePlan: [{obligations: [{id: obligation, description: "Compare the panels."}], capabilities: {visual: true}}],
    requestImage: async () => {
      fetches++;
      return {...page, ok: true, metadata: {kind: "figure", page: 1, pixel_scale: 1}};
    },
    initialFigure: (core, ...args) => { prepared++; return core.visualScout(...args); },
  });
  const signal = new AbortController().signal;
  await assert.rejects(runtime.inspect({...args, obligation_ids: ["unit-2-obligation-1"]}, signal), /obligation_ids_invalid/);
  assert.equal(fetches, 0);
  await assert.rejects(runtime.inspect(args, signal), /interrupted/);
  assert.deepEqual(visuals[0].pending_obligation_ids, [obligation]);
  await runtime.inspect(args, signal);
  await runtime.inspect(args, signal);
  assert.equal(prepared, 1);
  assert.equal(fetches, 1);
  assert.equal(scouts.length, 2);
  assert.equal(checks.length, 2);
  for (const image of [...scouts, ...checks]) assert.deepEqual(image, page);
  assert.equal((await runtime.companions(visuals, signal))[0].image, scouts[0]);
  assert.equal(JSON.stringify(visuals).includes(page.data), false);
  runtime.releaseImages();
  assert.equal(runtime.readyPageCount(), 0);
});

// Only IHDR is inspected during planning. The production decoder verifies the full image.
function header(w, h) {
  const bytes = Buffer.alloc(24);
  Buffer.from("89504e470d0a1a0a0000000d49484452", "hex").copy(bytes);
  bytes.writeUInt32BE(w, 16);
  bytes.writeUInt32BE(h, 20);
  return {...page, data: bytes.toString("base64")};
}

test("only the full page, overview, ordered zooms and neighborhood of an in-bounds figure qualify", () => {
  const images = [header(900, 1200), header(1600, 670), header(1240, 864), header(1240, 864), header(1600, 811)];
  const context = figure().context;
  const plan = originalRegions(context, images);
  assert.deepEqual(plan.regions, [
    {left: 92, top: 192, right: 608, bottom: 408},
    {left: 92, top: 192, right: 402, bottom: 408},
    {left: 298, top: 192, right: 608, bottom: 408},
    {left: 0, top: 72, right: 900, bottom: 528},
  ]);
  const fromBottom = {...bbox, t: 1000, b: 800, coord_origin: "BOTTOMLEFT"};
  assert.deepEqual(originalRegions({...context, bbox: fromBottom}, images), plan);
  for (const patch of [{bbox: {...bbox, l: -1}}, {bbox: {...bbox, t: Infinity}}, {bbox: {...bbox, r: 901}},
    {bbox: {...bbox, coord_origin: "BOTTOMLEFT"}}, {pixel_scale: 0}, {kind: "text"}, {bbox: null}]) {
    assert.equal(originalRegions({...context, ...patch}, images), undefined);
  }
  for (const views of [images.slice(1), images.slice(0, 3), images.with(1, images[4]),
    images.with(0, header(2001, 2000)), images.with(0, header(30_000, 2)), images.with(0, page)]) {
    assert.equal(originalRegions(context, views), undefined);
  }
});

test("a clipped vertical anchor gets two zooms only above the native 400 pixel boundary", () => {
  const anchor = {kind: "figure", pixel_scale: 2, bbox: {l: 0, t: 0, r: 92, b: 192}};
  const small = [header(900, 1200), header(800, 1600), header(1600, 1138)];
  const tall = [small[0], header(798, 1600), header(800, 964), header(800, 964), header(1600, 1140)];
  assert.equal(originalRegions(anchor, small).regions.length, 2);
  const stretched = {...anchor, bbox: {...anchor.bbox, b: 192.5}};
  assert.deepEqual(originalRegions(stretched, tall).regions, [
    {left: 0, top: 0, right: 200, bottom: 401},
    {left: 0, top: 0, right: 200, bottom: 241},
    {left: 0, top: 160, right: 200, bottom: 401},
    {left: 0, top: 0, right: 900, bottom: 641},
  ]);
  assert.equal(originalRegions(stretched, small), undefined);
  assert.equal(originalRegions(anchor, tall), undefined);
});

test("alignment letters are outside every content pixel and ambiguous spacing is rejected", () => {
  const rect = {left: 15, top: 30, right: 515, bottom: 430};
  assert.equal(marginPlan(500, 400, [[25, 29], [50]], rect, rect), undefined);
  const plan = marginPlan(500, 400, [[25, 225, 480], [50, 170, 260]], rect, rect);
  const source = new Uint8Array(4 * plan.w * plan.h).fill(143);
  const view = placeInMargin(source, plan);
  assert.equal(view.length, 500 * 400 * 4);
  assert.ok(view.includes(61));
  for (let y = 0; y < plan.h; y++) {
    const start = ((y + plan.y) * 500 + plan.x) * 4;
    assert.deepEqual(view.subarray(start, start + plan.w * 4), source.subarray(y * plan.w * 4, (y + 1) * plan.w * 4));
  }
  assert.throws(() => placeInMargin(source, {...plan, marks: [[80, 80, 0]]}), /out_of_margin/);
});

test("gutter detection keeps a regular array intact in the overview and splits in a blank gap", () => {
  const frame = {left: 0, top: 0, right: 600, bottom: 300};
  const pixels = new Uint8Array(600 * 300 * 4).fill(255);
  for (const y of [10, 160]) for (const x of [10, 160, 310, 460]) {
    for (let i = 0; i < 130; i++) {
      for (let j = 0; j < 130; j++) pixels.set([16, 16, 16, 255], 4 * (600 * (i + y) + x + j));
    }
  }
  const regions = [frame, {...frame, right: 360}, {...frame, left: 240}, {...frame, right: 700}];
  const copy = structuredClone(regions);
  const plan = planFigure(pixels, regions, frame);
  assert.deepEqual(regions, copy);
  assert.equal(plan.regions[0], frame);
  assert.equal(plan.regions[1].right, 300);
  assert.equal(plan.regions[2].left, 300);
  assert.equal(plan.regions[3], regions[3]);
  assert.equal(planFigure(pixels.slice(1), regions, frame), undefined);
  assert.equal(planFigure(pixels, regions, {...frame, top: -1}), undefined);
  assert.equal(planFigure(pixels, [], frame), undefined);
});

test("aligned native zooms preserve a shared panel, including exact edges and an offset origin", () => {
  const frame = {left: 97, top: 45, right: 697, bottom: 345};
  const native = [frame, {...frame, right: 457}, {...frame, left: 337}, {...frame, right: 750}];
  for (const [start, end, split] of [[245, 355, false], [240, 360, false],
    [239, 360, true], [240, 361, true]]) {
    const pixels = new Uint8Array(600 * 300 * 4).fill(255);
    for (const [a, b] of [[5, 115], [125, 235], [start, end], [365, 475], [485, 595]]) {
      for (const top of [5, 155]) for (let y = top; y < top + 140; y++) {
        for (let x = a; x < b; x++) pixels.set([23, 23, 23, 255], 4 * (600 * y + x));
      }
    }
    const plan = planFigure(pixels, native, frame);
    if (!split) assert.equal(plan, undefined);
    else {
      assert.equal(plan.regions[0], frame);
      assert.ok(plan.regions[1].right >= frame.left + end);
      assert.ok(plan.regions[2].left <= frame.left + start);
    }
  }
});

test("same-scale views preserve a narrow reference when a native cut crosses another panel", () => {
  const frame = {left: 0, top: 0, right: 600, bottom: 300};
  const regions = [frame, {...frame, right: 360}, {...frame, left: 240}, frame];
  for (const first of [76, 77]) {
    const pixels = new Uint8Array(600 * 300 * 4).fill(255);
    for (const [start, length] of [[5, first], [120, 100], [230, 100], [350, 100], [470, 100]]) {
      for (const y of [5, 155]) for (let row = y; row < y + 140; row++) {
        for (let i = start; i < start + length; i++) pixels.set([42, 42, 42, 255], 4 * (600 * row + i));
      }
    }
    const plan = planFigure(pixels, regions, frame);
    assert.equal(!!plan.sameScale, first < 77);
    assert.equal(plan.regions === regions, first < 77);
    if (first < 77) {
      assert.equal(plan.instruction, undefined);
      assert.equal(plan.padding.length, 3);
      for (const view of plan.padding) {
        assert.deepEqual(view.marks, []);
        assert.equal(view.h, plan.padding[0].h);
        assert.ok(view.x > 0 && view.y > 0);
      }
    } else {
      assert.equal(plan.padding, undefined);
    }
  }
});

test("mixed views share the overview only when both native detail crops hit the zoom limit", () => {
  for (const [w, h] of [[666, 360], [667, 360], [360, 666], [360, 667], [600, 401], [420, 400]]) {
    const frame = {left: 0, top: 0, right: w, bottom: h};
    const pixels = new Uint8Array(w * h * 4).fill(255);
    for (let y = 0; y < h / 2; y++) for (let x = 0; x < w / 2; x++) {
      pixels.set([50, 50, 50, 255], 4 * (w * y + x));
    }
    const length = Math.ceil(Math.max(w, h) * .6);
    const zooms = w > h ? [{...frame, right: length}, {...frame, left: w - length}]
      : [{...frame, bottom: length}, {...frame, top: h - length}];
    const regions = [frame, ...zooms, frame];
    const plan = planFigure(pixels, regions, frame);
    const shared = Math.max(length, Math.min(w, h)) <= 400;
    assert.equal(!!plan.sharedFrame, shared);
    assert.equal(plan.regions, regions);
    assert.equal(!!plan.instruction, !shared);
  }
});

test("a repeated panel needs compatible color and gray spacing, including off-word pixel offsets", () => {
  for (const pitch of [128, 131]) {
    const w = pitch * 4, h = 300;
    const frame = {left: 0, top: 0, right: w, bottom: h};
    const regions = [frame, {...frame, right: 310}, {...frame, left: w - 310}, {...frame, right: w + 100}];
    const pixels = new Uint8Array(w * h * 4).fill(255);
    const mark = (x, y, color) => pixels.set([...color, 255], 4 * (y * w + x));
    for (let i = 0; i < w; i += pitch) {
      for (let y = 54; y < 85; y++) {
        for (const row of [y, y + 148]) {
          for (let x = 0; x < 4; x++) mark(i + x + 30, row, [225, 0, 0]);
        }
      }
    }
    assert.equal(colorPattern(pixels, w, frame), "sparse");
    assert.equal(hasRepeatedBands(pixels, w, h, frame), false);
    assert.equal(planFigure(pixels, regions, frame), undefined);
    for (let x = 0; x < w; x += pitch) {
      for (let y = 20; y < 250; y++) mark(x + 73, y, [120, 120, 120]);
    }
    assert.equal(hasRepeatedBands(pixels, w, h, frame), true);
    const plan = planFigure(pixels, regions, frame);
    assert.equal(plan.overviewLast, true);
    assert.equal(plan.contrast, undefined);
    assert.equal(plan.regions, regions);
  }
});

test("a two-axis grid can get margin guides but one family of lines cannot", () => {
  const w = 600, h = 300;
  const rect = {left: 0, top: 0, right: w, bottom: h};
  const regions = [rect, {...rect, right: 360}, {...rect, left: 240}, {...rect, right: 700}];
  const pixels = new Uint8Array(w * h * 4).fill(255);
  for (let x = 60; x < w; x += 120) {
    for (let y = 0; y < h; y++) pixels.fill(168, 4 * (y * w + x), 4 * (y * w + x) + 3);
  }
  assert.equal(planFigure(pixels, regions, rect).padding, undefined);
  for (let y = 30; y < h; y += 60) {
    for (let x = 0; x < w; x++) pixels.fill(168, 4 * (y * w + x), 4 * (y * w + x) + 3);
  }
  const plan = planFigure(pixels, regions, rect);
  assert.equal(plan.padding.length, 3);
  assert.ok(plan.padding.every(p => p.marks.length > 0));
  pixels[3] = 0;
  assert.equal(planFigure(pixels, regions, rect).padding, undefined);
});

test("distributed series retain the full set of views and request comparisons within a condition", () => {
  const w = 600, h = 300;
  const frame = {left: 0, top: 0, right: w, bottom: h};
  const regions = [frame, {...frame, right: 360}, {...frame, left: 240}, {...frame, right: 680}];
  const pixels = new Uint8Array(w * h * 4).fill(255);
  for (let x = 50; x < w - 50; x++) {
    pixels.set([255, 0, 0, 255], 4 * (w * 60 + x));
    pixels.set([255, 128, 0, 255], 4 * (w * 90 + x));
  }
  const unchanged = pixels.slice();
  assert.equal(colorPattern(pixels, w, frame), "distributed");
  const plan = planFigure(pixels, regions, frame);
  assert.equal(plan.regions, regions);
  assert.equal(plan.overviewLast, true);
  assert.match(plan.instruction, /position or condition/);
  assert.match(plan.instruction, /readings|values/);
  assert.deepEqual(pixels, unchanged);
  // A filled inset changes which features to inspect, even on the same traces.
  for (let y = 180; y < 216; y++) {
    for (let x = 24; x < 60; x++) pixels.set([50, 50, 50, 255], 4 * (y * w + x));
  }
  assert.equal(colorPattern(pixels, w, frame), "distributed");
  const inset = planFigure(pixels, regions, frame);
  assert.match(inset.instruction, /distinguishing visual mark/);
  assert.equal(inset.overviewLast, undefined);
  // With no pair of zooms this rule is not eligible.
  assert.notEqual(planFigure(pixels, [regions[0], regions[3]], frame)?.instruction, plan.instruction);
});

test("the patch scan includes both far edges and ignores transparent pixels outside the selected box", () => {
  const w = 92, h = 55, box = {left: 7, top: 6, right: 87, bottom: 51};
  const pixels = new Uint8Array(w * h * 4);
  const paint = (n, a) => {
    for (let i = 0; i < n; i++) {
      const x = box.right - 1 - (i % 24), y = box.bottom - 1 - Math.floor(i / 24);
      pixels.set([224, 255, 255, a], 4 * (y * w + x));
    }
  };
  paint(24 * 24, 239);
  assert.equal(filledPatch(pixels, w, box), false);
  paint(403, 240);
  assert.equal(filledPatch(pixels, w, box), false);
  paint(404, 240);
  assert.equal(filledPatch(pixels, w, box), true);
  assert.equal(filledPatch(pixels, w, {...box, right: box.right - 1}), false);
  assert.equal(filledPatch(pixels, w, {...box, top: box.bottom - 23}), false);
});

test("isolated marks require an internal grid cell, not broken lines or a frame", () => {
  const w = 600, h = 300;
  const frame = {left: 0, top: 0, right: w, bottom: h};
  const regions = [frame, {...frame, right: 360}, {...frame, left: 240}, {...frame, right: 680}];
  const pixels = new Uint8Array(w * h * 4).fill(255);
  const gray = (x, y, value) => pixels.set([value, value, value, 255], 4 * (y * w + x));
  for (let y = 112; y < 140; y++) {
    for (let x = 208; x < 230; x++) pixels.set([245, 25, 25, 255], 4 * (y * w + x));
  }
  for (const x of [88, 402]) for (let y = 0; y < h; y++) gray(x, y, 217);
  assert.equal(colorPattern(pixels, w, frame), "sparse");
  assert.equal(hasGridCell(pixels, w, frame), false);
  assert.equal(planFigure(pixels, regions, frame), undefined);
  for (const y of [79, 223]) for (let x = 0; x < w; x++) gray(x, y, 217);
  assert.equal(hasGridCell(pixels, w, frame), true);
  const unchanged = pixels.slice();
  const plan = planFigure(pixels, regions, frame);
  assert.equal(plan.regions, regions);
  assert.equal(plan.marksOnly, true);
  assert.deepEqual(pixels, unchanged);
  for (let x = 397; x < 408; x++) gray(x, 79, 255);
  assert.equal(hasGridCell(pixels, w, frame), false);
  assert.equal(planFigure(pixels, regions, frame), undefined);
  assert.equal(hasGridCell(unchanged, w, {left: 88, right: 403, top: 79, bottom: 224}), false);
});
