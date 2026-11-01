from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Final, TypedDict

from paper_agent.models import JsonValue, PageText, scrub_sensitive_text


MAX_EXTERNAL_FRAGMENTS: Final = 512
MAX_EXTERNAL_FRAGMENT_MANIFEST: Final = 128
MAX_FRAGMENT_CHARS: Final = 4_000
MAX_HTML_READING_UNIT_UTF16: Final = 1_500
MAX_FRAGMENT_OVERLAP_CHARS: Final = 240
MAX_FRAGMENT_PREVIEW_CHARS: Final = 128
MAX_FRAGMENT_DISCOVERY_PREVIEW_CHARS: Final = 768
MAX_FRAGMENT_MANIFEST_BYTES: Final = 24 * 1024
MAX_SELECTED_FRAGMENTS: Final = 6
MAX_SELECTED_FRAGMENT_CHARS: Final = 24_000
FRAGMENT_ID_RE: Final = re.compile(r"^fragment-[0-9a-f]{12}$")
QUERY_TOKEN_RE: Final = re.compile(r"[^\W_]+", re.UNICODE)


class ExternalFragmentManifestItem(TypedDict):
    fragment_id: str
    page_start: int
    page_end: int
    char_count: int
    preview: str


class ExternalFragmentCacheItem(TypedDict):
    fragment_id: str
    page_start: int
    page_end: int
    text: str


@dataclass(frozen=True, slots=True)
class ExternalFragment:
    fragment_id: str
    page_start: int
    page_end: int
    text: str


