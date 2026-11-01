from __future__ import annotations

from typing import Final

from paper_agent.models import JsonObject
from paper_agent.structure_common import node_list, string_value
from paper_agent.structure_cursor import navigation_item

MAX_NEIGHBOR_SEEDS: Final = 16
MAX_NEIGHBOR_ITEMS: Final = 60
NEIGHBOR_DIRECTIONS: Final = frozenset({"incoming", "outgoing", "both"})
NEIGHBOR_RELATION_TYPES: Final = frozenset({"caption", "contains"})


class NeighborhoodError(ValueError):
    def __init__(self, code: str, status: int) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def bounded_structure_neighbors(
    structure: JsonObject,
    *,
    ids: list[str],
    direction: str,
    relation_types: list[str],
    limit: int,
) -> JsonObject:
    validate_neighborhood_request(ids, direction, relation_types, limit)
    nodes = node_list(structure)
    nodes_by_id = {value.strip(): node for node in nodes
                   if isinstance(value := node.get("id"), str) and value.strip()}
    missing = [node_id for node_id in ids if node_id not in nodes_by_id or string_value(node_id) != node_id]
    if missing:
        raise NeighborhoodError("paper_agent_neighborhood_id_not_found", 404)

    seed_ids = set(ids)
    allowed_relations = {value for value in relation_types if string_value(value) == value}
    selected_ids: list[str] = []
    selected_relations: list[JsonObject] = []
    seen_ids: set[str] = set()
    truncated = False
    raw_relations = structure.get("relations")
    for relation in raw_relations if isinstance(raw_relations, list) else []:
        if not isinstance(relation, dict):
            continue
        values = [relation.get(key) for key in ("type", "from", "to")]
        if not all(isinstance(value, str) for value in values):
            continue
        relation_type, from_id, to_id = [value.strip() for value in values]
        if relation_type not in allowed_relations:
            continue
        neighbor_id = related_id(from_id, to_id, seed_ids, direction)
        if not neighbor_id or neighbor_id not in nodes_by_id:
            continue
        if neighbor_id not in seen_ids:
            if len(selected_ids) >= limit:
                truncated = True
                continue
            # Keep credential scrubbing at the bounded output boundary, not every internal ID comparison.
            if string_value(neighbor_id) != neighbor_id:
                continue
            seen_ids.add(neighbor_id)
            selected_ids.append(neighbor_id)
        if neighbor_id in seen_ids and len(selected_relations) < MAX_NEIGHBOR_ITEMS * 2:
            selected_relations.append({"from": from_id, "to": to_id, "type": relation_type})
    return {
        "seed_ids": ids,
        "direction": direction,
        "relation_types": relation_types,
        "items": [neighborhood_item(nodes_by_id[node_id]) for node_id in selected_ids],
        "relations": selected_relations,
        "truncated": truncated,
        "limit": limit,
    }


def neighborhood_item(node: JsonObject) -> JsonObject:
    item = navigation_item(node)
    if item.get("kind") == "reference":
        item["preview"] = string_value(node.get("label"))
    return item


def validate_neighborhood_request(ids: list[str], direction: str, relation_types: list[str], limit: int) -> None:
    if not ids or len(ids) > MAX_NEIGHBOR_SEEDS or len(ids) != len(set(ids)):
        raise NeighborhoodError("paper_agent_neighborhood_invalid", 400)
    if direction not in NEIGHBOR_DIRECTIONS:
        raise NeighborhoodError("paper_agent_neighborhood_invalid", 400)
    if not relation_types or len(relation_types) != len(set(relation_types)) or not set(relation_types).issubset(NEIGHBOR_RELATION_TYPES):
        raise NeighborhoodError("paper_agent_neighborhood_invalid", 400)
    if not isinstance(limit, int) or not 1 <= limit <= MAX_NEIGHBOR_ITEMS:
        raise NeighborhoodError("paper_agent_neighborhood_invalid", 400)


def related_id(from_id: str, to_id: str, seed_ids: set[str], direction: str) -> str:
    if direction in {"outgoing", "both"} and from_id in seed_ids and to_id not in seed_ids:
        return to_id
    if direction in {"incoming", "both"} and to_id in seed_ids and from_id not in seed_ids:
        return from_id
    return ""
