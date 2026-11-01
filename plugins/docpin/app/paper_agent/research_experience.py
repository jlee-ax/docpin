from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Final

from paper_agent.models import JsonObject, JsonValue
from paper_agent.structure_common import node_list, string_list, string_value

MAX_EXPERIENCES: Final = 8
MAX_PROGRAM_STEPS: Final = 24
MAX_ANCHORS: Final = 24
MAX_UNITS: Final = 12
MAX_PREVIEW_CHARS: Final = 240
STEP_ID_RE: Final = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,47}$")
STRUCTURE_ID_RE: Final = re.compile(r"^(doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}$", re.IGNORECASE)
OPERATIONS: Final = frozenset(
    {
        "inspect_structure",
        "fetch_evidence",
        "inspect_visual",
        "search_external",
        "close_evidence",
        "draft_answer",
    }
)
CONDITIONS: Final = frozenset({"always", "if_gap"})
STATUSES: Final = frozenset({"complete", "skipped"})
TOP_LEVEL_KEYS: Final = frozenset(
    {"source_id", "artifact_generation", "unit_count", "program_steps", "anchors", "visual_ids", "external_used"}
)
STEP_KEYS: Final = frozenset({"id", "operation", "request_units", "depends_on", "when", "status"})
ANCHOR_KEYS: Final = frozenset({"evidence_id", "request_units"})


class ResearchExperienceError(ValueError):
    def __init__(self, code: str = "paper_agent_experience_invalid") -> None:
        super().__init__(code)
        self.code = code


def append_successful_experience(
    existing: JsonObject | None,
    payload: JsonObject,
    structure: JsonObject,
    *,
    source_id: str,
    parser: str,
    artifact_generation: str,
) -> tuple[JsonObject, bool]:
    if set(payload) != TOP_LEVEL_KEYS:
        raise ResearchExperienceError()
    if payload.get("source_id") != source_id or payload.get("artifact_generation") != artifact_generation:
        raise ResearchExperienceError()
    unit_count = payload.get("unit_count")
    if not isinstance(unit_count, int) or isinstance(unit_count, bool) or not 1 <= unit_count <= MAX_UNITS:
        raise ResearchExperienceError()

    node_ids = {string_value(node.get("id")) for node in node_list(structure)}
    steps = _validated_steps(payload.get("program_steps"), unit_count)
    anchors = _validated_anchors(payload.get("anchors"), unit_count, node_ids)
    visual_ids = _validated_visual_ids(payload.get("visual_ids"), {str(item["evidence_id"]) for item in anchors})
    external_used = payload.get("external_used")
    if not isinstance(external_used, bool):
        raise ResearchExperienceError()

    normalized: JsonObject = {
        "unit_count": unit_count,
        "program_steps": steps,
        "anchors": anchors,
        "visual_ids": visual_ids,
        "external_used": external_used,
    }
    digest = _experience_digest(normalized)
    record: JsonObject = {
        "experience_id": f"xp-{digest}",
        "created_at": _utc_now(),
        **normalized,
    }
    current = _current_records(existing, source_id=source_id, parser=parser, artifact_generation=artifact_generation)
    if any(item.get("experience_id") == record["experience_id"] for item in current):
        return _artifact(source_id, parser, artifact_generation, current), False
    return _artifact(source_id, parser, artifact_generation, [record, *current][:MAX_EXPERIENCES]), True


def public_research_experiences(
    artifact: JsonObject | None,
    structure: JsonObject,
    *,
    source_id: str,
    parser: str,
    artifact_generation: str,
) -> list[JsonObject]:
    records = _current_records(artifact, source_id=source_id, parser=parser, artifact_generation=artifact_generation)
    nodes = {string_value(node.get("id")): node for node in node_list(structure)}
    projected: list[JsonObject] = []
    for record in records:
        unit_count = record.get("unit_count")
        external_used = record.get("external_used")
        if not isinstance(unit_count, int) or isinstance(unit_count, bool) or not 1 <= unit_count <= MAX_UNITS or not isinstance(external_used, bool):
            continue
        try:
            steps = _validated_steps(record.get("program_steps"), unit_count)
            validated_anchors = _validated_anchors(record.get("anchors"), unit_count, set(nodes))
            visual_ids = _validated_visual_ids(record.get("visual_ids"), {str(item["evidence_id"]) for item in validated_anchors})
        except ResearchExperienceError:
            continue
        normalized: JsonObject = {
            "unit_count": unit_count,
            "program_steps": steps,
            "anchors": validated_anchors,
            "visual_ids": visual_ids,
            "external_used": external_used,
        }
        expected_id = f"xp-{_experience_digest(normalized)}"
        if record.get("experience_id") != expected_id:
            continue
        anchors: list[JsonObject] = []
        valid = True
        for raw_anchor in validated_anchors:
            evidence_id = raw_anchor["evidence_id"]
            node = nodes.get(evidence_id) if isinstance(evidence_id, str) else None
            units = raw_anchor.get("request_units")
            if node is None or not isinstance(units, list):
                valid = False
                break
            anchors.append({"evidence_id": evidence_id, "request_units": units, **_anchor_preview(node)})
        if not valid:
            continue
        projected.append(
            {
                "experience_id": expected_id,
                "unit_count": unit_count,
                "program_steps": steps,
                "anchors": anchors,
                "visual_ids": visual_ids,
                "external_used": external_used,
            }
        )
    return projected[:MAX_EXPERIENCES]


