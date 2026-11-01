from __future__ import annotations

import hashlib
import json
import re

from paper_agent.models import JsonObject
from paper_agent.structure_common import node_list, string_list, string_value

ORDINAL_ID_RE = re.compile(r"^([a-z]{2,3}-\d{4,8})(?:-[0-9a-f]{8})?$")


def with_structure_metadata(
    structure: JsonObject,
    source_id: str,
    source_fingerprint: str,
    created_at: str,
    artifact_generation: str,
) -> JsonObject:
    copied = json.loads(json.dumps(structure, ensure_ascii=False))
    if not isinstance(copied, dict):
        copied = {}
    copied["source_id"] = source_id
    copied["source_fingerprint"] = source_fingerprint
    copied["created_at"] = created_at
    copied["artifact_generation"] = artifact_generation
    return stabilize_structure_ids(copied, source_fingerprint)


def stabilize_structure_ids(structure: JsonObject, source_fingerprint: str) -> JsonObject:
    nodes = node_list(structure)
    id_map: dict[str, str] = {}
    for node in nodes:
        old_id = string_value(node.get("id"))
        if not old_id:
            continue
        new_id = stable_id_for_node(old_id, node, source_fingerprint)
        id_map[old_id] = new_id
        node["id"] = new_id
    for node in nodes:
        rewrite_node_references(node, id_map)
    rewrite_page_list(structure, id_map)
    rewrite_relations(structure, id_map)
    return structure


def stable_id_for_node(old_id: str, node: JsonObject, source_fingerprint: str) -> str:
    base = ordinal_base(old_id)
    digest = hashlib.sha256(f"{source_fingerprint}|{fingerprint_basis(old_id, node)}".encode("utf-8")).hexdigest()[:8]
    return f"{base}-{digest}"


def ordinal_base(node_id: str) -> str:
    match = ORDINAL_ID_RE.match(node_id)
    return match.group(1) if match else node_id[:32]


def fingerprint_basis(old_id: str, node: JsonObject) -> str:
    self_ref = string_value(node.get("self_ref"))
    if self_ref:
        return self_ref
    fields = {
        "old_id": old_id,
        "kind": string_value(node.get("kind")),
        "label": string_value(node.get("label")),
        "pages": node.get("pages") if isinstance(node.get("pages"), list) else [],
        "bbox": node.get("bbox") if isinstance(node.get("bbox"), dict) else {},
        "preview": string_value(node.get("preview")),
        "text": string_value(node.get("text"))[:220],
    }
    return json.dumps(fields, sort_keys=True, ensure_ascii=False)


def rewrite_node_references(node: JsonObject, id_map: dict[str, str]) -> None:
    section_id = string_value(node.get("section_id"))
    if section_id in id_map:
        node["section_id"] = id_map[section_id]
    parent_id = string_value(node.get("parent_id"))
    if parent_id in id_map:
        node["parent_id"] = id_map[parent_id]
    for key in ("caption_ids", "node_ids", "child_ids"):
        values = string_list(node.get(key))
        if values:
            node[key] = [id_map.get(value, value) for value in values]


def rewrite_page_list(structure: JsonObject, id_map: dict[str, str]) -> None:
    pages = structure.get("pages")
    if not isinstance(pages, list):
        return
    for page in pages:
        if not isinstance(page, dict):
            continue
        page_id = string_value(page.get("id"))
        if page_id in id_map:
            page["id"] = id_map[page_id]
        node_ids = string_list(page.get("node_ids"))
        if node_ids:
            page["node_ids"] = [id_map.get(node_id, node_id) for node_id in node_ids]


def rewrite_relations(structure: JsonObject, id_map: dict[str, str]) -> None:
    relations = structure.get("relations")
    if not isinstance(relations, list):
        return
    for relation in relations:
        if not isinstance(relation, dict):
            continue
        from_id = string_value(relation.get("from"))
        to_id = string_value(relation.get("to"))
        if from_id in id_map:
            relation["from"] = id_map[from_id]
        if to_id in id_map:
            relation["to"] = id_map[to_id]
