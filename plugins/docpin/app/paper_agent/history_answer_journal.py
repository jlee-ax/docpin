"""Finite, request-bound History dispatch reservations; no model decisions."""
from __future__ import annotations

import copy
import hashlib
import json
import re

from paper_agent.history_answer import validate_history_answer_trace
from paper_agent.history_retention import validate_history_retention
from paper_agent.models import MAX_PDF_PAGES
from paper_agent.storage import validate_generation, validate_source_id
from scripts.pi_stage_metrics import normalized_history_review_receipts

LIMITS = {"author": 2, "submission": 2, "review": 2, "revision": 1, "protocol": 1}
MAX_ORIGINAL_PAGES = 3


def _digest(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def _validate_original_pages(pages: object) -> None:
    if not isinstance(pages, list) or len(pages) > MAX_ORIGINAL_PAGES:
        raise ValueError("history_original_metadata_invalid")
    seen = set()
    base = {"source_id", "artifact_generation", "page", "pdf_sha256", "draft_sha256", "status"}
    for row in pages:
        if (not isinstance(row, dict) or row.get("status") not in ("reserved", "ready", "failed")
                or set(row) != base | ({"png_sha256", "pixel_scale", "bytes"} if row["status"] == "ready" else set())
                or not isinstance(row["source_id"], str) or not isinstance(row["artifact_generation"], str)
                or type(row["page"]) is not int or not 1 <= row["page"] <= MAX_PDF_PAGES
                or not _digest(row["pdf_sha256"]) or not _digest(row["draft_sha256"])):
            raise ValueError("history_original_metadata_invalid")
        validate_source_id(row["source_id"])
        validate_generation(row["artifact_generation"])
        key = (row["source_id"], row["artifact_generation"], row["page"])
        if key in seen:
            raise ValueError("history_original_metadata_invalid")
        seen.add(key)
        if row["status"] == "ready" and (not _digest(row["png_sha256"])
                or type(row["pixel_scale"]) not in (int, float) or not 0.5 <= row["pixel_scale"] <= 2
                or type(row["bytes"]) is not int or not 1 <= row["bytes"] <= 2 * 1024 * 1024):
            raise ValueError("history_original_metadata_invalid")


def journal_binding(record: dict) -> str:
    if not isinstance(record, dict):
        raise ValueError("history_journal_invalid")
    value = {key: record.get(key) for key in ("request_id", "research_scope_id", "payload", "agent_settings_snapshot")}
    try:
        encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeError):
        raise ValueError("history_journal_invalid") from None
    return hashlib.sha256(encoded).hexdigest()


def _validate_packet(prepared: object) -> None:
    if (not isinstance(prepared, dict) or set(prepared) != {"answer", "evidence_trace"}
            or not isinstance(prepared["answer"], str)):
        raise ValueError("history_prepared_invalid")
    validator = validate_history_retention if isinstance(prepared['evidence_trace'], dict) and 'retention' in prepared['evidence_trace'] else validate_history_answer_trace
    validator(prepared["evidence_trace"], answer=prepared["answer"])


def normalize_history_packet_presentation(prepared: object) -> dict:
    """Copy only a body-checked v3 map into its packet; do not rewrite other receipt fields."""
    if isinstance(prepared, dict) and isinstance(prepared.get("evidence_trace"), dict):
        trace = prepared["evidence_trace"]
        record = trace.get("answer_record")
        if isinstance(record, dict) and record.get("version") == 3:
            if set(prepared) != {"answer", "evidence_trace"} or not isinstance(prepared["answer"], str):
                raise ValueError("history_prepared_invalid")
            checked = validate_history_answer_trace(trace, answer=prepared["answer"])
            return {**prepared, "evidence_trace": {**trace, "answer_record": {
                **record, "answer_presentation": checked["answer_record"]["answer_presentation"]}}}
    _validate_packet(prepared)
    return prepared


def _validate_retained(retained: object, receipts: object, review_count: int) -> None:
    _validate_packet(retained)
    normalized = normalized_history_review_receipts(receipts)
    if normalized is None or normalized != receipts or len(normalized) > review_count:
        raise ValueError("history_retained_review_receipts_invalid")
    trace = retained["evidence_trace"]
    if trace["delivery_status"] in ("source_extract", "navigation_summary"):
        return
    if (trace["delivery_status"] not in {"reviewed_complete", "reviewed_limited", "scope_response"}
            or trace["semantic_review"]["reviewer_generation"] not in {row["generation"] for row in normalized}):
        raise ValueError("history_retained_unreviewed")