def _fragment_end(text: str, start: int) -> int:
    hard_end = min(len(text), start + MAX_FRAGMENT_CHARS)
    if hard_end == len(text):
        return hard_end
    lower_bound = max(start + (MAX_FRAGMENT_CHARS // 2), hard_end - 600)
    for marker in ("\n\n", "\n", ". ", "; "):
        boundary = text.rfind(marker, lower_bound, hard_end)
        if boundary >= lower_bound:
            return boundary + len(marker)
    return hard_end


def _query_variants(term: str) -> tuple[str, ...]:
    variants = [term]
    if len(term) > 7 and term.endswith("ity"):
        variants.append(term[:-3])
    elif len(term) > 5 and term.endswith("ies"):
        variants.append(f"{term[:-3]}y")
    elif len(term) > 4 and term.endswith("s"):
        variants.append(term[:-1])
    return tuple(dict.fromkeys(variants))


def _preview(
    text: str,
    query_terms: tuple[tuple[str, ...], ...] = (),
    limit: int = MAX_FRAGMENT_PREVIEW_CHARS,
) -> str:
    compact = " ".join(text.split())
    if len(compact) <= limit:
        return compact
    folded = compact.casefold()
    positions: list[int] = []
    for variants in query_terms:
        found = [folded.find(variant) for variant in variants if folded.find(variant) >= 0]
        if found:
            positions.append(min(found))
    if positions:
        # Keep native section identity visible even when query hits occur later.
        prefix_chars = limit - min(48, max(8, limit // 2))
        separator = " ... "
        width = limit - prefix_chars - len(separator)
        position = min((item for item in positions if item >= prefix_chars), default=max(positions))
        start = max(0, min(position - (width // 2), len(compact) - width))
        if start + width <= prefix_chars:
            start = len(compact) - width
        return compact[:prefix_chars] + separator + compact[start : start + width].strip()
    start_chars = min(max(1, limit - 96), max(1, limit - 12))
    middle_chars = min(16, max(1, (limit - start_chars - 10) // 3))
    end_chars = limit - start_chars - middle_chars - 10
    middle_start = max(0, (len(compact) // 2) - (middle_chars // 2))
    return " ... ".join(
        (
            compact[:start_chars],
            compact[middle_start : middle_start + middle_chars],
            compact[-end_chars:],
        )
    )


def build_external_fragments(pages: tuple[PageText, ...]) -> tuple[ExternalFragment, ...]:
    fragments: list[ExternalFragment] = []
    for page in pages:
        text = scrub_sensitive_text(page.text.strip())
        start = 0
        while text and start < len(text) and len(fragments) < MAX_EXTERNAL_FRAGMENTS:
            end = _fragment_end(text, start)
            fragment_text = text[start:end].strip()
            if fragment_text:
                ordinal = len(fragments)
                identity = f"v1\0{ordinal}\0{page.page}\0{fragment_text}".encode("utf-8")
                fragments.append(
                    ExternalFragment(
                        fragment_id=f"fragment-{hashlib.sha256(identity).hexdigest()[:12]}",
                        page_start=page.page,
                        page_end=page.page,
                        text=fragment_text,
                    )
                )
            if end >= len(text):
                break
            start = max(start + 1, end - MAX_FRAGMENT_OVERLAP_CHARS)
        if len(fragments) >= MAX_EXTERNAL_FRAGMENTS:
            break
    return tuple(fragments)


def build_external_html_fragments(sections: tuple[tuple[str, str], ...]) -> tuple[ExternalFragment, ...]:
    fragments: list[ExternalFragment] = []
    page_prefix = "[Page 1]\n"
    # Six section-local groups still fit the existing excerpt budget, including separators.
    group_limit = min(MAX_FRAGMENT_CHARS + len(page_prefix),
                      (MAX_SELECTED_FRAGMENT_CHARS - 2 * (MAX_SELECTED_FRAGMENTS - 1)) // MAX_SELECTED_FRAGMENTS)
    for section_index, (heading, body) in enumerate(sections):
        heading = " ".join(scrub_sensitive_text(heading).split())
        text = " ".join(scrub_sensitive_text(body).split())
        prefix = heading + "\n" if heading and text else heading
        header_width = len((page_prefix + prefix).encode("utf-16-le")) // 2
        room = MAX_HTML_READING_UNIT_UTF16 - header_width
        if room < 0 or (text and room < 1):
            raise ValueError("external_source_html_heading_too_long")
        start = 0
        while (heading or text) and len(fragments) < MAX_EXTERNAL_FRAGMENTS:
            units: list[str] = []
            group_width = 0
            while True:
                separator_width = 2 if units else 0
                room = min(MAX_HTML_READING_UNIT_UTF16,
                           group_limit - group_width - separator_width) - header_width
                end, width = start, 0
                while end < len(text):
                    size = 2 if ord(text[end]) > 0xFFFF else 1
                    if width + size > room:
                        break
                    width += size
                    end += 1
                if room < 0 or (end == start and start < len(text)):
                    if not units:
                        raise ValueError("external_source_html_heading_too_long")
                    break
                if end < len(text):
                    boundary = text.rfind(" ", start + (end - start) // 2, end)
                    if boundary > start:
                        end = boundary
                unit = page_prefix + prefix + text[start:end].strip()
                units.append(unit)
                group_width += separator_width + len(unit.encode("utf-16-le")) // 2
                start = end + (end < len(text) and text[end] == " ")
                if start >= len(text):
                    break
            # Internal page markers keep exact heading-bearing passages separate;
            # the native fragment id and range bind the complete adjacent group.
            fragment_text = "\n\n".join(units)[len(page_prefix):]
            identity = f"html-v3\0{section_index}\0{len(fragments)}\0{1}\0{fragment_text}".encode("utf-8")
            fragments.append(ExternalFragment(f"fragment-{hashlib.sha256(identity).hexdigest()[:12]}",
                                              1, 1, fragment_text))
            if start >= len(text):
                break
        if len(fragments) >= MAX_EXTERNAL_FRAGMENTS:
            break
    return tuple(fragments)


def _stratified_indexes(count: int, limit: int) -> list[int]:
    if count <= limit:
        return list(range(count))
    return [round(index * (count - 1) / (limit - 1)) for index in range(limit)]


def _manifest_indexes(
    fragments: tuple[ExternalFragment, ...],
    query: str,
) -> list[int]:
    limit = min(len(fragments), MAX_EXTERNAL_FRAGMENT_MANIFEST)
    if limit == 0:
        return []
    normalized_query = " ".join(query.casefold().split())
    terms = list(dict.fromkeys(
        token for token in QUERY_TOKEN_RE.findall(normalized_query) if len(token) > 1
    ))
    if not terms:
        return _stratified_indexes(len(fragments), limit)
    acronym = "".join(term[0] for term in terms if term[0].isascii() and term[0].isalnum())
    term_variants = tuple(_query_variants(term) for term in terms)
    texts = [" ".join(fragment.text.casefold().split()) for fragment in fragments]
    counts_by_fragment = [
        [max(text.count(variant) for variant in variants) for variants in term_variants]
        for text in texts
    ]
    document_frequencies = [
        sum(counts[term_index] > 0 for counts in counts_by_fragment)
        for term_index in range(len(term_variants))
    ]
    scores: list[tuple[int, int, int, int, int]] = []
    for index, (text, term_counts) in enumerate(zip(texts, counts_by_fragment, strict=True)):
        coverage = sum(count > 0 for count in term_counts)
        rarity = sum(
            (len(fragments) * 1_000) // frequency
            for count, frequency in zip(term_counts, document_frequencies, strict=True)
            if count > 0 and frequency > 0
        )
        phrase_or_acronym = int(bool(
            (normalized_query and normalized_query in text)
            or (len(acronym) > 1 and re.search(rf"\b{re.escape(acronym)}\b", text))
        ))
        scores.append((rarity, coverage, phrase_or_acronym, sum(min(count, 3) for count in term_counts), index))
    ranked = sorted(scores, key=lambda item: (-item[0], -item[1], -item[2], -item[3], item[4]))
    selected: list[int] = []
    observed: set[int] = set()
    for _rarity, coverage, _phrase_or_acronym, _frequency, index in ranked:
        if coverage <= 0:
            break
        observed.add(index)
        selected.append(index)
        if len(selected) >= limit:
            return selected
    for _rarity, coverage, _phrase_or_acronym, _frequency, index in ranked:
        if coverage <= 0:
            break
        for candidate in (index - 1, index + 1):
            if candidate < 0 or candidate >= len(fragments) or candidate in observed:
                continue
            observed.add(candidate)
            selected.append(candidate)
            if len(selected) >= limit:
                return selected
    for index in _stratified_indexes(len(fragments), limit):
        if index in observed:
            continue
        selected.append(index)
        if len(selected) >= limit:
            break
    return selected


def external_fragment_manifest(
    fragments: tuple[ExternalFragment, ...],
    query: str = "",
) -> list[ExternalFragmentManifestItem]:
    query_terms = tuple(
        _query_variants(token)
        for token in dict.fromkeys(QUERY_TOKEN_RE.findall(" ".join(query.casefold().split())))
        if len(token) > 1
    )
    selected = [fragments[index] for index in _manifest_indexes(fragments, query)]

    def render(limit: int) -> list[ExternalFragmentManifestItem]:
        return [{
            "fragment_id": fragment.fragment_id,
            "page_start": fragment.page_start,
            "page_end": fragment.page_end,
            "char_count": len(fragment.text),
            "preview": _preview(fragment.text, query_terms, limit),
        } for fragment in selected]

    def fits(manifest: list[ExternalFragmentManifestItem]) -> bool:
        encoded = json.dumps(manifest, ensure_ascii=False, separators=(",", ":"))
        return max(len(encoded.encode("utf-8")), len(encoded.encode("utf-16-le")) // 2) <= MAX_FRAGMENT_MANIFEST_BYTES

    # Keep all selected identities and spend the bounded discovery budget on
    # original context, leaving room for source-bound navigation history.
    low, high = 16, MAX_FRAGMENT_DISCOVERY_PREVIEW_CHARS
    best = render(low)
    while low <= high:
        middle = (low + high) // 2
        candidate = render(middle)
        if fits(candidate):
            best, low = candidate, middle + 1
        else:
            high = middle - 1
    return best


def external_fragments_to_cache(
    fragments: tuple[ExternalFragment, ...],
) -> list[ExternalFragmentCacheItem]:
    return [
        {
            "fragment_id": fragment.fragment_id,
            "page_start": fragment.page_start,
            "page_end": fragment.page_end,
            "text": fragment.text,
        }
        for fragment in fragments
    ]


def external_fragments_from_cache(value: JsonValue) -> tuple[ExternalFragment, ...] | None:
    if not isinstance(value, list) or len(value) > MAX_EXTERNAL_FRAGMENTS:
        return None
    fragments: list[ExternalFragment] = []
    observed: set[str] = set()
    for item in value:
        if not isinstance(item, dict):
            return None
        fragment_id = item.get("fragment_id")
        page_start = item.get("page_start")
        page_end = item.get("page_end")
        text = item.get("text")
        if (
            not isinstance(fragment_id, str)
            or FRAGMENT_ID_RE.fullmatch(fragment_id) is None
            or fragment_id in observed
            or not isinstance(page_start, int)
            or not isinstance(page_end, int)
            or page_start < 1
            or page_end < page_start
            or not isinstance(text, str)
            or not text
            or len(text) > MAX_FRAGMENT_CHARS
        ):
            return None
        observed.add(fragment_id)
        fragments.append(ExternalFragment(fragment_id, page_start, page_end, scrub_sensitive_text(text)))
    return tuple(fragments)


def selected_external_fragment_excerpt(
    fragments: tuple[ExternalFragment, ...],
    fragment_ids: tuple[str, ...] | list[str],
) -> str:
    if (
        not fragment_ids
        or len(fragment_ids) > MAX_SELECTED_FRAGMENTS
        or len(set(fragment_ids)) != len(fragment_ids)
        or any(FRAGMENT_ID_RE.fullmatch(fragment_id) is None for fragment_id in fragment_ids)
    ):
        raise ValueError("external_source_fragment_selection_invalid")
    by_id = {fragment.fragment_id: fragment for fragment in fragments}
    if any(fragment_id not in by_id for fragment_id in fragment_ids):
        raise ValueError("external_source_fragment_unknown")
    parts = [
        f"[Page {by_id[fragment_id].page_start}]\n{by_id[fragment_id].text}"
        for fragment_id in fragment_ids
    ]
    excerpt = "\n\n".join(parts)
    if len(excerpt) > MAX_SELECTED_FRAGMENT_CHARS:
        raise ValueError("external_source_fragment_selection_invalid")
    return excerpt


def selected_external_fragment_spans(
    fragments: tuple[ExternalFragment, ...],
    fragment_ids: tuple[str, ...] | list[str],
) -> list[dict[str, object]]:
    selected_external_fragment_excerpt(fragments, fragment_ids)
    by_id = {fragment.fragment_id: fragment for fragment in fragments}
    spans: list[dict[str, object]] = []
    offset = 0
    for fragment_id in fragment_ids:
        fragment = by_id[fragment_id]
        end = offset + len(f"[Page {fragment.page_start}]\n{fragment.text}")
        spans.append({"fragment_id": fragment_id, "start": offset, "end": end,
                      "offset_unit": "codepoint", "page_start": fragment.page_start,
                      "page_end": fragment.page_end})
        offset = end + 2
    return spans
