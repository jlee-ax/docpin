from __future__ import annotations

from typing import Final

from paper_agent.full_structure import normalize_docling_structure
from paper_agent.models import DocumentBlock, MAX_PDF_PAGES, MAX_PREVIEW_CHARS, PageText, ParsedDocument
from paper_agent.structure_normalize import picture_description_text

MAX_DOCLING_PAGES: Final = MAX_PDF_PAGES
MAX_DOCLING_PAGE_CHARS: Final = 20_000
MAX_DOCLING_DOCUMENT_CHARS: Final = 1_000_000


def parsed_document_from_docling(value: dict[str, object], parser_id: str = "docling_v1") -> ParsedDocument | None:
    document = value.get("document")
    if not isinstance(document, dict):
        return None
    json_content = document.get("json_content")
    if not isinstance(json_content, dict):
        return None
    texts = json_content.get("texts")
    if not isinstance(texts, list):
        return None
    builder = DoclingDocumentBuilder(parser_id)
    for item in texts:
        if isinstance(item, dict):
            builder.append_block(item.get("label"), item.get("text"), item.get("prov"), item.get("self_ref"))
    for item in list_items(json_content.get("tables")):
        builder.append_block("table", table_text(item), item.get("prov"), item.get("self_ref"))
    for item in list_items(json_content.get("pictures")):
        builder.append_block("picture", picture_text(item), item.get("prov"), item.get("self_ref"))
    return builder.document(normalize_docling_structure(json_content, parser_id))


class DoclingDocumentBuilder:
    def __init__(self, parser_id: str = "docling_v1") -> None:
        self.parser_id = parser_id
        self.page_parts: dict[int, list[str]] = {}
        self.blocks: list[DocumentBlock] = []
        self.document_chars = 0
        self.truncated = False

    def append_block(self, raw_label: object, raw_text: object, raw_prov: object, raw_ref: object) -> None:
        if not isinstance(raw_text, str) or not raw_text.strip() or not isinstance(raw_prov, list):
            return
        page = first_page(raw_prov)
        if page is None or page > MAX_DOCLING_PAGES:
            self.truncated = True
            return
        piece = self.capped_piece(raw_text)
        if not piece:
            return
        bucket = self.page_parts.setdefault(page, [])
        page_piece = self.capped_page_piece(bucket, piece)
        if not page_piece:
            return
        bucket.append(page_piece)
        self.blocks.append(
            DocumentBlock(
                label=normalized_label(raw_label),
                page=page,
                text_preview=page_piece[:MAX_PREVIEW_CHARS],
                text=page_piece,
                bbox=first_bbox(raw_prov),
                self_ref=safe_self_ref(raw_ref),
            )
        )

    def capped_piece(self, raw_text: str) -> str:
        available = max(0, min(len(raw_text), MAX_DOCLING_DOCUMENT_CHARS - self.document_chars))
        if available < len(raw_text):
            self.truncated = True
        if available <= 0:
            self.truncated = True
            return ""
        piece = raw_text[:available].strip()
        self.document_chars += len(piece)
        return piece

    def capped_page_piece(self, bucket: list[str], piece: str) -> str:
        current_chars = sum(len(part) for part in bucket)
        if current_chars + len(piece) <= MAX_DOCLING_PAGE_CHARS:
            return piece
        self.truncated = True
        return piece[: max(0, MAX_DOCLING_PAGE_CHARS - current_chars)].strip()

    def document(self, full_structure: dict[str, object] | None = None) -> ParsedDocument | None:
        pages = tuple(
            PageText(page=page, text="\n".join(parts), text_truncated=len("\n".join(parts)) >= MAX_DOCLING_PAGE_CHARS)
            for page, parts in sorted(self.page_parts.items())
            if "\n".join(parts).strip()
        )
        if not pages:
            return None
        return ParsedDocument(
            parser=self.parser_id,
            pages=pages,
            document_text_truncated=self.truncated,
            blocks=tuple(self.blocks),
            full_structure=full_structure,
        )


def list_items(value: object) -> list[dict[object, object]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def normalized_label(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        return "text"
    cleaned = "".join(char.lower() if char.isalnum() else "_" for char in value.strip())
    return "_".join(part for part in cleaned.split("_") if part)[:48] or "text"


def safe_self_ref(value: object) -> str:
    if not isinstance(value, str) or not value.startswith("#/"):
        return ""
    return value[:120]


def table_text(item: dict[object, object]) -> str:
    text = item.get("text")
    if isinstance(text, str) and text.strip():
        return text
    data = item.get("data")
    if not isinstance(data, dict):
        return caption_text(item)
    cells = data.get("table_cells")
    if not isinstance(cells, list):
        return caption_text(item)
    parts: list[str] = []
    for cell in cells[:80]:
        if not isinstance(cell, dict):
            continue
        cell_text = cell.get("text")
        if isinstance(cell_text, str) and cell_text.strip():
            parts.append(cell_text.strip())
    return " | ".join(parts) or caption_text(item) or "Table candidate"


def picture_text(item: dict[object, object]) -> str:
    return " ".join(part for part in [caption_text(item), picture_description_text(item)] if part) or "Picture candidate"


def caption_text(item: dict[object, object]) -> str:
    captions = item.get("captions")
    if not isinstance(captions, list):
        return ""
    parts: list[str] = []
    for caption in captions[:8]:
        if isinstance(caption, dict):
            value = caption.get("text")
            if isinstance(value, str) and value.strip():
                parts.append(value.strip())
        elif isinstance(caption, str) and caption.strip():
            parts.append(caption.strip())
    return " ".join(parts)


def first_page(prov: list[object]) -> int | None:
    for item in prov:
        if not isinstance(item, dict):
            continue
        page_no = item.get("page_no")
        if isinstance(page_no, int) and page_no >= 1:
            return page_no
    return None


def first_bbox(prov: list[object]) -> tuple[float, float, float, float]:
    for item in prov:
        if not isinstance(item, dict):
            continue
        bbox = item.get("bbox")
        if not isinstance(bbox, dict):
            continue
        values: list[float] = []
        for key in ("l", "t", "r", "b"):
            value = bbox.get(key)
            if not isinstance(value, int | float):
                values = []
                break
            values.append(float(value))
        if len(values) == 4:
            return (values[0], values[1], values[2], values[3])
    return ()