def _validate_journal(journal: object) -> None:
    keys = {"version", "binding", "counts", "reservations"}
    if (not isinstance(journal, dict) or not keys <= set(journal) <= keys | {"prepared", "review_receipts", "retained", "retained_review_receipts", "original_pages", "review_input_bindings"}
            or type(journal["version"]) is not int or journal["version"] != 1
            or not isinstance(journal["binding"], str) or not re.fullmatch(r"[a-f0-9]{64}", journal["binding"])
            or not isinstance(journal["counts"], dict) or set(journal["counts"]) != set(LIMITS)
            or any(type(journal["counts"][key]) is not int or not 0 <= journal["counts"][key] <= limit for key, limit in LIMITS.items())
            or not isinstance(journal["reservations"], list) or len(journal["reservations"]) > sum(LIMITS.values())):
        raise ValueError("history_journal_invalid")
    counts = dict.fromkeys(LIMITS, 0)
    operation_ids = set()
    for row in journal["reservations"]:
        if (not isinstance(row, dict) or set(row) != {"id", "phase"}
                or not isinstance(row["id"], str) or not re.fullmatch(r"[a-f0-9]{32}", row["id"])
                or not isinstance(row["phase"], str) or row["phase"] not in LIMITS
                or row["id"] in operation_ids):
            raise ValueError("history_journal_invalid")
        operation_ids.add(row["id"])
        counts[row["phase"]] += 1
        if row["phase"] == "revision":
            counts["author"] += 1
    if counts != journal["counts"]:
        raise ValueError("history_journal_invalid")
    if "original_pages" in journal:
        _validate_original_pages(journal["original_pages"])
    if "review_input_bindings" in journal:
        bindings = journal["review_input_bindings"]
        eligible = {row["id"] for row in journal["reservations"] if row["phase"] in {"review", "protocol"}}
        if (not isinstance(bindings, list) or len(bindings) > LIMITS["review"] + LIMITS["protocol"]
                or any(not isinstance(row, dict) or set(row) != {"operation_id", "input_sha256"}
                       or not isinstance(row["operation_id"], str) or row["operation_id"] not in eligible
                       or not _digest(row["input_sha256"]) for row in bindings)
                or len({row["operation_id"] for row in bindings}) != len(bindings)):
            raise ValueError("history_review_input_invalid")
    if "review_receipts" in journal:
        receipts = normalized_history_review_receipts(journal["review_receipts"])
        if ("prepared" not in journal or receipts is None or receipts != journal["review_receipts"]
                or len(receipts) > counts["review"]):
            raise ValueError("history_review_receipts_invalid")
    if "prepared" in journal:
        _validate_packet(journal["prepared"])
    if "retained" in journal or "retained_review_receipts" in journal:
        if (not {"retained", "retained_review_receipts"} <= set(journal)
                or counts["revision"] != 1 or counts["author"] != LIMITS["author"]):
            raise ValueError("history_retained_invalid")
        _validate_retained(journal["retained"], journal["retained_review_receipts"], counts["review"])


def history_journal(record: dict) -> dict:
    binding = journal_binding(record)
    if "history_answer_journal" not in record:
        return {"version": 1, "binding": binding, "counts": dict.fromkeys(LIMITS, 0), "reservations": []}
    journal = record["history_answer_journal"]
    if isinstance(journal, dict):
        journal = {**journal, **{key: normalize_history_packet_presentation(journal[key])
                                for key in ("prepared", "retained") if key in journal}}
    _validate_journal(journal)
    if journal["binding"] != binding:
        raise ValueError("history_journal_invalid")
    return copy.deepcopy(journal)


def recoverable_history_retained(journal: dict) -> dict | None:
    """An interrupted later review cannot restore an earlier positive certificate."""
    _validate_journal(journal)
    retained = normalize_history_packet_presentation(journal["retained"]) if "retained" in journal else None
    if retained is None:
        return None
    if ("prepared" in journal or retained["evidence_trace"]["delivery_status"] in ("source_extract", "navigation_summary")
            or journal["counts"]["review"] <= len(journal["retained_review_receipts"])):
        return copy.deepcopy(retained)
    trace = retained["evidence_trace"]
    # Validated code-point spans exclude only host-generated citation suffixes.
    answer = "\n\n".join(retained["answer"][block["start"]:block["end"]]
                         for block in trace["answer_record"]["blocks"])
    recovery = {"answer": answer, "evidence_trace": {
        "mode": "history", "graph_revision": trace["graph_revision"],
        "node_ids": [], "source_ids": [], "citation_map": [], "citation_ids": [],
        "sufficiency": "insufficient", "delivery_status": "unreviewed",
        "retention": {"version": 1, "body_sha256": hashlib.sha256(answer.encode("utf-8")).hexdigest(),
                      "reason": "review_protocol_incomplete"},
        "semantic_review": {"performed": False, "accepted": False, "evidence_supported": False}}}
    _validate_packet(recovery)
    return recovery


