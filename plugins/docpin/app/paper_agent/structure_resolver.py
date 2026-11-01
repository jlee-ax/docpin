from __future__ import annotations

import json

from paper_agent.models import JsonObject
from paper_agent.structure_common import (
    MAX_DETAIL_TEXT_CHARS,
    MAX_PAGE_REFS,
    MAX_TABLE_ROWS_DETAIL,
    node_list,
    string_list,
    string_value,
    table_row_strings,
    int_value,
)
from paper_agent.structure_inventory import bounded_provenance


def resolve_structure_ids(structure: JsonObject, ids: list[str], *, include_section_context: bool = False) -> JsonObject:
    nodes = {str(node.get("id") or ""): node for node in node_list(structure)}
    selected: list[JsonObject] = []
    errors: list[JsonObject] = []
    for requested_id in ids[:32]:
        node = nodes.get(requested_id)
        if node is None:
            errors.append({"id": requested_id, "error": "not_found"})
            continue
        selected.append(detail_for_node(node))
    result = {"selected_details": selected, "errors": errors}
    if include_section_context:
        primary_count = len(selected)
        positions = {node_id: index for index, node_id in enumerate(nodes)}
        sections: dict[str, list[int]] = {}
        selected_ids = {item["id"] for item in selected}
        companions: dict[str, dict[str, JsonObject]] = {
            node_id: {} for node_id in dict.fromkeys(ids[:32]) if node_id in nodes
        }
        relations = structure.get("relations")
        for relation in relations if isinstance(relations, list) else []:
            if not isinstance(relation, dict) or relation.get("type") != "caption":
                continue
            from_id, to_id = relation.get("from"), relation.get("to")
            if not isinstance(from_id, str) or not isinstance(to_id, str):
                continue
            if from_id not in nodes or to_id not in nodes:
                continue
            from_kind, to_kind = nodes[from_id].get("kind"), nodes[to_id].get("kind")
            if not ((from_kind == "caption" and to_kind in ("figure", "table"))
                    or (to_kind == "caption" and from_kind in ("figure", "table"))):
                continue
            for anchor, companion in ((from_id, to_id), (to_id, from_id)):
                if anchor in companions and companion not in selected_ids and string_value(companion) == companion:
                    companions[anchor][companion] = nodes[companion]
        for node_id in dict.fromkeys(ids[:32]):
            if node_id not in nodes:
                continue
            section = nodes[node_id].get("section_id")
            if isinstance(section, str) and nodes.get(section, {}).get("kind") == "section":
                sections.setdefault(section, []).append(positions[node_id])
        groups = {section: [node for node in nodes.values()
                           if node.get("section_id") == section and node.get("id") not in selected_ids
                           and node.get("kind") not in {"document", "page", "section", "reference"}]
                  for section in sections}
        # Chart-owned text labels must not crowd out independent section prose.
        # This is bounded structural context, not relevance ranking or retrieval.
        for section, group in groups.items():
            group.sort(key=lambda node: (min(abs(positions[node["id"]] - anchor) for anchor in sections[section]),
                                         positions[node["id"]]))
            kinds: dict[str, dict[str, list[JsonObject]]] = {}
            for node in group:
                parent = nodes.get(string_value(node.get("parent_id")), {})
                owner = string_value(parent.get("kind"))
                owners = kinds.setdefault(string_value(node.get("kind")), {})
                owners.setdefault(owner if owner in {"figure", "table"} else "section", []).append(node)
            buckets = [[bucket[index]
                        for index in range(max((len(bucket) for bucket in owners.values()), default=0))
                        for bucket in owners.values() if index < len(bucket)]
                       for owners in kinds.values()]
            groups[section] = [bucket[index]
                               for index in range(max((len(bucket) for bucket in buckets), default=0))
                               for bucket in buckets if index < len(bucket)]
        context_ids: list[str] = []
        context_bytes = 0
        context_seen = set(selected_ids)

        def retain_context(node: JsonObject) -> None:
            nonlocal context_bytes
            if len(context_ids) >= 32 or node["id"] in context_seen:
                return
            detail = detail_for_node(node)
            size = len(json.dumps(detail, ensure_ascii=False).encode("utf-8"))
            if context_bytes + size > 24 * 1024:
                return
            selected.append(detail)
            context_ids.append(detail["id"])
            context_seen.add(detail["id"])
            context_bytes += size

        # Preserve explicit primary/caption companions before ordinary section atoms,
        # fairly across requested anchors and within the same context budget.
        companion_groups = [list(group.values()) for group in companions.values() if group]
        for index in range(min(32, max((len(group) for group in companion_groups), default=0))):
            for group in companion_groups:
                if index < len(group):
                    retain_context(group[index])
        companion_count = len(context_ids)
        for index in range(min(32, max((len(group) for group in groups.values()), default=0))):
            if len(context_ids) >= 32:
                break
            for group in groups.values():
                if index >= len(group) or len(context_ids) >= 32:
                    continue
                retain_context(group[index])
        # Fair allocation changes membership, not the retained native-kind distance order.
        ordinary: dict[tuple[str, str], list[str]] = {}
        for node_id in context_ids[companion_count:]:
            node = nodes[node_id]
            ordinary.setdefault((node["section_id"], string_value(node.get("kind"))), []).append(node_id)
        ordered = {key: iter(sorted(bucket, key=lambda node_id: (
            min(abs(positions[node_id] - anchor) for anchor in sections[key[0]]), positions[node_id])))
                   for key, bucket in ordinary.items()}
        for index in range(companion_count, len(context_ids)):
            node = nodes[context_ids[index]]
            context_ids[index] = next(ordered[(node["section_id"], string_value(node.get("kind")))])
        context_details = {item["id"]: item for item in selected[primary_count:]}
        selected[primary_count:] = [context_details[node_id] for node_id in context_ids]
        fetched = set(context_ids)
        result["section_context"] = {
            "evidence_ids": context_ids,
            "sections": [{"section_id": section, "all_items_fetched": all(node["id"] in fetched for node in group)}
                         for section, group in groups.items()],
        }
    return result


