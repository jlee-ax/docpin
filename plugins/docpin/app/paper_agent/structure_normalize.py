from __future__ import annotations

from paper_agent.models import JsonObject
from paper_agent.structure_common import (
    collect_refs,
    dedupe,
    first_bbox,
    first_page,
    int_value,
    list_items,
    normalized_label,
    page_counts,
    preview,
    reference_preview,
    safe_self_ref,
    safe_text,
    table_preview,
    text_kind,
)

CODE_FORMULA_MODEL = "docling-project/CodeFormulaV2"
CODE_FORMULA_REVISION = "ecedbe111d15c2dc60bfd4a823cbe80127b58af4"
PICTURE_MODEL = "HuggingFaceTB/SmolVLM-256M-Instruct"
PICTURE_MODEL_REVISION = "7e3e67edbbed1bf9888184d9df282b700a323964"
CHART_MODEL = "ibm-granite/granite-vision-3.3-2b-chart2csv-preview"
CHART_MODEL_REVISION = "298ed4d871264431ec555fa93901bc094579b005"
MAX_NORMALIZED_TABLE_ROWS = 5000
MAX_NORMALIZED_TABLE_COLUMNS = 500
MAX_NORMALIZED_TABLE_CELLS = 100_000


def normalize_docling_structure(json_content: dict[str, object], parser_id: str = "docling_v1") -> JsonObject:
    texts = list_items(json_content.get("texts"))
    tables = list_items(json_content.get("tables"))
    pictures = list_items(json_content.get("pictures"))
    nodes: list[JsonObject] = []
    relations: list[JsonObject] = []
    page_nodes: dict[int, list[str]] = {}
    caption_by_ref: dict[str, JsonObject] = {}
    explicit_parent_refs: dict[str, str] = {}
    warnings: list[str] = []
    title = first_title(texts)
    visual_available = parser_id.startswith("docling_visual_v2")
    nodes.append({"id": "doc-0001", "kind": "document", "title": title, "preview": preview(title), "pages": [], "visual_evidence": visual_available})
    counters = {"section": 0, "text": 0, "caption": 0, "equation": 0, "table": 0, "figure": 0, "unknown": 0, "reference": 0}
    current_section = ""
    current_section = append_text_nodes(
        texts,
        nodes,
        page_nodes,
        caption_by_ref,
        counters,
        current_section,
        parser_id,
        explicit_parent_refs,
    )
    append_table_nodes(tables, nodes, relations, page_nodes, caption_by_ref, counters, visual_available, explicit_parent_refs)
    append_picture_nodes(pictures, nodes, relations, page_nodes, caption_by_ref, counters, visual_available, explicit_parent_refs)
    direct_child_refs = append_reference_nodes(json_content, nodes, counters)
    if counters["equation"] == 0:
        warnings.append("native_equations=0")
    nodes_by_id = {str(node["id"]): node for node in nodes}
    counts_by_page = {page: page_counts([nodes_by_id[node_id] for node_id in ids], ids) for page, ids in page_nodes.items()}
    for page in sorted(page_nodes):
        node_ids = page_nodes[page]
        nodes.append({"id": f"pg-{page:04d}", "kind": "page", "page": page, "pages": [page], "node_ids": node_ids, "counts": counts_by_page[page], "visual_available": visual_available})
    append_structural_hierarchy(nodes, relations, direct_child_refs, explicit_parent_refs)
    return {
        "version": 1,
        "parser": parser_id,
        "parser_version": parser_id,
        "source_id": "",
        "source_fingerprint": "",
        "title": title,
        "stats": stats_for(nodes, page_nodes, counters),
        "nodes": nodes,
        "relations": relations,
        "pages": [{"id": f"pg-{page:04d}", "page": page, "node_ids": page_nodes[page], "counts": counts_by_page[page]} for page in sorted(page_nodes)],
        "warnings": warnings,
        "visual_evidence": visual_available,
    }


