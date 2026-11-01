import { register, requestJson, textResult } from './docpin-client.js';
import { quickReadSnapshot } from '../assets/quick-targets.js';
import { recordQuickRead, quickReadState } from './quick-state.js';
import { quickTableContext, quickCompareCells } from './quick-tables.js';

export function quickReadDeadlineMs(params = {}) {
  const search = (typeof params.query === 'string' && params.query.trim())
    || (Array.isArray(params.queries) && params.queries.length > 0);
  return search && !params.pages?.length && params.annotations !== true ? 20000 : 2500;
}

export default function quickReader(pi) {
  const expected = JSON.parse(process.env.DOCPIN_QUICK_DOCUMENT || 'null');
  if (!expected?.source_id || !expected.research_scope_id || !expected.fingerprint) return;
  pi.on('before_provider_request', event => ({
    ...event.payload,
    text: {...event.payload.text, format:{type:'json_object'}},
  }));
  let calls = 0;
  let completionPages = new Set();
  register(pi, {
    name: 'docpin_quick_read', label: 'Read document passages or saved notes',
    description: 'Read-only local lookup in the current PDF. Search query or up to four queries together for a whole-document literal match overview and page-distributed snippets. This includes modules/definitions only when they match: inspect snippets and expand with document-observed related terms as needed. Read up to four pages together for exact text-unit IDs, including continuations without the original keyword. Ready paragraph_ranges identify complete structural paragraphs that exactly match those units; use their exact boundaries for whole-paragraph requests. An entry with ranges is ONE paragraph interrupted by unrelated page content: copy ALL its ranges and start_text/end_text boundaries into the action, never merge the endpoints across the interruption. Missing ranges do not prove absence or authorize guessing a boundary. Page filters apply ONLY when explicitly supplied. Search snippets include exact version-bound range and match_range anchors; snippets are excerpts, never guaranteed complete passages. sentence_ranges on page reads span full sentences across layout lines. Copy observed anchors unchanged; do not invent offsets. Use aspects for distinct requested parts, retaining selected/unresolved coverage. tables=true adds ready native-text-aligned rows and per-column numeric_order without waiting for parsing; magnitude is not better/worse. For saved notes/marks set annotations=true; page, query, color and kind can narrow them. Use at most two calls normally. If the second call is a whole-document search overview, one final pages-only read (optionally with tables=true) may open up to four pages observed in its matches or section_index; it cannot search again or open unobserved pages. No Evidence workflow, web access, or writes.',
    parameters: {type:'object', additionalProperties:false, properties:{
      pages:{type:'array',maxItems:4,items:{type:'integer',minimum:1,maximum:100000}, description:'Physical PDF pages explicitly requested by the user or located in observed document/search context. Optional section_index gives existing document headings and their real pages; it is navigation only, not passage content or annotation ranges. Read a matching section page before using its content. Never infer a page from a section number or an appendix reference. For an unknown location omit pages and search the whole document first.'},
      query:{type:'string',maxLength:160,description:'A literal term to locate. A hit may be a cross-reference rather than the target passage. If it refers elsewhere, search the observed section label or distinctive wording without a page filter before reading pages.'}, annotations:{type:'boolean'},
      queries:{type:'array',maxItems:4,items:{type:'string',minLength:1,maxLength:160}},
      tables:{type:'boolean',description:'Include ready native-text-aligned table rows on requested pages. No parsing wait; numeric_order is ordering, not better/worse.'},
      compare:{type:'array',maxItems:8,items:{type:'object',additionalProperties:false,required:['left','right'],properties:{
        left:{type:'string',maxLength:128},right:{type:'string',maxLength:128}}},
        description:'Optional exact comparison of already observed decimal cell IDs in the same column. Must be the only parameter; consumes one of the existing reads.'},
      aspects:{type:'array',maxItems:4,items:{type:'object',additionalProperties:false,required:['label','query'],properties:{
        label:{type:'string',minLength:1,maxLength:120},query:{type:'string',minLength:1,maxLength:160}}},
        description:'For multi-part or conceptual discovery, associate up to four aspects with keywords in the document language. Exact phrases are tried first; absent phrases return explicitly labeled lexical candidates using their component words. These are navigation candidates, not semantic coverage or exact matches. Read relevant passages before deciding. Reuse labels; do not invent section headings. Alternative to query/queries, not extra calls.'},
      color:{type:'string',enum:['yellow','green','pink','blue','orange']}, kind:{type:'string',enum:['note','highlight','underline']},
    }},
    async run(params, signal) {
      if (params.tables != null && typeof params.tables !== 'boolean') throw new Error('Invalid table request.');
      if (params.compare != null && Object.keys(params).some(key=>key!=='compare')) throw new Error('Comparison must use observed cells only.');
      const aspects = params.aspects;
      if (aspects != null && (!Array.isArray(aspects) || !aspects.length || aspects.length > 4 || params.query || params.queries
          || aspects.some(item => !item || Object.keys(item).sort().join(',') !== 'label,query'
            || typeof item.label !== 'string' || !item.label.trim() || item.label.length > 120
            || typeof item.query !== 'string' || !item.query.trim() || item.query.length > 160)
          || new Set(aspects.map(item=>item.label)).size !== aspects.length)) throw new Error('Invalid Quick aspects.');
      if (params.queries != null && (!Array.isArray(params.queries) || params.queries.length > 4 || params.query
          || params.queries.some(term => typeof term !== 'string' || !term.trim() || term.length > 160))) throw new Error('Invalid Quick queries.');
      const completesSearch = calls === 2 && Array.isArray(params.pages) && params.pages.length > 0
        && Object.keys(params).every(key => key === 'pages' || key === 'tables')
        && params.pages.every(page => completionPages.has(page));
      if (++calls > 2 && !completesSearch) return textResult({error:'quick_read_budget_exhausted', message:'Finish the Quick answer using the observed context; no more lookup calls are available.'});
      completionPages = new Set();
      if (signal?.aborted) throw new Error('Quick read cancelled.');
      if (params.compare != null) return textResult({comparisons:quickCompareCells(quickReadState(pi).tables,params.compare)});
      const lookup = {...params};
      if (aspects) { delete lookup.aspects; lookup.queries = [...new Set(aspects.map(item=>item.query.trim()))]; lookup.discovery = true; }
      quickReadSnapshot({pages:[]}, {annotations:[]}, lookup);
      const query = new URLSearchParams({source_id:expected.source_id});
      for (const [key, value] of Object.entries(lookup)) query.set(key, key === 'queries' ? JSON.stringify(value) : Array.isArray(value) ? value.join(',') : String(value));
      const deadline = quickReadDeadlineMs(lookup);
      const abort = signal ? AbortSignal.any([signal, AbortSignal.timeout(deadline)]) : AbortSignal.timeout(deadline);
      const response = await requestJson(`/api/quick-document?${query}`, {signal:abort});
      const data = response.data;
      if (!response.ok || ['source_id','research_scope_id','fingerprint','revision'].some(key => expected[key] !== data[key])) {
        return textResult({error:'quick_document_changed_or_unavailable', message:'The original document or annotation state is unavailable. Do not modify annotations from this request.'});
      }
      const result = quickReadSnapshot({...data.document, search:data.search}, data.saved, lookup, 12000, true);
      if(params.tables) result.tables = quickTableContext(data.document);
      if (aspects) result.aspects = aspects.map(item => ({label:item.label, query:item.query.trim(),
        literal_matches:result.search?.total_matches?.[result.search?.queries?.indexOf(item.query.trim())] ?? 0,
        snippet_indexes:(result.search?.snippets || []).flatMap((snippet,index)=>snippet.query===item.query.trim()?[index]:[])}));
      result.matched_pages = data.matched_pages;
      result.truncated ||= data.truncated;
      result.annotation_count = data.annotation_count;
      result.annotations_truncated ||= data.annotation_count > result.annotations.length;
      while (JSON.stringify(result).length > 23000 && result.search?.snippets?.length) {
        result.search.snippets.pop(); result.search.snippets_truncated = true;
        for (const aspect of result.aspects || []) aspect.snippet_indexes = aspect.snippet_indexes.filter(index=>index<result.search.snippets.length);
      }
      while (JSON.stringify(result).length > 23000 && result.sentence_ranges?.length) {result.sentence_ranges.pop(); result.truncated = true;}
      while (JSON.stringify(result).length > 23000 && result.tables?.length) {result.tables.pop(); result.tables_truncated = true;}
      if (JSON.stringify(result).length > 23000) throw new Error('Quick packet exceeds read bound.');
      if (!result.units.length && result.search?.scope === 'document') {
        completionPages = new Set([...(result.search.page_counts || []).map(item=>item.page),
          ...(result.search.snippets || []).map(item=>item.page), ...(result.section_index || []).flatMap(section => section.pages)]
          .filter(page => Number.isInteger(page) && page > 0));
      }
      recordQuickRead(pi, result);
      return textResult(result);
    },
  });
}
