import assert from "node:assert/strict";
import {sealLayout, verifyLayout} from "./answer-layout.js";

// undefined is the legacy delimiter contract; null is an explicitly literal v2 body.
export function reviewPresentationLayout({body, answerPresentationVersion, answerPresentation} = {}) {
  if (answerPresentationVersion !== 2) {
    assert.ok((answerPresentationVersion === undefined || answerPresentationVersion === 1)
      && answerPresentation == null, "review_presentation_version_invalid");
    return undefined;
  }
  assert.equal(typeof body, "string", "review_presentation_body_missing");
  return verifyLayout(body, answerPresentation) ? answerPresentation.layout : null;
}

export function reviewPresentationFields(options) {
  const layout = reviewPresentationLayout(options);
  if (layout === undefined) return {};
  return {answer_presentation_version: 2,
    answer_presentation: layout ? sealLayout(options.body, layout) : null};
}

export function reviewPresentationOptions(base) {
  if (!base || !Object.hasOwn(base, "answer_presentation_version")) {
    assert.ok(!base || !Object.hasOwn(base, "answer_presentation"), "review_presentation_version_missing");
    return {};
  }
  assert.ok(base.answer_presentation_version === 2 && (base.answer_presentation === null
    || verifyLayout(base.exact_body, base.answer_presentation)), "review_presentation_binding_invalid");
  return {body: base.exact_body, answerPresentationVersion: 2, answerPresentation: base.answer_presentation};
}

const boundary = (body, n) => Number.isSafeInteger(n) && n >= 0 && n <= body.length
  && !(body.charCodeAt(n - 1) >= 0xd800 && body.charCodeAt(n - 1) <= 0xdbff
    && body.charCodeAt(n) >= 0xdc00 && body.charCodeAt(n) <= 0xdfff);

export function reviewRangeIntact(start, end, options) {
  const layout = reviewPresentationLayout(options);
  if (layout === undefined) return true;
  const {body} = options;
  if (!boundary(body, start) || !boundary(body, end) || start > end) return false;
  const cuts = (a, b) => a < start && start < b || a < end && end < b;
  return !layout || !(layout.tables.some(r => cuts(r.start, r.end))
    || layout.spans.some(r => cuts(r.start, r.end)) || layout.escapes.some(pos => cuts(pos, pos + 2)));
}