def append_text_nodes(
    texts: list[dict[object, object]],
    nodes: list[JsonObject],
    page_nodes: dict[int, list[str]],
    caption_by_ref: dict[str, JsonObject],
    counters: dict[str, int],
    current_section: str,
    parser_id: str,
    explicit_parent_refs: dict[str, str],
) -> str:
    section_id = current_section
    for item in texts:
        text = safe_text(item.get("text"))
        label = normalized_label(item.get("label"))
        kind = text_kind(label)
        if not text and kind != "equation":
            continue
        counters[kind] += 1
        node_id = f"{prefix_for(kind)}-{counters[kind]:04d}"
        if kind == "section":
            section_id = node_id
        page = first_page(item.get("prov"))
        node: JsonObject = {
            "id": node_id,
            "kind": kind,
            "label": label,
            "text": text,
            "preview": preview(text),
            "pages": [page] if page else [],
            "bbox": first_bbox(item.get("prov")),
            "self_ref": safe_self_ref(item.get("self_ref")),
            "text_available": bool(text),
        }
        if section_id and kind != "section":
            node["section_id"] = section_id
        node["provenance"] = text_provenance(kind, parser_id, bool(text))
        node["visual_available"] = parser_id.startswith("docling_visual_v2") and page > 0
        nodes.append(node)
        parent_ref = referenced_self_ref(item.get("parent"))
        if parent_ref:
            explicit_parent_refs[node_id] = parent_ref
        add_page_node(page_nodes, page, node_id)
        self_ref = safe_self_ref(item.get("self_ref"))
        if self_ref and kind == "caption":
            caption_by_ref[self_ref] = node
    return section_id


def append_table_nodes(
    tables: list[dict[object, object]],
    nodes: list[JsonObject],
    relations: list[JsonObject],
    page_nodes: dict[int, list[str]],
    caption_by_ref: dict[str, JsonObject],
    counters: dict[str, int],
    visual_available: bool,
    explicit_parent_refs: dict[str, str],
) -> None:
    for item in tables:
        counters["table"] += 1
        node_id = f"tbl-{counters['table']:04d}"
        page = first_page(item.get("prov"))
        caption_ids, caption_texts = captions_for(item, caption_by_ref)
        rows = table_rows(item)
        nodes.append(
            {
                "id": node_id,
                "kind": "table",
                "label": "table",
                "pages": [page] if page else [],
                "bbox": first_bbox(item.get("prov")),
                "self_ref": safe_self_ref(item.get("self_ref")),
                "caption_ids": caption_ids,
                "caption_texts": caption_texts,
                "rows": rows,
                "dimensions": table_dimensions(item, rows),
                "preview": preview(" ".join(caption_texts) or table_preview(rows) or "Table"),
                "provenance": [{"origin": "docling_native", "extractor": "docling_table"}],
                "visual_available": visual_available and page > 0,
            }
        )
        add_page_node(page_nodes, page, node_id)
        relations.extend({"from": node_id, "to": caption_id, "type": "caption"} for caption_id in caption_ids)
        parent_ref = referenced_self_ref(item.get("parent"))
        if parent_ref:
            explicit_parent_refs[node_id] = parent_ref


def append_picture_nodes(
    pictures: list[dict[object, object]],
    nodes: list[JsonObject],
    relations: list[JsonObject],
    page_nodes: dict[int, list[str]],
    caption_by_ref: dict[str, JsonObject],
    counters: dict[str, int],
    visual_available: bool,
    explicit_parent_refs: dict[str, str],
) -> None:
    for item in pictures:
        counters["figure"] += 1
        node_id = f"fig-{counters['figure']:04d}"
        page = first_page(item.get("prov"))
        caption_ids, caption_texts = captions_for(item, caption_by_ref)
        description, description_provenance = picture_description(item)
        chart_rows, chart_provenance = picture_chart(item)
        provenance = [{"origin": "docling_native", "extractor": "docling_picture"}]
        provenance.extend(description_provenance)
        provenance.extend(chart_provenance)
        nodes.append(
            {
                "id": node_id,
                "kind": "figure",
                "label": normalized_label(item.get("label")) or "picture",
                "pages": [page] if page else [],
                "bbox": first_bbox(item.get("prov")),
                "self_ref": safe_self_ref(item.get("self_ref")),
                "caption_ids": caption_ids,
                "caption_texts": caption_texts,
                "description": description,
                "chart_rows": chart_rows,
                "provenance": provenance,
                "image_not_exposed": True,
                "visual_available": visual_available and page > 0,
                "preview": preview(" ".join(part for part in [" ".join(caption_texts), description] if part) or "Figure"),
            }
        )
        add_page_node(page_nodes, page, node_id)
        relations.extend({"from": node_id, "to": caption_id, "type": "caption"} for caption_id in caption_ids)
        parent_ref = referenced_self_ref(item.get("parent"))
        if parent_ref:
            explicit_parent_refs[node_id] = parent_ref


