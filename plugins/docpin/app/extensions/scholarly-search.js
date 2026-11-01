import { requestJson } from "./docpin-client.js";

const PROVIDER_TIMEOUT_MS = 8_000;
const RESULT_LIMIT = 8;
const MAX_RESPONSE_BYTES = 512 * 1024;
const CACHE_TTL_MS = 15 * 60 * 1000;
const CACHE_LIMIT = 64;
const CACHE = new Map();
const ARXIV_STOP_TERMS = new Set(
  "a an the is are was were be been being of for from with to in on at by and or as into using via towards toward all you have has had this that these those model models learning"
    .split(" "),
);
const LEARNING_QUERY_STOP_TERMS = new Set(
  "beginner beginners basic basics course courses guide high introduction introductory intro learn learning lecture lectures lesson lessons note notes open official prerequisite prerequisites reliable resource resources school student students textbook tutorial university overview"
    .split(" "),
);
const MIT_OPEN_SEARCH_URL = "https://open.mit.edu/api/v0/search/";
const OPEN_TEXTBOOK_SEARCH_URL = "https://open.umn.edu/opentextbooks/textbooks.json";
const OERSI_SEARCH_URL = "https://oersi.org/api/search/oer_data/_search";
const WIKIPEDIA_SEARCH_URL = "https://en.wikipedia.org/w/rest.php/v1/search/page";

function compact(value, limit) {
  return String(value || "").replace(/[\u0000-\u001f\u007f]+/g, " ").replace(/\s+/g, " ").trim().slice(0, limit);
}

function safeUrl(value) {
  try {
    const parsed = new URL(String(value || ""));
    if (!["http:", "https:"].includes(parsed.protocol) || parsed.username || parsed.password || parsed.href.length > 2_000) return "";
    return parsed.toString();
  } catch {
    return "";
  }
}