def _validated_steps(value: JsonValue | object, unit_count: int) -> list[JsonObject]:
    if not isinstance(value, list) or not 4 <= len(value) <= MAX_PROGRAM_STEPS:
        raise ResearchExperienceError()
    steps: list[JsonObject] = []
    seen_ids: set[str] = set()
    for raw in value:
        if not isinstance(raw, dict) or set(raw) != STEP_KEYS:
            raise ResearchExperienceError()
        step_id = raw.get("id")
        operation = raw.get("operation")
        depends_on = raw.get("depends_on")
        when = raw.get("when")
        status = raw.get("status")
        units = _unit_indexes(raw.get("request_units"), unit_count)
        if (
            not isinstance(step_id, str)
            or STEP_ID_RE.fullmatch(step_id) is None
            or step_id in seen_ids
            or operation not in OPERATIONS
            or when not in CONDITIONS
            or status not in STATUSES
            or not isinstance(depends_on, list)
            or any(not isinstance(item, str) or item not in seen_ids for item in depends_on)
            or len(depends_on) != len(set(depends_on))
            or (operation not in {"inspect_visual", "search_external"} and when != "always")
            or (status == "skipped" and when != "if_gap")
        ):
            raise ResearchExperienceError()
        seen_ids.add(step_id)
        steps.append(
            {
                "id": step_id,
                "operation": operation,
                "request_units": units,
                "depends_on": list(depends_on),
                "when": when,
                "status": status,
            }
        )
    _validate_successful_program(steps, unit_count)
    return steps


def _validate_successful_program(steps: list[JsonObject], unit_count: int) -> None:
    by_id = {str(step["id"]): step for step in steps}
    by_operation = lambda operation: [step for step in steps if step.get("operation") == operation]
    inspect_steps = by_operation("inspect_structure")
    fetch_steps = by_operation("fetch_evidence")
    close_steps = by_operation("close_evidence")
    draft_steps = by_operation("draft_answer")
    if not inspect_steps or not fetch_steps or len(close_steps) != 1 or len(draft_steps) != 1:
        raise ResearchExperienceError()
    if steps[-1].get("operation") != "draft_answer" or steps[-1].get("status") != "complete":
        raise ResearchExperienceError()
    for unit in range(unit_count):
        required = [inspect_steps, fetch_steps, close_steps, draft_steps]
        if any(not any(unit in step.get("request_units", []) and step.get("status") == "complete" for step in group) for group in required):
            raise ResearchExperienceError()
    if any(not _reaches(by_id, step, "inspect_structure") for step in fetch_steps):
        raise ResearchExperienceError()
    close_ancestors = _ancestor_ids(by_id, close_steps[0])
    if any(
        step.get("operation") in {"fetch_evidence", "inspect_visual", "search_external"}
        and step.get("id") not in close_ancestors
        for step in steps
    ):
        raise ResearchExperienceError()
    if not _reaches(by_id, draft_steps[0], "close_evidence"):
        raise ResearchExperienceError()


def _reaches(by_id: dict[str, JsonObject], step: JsonObject, operation: str, seen: set[str] | None = None) -> bool:
    if step.get("operation") == operation:
        return True
    visited = set() if seen is None else seen
    step_id = str(step.get("id") or "")
    if step_id in visited:
        return False
    visited.add(step_id)
    dependencies = step.get("depends_on")
    if not isinstance(dependencies, list):
        return False
    return any(_reaches(by_id, by_id[dependency], operation, visited) for dependency in dependencies if dependency in by_id)


