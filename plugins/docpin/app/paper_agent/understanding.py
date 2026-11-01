from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Final

from paper_agent.models import DocumentBlock, MAX_UNDERSTANDING_ITEMS, MAX_UNDERSTANDING_TEXT, PageText, PaperUnderstanding

DATE_RE: Final = re.compile(r"\b(?:19|20)\d{2}(?:[-./]\d{1,2}(?:[-./]\d{1,2})?)?\b")
SPACE_RE: Final = re.compile(r"\s+")
SENTENCE_RE: Final = re.compile(r"(?<=[.!?。．다요음함됨니다])\s+")

SECTION_CUES: Final = (
    "TL;DR",
    "Abstract",
    "Introduction",
    "Scope",
    "Verification strategy",
    "Execution strategy",
    "Dependency matrix",
    "Acceptance criteria",
    "Final verification wave",
    "Success criteria",
    "References",
)

POINT_CUES: Final = (
    "얻게 되는 것",
    "이 접근 방식을 택한 이유",
    "수행하지 않을 것",
    "반드시 포함해야 함",
    "반드시 포함해서는 안 됨",
    "Verification strategy",
    "Execution strategy",
    "Acceptance criteria",
    "Pass condition",
    "Success criteria",
)


def build_understanding(
    source_name: str,
    parser: str = "pdfjs_cache",
    pages: tuple[PageText, ...] = (),
    blocks: tuple[DocumentBlock, ...] = (),
) -> PaperUnderstanding:
    text = clean_text(" ".join(page.text for page in pages[:20]))
    title, title_source = extract_title(source_name, text, blocks, parser)
    outline = extract_structural_outline(blocks) or extract_outline(text)
    method = understanding_method(parser, blocks)
    return PaperUnderstanding(
        method=method,
        title=title,
        dates=tuple(first_unique(DATE_RE.findall(text), MAX_UNDERSTANDING_ITEMS)),
        outline=tuple(outline),
        key_points=tuple(extract_key_points(text)),
        limitations=limitations_for(method),
        title_source=title_source,
    )


def clean_text(text: str) -> str:
    return SPACE_RE.sub(" ", text).strip()


def understanding_method(parser: str, blocks: tuple[DocumentBlock, ...]) -> str:
    if parser.startswith("docling_"):
        if any(block.label in {"title", "section_header", "caption", "table", "picture"} for block in blocks):
            return "docling_structure_v1"
        return "docling_text_v1"
    return "pdfjs_text_v1"


def limitations_for(method: str) -> tuple[str, ...]:
    if method == "docling_structure_v1":
        return ("bounded_docling_structure", "context_packet_only", "no_llm_semantic_memory")
    if method == "docling_text_v1":
        return ("bounded_docling_text", "context_packet_only", "no_llm_semantic_memory")
    return ("bounded_pdfjs_text", "context_packet_only", "no_llm_semantic_memory")


def extract_title(
    source_name: str,
    text: str,
    blocks: tuple[DocumentBlock, ...] = (),
    parser: str = "pdfjs_cache",
) -> tuple[str, str]:
    title_prefix = "docling"
    candidate, explicit = _layout_title_candidates(
        (
            block.label,
            block.text_preview or block.text,
            block.page,
            block.bbox,
            index,
        )
        for index, block in enumerate(blocks)
    )
    if candidate:
        return limit_text(candidate), f"{title_prefix}_{'title' if explicit else 'layout_title'}"
    cleaned_name = source_name.rsplit(".", 1)[0].strip()
    if cleaned_name:
        return limit_text(cleaned_name), "filename_fallback"
    return limit_text(text.split("·", 1)[0].strip()), "text_fallback"


def extract_title_from_structure(structure: object) -> str:
    if not isinstance(structure, dict):
        return ""
    nodes = structure.get("nodes")
    if not isinstance(nodes, list):
        return ""

    def candidates() -> Iterable[tuple[str, str, int, tuple[float, ...], int]]:
        for index, node in enumerate(nodes):
            if not isinstance(node, dict):
                continue
            pages = node.get("pages")
            page = pages[0] if isinstance(pages, list) and pages and isinstance(pages[0], int) else node.get("page")
            bbox = node.get("bbox")
            coordinates = tuple(
                float(bbox[key])
                for key in ("l", "t", "r", "b")
                if isinstance(bbox, dict) and isinstance(bbox.get(key), int | float)
            )
            yield (
                str(node.get("label") or ""),
                str(node.get("text") or node.get("text_preview") or ""),
                page if isinstance(page, int) and not isinstance(page, bool) else 0,
                coordinates,
                index,
            )

    title, _explicit = _layout_title_candidates(candidates())
    return limit_text(title) if title else ""


def _layout_title_candidates(
    candidates: Iterable[tuple[str, str, int, tuple[float, ...], int]],
) -> tuple[str, bool]:
    explicit: list[tuple[str, float, float, int]] = []
    headings: list[tuple[str, float, float, int]] = []
    for label, raw_text, page, bbox, index in candidates:
        text = clean_text(raw_text)
        if not text or page != 1 or label not in {"title", "section_header"}:
            continue
        width = abs(bbox[2] - bbox[0]) if len(bbox) == 4 else 0.0
        height = abs(bbox[3] - bbox[1]) if len(bbox) == 4 else 0.0
        target = explicit if label == "title" else headings
        target.append((text, height, width, index))
    pool = explicit or headings
    if not pool:
        return "", False
    selected = max(pool, key=lambda item: (item[1], item[2], -item[3]))
    return selected[0], bool(explicit)


def extract_structural_outline(blocks: tuple[DocumentBlock, ...]) -> list[str]:
    outline: list[str] = []
    for block in blocks:
        if block.label != "section_header":
            continue
        candidate = limit_text(block.text_preview)
        if candidate and candidate.lower() not in {"references", "bibliography"}:
            add_unique(outline, candidate)
        if len(outline) >= MAX_UNDERSTANDING_ITEMS:
            break
    return outline


def extract_outline(text: str) -> list[str]:
    outline: list[str] = []
    for cue in SECTION_CUES:
        if cue in text:
            outline.append(cue)
        if len(outline) >= MAX_UNDERSTANDING_ITEMS:
            return outline
    for sentence in SENTENCE_RE.split(text):
        candidate = limit_text(sentence)
        if 12 <= len(candidate) <= 90 and candidate not in outline:
            outline.append(candidate)
        if len(outline) >= MAX_UNDERSTANDING_ITEMS:
            break
    return outline


def extract_key_points(text: str) -> list[str]:
    points: list[str] = []
    for cue in POINT_CUES:
        index = text.find(cue)
        if index < 0:
            continue
        add_unique(points, limit_text(text[index : index + MAX_UNDERSTANDING_TEXT]))
        if len(points) >= MAX_UNDERSTANDING_ITEMS:
            return points
    for sentence in SENTENCE_RE.split(text):
        candidate = limit_text(sentence)
        if len(candidate) >= 40:
            add_unique(points, candidate)
        if len(points) >= MAX_UNDERSTANDING_ITEMS:
            break
    return points


def add_unique(items: list[str], value: str) -> None:
    if value and value not in items:
        items.append(value)


def first_unique(values: list[str], limit: int) -> list[str]:
    results: list[str] = []
    for value in values:
        add_unique(results, value)
        if len(results) >= limit:
            break
    return results


def limit_text(text: str) -> str:
    text = clean_text(text)
    if len(text) <= MAX_UNDERSTANDING_TEXT:
        return text
    return text[: MAX_UNDERSTANDING_TEXT - 1].rstrip() + "…"
