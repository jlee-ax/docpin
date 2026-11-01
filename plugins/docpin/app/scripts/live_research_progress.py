"""Display-only metadata from an executing host tool, never evidence."""
from __future__ import annotations

import json
import re
from unicodedata import category

if __package__:
    from .credential_boundary import contains_auth_credential
else:
    from credential_boundary import contains_auth_credential

PHASES = {
    "planning": "Checking the request",
    "structure": "Opening document structure",
    "selecting": "Selecting relevant sections",
    "reading": "Reading selected evidence",
    "visual": "Inspecting selected page visuals",
    "searching": "Finding external sources",
    "candidates": "Comparing source candidates",
    "fetching": "Opening the source",
    "verifying": "Checking source support",
    "closing": "Checking evidence coverage",
    "drafting": "Composing the answer",
    "reviewing": "Reviewing claims and citations",
    "unavailable": "Continuing source recovery",
}
STATES = {"candidate", "selected", "reading", "checking", "unavailable", "query", "focus"}
TOOLS = {"docpin_execute_program", "docpin_external_research", "docpin_inventory", "docpin_spine", "docpin_structure_scout", "docpin_evidence", "docpin_visual_evidence", "docpin_visual_scout", "docpin_close_evidence", "docpin_composition_packet", "docpin_submit_draft", "docpin_review_draft", "docpin_submit_history_answer"}
STEPS = {"inventory_inspected", "evidence_expanded", "evidence_selected", "visual_evidence_inspected", "visual_evidence_verified", "external_sources_verified", "evidence_closed", "composition_prepared", "answer_drafted", "answer_revised", "semantic_reviewed", "revision_reviewed"}
PRIVATE = re.compile(r"https?://|file://|data:image|/(?:Users|home|private|tmp|var|etc|Applications|Volumes)/|[A-Za-z]:\\|\b(?:web-[0-9a-f]{12}|(?:doc|pg|sec|txt|eq|fig|tbl|cap|ref|unk)-\d{4,8}-[0-9a-f]{8})\b|<[^>]*>|[\x00-\x1f\x7f]", re.I)


def english_progress_copy(text: str) -> bool:
    return all(" " <= character <= "~" or category(character).startswith("P") for character in text)


def research_progress_text(value: object, *, bound: bool = False) -> str | None:
    keys = {"phase", "targets", "step", "summary"} if bound else {"phase", "targets"}
    if not isinstance(value, dict) or set(value) != keys:
        return None
    if bound:
        summary = value["summary"]
        if not isinstance(value["step"], str) or value["step"] not in STEPS:
            return None
        if not isinstance(summary, str) or len(summary) > 200 or not english_progress_copy(summary) or PRIVATE.search(summary) or contains_auth_credential(summary):
            return None
        if summary and value["targets"]:
            return None
    if not isinstance(value["phase"], str) or value["phase"] not in PHASES:
        return None
    targets = value["targets"]
    if not isinstance(targets, list) or len(targets) > 3:
        return None
    for target in targets:
        if not isinstance(target, dict) or set(target) != {"label", "detail", "state"}:
            return None
        if not isinstance(target["state"], str) or target["state"] not in STATES:
            return None
        for key, limit in (("label", 100), ("detail", 60)):
            text = target[key]
            if not isinstance(text, str) or len(text) > limit or (key == "label" and not text.strip()):
                return None
            if not english_progress_copy(text) or PRIVATE.search(text) or contains_auth_credential(text):
                return None
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
