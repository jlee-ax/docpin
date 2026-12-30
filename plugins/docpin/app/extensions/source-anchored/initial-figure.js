// The shared orchestrator validates the anchor, prepares the original views and
// keeps its own audit cache. Match only the ensuing single-figure scout dispatch.
async function prepare(context, images, signal) {
  const {figureDetails} = await import("./figure-reading.js");
  return figureDetails(context, images, signal);
}

export function initialFigureReader(runChild, details = prepare) {
  // A page may be shared by two anchors. Give each inspection a distinct envelope
  // around the same PNG bytes. No marker enters the prompt, checkpoint or source.
  const pending = new WeakMap();

  async function inspect(orchestration, ctx, signal, request) {
    const item = request?.items?.length === 1 ? request.items[0] : null;
    if (item?.context?.kind !== "figure" || !item.image || signal?.aborted) {
      return orchestration.visualScout(ctx, signal, request);
    }
    const image = {...item.image};
    pending.set(image, item.context);
    try {
      return await orchestration.visualScout(ctx, signal, {...request, items: [{...item, image}]});
    } finally {
      pending.delete(image);
    }
  }

  async function run(spec, ...args) {
    if (spec.role !== "visual_scout" || spec.submitName !== "docpin_submit_visual_scout") {
      return runChild(spec, ...args);
    }
    const page = spec.images?.[0];
    const context = pending.get(page);
    if (!context) return runChild(spec, ...args);
    pending.delete(page);
    const ids = spec.parameters?.properties?.items?.items?.properties?.evidence_id?.enum;
    if (!spec.signal?.aborted && ids?.length === 1 && ids[0] === context.evidence_id) {
      try {
        const result = await details(context, spec.images, spec.signal);
        if (result && !spec.signal?.aborted && result.images[0] === page &&
            result.images.length === spec.images.length && result.guide) {
          spec = {...spec, images: result.images, prompt: spec.prompt + "\n\n" + result.guide};
        }
      } catch {
        // An optional view failed. Leave the already validated request intact.
      }
    }
    // A dispatch error or cancellation belongs to the original runner. Never retry.
    return runChild(spec, ...args);
  }

  return {inspect, run};
}