def append_reference_nodes(
    json_content: dict[str, object],
    nodes: list[JsonObject],
    counters: dict[str, int],
) -> dict[str, list[str]]:
    direct_refs_by_id: dict[str, list[str]] = {}
    for label, value in reference_entries(json_content):
        counters["reference"] += 1
        node_id = f"ref-{counters['reference']:04d}"
        nodes.append(
            {
                "id": node_id,
                "kind": "reference",
                "label": label,
                "self_ref": safe_self_ref(value.get("self_ref")) if isinstance(value, dict) else "",
                "child_refs": collect_refs(value, limit=None),
                "preview": reference_preview(label, value),
                "pages": [first_page(value.get("prov"))] if isinstance(value, dict) and first_page(value.get("prov")) else [],
            }
        )
        direct_refs_by_id[node_id] = direct_child_refs(value)
    return direct_refs_by_id


def direct_child_refs(value: object) -> list[str]:
    candidates: object = value
    if isinstance(value, dict) and "children" in value:
        candidates = value.get("children")
    if not isinstance(candidates, list):
        return []
    refs: list[str] = []
    for candidate in candidates:
        ref = referenced_self_ref(candidate)
        if ref:
            refs.append(ref)
    return dedupe(refs)


def referenced_self_ref(value: object) -> str:
    if isinstance(value, dict):
        return safe_self_ref(value.get("$ref")) or safe_self_ref(value.get("self_ref"))
    return safe_self_ref(value)


def append_structural_hierarchy(
    nodes: list[JsonObject],
    relations: list[JsonObject],
    direct_refs_by_id: dict[str, list[str]],
    explicit_parent_refs: dict[str, str],
) -> None:
    nodes_by_id = {str(node.get("id") or ""): node for node in nodes if str(node.get("id") or "")}
    document_id = next((node_id for node_id, node in nodes_by_id.items() if node.get("kind") == "document"), "")
    ref_to_id = {
        str(node.get("self_ref") or ""): node_id
        for node_id, node in nodes_by_id.items()
        if isinstance(node.get("self_ref"), str) and str(node.get("self_ref") or "")
    }
    top_level_ids: dict[str, str] = {}
    for node_id, node in nodes_by_id.items():
        label = str(node.get("label") or "")
        if node.get("kind") == "reference" and label in {"body", "groups", "furniture", "pages"}:
            top_level_ids[label] = node_id
            ref_to_id[f"#/{label}"] = node_id

    relation_keys = {
        (str(relation.get("from") or ""), str(relation.get("to") or ""), str(relation.get("type") or ""))
        for relation in relations
    }
    parent_ranks: dict[str, int] = {}
    for node_id in top_level_ids.values():
        add_contains_relation(nodes_by_id, relations, relation_keys, parent_ranks, document_id, node_id, 10)

    reference_ids = [node_id for node_id, node in nodes_by_id.items() if node.get("kind") == "reference"]
    for parent_id in reference_ids:
        parent = nodes_by_id[parent_id]
        rank = hierarchy_rank(str(parent.get("label") or ""))
        for child_ref in direct_refs_by_id.get(parent_id, []):
            child_id = ref_to_id.get(child_ref, "")
            add_contains_relation(nodes_by_id, relations, relation_keys, parent_ranks, parent_id, child_id, rank)

    for child_id, parent_ref in explicit_parent_refs.items():
        add_contains_relation(nodes_by_id, relations, relation_keys, parent_ranks, ref_to_id.get(parent_ref, ""), child_id, 50)

    for child_id, child in nodes_by_id.items():
        section_id = str(child.get("section_id") or "")
        if section_id:
            add_contains_relation(nodes_by_id, relations, relation_keys, parent_ranks, section_id, child_id, 45)


