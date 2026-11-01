import {createHash} from "node:crypto";

const marker = /\[((?:doc|pg|sec|txt|eq|fig|tbl|cap|ref|unk)-\d{4,8}-[0-9a-f]{8}|web-[0-9a-f]{12})\]/g;
const privateText = /data:image|authorization:\s*bearer|\/(?:Users|private|tmp|var|home)\//i;

// Match the receiver's ensure_ascii=False JSON spacing, including envelope fields.
const wireJson = value => Array.isArray(value) ? `[${value.map(wireJson).join(", ")}]`
  : value && typeof value === "object" ? `{${Object.entries(value).map(([key, item]) =>
    `${JSON.stringify(key)}: ${wireJson(item)}`).join(", ")}}` : JSON.stringify(value);

// Lossless display transport. Up to 192 occurrences x four exact excerpts;
// deduplicate quotes and reference assertions by Unicode code-point offsets.
export function packCitationDetails(details, answer) {
  if (!details.length) return {};
  const digest = createHash("sha256").update(answer, "utf8").digest("hex");
  const fields = {citation_details: details, citation_details_body_sha256: digest};
  if (Buffer.byteLength(wireJson(fields), "utf8") <= 32768) return fields;
  const quotes = [], quoteIds = new Map();
  const rows = details.map(row => ({...row, uses: row.uses.map(use => {
    if (!quoteIds.has(use.quote)) {quoteIds.set(use.quote, quotes.length); quotes.push(use.quote);}
    const {quote, assertion, ...rest} = use;
    const offset = assertion == null ? -1 : answer.indexOf(assertion);
    return {...rest, quote_ref: quoteIds.get(quote), ...(offset < 0 ? {} : {
      assertion_range: [[...answer.slice(0, offset)].length, [...assertion].length],
    })};
  })}));
  return {citation_details: rows, citation_details_body_sha256: digest, citation_detail_quotes: quotes};
}

function expandedDetails(trace, answer) {
  const characters = [...answer];
  return trace.citation_details.map(row => ({...row, uses: row.uses.map(use => {
    const {quote_ref, assertion_range, ...rest} = use;
    return {...rest, ...(quote_ref == null ? {} : {quote: trace.citation_detail_quotes?.[quote_ref]}),
      ...(assertion_range == null ? {} : {assertion: characters.slice(assertion_range[0],
        assertion_range[0] + assertion_range[1]).join("")})};
  })}));
}

// Reinsert approved excerpt details into retained prose using the saved projection,
// never by searching for similar claims or granting the extra prose authority.
export function rebindProjectedCitationDetails(trace, sourceAnswer, answer, sourceParts, parts, retainedIds) {
  if (!Array.isArray(trace.citation_details)
    || trace.citation_details_body_sha256 !== createHash("sha256").update(sourceAnswer, "utf8").digest("hex")
    || sourceParts.length !== retainedIds.length || new Set(retainedIds).size !== retainedIds.length
    || sourceParts.map(row => row.text).join("\n\n") !== sourceAnswer
    || parts.map(row => row.text).join("\n\n") !== answer) return {};
  const offsets = []; let total = 0;
  for (const part of parts) {offsets.push(total); total += [...part.text.matchAll(marker)].length;}
  const occurrences = new Map(); let old = 0;
  for (let index = 0; index < sourceParts.length; index++) {
    const id = retainedIds[index], source = sourceParts[index];
    if (!Number.isSafeInteger(id) || id < 0 || parts[id]?.text !== source.text) return {};
    for (const [local, match] of [...source.text.matchAll(marker)].entries())
      occurrences.set(old++, {occurrence: offsets[id] + local, evidence_id: match[1]});
  }
  const details = [];
  for (const row of expandedDetails(trace, sourceAnswer)) {
    const target = occurrences.get(row.occurrence);
    if (!target || target.evidence_id !== row.evidence_id) continue;
    const next = {...structuredClone(row), occurrence: target.occurrence};
    details.push(next);
  }
  return packCitationDetails(details, answer);
}

// Display projection only. The caller supplies independently approved bindings.
export function citationDetailsTrace(answer, parts, details, ledger, originalSegmentIds = null) {
  const result = []; let occurrence = 0;
  for (const part of parts) {
    const segmentId = originalSegmentIds?.[part.id] ?? part.id;
    for (const match of part.text.matchAll(marker)) {
      const id = match[1], uses = [], seen = new Set();
      for (const detail of details.filter(row => row.segment_id === segmentId && row.evidence_id === id)) {
        if (!["direct_fact", "derivation_premise"].includes(detail.use)
          || typeof detail.quote !== "string" || !detail.quote.trim()
          || [...detail.quote].length > 1600 || privateText.test(detail.quote)) continue;
        const record = ledger[id];
        if (!record) continue;
        const provenance = id.startsWith("web-")
          ? record.support_bindings?.find(row => row.span_index === detail.span_index)?.provenance : null;
        const pages = Array.isArray(record.pages) ? record.pages.filter(page => Number.isSafeInteger(page) && page > 0) : [];
        const pageStart = provenance?.page_start ?? (pages.length ? Math.min(...pages) : record.page);
        const pageEnd = provenance?.page_end ?? (pages.length ? Math.max(...pages) : pageStart);
        const use = {kind: detail.use, quote: detail.quote,
          ...(typeof detail.assertion === "string" && detail.assertion.trim()
            && [...detail.assertion].length <= 1600 && part.text.includes(detail.assertion)
            && !privateText.test(detail.assertion) ? {assertion: detail.assertion} : {}),
          ...(Number.isSafeInteger(pageStart) && pageStart > 0 && Number.isSafeInteger(pageEnd)
            && pageEnd >= pageStart ? {page_start: pageStart, page_end: pageEnd} : {})};
        const key = JSON.stringify(use);
        if (!seen.has(key) && uses.length < 4) {seen.add(key); uses.push(use);}
      }
      const row = {occurrence, evidence_id: id, uses}; occurrence++;
      if (!uses.length || result.length === 192) continue;
      result.push(row);
    }
  }
  return packCitationDetails(result, answer);
}
