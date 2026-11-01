function isRecord(value) {
  return Object.prototype.toString.call(value) === "[object Object]";
}

function list(value) {
  return Array.isArray(value) ? value : [];
}

function boundedText(value, maxLength = 900) {
  const text = String(value || "").replace(/\s+/g, " ").trim();
  return text.length > maxLength ? `${text.slice(0, maxLength).trim()}...` : text;
}

function addCandidateId(ids, seen, value) {
  const id = typeof value === "string" ? value : isRecord(value) ? value.id : "";
  if (!id || seen.has(id)) {
    return;
  }
  seen.add(id);
  ids.push(id);
}

function addBucket(ids, seen, items, limit, bucketLimit) {
  if (ids.length >= limit) {
    return;
  }
  let added = 0;
  for (const item of list(items)) {
    const before = ids.length;
    addCandidateId(ids, seen, item);
    added += ids.length > before ? 1 : 0;
    if (ids.length >= limit || added >= bucketLimit) {
      return;
    }
  }
}

function addPageRefs(ids, seen, pages, limit, bucketLimit) {
  const pageRefs = list(pages).map((page) => (isRecord(page) ? [...list(page.refs), ...list(page.node_ids)] : []));
  let added = 0;
  for (let index = 0; ids.length < limit && added < bucketLimit; index += 1) {
    let found = false;
    for (const refs of pageRefs) {
      if (index >= refs.length) {
        continue;
      }
      found = true;
      const before = ids.length;
      addCandidateId(ids, seen, refs[index]);
      added += ids.length > before ? 1 : 0;
      if (ids.length >= limit || added >= bucketLimit) {
        return;
      }
    }
    if (!found) {
      return;
    }
  }
}

export function inventoryFrom(data) {
  return isRecord(data) && isRecord(data.inventory) ? data.inventory : isRecord(data) ? data : {};
}

export function candidateLimit(value) {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? Math.min(Math.floor(parsed), 32) : 24;
}

export function collectCandidateIds(inventory, limit) {
  const ids = [];
  const seen = new Set();
  addBucket(ids, seen, inventory.equations, limit, 8);
  addBucket(ids, seen, inventory.tables, limit, 8);
  addBucket(ids, seen, inventory.figures, limit, 6);
  addBucket(ids, seen, inventory.captions, limit, 8);
  addBucket(ids, seen, inventory.unknowns, limit, 6);
  addPageRefs(ids, seen, inventory.pages, limit, 12);
  for (const field of ["sections", "outline", "groups"]) {
    addBucket(ids, seen, inventory[field], limit, limit);
    if (ids.length >= limit) {
      return ids;
    }
  }
  return ids.slice(0, limit);
}

function detailText(detail) {
  const parts = [];
  for (const key of ["text", "preview", "expression", "label", "title"]) {
    if (typeof detail[key] === "string") {
      parts.push(detail[key]);
    }
  }
  for (const caption of list(detail.caption_texts)) {
    if (typeof caption === "string") {
      parts.push(caption);
    }
  }
  for (const row of list(detail.rows)) {
    if (typeof row === "string") {
      parts.push(row);
    }
  }
  return boundedText(parts.join(" "), 1200);
}

function candidateGroups(detail) {
  const kind = String(detail.kind || "").toLowerCase();
  const groups = [];
  if (kind === "table") {
    groups.push("table");
  }
  if (kind === "figure" || kind === "picture") {
    groups.push("figure");
  }
  if (kind === "caption") {
    groups.push("caption");
  }
  if (kind === "equation" || kind === "formula") {
    groups.push("formula_like");
  }
  if (groups.length === 0 || ["section", "text", "paragraph", "unknown", "page"].includes(kind)) {
    groups.push("text");
  }
  return groups;
}

function pageList(detail) {
  return list(detail.pages).filter((page) => Number.isInteger(page) && page > 0).slice(0, 8);
}

export function candidatesFromDetails(details) {
  const grouped = { formula_like: [], table: [], figure: [], caption: [], text: [] };
  const candidates = [];
  for (const detail of details) {
    if (!isRecord(detail) || typeof detail.id !== "string" || !detail.id) {
      continue;
    }
    const text = detailText(detail);
    const groups = candidateGroups(detail);
    const candidate = { id: detail.id, kind: typeof detail.kind === "string" ? detail.kind : "unknown", groups, pages: pageList(detail), text };
    for (const group of groups) {
      if (grouped[group] && !grouped[group].includes(detail.id)) {
        grouped[group].push(detail.id);
      }
    }
    candidates.push(candidate);
  }
  return { grouped, candidates };
}