function normalizeDoi(value) {
  let doi = compact(value, 300).replace(/^https?:\/\/(?:dx\.)?doi\.org\//i, "").replace(/^doi:\s*/i, "");
  doi = doi.replace(/[.,;:]+$/g, "").toLowerCase();
  return /^10\.\d{4,9}\/[\S]+$/i.test(doi) ? doi : "";
}

function normalizeArxiv(value) {
  let identifier = compact(value, 200)
    .replace(/^https?:\/\/(?:www\.)?arxiv\.org\/(?:abs|pdf|html)\//i, "")
    .replace(/^arxiv:\s*/i, "")
    .replace(/\.pdf$/i, "")
    .split(/[?#]/, 1)[0];
  const match = identifier.match(/^(?:[a-z-]+(?:\.[a-z]{2})?\/\d{7}|\d{4}\.\d{4,5})(?:v\d+)?$/i);
  if (!match) return "";
  return identifier.replace(/v\d+$/i, "").toLowerCase();
}

function normalizeOpenAlex(value) {
  const identifier = compact(value, 80).replace(/^https?:\/\/(?:api\.)?openalex\.org\//i, "").toUpperCase();
  return /^W\d{5,20}$/.test(identifier) ? identifier : "";
}

function arxivFromDoi(value) {
  const doi = normalizeDoi(value);
  const match = doi.match(/^10\.48550\/arxiv\.([a-z-]+(?:\.[a-z]{2})?\/\d{7}|\d{4}\.\d{4,5})(?:v\d+)?$/i);
  return match ? normalizeArxiv(match[1]) : "";
}

function yearValue(value) {
  const year = Number(value);
  return Number.isInteger(year) && year >= 1600 && year <= new Date().getUTCFullYear() + 1 ? year : 0;
}

function titleIdentity(title, year) {
  const normalized = compact(title, 500)
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
  return normalized.length >= 8 && year ? `title:${normalized}:${year}` : "";
}

function searchTerms(value) {
  return compact(value, 600)
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .match(/[a-z0-9]+/g) || [];
}

export function learningDiscoveryQuery(query) {
  const terms = searchTerms(query).filter((term) => (
    !LEARNING_QUERY_STOP_TERMS.has(term) && !ARXIV_STOP_TERMS.has(term)
  ));
  return terms.slice(0, 8).join(" ") || compact(query, 180);
}

export function arxivDiscoveryQuery(query) {
  if (normalizeArxiv(query)) return compact(query, 180);
  const terms = searchTerms(query).filter((term) => term.length > 1 && !ARXIV_STOP_TERMS.has(term));
  if (terms.length <= 7) return terms.join(" ") || compact(query, 180);
  return [...terms.slice(0, 6), terms.at(-1)].join(" ");
}

export function rankScholarlyResults(results, query) {
  const queryTerms = new Set(searchTerms(query));
  const queryText = [...queryTerms].join(" ");
  const providerPriority = { arxiv: 0, crossref: 1, openalex: 2 };
  return [...results].sort((left, right) => {
    const score = (item) => {
      const titleTerms = new Set(searchTerms(item.title));
      const overlap = [...titleTerms].filter((term) => queryTerms.has(term)).length;
      const titleCoverage = overlap / Math.max(1, titleTerms.size);
      const queryCoverage = overlap / Math.max(1, queryTerms.size);
      const titleText = [...titleTerms].join(" ");
      const phrase = titleText && (queryText.includes(titleText) || titleText.includes(queryText)) ? 1 : 0;
      return titleCoverage * 100 + queryCoverage * 20 + phrase * 40;
    };
    return score(right) - score(left)
      || (providerPriority[left.engine] ?? 9) - (providerPriority[right.engine] ?? 9)
      || left.title.localeCompare(right.title);
  });
}

function resultAliases(result) {
  return new Set([
    result.doi ? `doi:${result.doi}` : "",
    result.arxiv_id ? `arxiv:${result.arxiv_id}` : "",
    titleIdentity(result.title, result.year),
  ].filter(Boolean));
}

function resultPriority(result) {
  if (result.engine === "arxiv" && result.arxiv_id && /arxiv\.org\/abs\//i.test(result.url)) return 0;
  if (result.arxiv_id && /arxiv\.org\/abs\//i.test(result.url)) return 1;
  if (result.doi && /doi\.org\//i.test(result.url)) return 2;
  if (!/openalex\.org\//i.test(result.url)) return 3;
  return 4;
}

function normalizedResult(result) {
  const title = compact(result?.title, 500);
  const url = safeUrl(result?.url);
  const provider = compact(result?.engine, 40).toLowerCase();
  if (!title || !url || !["arxiv", "openalex", "crossref"].includes(provider)) return null;
  const doi = normalizeDoi(result?.doi);
  const normalized = {
    title,
    url,
    content: compact(result?.content, 700),
    engine: provider,
    providers: [provider],
    doi,
    arxiv_id: normalizeArxiv(result?.arxiv_id) || arxivFromDoi(doi),
    openalex_id: normalizeOpenAlex(result?.openalex_id),
    year: yearValue(result?.year),
  };
  normalized.aliases = resultAliases(normalized);
  normalized.priority = resultPriority(normalized);
  return normalized;
}

function mergeGroup(items) {
  const ordered = [...items].sort((left, right) => left.priority - right.priority);
  const preferred = ordered[0];
  const providers = [...new Set(ordered.flatMap((item) => item.providers))];
  const aliases = new Set(ordered.flatMap((item) => [...item.aliases]));
  const summaries = [...new Set(ordered.map((item) => item.content).filter(Boolean))];
  return {
    title: ordered.reduce((best, item) => item.title.length > best.length ? item.title : best, preferred.title),
    url: preferred.url,
    content: compact(summaries.join(" | "), 700),
    engine: providers[0],
    engines: providers,
    doi: ordered.find((item) => item.doi)?.doi || "",
    arxiv_id: ordered.find((item) => item.arxiv_id)?.arxiv_id || "",
    openalex_id: ordered.find((item) => item.openalex_id)?.openalex_id || "",
    year: ordered.find((item) => item.year)?.year || 0,
    aliases,
    providers,
    priority: preferred.priority,
  };
}

export function mergeScholarlyResults(values) {
  const groups = [];
  for (const raw of Array.isArray(values) ? values : []) {
    const candidate = normalizedResult(raw);
    if (!candidate) continue;
    const matching = groups
      .map((group, index) => [...candidate.aliases].some((alias) => group.aliases.has(alias)) ? index : -1)
      .filter((index) => index >= 0);
    if (!matching.length) {
      groups.push(candidate);
      continue;
    }
    const members = [candidate, ...matching.map((index) => groups[index])];
    const merged = mergeGroup(members);
    groups[matching[0]] = merged;
    for (const index of matching.slice(1).sort((left, right) => right - left)) groups.splice(index, 1);
  }
  return groups.slice(0, 24).map(({ aliases, priority, providers, ...result }) => result);
}

async function boundedJson(url, signal, init = {}) {
  const response = await fetch(url, {
    ...init,
    headers: {
      ...(init.headers || {}),
      Accept: "application/json",
      "User-Agent": "DocPin/1.0 scholarly metadata lookup",
    },
    redirect: "error",
    signal,
  });
  if (!response.ok) throw new Error("provider_unavailable");
  const declared = Number(response.headers.get("content-length") || "0");
  if (Number.isFinite(declared) && declared > MAX_RESPONSE_BYTES) throw new Error("provider_response_too_large");
  if (!response.body) return {};
  const reader = response.body.getReader();
  const chunks = [];
  let size = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > MAX_RESPONSE_BYTES) {
      await reader.cancel();
      throw new Error("provider_response_too_large");
    }
    chunks.push(value);
  }
  return JSON.parse(Buffer.concat(chunks.map((chunk) => Buffer.from(chunk))).toString("utf8"));
}

function plainLearningText(value) {
  return compact(String(value || "")
    .replace(/&lt;[^&]{0,1000}?&gt;/gi, " ")
    .replace(/<[^>]*>/g, " ")
    .replace(/&(?:amp|#38);/gi, "&")
    .replace(/&(?:quot|#34);/gi, '"')
    .replace(/&(?:apos|#39);/gi, "'")
    .replace(/&(?:lt|#60);/gi, "<")
    .replace(/&(?:gt|#62);/gi, ">")
    .replace(/&(?:[a-z][a-z0-9]+|#x?[0-9a-f]+);/gi, " "), 700);
}

function learningTerm(query, options) {
  return compact(options?.canonical_term, 120) || learningDiscoveryQuery(query);
}

function localizedLearningText(value) {
  if (typeof value === "string") return compact(value, 700);
  if (Array.isArray(value)) return compact(value.map(localizedLearningText).filter(Boolean).join(" "), 700);
  if (!value || typeof value !== "object") return "";
  return compact(value.en || Object.values(value).find((item) => typeof item === "string"), 700);
}

function learningTermCoverage(value, targetTerms) {
  const terms = new Set(searchTerms(value));
  return [...targetTerms].filter((target) => (
    terms.has(target)
    || terms.has(`${target}s`)
    || (target.endsWith("s") && terms.has(target.slice(0, -1)))
  )).length;
}

function minimumLearningMatches(targetTerms) {
  return Math.min(2, targetTerms.size);
}

function rankLearningResults(results, term, query) {
  const targetTerms = new Set(searchTerms(term).filter((value) => !ARXIV_STOP_TERMS.has(value)));
  const discoveryTerms = new Set(
    searchTerms(learningDiscoveryQuery(query)).filter((value) => (
      !targetTerms.has(value)
      && ![...targetTerms].some((target) => value === `${target}s` || target === `${value}s`)
    )),
  );
  const minimumMatches = minimumLearningMatches(targetTerms);
  const minimumDiscoveryMatches = minimumLearningMatches(discoveryTerms);
  const normalizedTerm = [...targetTerms].join(" ");
  const providerPriority = { oersi: 30, open_textbook: 28, mit_ocw: 26, wikipedia: 20 };
  const score = (item) => {
    const title = searchTerms(item.title).join(" ");
    const titleCoverage = learningTermCoverage(item.title, targetTerms);
    const bodyCoverage = learningTermCoverage(item.content, targetTerms);
    const discoveryTitleCoverage = learningTermCoverage(item.title, discoveryTerms);
    const discoveryCoverage = learningTermCoverage(`${item.title} ${item.content}`, discoveryTerms);
    return (title.includes(normalizedTerm) ? 200 : 0)
      + titleCoverage * 30
      + bodyCoverage * 5
      + discoveryTitleCoverage * 15
      + discoveryCoverage * 4
      + (providerPriority[item.engine] || 0);
  };
  return results
    .filter((item) => {
      const text = `${item.title} ${item.content}`;
      const targetCoverage = learningTermCoverage(text, targetTerms);
      const discoveryCoverage = learningTermCoverage(text, discoveryTerms);
      const parentTopicTextbook = ["open_textbook", "oersi"].includes(item.engine)
        && learningTermCoverage(item.title, discoveryTerms) > 0;
      return targetCoverage === targetTerms.size
        || (
          targetCoverage >= minimumMatches
          && (item.engine !== "wikipedia" || !discoveryTerms.size || discoveryCoverage > 0)
        )
        || parentTopicTextbook
        || (discoveryTerms.size > 0 && discoveryCoverage >= minimumDiscoveryMatches);
    })
    .sort((left, right) => score(right) - score(left) || left.title.localeCompare(right.title));
}

function mitSearchBody(query, objectType, runSlug = "") {
  const fields = objectType === "resourcefile"
    ? ["content", "title.english^3", "short_description.english^2", "department_name", "resource_type"]
    : ["title.english^3", "short_description.english^2", "full_description.english", "topics", "department_name"];
  const filters = [{ term: { object_type: objectType } }];
  if (runSlug) filters.push({ term: { run_slug: runSlug } });
  return {
    from: 0,
    size: RESULT_LIMIT,
    _source: ["title", "url", "key", "short_description", "resource_type", "run_title", "run_slug", "runs"],
    query: {
      bool: {
        filter: filters,
        should: [
          { match_phrase: { content: { query, boost: 8 } } },
          { multi_match: { query, operator: runSlug ? "or" : "and", minimum_should_match: runSlug ? "50%" : undefined, fields } },
        ],
        minimum_should_match: 1,
      },
    },
    highlight: {
      pre_tags: [""],
      post_tags: [""],
      fields: {
        content: { fragment_size: 320, number_of_fragments: 1 },
        short_description: { fragment_size: 220, number_of_fragments: 1 },
      },
    },
  };
}

async function mitSearch(body, signal) {
  return boundedJson(MIT_OPEN_SEARCH_URL, providerSignal(signal), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

function mitResourceResult(hit) {
  const source = hit?._source;
  const rawPath = compact(source?.url || source?.key, 1_000).replace(/^(?:\.\.\/)+/, "");
  const url = safeUrl(rawPath ? new URL(rawPath, "https://ocw.mit.edu/") : "");
  const title = compact(source?.title || source?.run_title, 500);
  if (!title || !url) return null;
  const highlighted = Object.values(hit?.highlight || {}).flat().join(" ");
  return {
    title,
    url,
    content: plainLearningText(highlighted || source?.short_description),
    engine: "mit_ocw",
  };
}

async function searchMitOpenCourseware(query, signal, options) {
  const term = learningTerm(query, options);
  const branches = await Promise.allSettled([
    mitSearch(mitSearchBody(term, "resourcefile"), signal).then(payload => [payload]),
    mitSearch(mitSearchBody(compact(query, 180), "course"), signal).then(async courses => {
      const courseHits = Array.isArray(courses?.hits?.hits) ? courses.hits.hits : [];
      const runSlugs = [...new Set(courseHits.flatMap((hit) => {
        const source = hit?._source;
        const runs = Array.isArray(source?.runs) ? source.runs : [];
        return [source?.run_slug, ...runs.map((run) => run?.slug)].map((value) => compact(value, 300)).filter(Boolean);
      }))].slice(0, 2);
      const refined = await Promise.allSettled(runSlugs.map((runSlug) => (
        mitSearch(mitSearchBody(term, "resourcefile", runSlug), signal)
      )));
      return refined.flatMap(outcome => outcome.status === "fulfilled" ? [outcome.value] : []);
    }),
  ]);
  if (branches.every(outcome => outcome.status === "rejected")) throw branches[0].reason;
  const hits = branches.flatMap(outcome => outcome.status === "fulfilled" ? outcome.value : []).flatMap((payload) => (
    Array.isArray(payload?.hits?.hits) ? payload.hits.hits : []
  ));
  const seen = new Set();
  return hits.flatMap((hit) => {
    const result = mitResourceResult(hit);
    if (!result || seen.has(result.url)) return [];
    seen.add(result.url);
    return [result];
  }).slice(0, RESULT_LIMIT);
}

function textbookResult(item) {
  const title = compact(item?.title, 500);
  const formats = Array.isArray(item?.formats) ? item.formats : [];
  const formatUrls = formats.map((entry) => safeUrl(entry?.url)).filter(Boolean);
  const url = formatUrls.find((value) => /(?:\.pdf(?:$|[?#])|[?&]type=pdf(?:&|$))/i.test(value))
    || formatUrls[0]
    || safeUrl(item?.url);
  if (!title || !url) return null;
  const parsedUrl = new URL(url);
  if (parsedUrl.pathname === "/" && !parsedUrl.search) return null;
  const subjects = Array.isArray(item?.subjects) ? item.subjects.map((entry) => entry?.name).filter(Boolean) : [];
  return {
    title,
    url,
    content: compact([item?.description, subjects.join(", ")].filter(Boolean).join(" · "), 700),
    engine: "open_textbook",
  };
}

async function searchOpenTextbooks(query, signal, options) {
  const term = learningTerm(query, options);
  const terms = searchTerms(term).filter((value) => value.length >= 4 && !ARXIV_STOP_TERMS.has(value));
  const discoveryTerms = searchTerms(learningDiscoveryQuery(query))
    .filter((value) => (
      value.length >= 4
      && !terms.includes(value)
      && !terms.some((target) => value === `${target}s` || target === `${value}s`)
    ));
  const variants = [...new Set([term, ...terms, ...discoveryTerms])].slice(0, 8);
  const settled = await Promise.allSettled(variants.map((value) => {
    const url = new URL(OPEN_TEXTBOOK_SEARCH_URL);
    url.searchParams.set("q", value);
    url.searchParams.set("language", "eng");
    return boundedJson(url, providerSignal(signal));
  }));
  if (settled.every(outcome => outcome.status === "rejected")) throw settled[0].reason;
  const payloads = settled.flatMap(outcome => outcome.status === "fulfilled" ? [outcome.value] : []);
  const targetTerms = new Set(searchTerms(term));
  const discoveryTermSet = new Set(discoveryTerms);
  const records = new Map();
  for (const payload of payloads) {
    for (const item of Array.isArray(payload?.data) ? payload.data : []) {
      const key = String(item?.id || item?.url || "");
      if (key && !records.has(key)) records.set(key, item);
    }
  }
  const score = (item) => {
    const titleTerms = new Set(searchTerms(item?.title));
    const bodyTerms = new Set(searchTerms(item?.description));
    return [...targetTerms].reduce((total, value) => total + (titleTerms.has(value) ? 10 : 0) + (bodyTerms.has(value) ? 1 : 0), 0)
      + [...discoveryTermSet].reduce((total, value) => total + (titleTerms.has(value) ? 4 : 0) + (bodyTerms.has(value) ? 1 : 0), 0);
  };
  const minimumMatches = minimumLearningMatches(targetTerms);
  const matches = (item) => {
    const recordTerms = new Set(searchTerms([item?.title, item?.description].filter(Boolean).join(" ")));
    return [...targetTerms].filter((value) => recordTerms.has(value)).length;
  };
  const discoveryMatches = (item) => {
    const recordTerms = new Set(searchTerms([item?.title, item?.description].filter(Boolean).join(" ")));
    return [...discoveryTermSet].filter((value) => recordTerms.has(value)).length;
  };
  return [...records.values()]
    .filter((item) => matches(item) >= minimumMatches || discoveryMatches(item) > 0)
    .sort((left, right) => score(right) - score(left) || String(left?.title || "").localeCompare(String(right?.title || "")))
    .flatMap((item) => textbookResult(item) || [])
    .slice(0, RESULT_LIMIT);
}

function oersiResult(item) {
  const title = localizedLearningText(item?.name);
  const description = localizedLearningText(item?.description);
  const languages = Array.isArray(item?.inLanguage) ? item.inLanguage.map((value) => compact(value, 20).toLowerCase()) : [];
  if (languages.length && !languages.some((value) => value === "en" || value.startsWith("en-"))) return null;
  const resourceTypes = (Array.isArray(item?.learningResourceType) ? item.learningResourceType : [])
    .map((value) => localizedLearningText(value?.prefLabel))
    .filter(Boolean);
  if (resourceTypes.length && resourceTypes.every((value) => /^(?:audio|image|video)$/i.test(value))) return null;
  const encodings = Array.isArray(item?.encoding) ? item.encoding : [];
  const directEncoding = encodings.find((value) => {
    const contentUrl = safeUrl(value?.contentUrl);
    const format = compact(value?.encodingFormat, 80).toLowerCase();
    return contentUrl && (format === "application/pdf" || format.startsWith("text/html") || /\.pdf(?:$|[?#])/i.test(contentUrl));
  });
  const url = safeUrl(directEncoding?.contentUrl) || safeUrl(item?.id) || "";
  if (!title || !url) return null;
  const providers = (Array.isArray(item?.mainEntityOfPage) ? item.mainEntityOfPage : [])
    .map((value) => localizedLearningText(value?.provider?.name))
    .filter(Boolean);
  return {
    title,
    url,
    content: compact([
      providers.length ? `Provider: ${[...new Set(providers)].join(", ")}` : "",
      resourceTypes.length ? `Resource type: ${[...new Set(resourceTypes)].join(", ")}` : "",
      description,
    ].filter(Boolean).join(" · "), 700),
    engine: "oersi",
  };
}

async function searchOersi(query, signal, options) {
  const term = learningTerm(query, options);
  const payload = await boundedJson(OERSI_SEARCH_URL, providerSignal(signal), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      size: 16,
      from: 0,
      track_total_hits: false,
      _source: ["name", "description", "id", "mainEntityOfPage.provider.name", "encoding.contentUrl", "encoding.encodingFormat", "learningResourceType.prefLabel", "inLanguage"],
      query: { multi_match: { query: term, fields: ["name^4", "description^2", "keywords"], operator: "and" } },
    }),
  });
  return (Array.isArray(payload?.hits?.hits) ? payload.hits.hits : [])
    .flatMap((hit) => oersiResult(hit?._source) || [])
    .slice(0, RESULT_LIMIT);
}

async function searchWikipedia(query, signal, options) {
  const term = learningTerm(query, options);
  const url = new URL(WIKIPEDIA_SEARCH_URL);
  url.searchParams.set("q", term);
  url.searchParams.set("limit", String(RESULT_LIMIT));
  const payload = await boundedJson(url, providerSignal(signal));
  return (Array.isArray(payload?.pages) ? payload.pages : []).flatMap((item) => {
    const title = compact(item?.title, 500);
    const key = compact(item?.key, 700);
    const pageUrl = safeUrl(key ? `https://en.wikipedia.org/wiki/${encodeURIComponent(key).replace(/%2F/gi, "/")}` : "");
    if (!title || !pageUrl) return [];
    return [{
      title,
      url: pageUrl,
      content: plainLearningText([item?.description, item?.excerpt].filter(Boolean).join(" · ")),
      engine: "wikipedia",
    }];
  });
}

export async function searchLearningResources(query, signal, options = {}) {
  const normalizedQuery = compact(query, 180);
  if (!normalizedQuery) throw new Error("external_search_response_invalid");
  const term = learningTerm(normalizedQuery, options);
  const key = `learning:${term.toLocaleLowerCase()}:${learningDiscoveryQuery(normalizedQuery).toLocaleLowerCase()}`;
  const hit = cached(key);
  if (hit) return { ...hit, cached: true };
  const providers = [
    ["oersi", searchOersi],
    ["mit_ocw", searchMitOpenCourseware],
    ["open_textbook", searchOpenTextbooks],
    ["wikipedia", searchWikipedia],
  ];
  const settled = await Promise.allSettled(providers.map(([, provider]) => (
    provider(normalizedQuery, signal, options)
  )));
  if (signal?.aborted) throw signal.reason || new Error("external_source_fetch_aborted");
  const results = [];
  const unresponsive = [];
  for (const [index, outcome] of settled.entries()) {
    const provider = providers[index][0];
    if (outcome.status === "fulfilled") results.push(...outcome.value);
    else unresponsive.push([provider, "unavailable"]);
  }
  const value = {
    backend: "open_learning",
    results: rankLearningResults(results, term, normalizedQuery),
    unresponsive_engines: unresponsive,
    provider_count: providers.length,
    responsive_provider_count: providers.length - unresponsive.length,
  };
  if (value.responsive_provider_count > 0) remember(key, value);
  return value;
}

function providerSignal(signal) {
  const timeout = AbortSignal.timeout(PROVIDER_TIMEOUT_MS);
  return signal ? AbortSignal.any([signal, timeout]) : timeout;
}

async function searchArxiv(query, signal) {
  const response = await requestJson("/api/arxiv/search", {
    method: "POST",
    body: { query: arxivDiscoveryQuery(query), start: 0 },
    signal: providerSignal(signal),
  });
  if (!response.ok || !Array.isArray(response.data?.results)) throw new Error("provider_unavailable");
  return response.data.results.slice(0, RESULT_LIMIT).map((item) => ({
    title: item.title,
    url: item.abs_url,
    content: [item.authors?.slice(0, 4).join(", "), item.year, item.abstract].filter(Boolean).join(" · "),
    engine: "arxiv",
    doi: item.doi,
    arxiv_id: item.base_id,
    year: item.year,
  }));
}

function openAlexArxivId(item) {
  return normalizeArxiv(item?.ids?.arxiv || item?.primary_location?.landing_page_url || item?.primary_location?.pdf_url);
}

function openAlexResult(item) {
  const doi = normalizeDoi(item?.doi || item?.ids?.doi);
  const arxivId = openAlexArxivId(item);
  const location = safeUrl(item?.primary_location?.landing_page_url || item?.primary_location?.pdf_url);
  const urlValue = arxivId
    ? `https://arxiv.org/abs/${arxivId}`
    : doi
      ? `https://doi.org/${doi}`
      : location;
  const authors = Array.isArray(item?.authorships)
    ? item.authorships.slice(0, 4).map((entry) => compact(entry?.author?.display_name, 120)).filter(Boolean)
    : [];
  return {
    title: item?.title,
    url: urlValue,
    content: [authors.join(", "), item?.publication_year].filter(Boolean).join(" · "),
    engine: "openalex",
    doi,
    arxiv_id: arxivId,
    openalex_id: normalizeOpenAlex(item?.id),
    year: item?.publication_year,
  };
}

async function searchOpenAlex(query, signal) {
  const url = new URL("https://api.openalex.org/works");
  url.searchParams.set("search", query);
  url.searchParams.set("per-page", String(RESULT_LIMIT));
  url.searchParams.set("select", "id,doi,title,publication_year,authorships,primary_location,ids");
  const apiKey = compact(process.env.OPENALEX_API_KEY, 300);
  if (apiKey) url.searchParams.set("api_key", apiKey);
  const payload = await boundedJson(url, providerSignal(signal));
  if (!Array.isArray(payload?.results)) throw new Error("provider_response_invalid");
  return payload.results.map(openAlexResult);
}

export async function searchScholarlyRelations(seed, signal) {
  const openAlexId = normalizeOpenAlex(seed?.openalex_id);
  const references = seed?.direction === "references";
  const backend = references ? "openalex_reference" : "openalex_citation";
  if (!openAlexId) return { backend, results: [], unresponsive_engines: [] };
  const url = new URL("https://api.openalex.org/works");
  url.searchParams.set("filter", `${references ? "cited_by" : "cites"}:${openAlexId}`);
  url.searchParams.set("per-page", references ? "24" : String(Math.min(4, RESULT_LIMIT)));
  if (references) url.searchParams.set("sort", "cited_by_count:desc");
  url.searchParams.set("select", "id,doi,title,publication_year,authorships,primary_location,ids");
  const apiKey = compact(process.env.OPENALEX_API_KEY, 300);
  if (apiKey) url.searchParams.set("api_key", apiKey);
  try {
    const deadline = providerSignal(signal);
    let payload = await boundedJson(url, deadline);
    if (!Array.isArray(payload?.results)) throw new Error("provider_response_invalid");
    // Preprints may omit bibliography metadata present on the journal edition.
    if (references && !payload.results.length && titleIdentity(seed?.title, 1)) {
      const lookup = new URL(url);
      lookup.searchParams.delete("filter");
      lookup.searchParams.delete("sort");
      lookup.searchParams.set("search", compact(seed.title, 500));
      lookup.searchParams.set("per-page", "4");
      const editions = await boundedJson(lookup, deadline);
      const edition = (Array.isArray(editions?.results) ? editions.results : []).find((item) => (
        normalizeOpenAlex(item?.id) && normalizeOpenAlex(item.id) !== openAlexId
        && titleIdentity(item?.title, 1) === titleIdentity(seed.title, 1)
      ));
      if (edition) {
        url.searchParams.set("filter", `cited_by:${normalizeOpenAlex(edition.id)}`);
        payload = await boundedJson(url, deadline);
        if (!Array.isArray(payload?.results)) throw new Error("provider_response_invalid");
      }
    }
    return {
      backend,
      results: mergeScholarlyResults(payload.results.map(openAlexResult)),
      unresponsive_engines: [],
      provider_count: 1,
      responsive_provider_count: 1,
    };
  } catch (error) {
    if (signal?.aborted) throw error;
    return {
      backend,
      results: [],
      unresponsive_engines: [["openalex", "unavailable"]],
      provider_count: 1,
      responsive_provider_count: 0,
    };
  }
}

function crossrefYear(item) {
  for (const field of ["published", "published-print", "published-online", "issued", "created"]) {
    const parts = item?.[field]?.["date-parts"];
    if (Array.isArray(parts) && Array.isArray(parts[0]) && yearValue(parts[0][0])) return parts[0][0];
  }
  return 0;
}

async function searchCrossref(query, signal) {
  const url = new URL("https://api.crossref.org/works");
  url.searchParams.set("query.bibliographic", query);
  url.searchParams.set("rows", String(RESULT_LIMIT));
  url.searchParams.set("select", "DOI,title,author,published,published-print,published-online,issued,created,URL,type,container-title");
  const payload = await boundedJson(url, providerSignal(signal));
  const items = payload?.message?.items;
  if (!Array.isArray(items)) throw new Error("provider_response_invalid");
  return items.map((item) => {
    const doi = normalizeDoi(item?.DOI);
    const authors = Array.isArray(item?.author)
      ? item.author.slice(0, 4).map((author) => compact([author?.given, author?.family].filter(Boolean).join(" "), 120)).filter(Boolean)
      : [];
    const year = crossrefYear(item);
    return {
      title: Array.isArray(item?.title) ? item.title[0] : item?.title,
      url: doi ? `https://doi.org/${doi}` : safeUrl(item?.URL),
      content: [authors.join(", "), year, Array.isArray(item?.["container-title"]) ? item["container-title"][0] : ""].filter(Boolean).join(" · "),
      engine: "crossref",
      doi,
      year,
    };
  });
}

function cached(key) {
  const item = CACHE.get(key);
  if (!item || item.expiresAt <= Date.now()) {
    CACHE.delete(key);
    return null;
  }
  CACHE.delete(key);
  CACHE.set(key, item);
  return structuredClone(item.value);
}

function remember(key, value) {
  CACHE.set(key, { expiresAt: Date.now() + CACHE_TTL_MS, value: structuredClone(value) });
  while (CACHE.size > CACHE_LIMIT) CACHE.delete(CACHE.keys().next().value);
}

export async function searchScholarly(query, signal, options = {}) {
  const normalizedQuery = compact(query, 180);
  if (!normalizedQuery) throw new Error("external_search_response_invalid");
  const discoveryQuery = options.source_strategy === "primary_relation_only" || options.lane === "canonical_identity"
    ? compact(options.canonical_term, 120) || normalizedQuery : normalizedQuery;
  const key = JSON.stringify([normalizedQuery, discoveryQuery]).toLocaleLowerCase();
  const hit = cached(key);
  if (hit) return { ...hit, cached: true };
  const providers = [
    ["arxiv", searchArxiv],
    ["openalex", searchOpenAlex],
    ["crossref", searchCrossref],
  ];
  const settled = await Promise.allSettled(providers.map(([provider, search]) => (
    search(provider === "crossref" ? normalizedQuery : discoveryQuery, signal)
  )));
  if (signal?.aborted) throw signal.reason || new Error("external_source_fetch_aborted");
  const results = [];
  const unresponsive = [];
  for (const [index, outcome] of settled.entries()) {
    const provider = providers[index][0];
    if (outcome.status === "fulfilled") results.push(...outcome.value);
    else unresponsive.push([provider, "unavailable"]);
  }
  const value = {
    backend: "scholarly_registry",
    results: rankScholarlyResults(mergeScholarlyResults(results), discoveryQuery),
    unresponsive_engines: unresponsive,
    provider_count: providers.length,
    responsive_provider_count: providers.length - unresponsive.length,
  };
  if (value.responsive_provider_count > 0) remember(key, value);
  return value;
}