def visual_target_for_id(structure: JsonObject, evidence_id: str) -> JsonObject | None:
    node = next((item for item in node_list(structure) if item.get("id") == evidence_id), None)
    if node is None or not bool(node.get("visual_available")):
        return None
    pages = node.get("pages")
    page = next((item for item in pages if isinstance(item, int) and item > 0), 0) if isinstance(pages, list) else 0
    if not page and node.get("kind") == "page":
        page = int_value(node.get("page"))
    if page < 1:
        return None
    kind = string_value(node.get("kind"))
    bbox: object = node.get("bbox") if isinstance(node.get("bbox"), dict) else {}
    if kind == "page":
        bbox = "full-page"
    return {
        "evidence_id": string_value(node.get("id")),
        "kind": kind,
        "page": page,
        "bbox": bbox,
    }


def detail_for_node(node: JsonObject) -> JsonObject:
    kind = string_value(node.get("kind"))
    base = {
        "id": string_value(node.get("id")),
        "kind": kind,
        "pages": node.get("pages") if isinstance(node.get("pages"), list) else [],
        "bbox": node.get("bbox") if isinstance(node.get("bbox"), dict) else {},
        "preview": string_value(node.get("preview")),
        "visual_available": bool(node.get("visual_available")),
    }
    if kind == "table":
        base.update(
            {
                "caption_texts": string_list(node.get("caption_texts")),
                "caption_refs": string_list(node.get("caption_ids"))[:MAX_PAGE_REFS],
                "dimensions": node.get("dimensions") if isinstance(node.get("dimensions"), dict) else {},
                "rows": table_row_strings(node.get("rows"))[:MAX_TABLE_ROWS_DETAIL],
            }
        )
    elif kind == "figure":
        base.update(
            {
                "caption_texts": string_list(node.get("caption_texts")),
                "caption_refs": string_list(node.get("caption_ids"))[:MAX_PAGE_REFS],
                "description": string_value(node.get("description"))[:MAX_DETAIL_TEXT_CHARS],
                "chart_rows": table_row_strings(node.get("chart_rows"))[:MAX_TABLE_ROWS_DETAIL],
                "provenance": bounded_provenance(node.get("provenance")),
                "image_not_exposed": True,
            }
        )
    elif kind == "page":
        base.update({"page": int_value(node.get("page")), "node_ids": string_list(node.get("node_ids"))[:MAX_PAGE_REFS], "counts": node.get("counts") if isinstance(node.get("counts"), dict) else {}})
    elif kind == "reference":
        child_ids = string_list(node.get("child_ids"))[:MAX_PAGE_REFS]
        label = string_value(node.get("label"))
        base.update(
            {
                "label": label,
                "preview": f"{label} | children={len(child_ids)}" if label else f"children={len(child_ids)}",
                "child_refs": child_ids,
            }
        )
    else:
        base["text"] = string_value(node.get("text"))[:MAX_DETAIL_TEXT_CHARS]
        if kind == "equation":
            base["text_available"] = bool(node.get("text_available"))
        base["provenance"] = bounded_provenance(node.get("provenance"))
    return base