def reserve_history_phase(journal: dict, phase: object, operation_id: object) -> bool:
    if (not isinstance(phase, str) or phase not in LIMITS
            or not isinstance(operation_id, str) or not re.fullmatch(r"[a-f0-9]{32}", operation_id)):
        raise ValueError("history_reservation_invalid")
    _validate_journal(journal)
    for row in journal["reservations"]:
        if row["id"] == operation_id:
            if row["phase"] != phase:
                raise ValueError("history_reservation_conflict")
            return True
    counts = journal["counts"]
    if "prepared" in journal or counts[phase] >= LIMITS[phase] or (phase == "revision" and counts["author"] >= LIMITS["author"]):
        return False
    counts[phase] += 1
    if phase == "revision":
        counts["author"] += 1
    journal["reservations"].append({"id": operation_id, "phase": phase})
    return True


def reserve_history_repair(journal: dict, retained: object, receipts: object, operation_id: object) -> bool:
    _validate_journal(journal)
    retained = normalize_history_packet_presentation(retained)
    _validate_retained(retained, receipts, journal["counts"]["review"])
    if "retained" in journal:
        if normalize_history_packet_presentation(journal["retained"]) != retained or journal["retained_review_receipts"] != receipts:
            raise ValueError("history_retained_conflict")
    elif any(row["id"] == operation_id for row in journal["reservations"]):
        raise ValueError("history_repair_operation_conflict")
    if journal["counts"]["author"] == 0:
        raise ValueError("history_repair_without_author")
    candidate = copy.deepcopy(journal)
    if not reserve_history_phase(candidate, "revision", operation_id):
        return False
    candidate.update(retained=copy.deepcopy(retained), retained_review_receipts=copy.deepcopy(receipts))
    _validate_journal(candidate)
    journal.clear()
    journal.update(candidate)
    return True


def bind_history_review_input(journal: dict, operation_id: object, input_sha256: object) -> bool:
    _validate_journal(journal)
    if (not isinstance(operation_id, str) or not re.fullmatch(r"[a-f0-9]{32}", operation_id)
            or not _digest(input_sha256)):
        raise ValueError("history_review_input_invalid")
    if not any(row["id"] == operation_id and row["phase"] in {"review", "protocol"} for row in journal["reservations"]):
        raise ValueError("history_review_input_unreserved")
    for row in journal.get("review_input_bindings", []):
        if row["operation_id"] == operation_id:
            if row["input_sha256"] != input_sha256:
                raise ValueError("history_review_input_conflict")
            return True
    if "prepared" in journal:
        raise ValueError("history_review_input_closed")
    journal.setdefault("review_input_bindings", []).append({"operation_id": operation_id, "input_sha256": input_sha256})
    return True


def reserve_history_original_page(journal: dict, source_id: str, generation: str, page: int,
                                  pdf_sha256: str, draft_sha256: str) -> tuple[dict, bool]:
    _validate_journal(journal)
    row = {"source_id": source_id, "artifact_generation": generation, "page": page,
           "pdf_sha256": pdf_sha256, "draft_sha256": draft_sha256, "status": "reserved"}
    _validate_original_pages([row])
    for saved in journal.get("original_pages", []):
        if (saved["source_id"], saved["artifact_generation"], saved["page"]) == (source_id, generation, page):
            if saved["pdf_sha256"] != pdf_sha256:
                raise ValueError("history_original_conflict")
            if saved["status"] != "ready":
                raise ValueError("history_original_" + ("pending" if saved["status"] == "reserved" else "failed"))
            return saved, False
    if "prepared" in journal:
        raise ValueError("history_original_closed")
    if len(journal.get("original_pages", [])) >= MAX_ORIGINAL_PAGES:
        raise ValueError("history_original_budget_exhausted")
    journal.setdefault("original_pages", []).append(row)
    return row, True


def finish_history_original_page(journal: dict, source_id: str, generation: str, page: int,
                                 png_sha256: str | None = None, pixel_scale: float | None = None,
                                 byte_count: int | None = None) -> None:
    _validate_journal(journal)
    for row in journal.get("original_pages", []):
        if (row["source_id"], row["artifact_generation"], row["page"]) == (source_id, generation, page):
            if row["status"] != "reserved":
                raise ValueError("history_original_conflict")
            updated = {**row, "status": "failed" if png_sha256 is None else "ready"}
            if png_sha256 is not None:
                updated.update(png_sha256=png_sha256, pixel_scale=pixel_scale, bytes=byte_count)
            _validate_original_pages([updated])
            row.clear()
            row.update(updated)
            return
    raise ValueError("history_original_unreserved")