def hierarchy_rank(label: str) -> int:
    if label == "body":
        return 20
    if label in {"groups", "furniture", "pages"}:
        return 30
    return 40


def add_contains_relation(
    nodes_by_id: dict[str, JsonObject],
    relations: list[JsonObject],
    relation_keys: set[tuple[str, str, str]],
    parent_ranks: dict[str, int],
    parent_id: str,
    child_id: str,
    rank: int,
) -> None:
    if not parent_id or not child_id or parent_id == child_id or parent_id not in nodes_by_id or child_id not in nodes_by_id:
        return
    relation_key = (parent_id, child_id, "contains")
    if relation_key not in relation_keys:
        relations.append({"from": parent_id, "to": child_id, "type": "contains"})
        relation_keys.add(relation_key)
    parent = nodes_by_id[parent_id]
    child_ids = parent.get("child_ids")
    if not isinstance(child_ids, list):
        child_ids = []
        parent["child_ids"] = child_ids
    if child_id not in child_ids:
        child_ids.append(child_id)
    if rank > parent_ranks.get(child_id, -1):
        nodes_by_id[child_id]["parent_id"] = parent_id
        parent_ranks[child_id] = rank


def reference_entries(json_content: dict[str, object]) -> list[tuple[str, object]]:
    entries: list[tuple[str, object]] = []
    for key in ("body", "groups", "furniture", "pages"):
        value = json_content.get(key)
        if value is None:
            continue
        entries.append((key, value))
        if isinstance(value, list):
            entries.extend((f"{key}[{index}]", item) for index, item in enumerate(value))
    return entries


def first_title(texts: list[dict[object, object]]) -> str:
    for item in texts:
        if normalized_label(item.get("label")) == "title":
            title = safe_text(item.get("text"))
            if title:
                return title
    return ""


def add_page_node(page_nodes: dict[int, list[str]], page: int, node_id: str) -> None:
    if page > 0:
        page_nodes.setdefault(page, []).append(node_id)


def captions_for(item: dict[object, object], caption_by_ref: dict[str, JsonObject]) -> tuple[list[str], list[str]]:
    caption_ids: list[str] = []
    caption_texts: list[str] = []
    for caption in list_items(item.get("captions")):
        ref = safe_self_ref(caption.get("$ref"))
        if ref and ref in caption_by_ref:
            node = caption_by_ref[ref]
            caption_ids.append(str(node.get("id") or ""))
            text = str(node.get("text") or "")
            if text:
                caption_texts.append(text)
            continue
        text = safe_text(caption.get("text"))
        if text:
            caption_texts.append(text)
    return dedupe(caption_ids), dedupe(caption_texts)


def text_provenance(kind: str, parser_id: str, text_available: bool = True) -> list[JsonObject]:
    if kind == "equation" and "formula" in parser_id:
        return [
            {
                "origin": "formula_enrichment",
                "extractor": "code_formula",
                "model": CODE_FORMULA_MODEL,
                "revision": CODE_FORMULA_REVISION,
            }
        ]
    if kind == "equation" and not text_available:
        return [{"origin": "docling_layout", "extractor": "layout_detector"}]
    return [{"origin": "docling_native", "extractor": "docling_text"}]


def picture_description_text(item: dict[object, object]) -> str:
    description, _provenance = picture_description(item)
    return description


def picture_description(item: dict[object, object]) -> tuple[str, list[JsonObject]]:
    meta = item.get("meta")
    if isinstance(meta, dict):
        description = meta.get("description")
        if isinstance(description, dict):
            text = safe_text(description.get("text"))
            if text:
                model = safe_text(description.get("created_by")) or PICTURE_MODEL
                return text, [model_provenance("picture_description", model, PICTURE_MODEL_REVISION, description.get("confidence"))]
    for annotation in list_items(item.get("annotations")):
        if safe_text(annotation.get("kind")) != "description":
            continue
        text = safe_text(annotation.get("text"))
        if text:
            model = safe_text(annotation.get("provenance")) or PICTURE_MODEL
            return text, [model_provenance("picture_description", model, PICTURE_MODEL_REVISION, None)]
    return "", []


