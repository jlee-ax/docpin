"""Bounded literal discovery over the existing PDF.js text cache; no semantic ranking."""
from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left
from collections.abc import Iterator
from typing import NotRequired, TypedDict


class PageText(TypedDict):
    page: int
    text: str
    text_truncated: NotRequired[bool]
    source_text_version: NotRequired[str]


class PageMatches(TypedDict):
    page: int
    counts: list[int]


class SearchSnippet(TypedDict):
    page: int
    query: str
    text: str
    start: int
    end: int
    range: dict[str, str]
    match_range: NotRequired[dict[str, str]]
    match_kind: NotRequired[str]
    matched_terms: NotRequired[list[str]]
    boundary: str


class SearchOverview(TypedDict):
    queries: list[str]
    scope: str
    pages_scanned: int
    page_count: int
    complete: bool
    page_counts: list[PageMatches]
    total_matches: list[int]
    matched_page_count: int
    snippets: list[SearchSnippet]
    snippets_truncated: bool


CJK = r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]"
CJK_GAP = re.compile(rf"({CJK}) (?={CJK}|[,;:!?])")
PRESENTATION = re.compile(r"[\uFB00-\uFB06\uFF01-\uFF5E]")
FOLD_CHUNKS = re.compile(r"[\x00-\x7f]+(?=[\x00-\x7f])|.", re.DOTALL)


def source_text_version(text: str) -> str:
    raw = text.encode("utf-16-le")
    hash_value = 2166136261
    for index in range(0, len(raw), 2):
        hash_value = ((hash_value ^ (raw[index] | raw[index + 1] << 8)) * 16777619) & 0xffffffff
    return f"{hash_value:x}"


def source_anchor(page: int, text: str, start: int, end: int) -> dict[str, str]:
    return {"anchor": f"p{page}-{source_text_version(text)}-a{start}-{end}"}


def search_text_map(raw: str) -> tuple[str, list[int], list[int]]:
    """Return normalized discovery text and reversible original codepoint offsets."""
    text = fold_text(raw)
    # Ordinary ASCII/NFC pages need no per-character normalization or cluster objects.
    if raw.isascii() or (len(text) == len(raw) and unicodedata.is_normalized("NFC", raw)
                        and not any(unicodedata.combining(char) for char in raw)):
        starts, ends = list(range(len(raw))), list(range(1, len(raw) + 1))
    else:
        chunks: list[tuple[int, str]] = []
        # Leave each ASCII run's last character available for a following combining mark.
        for match in FOLD_CHUNKS.finditer(raw):
            index, char = match.start(), match[0]
            if chunks and len(char) == 1 and (unicodedata.combining(char) or (
                    "\u1160" <= char <= "\u11ff"
                    and len(unicodedata.normalize("NFC", chunks[-1][1] + char))
                    < len(unicodedata.normalize("NFC", chunks[-1][1])) + 1)):
                start, previous = chunks[-1]
                chunks[-1] = (start, previous + char)
            else:
                chunks.append((index, char))
        text_parts, starts, ends = [], [], []
        for start, chunk in chunks:
            if chunk.isascii():
                text = chunk.lower()
                starts.extend(range(start, start + len(chunk)))
                ends.extend(range(start + 1, start + len(chunk) + 1))
            else:
                text = PRESENTATION.sub(lambda match: unicodedata.normalize("NFKC", match[0]),
                                        unicodedata.normalize("NFC", chunk)).lower()
                starts.extend([start] * len(text))
                ends.extend([start + len(chunk)] * len(text))
            text_parts.append(text)
        text = "".join(text_parts)

    def replace(pattern: str, replacement: str) -> None:
        nonlocal text, starts, ends
        parts, new_starts, new_ends, cursor = [], [], [], 0
        for match in re.finditer(pattern, text):
            first, last = match.span()
            if text[first:last] == replacement:
                continue
            parts.extend((text[cursor:first], replacement))
            new_starts.extend(starts[cursor:first])
            new_ends.extend(ends[cursor:first])
            new_starts.extend([starts[first]] * len(replacement))
            new_ends.extend([ends[last - 1]] * len(replacement))
            cursor = last
        if not parts:
            return
        parts.append(text[cursor:])
        new_starts.extend(starts[cursor:])
        new_ends.extend(ends[cursor:])
        text, starts, ends = "".join(parts), new_starts, new_ends

    if "-" in text and "\n" in text:
        replace(r"(?<=[^\W\d_])-\s*\n\s*(?=[^\W\d_])", "")
    replace(r"\s+", " ")
    if not text.isascii():
        replace(rf"(?<={CJK}) (?={CJK}|[,;:!?])", "")
    replace(r"^ +| +$", "")
    return text, starts, ends


