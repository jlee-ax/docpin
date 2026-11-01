from __future__ import annotations

from paper_agent.models import JsonObject, JsonValue
from paper_agent.structure_common import (
    MAX_INVENTORY_ITEMS,
    MAX_PAGE_REFS,
    MAX_PREVIEW_CHARS,
    count_kind,
    int_value,
    node_list,
    string_list,
    string_value,
    table_row_strings,
)


def build_inventory(structure: JsonObject, *, spread: bool = False) -> JsonObject:
    nodes = node_list(structure)
    stats = structure.get("stats") if isinstance(structure.get("stats"), dict) else {}
    distributed = False

    def bounded_nodes(kind: str) -> list[JsonObject]:
        nonlocal distributed
        items = [node for node in nodes if node.get("kind") == kind]
        if spread and len(items) > MAX_INVENTORY_ITEMS:
            distributed = True
            return [items[index * (len(items) - 1) // (MAX_INVENTORY_ITEMS - 1)] for index in range(MAX_INVENTORY_ITEMS)]
        return items[:MAX_INVENTORY_ITEMS]

    sections = [section_inventory(node) for node in bounded_nodes("section")]
    tables = [table_inventory(node) for node in bounded_nodes("table")]
    figures = [figure_inventory(node) for node in bounded_nodes("figure")]
    captions = [caption_inventory(node) for node in bounded_nodes("caption")]
    equations = [equation_inventory(node) for node in bounded_nodes("equation")]
    references = [reference_inventory(node) for node in bounded_nodes("reference")]
    pages = [page_inventory(node) for node in bounded_nodes("page")]
    unknowns = [unknown_inventory(node) for node in bounded_nodes("unknown")]
    document = document_inventory(structure, stats)
    if distributed:
        document["preview_distribution"] = "source_order_spread"
    return {
        "version": 1,
        "document": document,
        "outline": sections,
        "sections": sections,
        "tables": tables,
        "figures": figures,
        "captions": captions,
        "equations": equations,
        "references": references,
        "pages": pages,
        "unknowns": unknowns,
        "truncated": any(count_kind(nodes, kind) > MAX_INVENTORY_ITEMS for kind in ["section", "table", "figure", "caption", "equation", "reference", "page", "unknown"]),
    }


def document_inventory(structure: JsonObject, stats: object) -> JsonObject:
    return {
        "parser": string_value(structure.get("parser")),
        "parser_version": string_value(structure.get("parser_version")),
        "source_fingerprint_prefix": string_value(structure.get("source_fingerprint"))[:12],
        "artifact_generation": string_value(structure.get("artifact_generation")),
        "title": string_value(structure.get("title")),
        "page_count": int_value(stats.get("pages")) if isinstance(stats, dict) else 0,
        "counts": stats if isinstance(stats, dict) else {},
        "warnings": string_list(structure.get("warnings")),
        "full_structure_private": True,
        "inventory_bounded": True,
        "visual_evidence": bool(structure.get("visual_evidence")),
    }


def section_inventory(node: JsonObject) -> JsonObject:
    return {"id": string_value(node.get("id")), "title": string_value(node.get("text")), "pages": list_value(node.get("pages"))}


def table_inventory(node: JsonObject) -> JsonObject:
    rows = table_row_strings(node.get("rows"))
    return {
        "id": string_value(node.get("id")),
        "caption": " ".join(string_list(node.get("caption_texts")))[:MAX_PREVIEW_CHARS],
        "pages": list_value(node.get("pages")),
        "dimensions": node.get("dimensions") if isinstance(node.get("dimensions"), dict) else {},
        "preview_rows": rows[:2],
        "visual_available": bool(node.get("visual_available")),
    }


def figure_inventory(node: JsonObject) -> JsonObject:
    return {
        "id": string_value(node.get("id")),
        "caption": " ".join(string_list(node.get("caption_texts")))[:MAX_PREVIEW_CHARS],
        "pages": list_value(node.get("pages")),
        "bbox": node.get("bbox") if isinstance(node.get("bbox"), dict) else {},
        "description": string_value(node.get("description"))[:MAX_PREVIEW_CHARS],
        "provenance": bounded_provenance(node.get("provenance")),
        "image_not_exposed": True,
        "visual_available": bool(node.get("visual_available")),
    }


def caption_inventory(node: JsonObject) -> JsonObject:
    return {"id": string_value(node.get("id")), "text": string_value(node.get("text"))[:MAX_PREVIEW_CHARS], "pages": list_value(node.get("pages"))}


def equation_inventory(node: JsonObject) -> JsonObject:
    return {
        "id": string_value(node.get("id")),
        "expression": string_value(node.get("text"))[:MAX_PREVIEW_CHARS],
        "text_available": bool(node.get("text_available")),
        "pages": list_value(node.get("pages")),
        "provenance": bounded_provenance(node.get("provenance")),
        "visual_available": bool(node.get("visual_available")),
    }


def reference_inventory(node: JsonObject) -> JsonObject:
    child_ids = string_list(node.get("child_ids"))[:MAX_PAGE_REFS]
    label = string_value(node.get("label"))
    return {
        "id": string_value(node.get("id")),
        "label": label,
        "preview": f"{label} | children={len(child_ids)}" if label else f"children={len(child_ids)}",
        "child_refs": child_ids,
        "pages": list_value(node.get("pages")),
    }


def page_inventory(node: JsonObject) -> JsonObject:
    return {
        "id": string_value(node.get("id")),
        "page": int_value(node.get("page")),
        "counts": node.get("counts") if isinstance(node.get("counts"), dict) else {},
        "refs": string_list(node.get("node_ids"))[:MAX_PAGE_REFS],
        "visual_available": bool(node.get("visual_available")),
    }


def unknown_inventory(node: JsonObject) -> JsonObject:
    return {"id": string_value(node.get("id")), "label": string_value(node.get("label")), "preview": string_value(node.get("preview")), "pages": list_value(node.get("pages"))}


def list_value(value: JsonValue | object) -> JsonValue:
    return value if isinstance(value, list) else []


def bounded_provenance(value: object) -> list[JsonObject]:
    if not isinstance(value, list):
        return []
    result: list[JsonObject] = []
    for item in value[:4]:
        if not isinstance(item, dict):
            continue
        clean: JsonObject = {}
        for key in ("origin", "extractor", "model", "revision"):
            text = string_value(item.get(key))
            if text:
                clean[key] = text[:160]
        confidence = item.get("confidence")
        if isinstance(confidence, int | float):
            clean["confidence"] = round(float(confidence), 4)
        if clean:
            result.append(clean)
    return result