def _ancestor_ids(by_id: dict[str, JsonObject], step: JsonObject) -> set[str]:
    result: set[str] = set()
    pending = list(step.get("depends_on") if isinstance(step.get("depends_on"), list) else [])
    while pending:
        step_id = pending.pop()
        if not isinstance(step_id, str) or step_id in result or step_id not in by_id:
            continue
        result.add(step_id)
        dependencies = by_id[step_id].get("depends_on")
        if isinstance(dependencies, list):
            pending.extend(dependencies)
    return result


def _validated_anchors(value: JsonValue | object, unit_count: int, node_ids: set[str]) -> list[JsonObject]:
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_ANCHORS:
        raise ResearchExperienceError()
    anchors: list[JsonObject] = []
    seen_ids: set[str] = set()
    covered_units: set[int] = set()
    for raw in value:
        if not isinstance(raw, dict) or set(raw) != ANCHOR_KEYS:
            raise ResearchExperienceError()
        evidence_id = raw.get("evidence_id")
        units = _unit_indexes(raw.get("request_units"), unit_count)
        if (
            not isinstance(evidence_id, str)
            or STRUCTURE_ID_RE.fullmatch(evidence_id) is None
            or evidence_id not in node_ids
            or evidence_id in seen_ids
        ):
            raise ResearchExperienceError()
        seen_ids.add(evidence_id)
        covered_units.update(units)
        anchors.append({"evidence_id": evidence_id, "request_units": units})
    if covered_units != set(range(unit_count)):
        raise ResearchExperienceError()
    return anchors


def _validated_visual_ids(value: JsonValue | object, anchor_ids: set[str]) -> list[str]:
    if not isinstance(value, list) or len(value) > 3:
        raise ResearchExperienceError()
    if any(not isinstance(item, str) or item not in anchor_ids for item in value) or len(value) != len(set(value)):
        raise ResearchExperienceError()
    return list(value)


def _unit_indexes(value: JsonValue | object, upper_bound: int) -> list[int]:
    if not isinstance(value, list) or not value:
        raise ResearchExperienceError()
    if any(not isinstance(item, int) or isinstance(item, bool) or item < 0 or item >= upper_bound for item in value):
        raise ResearchExperienceError()
    if len(value) != len(set(value)):
        raise ResearchExperienceError()
    return list(value)


def _current_records(
    artifact: JsonObject | None,
    *,
    source_id: str,
    parser: str,
    artifact_generation: str,
) -> list[JsonObject]:
    if (
        not isinstance(artifact, dict)
        or artifact.get("version") != 1
        or artifact.get("source_id") != source_id
        or artifact.get("parser") != parser
        or artifact.get("artifact_generation") != artifact_generation
    ):
        return []
    records = artifact.get("experiences")
    if not isinstance(records, list):
        return []
    return [item for item in records[:MAX_EXPERIENCES] if isinstance(item, dict)]


def _artifact(source_id: str, parser: str, artifact_generation: str, records: list[JsonObject]) -> JsonObject:
    return {
        "version": 1,
        "source_id": source_id,
        "parser": parser,
        "artifact_generation": artifact_generation,
        "experiences": records[:MAX_EXPERIENCES],
    }


def _experience_digest(normalized: JsonObject) -> str:
    return hashlib.sha256(
        json.dumps(normalized, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:16]


def _anchor_preview(node: JsonObject) -> JsonObject:
    preview: JsonObject = {"kind": string_value(node.get("kind"))[:32]}
    page = node.get("page")
    if isinstance(page, int) and not isinstance(page, bool) and page > 0:
        preview["page"] = page
    pages: list[int] = []
    raw_pages = node.get("pages")
    if isinstance(raw_pages, list):
        pages = [item for item in raw_pages if isinstance(item, int) and not isinstance(item, bool) and item > 0][:8]
    if pages:
        preview["pages"] = pages
    text = _preview_text(node)
    if text:
        preview["preview"] = text
    if isinstance(node.get("visual_available"), bool):
        preview["visual_available"] = node.get("visual_available")
    return preview


def _preview_text(node: JsonObject) -> str:
    caption_texts = string_list(node.get("caption_texts"))
    candidates = [
        string_value(node.get("text")),
        " ".join(caption_texts),
        string_value(node.get("description")),
        string_value(node.get("label")),
        string_value(node.get("preview")),
    ]
    return next((" ".join(value.split())[:MAX_PREVIEW_CHARS] for value in candidates if value.strip()), "")


def _utc_now() -> str:
    return datetime.now(tz=UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