def literal_pattern(query: str) -> re.Pattern[str]:
    term, _, _ = search_text_map(query)
    if not term:
        raise ValueError("empty_literal_query")
    cjk = CJK
    term = re.sub(rf"(?<={cjk})\s+(?={cjk})", "", term)
    parts = [r"\s+" if char == " " else re.escape(char) for char in term]
    pattern = "".join(part + (r"\s*" if index + 1 < len(term) and re.fullmatch(cjk, term[index]) and re.fullmatch(cjk, term[index + 1]) else "") for index, part in enumerate(parts))
    return re.compile((r"(?<!\w)" if term[0].isalnum() and not re.fullmatch(cjk, term[0]) else "") + pattern
                      + (r"(?!\w)" if term[-1].isalnum() and not re.fullmatch(cjk, term[-1]) else ""))


def fold_text(raw: str) -> str:
    if raw.isascii():
        return raw.lower()
    text = unicodedata.normalize("NFC", raw)
    text = PRESENTATION.sub(lambda m: unicodedata.normalize("NFKC", m[0]), text)
    # Match JS per-grapheme lowercasing rather than context-sensitive final sigma.
    return text.replace("\u03a3", "\u03c3").lower()


def search_text(raw: str) -> str:
    text = fold_text(raw)
    if "-" in text and "\n" in text:
        text = re.sub(r"(?<=[^\W\d_])-\s*\n\s*(?=[^\W\d_])", "", text)
    text = " ".join(text.split())
    return text if text.isascii() else CJK_GAP.sub(r"\1", text)


def literal_spans(text: str, term: str) -> Iterator[tuple[int, int]]:
    """Match already-normalized text with the literal pattern's word boundaries."""
    if not term:
        raise ValueError("empty_literal_query")
    escaped = re.escape(term)
    # Check the left boundary after the literal so the regex retains its fast prefix scan.
    left = rf"(?<!\w{escaped})" if term[0].isalnum() and not re.fullmatch(CJK, term[0]) else ""
    right = r"(?!\w)" if term[-1].isalnum() and not re.fullmatch(CJK, term[-1]) else ""
    return map(re.Match.span, re.finditer(escaped + left + right, text))