def picture_chart(item: dict[object, object]) -> tuple[list[list[str]], list[JsonObject]]:
    meta = item.get("meta")
    if isinstance(meta, dict):
        tabular_chart = meta.get("tabular_chart")
        if isinstance(tabular_chart, dict):
            rows = table_rows({"data": tabular_chart.get("chart_data")})
            if rows:
                model = safe_text(tabular_chart.get("created_by")) or CHART_MODEL
                return rows, [model_provenance("chart_extraction", model, CHART_MODEL_REVISION, tabular_chart.get("confidence"))]
    for annotation in list_items(item.get("annotations")):
        if safe_text(annotation.get("kind")) != "tabular_chart_data":
            continue
        rows = table_rows({"data": annotation.get("chart_data")})
        if rows:
            return rows, [model_provenance("chart_extraction", CHART_MODEL, CHART_MODEL_REVISION, None)]
    return [], []


def model_provenance(origin: str, model: str, revision: str, raw_confidence: object) -> JsonObject:
    result: JsonObject = {"origin": origin, "extractor": origin, "model": model, "revision": revision}
    if isinstance(raw_confidence, int | float) and 0 <= float(raw_confidence) <= 1:
        result["confidence"] = round(float(raw_confidence), 4)
    return result


def table_rows(item: dict[object, object]) -> list[list[str]]:
    rows = item.get("rows")
    if isinstance(rows, list):
        bounded: list[list[str]] = []
        remaining_cells = MAX_NORMALIZED_TABLE_CELLS
        for row in rows[:MAX_NORMALIZED_TABLE_ROWS]:
            if not isinstance(row, list) or remaining_cells <= 0:
                continue
            cells = [safe_text(cell) for cell in row[: min(MAX_NORMALIZED_TABLE_COLUMNS, remaining_cells)]]
            if any(cells):
                bounded.append(cells)
                remaining_cells -= len(cells)
        return bounded
    data = item.get("data")
    if not isinstance(data, dict):
        return []
    cells = list_items(data.get("table_cells"))
    sparse: dict[tuple[int, int], str] = {}
    max_row = -1
    max_col = -1
    for cell in cells:
        text = safe_text(cell.get("text"))
        if text:
            row = int_value(cell.get("start_row_offset_idx"))
            col = int_value(cell.get("start_col_offset_idx"))
            if not 0 <= row < MAX_NORMALIZED_TABLE_ROWS or not 0 <= col < MAX_NORMALIZED_TABLE_COLUMNS:
                continue
            if len(sparse) >= MAX_NORMALIZED_TABLE_CELLS:
                break
            sparse[(row, col)] = text
            max_row = max(max_row, row)
            max_col = max(max_col, col)
    if max_row < 0 or max_col < 0 or (max_row + 1) * (max_col + 1) > MAX_NORMALIZED_TABLE_CELLS:
        return []
    return [[sparse.get((row, col), "") for col in range(max_col + 1)] for row in range(max_row + 1)]


def table_dimensions(item: dict[object, object], rows: list[list[str]]) -> JsonObject:
    data = item.get("data")
    num_rows = int(data.get("num_rows") or 0) if isinstance(data, dict) else 0
    num_cols = int(data.get("num_cols") or 0) if isinstance(data, dict) else 0
    return {"rows": num_rows or len(rows), "columns": num_cols or max((len(row) for row in rows), default=0)}


def prefix_for(kind: str) -> str:
    return {"section": "sec", "text": "txt", "caption": "cap", "equation": "eq", "unknown": "unk"}[kind]


def stats_for(nodes: list[JsonObject], page_nodes: dict[int, list[str]], counters: dict[str, int]) -> JsonObject:
    return {
        "nodes": len(nodes),
        "pages": len(page_nodes),
        "sections": counters["section"],
        "texts": counters["text"],
        "captions": counters["caption"],
        "tables": counters["table"],
        "figures": counters["figure"],
        "equations": counters["equation"],
        "references": counters["reference"],
        "unknowns": counters["unknown"],
    }
