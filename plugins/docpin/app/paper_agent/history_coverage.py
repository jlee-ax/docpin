from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Final

from paper_agent.models import JsonObject
from paper_agent.storage import validate_generation, validate_source_id

MAX_COVERAGE_UNIT_IDS: Final = 24
MAX_COVERAGE_UNIT_BYTES: Final = 96 * 1024
MAX_COVERAGE_UNITS: Final = 4_096
_EVIDENCE_ID_RE: Final = re.compile(
    r"^(?:sec|txt|tbl|fig|cap|eq|unk)-\d{4,8}-[0-9a-f]{8}$",
    re.IGNORECASE,
)
_COVERED_KINDS: Final = frozenset({
    "text", "section", "table", "figure", "caption", "equation", "unknown",
})


class CoveragePlanError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class CoveragePlan:
    digest: str
    units: tuple[tuple[str, ...], ...]


def build_coverage_plan(structure: JsonObject, source_id: str, generation: str) -> CoveragePlan:
    validate_source_id(source_id)
    validate_generation(generation)
    if structure.get("source_id") != source_id or structure.get("artifact_generation") != generation:
        raise CoveragePlanError("history_coverage_generation_mismatch")
    raw_nodes = structure.get("nodes")
    if not isinstance(raw_nodes, list):
        raise CoveragePlanError("history_coverage_structure_invalid")

    units: list[tuple[str, ...]] = []
    current: list[str] = []
    current_bytes = 0
    seen: set[str] = set()
    for node in raw_nodes:
        if not isinstance(node, dict) or node.get("kind") not in _COVERED_KINDS:
            continue
        evidence_id = node.get("id")
        if not isinstance(evidence_id, str) or _EVIDENCE_ID_RE.fullmatch(evidence_id) is None or evidence_id in seen:
            continue
        item_bytes = len(json.dumps(node, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))
        if current and (
            len(current) >= MAX_COVERAGE_UNIT_IDS
            or current_bytes + item_bytes > MAX_COVERAGE_UNIT_BYTES
        ):
            units.append(tuple(current))
            current, current_bytes = [], 0
        current.append(evidence_id)
        current_bytes += item_bytes
        seen.add(evidence_id)
    if current:
        units.append(tuple(current))
    if len(units) > MAX_COVERAGE_UNITS:
        raise CoveragePlanError("history_coverage_plan_too_large")
    digest = hashlib.sha256(json.dumps(
        ["docpin-history-coverage", 1, source_id, generation, units],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")).hexdigest()
    return CoveragePlan(digest=digest, units=tuple(units))
