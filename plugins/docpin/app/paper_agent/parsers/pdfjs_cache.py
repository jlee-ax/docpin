from __future__ import annotations

import json
from pathlib import Path

from paper_agent.models import MAX_CHUNKS, PageText, ParsedDocument


class PdfJsCacheParser:
    name = "pdfjs_cache"

    def parse(self, cache_path: Path) -> ParsedDocument | None:
        if not cache_path.exists():
            return None
        try:
            with cache_path.open(encoding="utf-8") as file:
                raw = json.load(file)
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(raw, dict):
            return None
        pages_value = raw.get("pages")
        if not isinstance(pages_value, list):
            return None
        pages: list[PageText] = []
        for item in pages_value:
            if not isinstance(item, dict):
                continue
            page = item.get("page")
            text = item.get("text")
            if isinstance(page, int) and page >= 1 and isinstance(text, str) and text.strip():
                pages.append(PageText(page=page, text=text, text_truncated=bool(item.get("text_truncated"))))
        if not pages:
            return None
        return ParsedDocument(
            parser=self.name,
            pages=tuple(pages[:MAX_CHUNKS]),
            document_text_truncated=bool(raw.get("document_text_truncated")),
        )
