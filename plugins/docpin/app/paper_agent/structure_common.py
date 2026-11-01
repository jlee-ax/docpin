from __future__ import annotations

from typing import Final

from paper_agent.models import JsonObject, JsonValue, scrub_sensitive_text

MAX_PREVIEW_CHARS: Final = 220
MAX_DETAIL_TEXT_CHARS: Final = 4000
MAX_TABLE_ROWS_DETAIL: Final = 40
MAX_TABLE_ROWS_INVENTORY: Final = 2
MAX_INVENTORY_ITEMS: Final = 60
MAX_PAGE_REFS: Final = 24
MAX_REFERENCE_ITEMS: Final = 80


def list_items(value: object) -> list[dict[object, object]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def node_list(structure: JsonObject) -> list[JsonObject]:
    nodes = structure.get("nodes")
    return [node for node in nodes if isinstance(node, dict)] if isinstance(nodes, list) else []


def normalized_label(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        return "text"
    cleaned = "".join(char.lower() if char.isalnum() else "_" for char in value.strip())
    return "_".join(part for part in cleaned.split("_") if part)[:48] or "text"


def text_kind(label: str) -> str:
    if label in {"section_header", "heading", "header"}:
        return "section"
    if label == "caption":
        return "caption"
    if "formula" in label or "equation" in label:
        return "equation"
    if label in {"title", "text", "paragraph", "list_item"}:
        return "text"
    return "unknown" if label.startswith("unknown") else "text"


def safe_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return scrub_sensitive(value.strip())


def scrub_sensitive(text: str) -> str:
    return scrub_sensitive_text(text)


def preview(text: str) -> str:
    cleaned = " ".join(text.split())
    return cleaned[:MAX_PREVIEW_CHARS]


def safe_self_ref(value: object) -> str:
    if not isinstance(value, str) or not value.startswith("#/"):
        return ""
    return value[:160]


def first_page(value: object) -> int:
    if not isinstance(value, list):
        return 0
    for item in value:
        if not isinstance(item, dict):
            continue
        page = item.get("page_no")
        if isinstance(page, int) and page > 0:
            return page
    return 0


def first_bbox(value: object) -> JsonObject:
    if not isinstance(value, list):
        return {}
    for item in value:
        if not isinstance(item, dict):
            continue
        bbox = item.get("bbox")
        if not isinstance(bbox, dict):
            continue
        result: JsonObject = {}
        for key in ("l", "t", "r", "b"):
            number = bbox.get(key)
            if not isinstance(number, int | float):
                return {}
            result[key] = round(float(number), 3)
        return result
    return {}


def int_value(value: JsonValue | object) -> int:
    return value if isinstance(value, int) else 0


def string_value(value: JsonValue | object) -> str:
    return scrub_sensitive(value.strip()) if isinstance(value, str) else ""


def string_list(value: JsonValue | object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [string_value(item) for item in value if isinstance(item, str)]


def dedupe(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value and value not in seen:
            result.append(value)
            seen.add(value)
    return result


def count_kind(nodes: list[JsonObject], kind: str) -> int:
    return sum(1 for node in nodes if node.get("kind") == kind)


def page_counts(nodes: list[JsonObject], ids: list[str]) -> JsonObject:
    id_set = set(ids)
    counts: dict[str, int] = {}
    for node in nodes:
        if str(node.get("id") or "") not in id_set:
            continue
        kind = string_value(node.get("kind")) or "unknown"
        counts[kind] = counts.get(kind, 0) + 1
    return counts


def table_row_strings(value: JsonValue) -> list[list[str]]:
    if not isinstance(value, list):
        return []
    rows: list[list[str]] = []
    for row in value:
        if isinstance(row, list):
            rows.append([string_value(cell) for cell in row])
    return rows


def table_preview(rows: list[list[str]]) -> str:
    return " | ".join(cell for row in rows[:1] for cell in row if cell)


def collect_refs(value: object, limit: int | None = MAX_PAGE_REFS) -> list[str]:
    refs: list[str] = []
    collect_refs_into(value, refs, limit)
    return dedupe(refs)


def collect_refs_into(value: object, refs: list[str], limit: int | None) -> None:
    if limit is not None and len(refs) >= limit:
        return
    if isinstance(value, dict):
        ref = safe_self_ref(value.get("$ref")) or safe_self_ref(value.get("self_ref"))
        if ref:
            refs.append(ref)
        for item in value.values():
            collect_refs_into(item, refs, limit)
            if limit is not None and len(refs) >= limit:
                return
    elif isinstance(value, list):
        for item in value:
            collect_refs_into(item, refs, limit)
            if limit is not None and len(refs) >= limit:
                return


def reference_preview(label: str, value: object) -> str:
    parts = [label]
    if isinstance(value, dict):
        for key in ("self_ref", "$ref", "label", "name", "type"):
            text = safe_text(value.get(key))
            if text:
                parts.append(f"{key}={text}")
        child_refs = collect_refs(value, 4)
        if child_refs:
            parts.append("refs=" + ", ".join(child_refs))
        parts.append("keys=" + ", ".join(str(key) for key in list(value.keys())[:8]))
    elif isinstance(value, list):
        parts.append(f"items={len(value)}")
        child_refs = collect_refs(value, 4)
        if child_refs:
            parts.append("refs=" + ", ".join(child_refs))
    else:
        parts.append(safe_text(value))
    return preview(" | ".join(part for part in parts if part))
