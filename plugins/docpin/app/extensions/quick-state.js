const states = new WeakMap();

export function quickReadState(pi) {
  if (!states.has(pi)) states.set(pi, {anchors:new Map(), aspects:[], tables:[]});
  return states.get(pi);
}

export function recordQuickRead(pi, result) {
  const state = quickReadState(pi);
  for (const unit of result.units || []) {
    if (unit.range?.anchor) state.anchors.set(unit.range.anchor, {page:unit.page});
  }
  for (const snippet of result.search?.snippets || []) {
    for (const range of [snippet.range, snippet.match_range]) {
      if (range?.anchor) state.anchors.set(range.anchor, {page:snippet.page});
    }
  }
  for (const sentence of result.sentence_ranges || []) {
    if (sentence.range?.anchor) state.anchors.set(sentence.range.anchor, {page:sentence.page});
  }
  for (const table of result.tables || []) {
    const index = state.tables.findIndex(item=>item.id===table.id);
    if (index>=0) state.tables[index]=structuredClone(table);
    else if(state.tables.length<8) state.tables.push(structuredClone(table));
    for (const row of table.rows) {
      if (row.range?.anchor) state.anchors.set(row.range.anchor,{page:table.page});
      for (const cell of row.cells) if(cell?.range?.anchor) state.anchors.set(cell.range.anchor,{page:table.page});
    }
  }
  if (Array.isArray(result.aspects)) {
    for (const aspect of result.aspects) {
      const prior = state.aspects.find(item => item.label === aspect.label);
      if (prior) Object.assign(prior, aspect);
      else if (state.aspects.length < 4) state.aspects.push(structuredClone(aspect));
    }
  }
}