def quick_search_overview(pages: list[PageText], queries: list[str], page_count: int,
                          selected_pages: list[int], *, discovery: bool = False) -> SearchOverview:
    terms = [search_text_map(query)[0] for query in queries]
    if any(not term for term in terms):
        raise ValueError("empty_literal_query")
    tokens = [list(dict.fromkeys(re.findall(r"[^\W_]{2,}", search_text(query))))[:8]
              for query in queries] if discovery else []
    frequencies = [{term:0 for term in query_tokens} for query_tokens in tokens]
    candidate_windows = [[] for _ in queries]
    totals, counts, windows, scanned_pages = [0] * len(queries), [], [], []
    by_page = {page["page"]:page for page in pages}
    for page in sorted(pages, key=lambda item: item["page"]):
        if selected_pages and page["page"] not in selected_pages:
            continue
        scanned_pages.append(page)
        text = search_text(page["text"])
        page_counts, page_windows = [0] * len(queries), []
        for index, term in enumerate(terms):
            previous_end, term_windows = -1, 0
            for first, last in literal_spans(text, term):
                page_counts[index] += 1
                if first < previous_end or term_windows >= 8 // len(terms):
                    continue
                start, end = max(0,first-180), min(len(text),last+340)
                page_windows.append({"page":page["page"],"query":queries[index],
                    "start":start,"end":end,"match_start":first,"match_end":last})
                previous_end, term_windows = end, term_windows + 1
        totals = [a+b for a,b in zip(totals,page_counts)]
        if any(page_counts):
            counts.append({"page":page["page"],"counts":page_counts})
            windows.append(page_windows)
        page_hits = {}
        for index, query_tokens in enumerate(tokens):
            if len(query_tokens) < 2 or totals[index]:
                continue
            for term in query_tokens:
                if term not in page_hits:
                    page_hits[term] = list(literal_spans(text, term))
            hits = {term:page_hits[term] for term in query_tokens}
            for term, spans in hits.items():
                frequencies[index][term] += bool(spans)
            previous_end, candidates = -1, []
            for first,last in sorted(span for spans in hits.values() for span in spans):
                if first < previous_end:
                    continue
                start,end = max(0,first-180),min(len(text),last+340)
                matched = []
                for term, spans in hits.items():
                    position = bisect_left(spans, (start,))
                    if position < len(spans) and spans[position][0] < end:
                        matched.append(term)
                candidates.append({"page":page["page"],"query":queries[index],"start":start,"end":end,
                    "match_start":first,"match_end":last,"match_kind":"token_candidate","matched_terms":matched})
                previous_end = end
            # Bound retained candidates per page without retaining per-character maps.
            candidates.sort(key=lambda item:(-len(item["matched_terms"]),item["start"]))
            candidate_windows[index].extend(candidates[:8])

    candidate_pages: set[int] = set()
    for index,candidates in enumerate(candidate_windows):
        if totals[index]:
            continue
        candidates.sort(key=lambda item:(-sum(1/frequencies[index][term] for term in item["matched_terms"]),
                                         item["page"],item["start"]))
        selected = candidates[:16]
        candidate_pages.update(item["page"] for item in selected)
        windows.append(selected)
    streams = [[] for _ in queries]
    for depth in range(16):
        for page_windows in windows:
            for index,term in enumerate(queries):
                matches = [item for item in page_windows if item["query"] == term]
                if depth < len(matches):
                    streams[index].append(matches[depth])

    # Build reversible maps only for the bounded excerpts actually returned.
    maps, snippets, budget = {}, [], 8000
    mapped_windows = 0
    for depth in range(max((len(stream) for stream in streams),default=0)):
        if budget < 100 or mapped_windows >= 32:
            break
        for stream in streams:
            if depth >= len(stream) or len(snippets) >= 32 or budget < 100 or mapped_windows >= 32:
                continue
            item = stream[depth]
            page = by_page[item["page"]]
            mapped_windows += 1
            if page["page"] not in maps:
                if len(maps) >= 8:
                    maps.pop(next(iter(maps)))
                normalized, starts, ends = search_text_map(page["text"])
                offsets = range(len(page["text"]) + 1)
                if re.search(r"[\U00010000-\U0010ffff]", page["text"]):
                    offsets = [0]
                    for char in page["text"]:
                        offsets.append(offsets[-1] + (2 if ord(char)>0xffff else 1))
                maps[page["page"]] = starts,ends,offsets,page.get("source_text_version") or source_text_version(page["text"])
            starts,ends,offsets,version = maps[page["page"]]
            start,end = starts[item["start"]],ends[item["end"]-1]
            excerpt = page["text"][start:end]
            if len(excerpt) > budget:
                continue
            start16,end16 = offsets[start],offsets[end]
            match_start,match_end = offsets[starts[item["match_start"]]],offsets[ends[item["match_end"]-1]]
            snippets.append({"page":page["page"],"query":item["query"],"text":excerpt,
                "start":start16,"end":end16,"boundary":"excerpt",
                "range":{"anchor":f"p{page['page']}-{version}-a{start16}-{end16}"},
                **({"match_range":{"anchor":f"p{page['page']}-{version}-a{match_start}-{match_end}"}} if "match_kind" not in item else {}),
                **({key:item[key] for key in ("match_kind","matched_terms")} if "match_kind" in item else {})})
            budget -= len(excerpt)
    return {"queries":queries,"scope":"pages" if selected_pages else "document",
        **({"candidate_pages":sorted(candidate_pages),"discovery":"lexical_candidates_not_semantic_coverage"} if discovery else {}),
        "pages_scanned":len(scanned_pages),"page_count":page_count,
        "complete":page_count>0 and len(scanned_pages)==(len(set(selected_pages)) if selected_pages else page_count)
            and all(page["text"].strip() and not page.get("text_truncated") for page in scanned_pages),
        "page_counts":counts[:100],"total_matches":totals,"matched_page_count":len(counts),
        "snippets":snippets,"snippets_truncated":len(snippets)<sum(len(items) for items in windows) or sum(totals)>len(snippets)}
