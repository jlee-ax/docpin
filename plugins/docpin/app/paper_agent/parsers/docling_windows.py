from __future__ import annotations

import hashlib
import json
from pathlib import Path

from paper_agent.storage import atomic_write_bytes

WINDOW_PAGES = 32
MAX_WINDOW_BYTES = 16 * 1024 * 1024
MAX_DOCUMENT_BYTES = 64 * 1024 * 1024
COLLECTIONS = ("texts", "tables", "pictures", "groups", "key_value_items", "form_items")


def window_document(raw: bytes, start: int, end: int) -> dict:
    if len(raw) > MAX_WINDOW_BYTES:
        raise ValueError("docling_response_too_large")
    value = json.loads(raw)
    if value.get("status") not in (None, "success"):
        raise ValueError("docling_conversion_failed")
    document = value.get("document", {}).get("json_content")
    if not isinstance(document, dict) or not isinstance(document.get("texts"), list):
        raise ValueError("docling_response_invalid")
    pages = document.get("pages")
    if not isinstance(pages, dict) or set(pages) != {str(page) for page in range(start, end + 1)}:
        raise ValueError("docling_page_coverage_incomplete")
    if any(type(value.get("page_no")) is not int or value["page_no"] != int(key) for key, value in pages.items()):
        raise ValueError("docling_page_provenance_invalid")
    for key in COLLECTIONS:
        for item in document.get(key, []):
            for prov in item.get("prov", []):
                page = prov.get("page_no")
                if type(page) is not int or not start <= page <= end:
                    raise ValueError("docling_page_provenance_invalid")
    return document


def merge_window_documents(parts: list[dict]) -> dict:
    merged = {**parts[0], **{key: [] for key in COLLECTIONS}, "pages": {}}
    for root in ("body", "furniture"):
        merged[root] = {**parts[0].get(root, {}), "children": []}
    for part in parts:
        if part.get("origin") != parts[0].get("origin"):
            raise ValueError("docling_source_provenance_mismatch")
        offsets = {key: len(merged[key]) for key in COLLECTIONS}

        def rebase(value):
            if isinstance(value, list):
                return [rebase(child) for child in value]
            if not isinstance(value, dict):
                return value
            result = {}
            for key, child in value.items():
                if key in ("$ref", "self_ref") and isinstance(child, str):
                    segments = child.split("/")
                    if len(segments) == 3 and segments[0] == "#" and segments[1] in offsets and segments[2].isdigit():
                        child = f"#/{segments[1]}/{int(segments[2]) + offsets[segments[1]]}"
                result[key] = rebase(child)
            return result

        for key in COLLECTIONS:
            merged[key].extend(rebase(part.get(key, [])))
        merged["pages"].update(part.get("pages", {}))
        for root in ("body", "furniture"):
            merged[root]["children"].extend(rebase(part.get(root, {}).get("children", [])))
    return {"document": {"json_content": merged}}


def read_window(path: Path, start: int, end: int) -> bytes | None:
    try:
        if path.stat().st_size > MAX_WINDOW_BYTES:
            return None
        raw = path.read_bytes()
        window_document(raw, start, end)
        return raw
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def write_window(path: Path, raw: bytes, start: int, end: int) -> None:
    window_document(raw, start, end)
    atomic_write_bytes(path, raw)


def window_cache_key(fingerprint: str, profile: str, page_count: int) -> str:
    return hashlib.sha256(f"v1:{fingerprint}:{profile}:{page_count}:{WINDOW_PAGES}".encode()).hexdigest()
