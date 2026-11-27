from __future__ import annotations

# noqa: SIZE_OK - one bounded, security-critical Pi evidence trace validator.

import hashlib
import json
import re
from typing import Final

if __package__:
    from .answer_layout import FIELDS as PRESENTATION_FIELDS, normalized_presentation_fields
    from .credential_boundary import redact_auth_credentials
    from .pi_event_trace import answer_receipt, normalized_reviewed_delivery, ordered_external_ids, ordered_structure_ids, reviewer_session_completed
else:
    from answer_layout import FIELDS as PRESENTATION_FIELDS, normalized_presentation_fields
    from credential_boundary import redact_auth_credentials
    from pi_event_trace import answer_receipt, normalized_reviewed_delivery, ordered_external_ids, ordered_structure_ids, reviewer_session_completed


STRUCTURE_ID_RE = re.compile(r"\b(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}\b")
OBLIGATION_ID_RE = re.compile(r"unit-\d+-obligation-\d+")
EVIDENCE_INSUFFICIENT_MESSAGE = "The available document evidence is insufficient to support a reliable answer."
EVIDENCE_PROCESSING_FAILED_MESSAGE = "The research answer could not be completed. Please retry."
MAX_DOCUMENT_CITATIONS_PER_BLOCK: Final = 16
MAX_DRAFT_BLOCKS: Final = 12
MAX_DOCUMENT_CITATIONS: Final = MAX_DOCUMENT_CITATIONS_PER_BLOCK * MAX_DRAFT_BLOCKS
MAX_VISUAL_ANCHORS: Final = 12
MAX_SELECTED_EVIDENCE: Final = MAX_DOCUMENT_CITATIONS + MAX_VISUAL_ANCHORS
CITATION_DETAIL_FIELDS: Final = frozenset({"citation_details", "citation_details_body_sha256", "citation_detail_quotes"})
CITATION_TRANSPORT_FIELDS: Final = CITATION_DETAIL_FIELDS | {"citation_anchors"}
# 192 occurrences x four quotes x 1600 code points, including JSON escaping.
# This bounds the complete compact transport, not a first-come excerpt budget.
MAX_CITATION_DETAIL_BYTES: Final = 8 * 1024 * 1024
FINAL_CITATION_RE: Final = re.compile(r"\[((?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}|web-[0-9a-f]{12})\]")
PRIVATE_CITATION_QUOTE_RE: Final = re.compile(
    r"[\ud800-\udfff\x00-\x08\x0b\x0c\x0e-\x1f]|data:image|file:/{1,3}|"
    r"/(?:Users|tmp|private|var|home|etc|Applications|Volumes|data)(?:/|\b)|"
    r"(?:[A-Za-z]:[\\/]|\\\\[^\s\\]+\\|~/)|https?://[^\s/]+@|"
    r"(?:iVBORw0KGgo|/9j/)[A-Za-z0-9+/=]{32,}|"
    r"(?:^|[\s\"'(=])/(?!/)[A-Za-z_][\w.-]*(?:/[\w.-]+)+", re.IGNORECASE,
)
REQUEST_FAILURE_CODES: Final = frozenset(
    {
        "missing_document_evidence",
        "missing_external_evidence",
        "unsupported_requested_detail",
        "invalid_scope_plan",
    }
)
EXTERNAL_REQUIREMENTS: Final = frozenset({"none", "explicit_source_required", "prerequisite_if_gap"})
VISUAL_CERTIFICATE_STATUSES: Final = frozenset({"resolved", "partial", "unresolved"})
CLOSURE_STATES: Final = frozenset({"closed", "open", "contested"})
CLOSURE_ISSUES: Final = frozenset({
    "none", "closed_support_incomplete", "open_gap_unjustified", "contested_gap_unjustified",
    "state_inconsistent", "paper_evidence_missing", "external_prerequisite_missing", "visual_support_missing",
})
CLOSURE_RECOVERY_ACTIONS: Final = frozenset({"none", "revise_closure", "continue_document", "inspect_visual", "search_external"})


def normalized_visual_certificates(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list):
        return []
    certificates: list[dict[str, object]] = []
    for item in value[:MAX_VISUAL_ANCHORS]:
        if not isinstance(item, dict):
            continue
        evidence_id = item.get("evidence_id")
        status = item.get("status")
        supported = item.get("supported_obligation_ids")
        unresolved = item.get("unresolved_obligation_ids")
        if not isinstance(evidence_id, str) or STRUCTURE_ID_RE.fullmatch(evidence_id) is None:
            continue
        if not isinstance(status, str) or status not in VISUAL_CERTIFICATE_STATUSES:
            continue
        supported_ids = [item for item in supported[:8] if isinstance(item, str) and OBLIGATION_ID_RE.fullmatch(item)] if isinstance(supported, list) else []
        unresolved_ids = [item for item in unresolved[:8] if isinstance(item, str) and OBLIGATION_ID_RE.fullmatch(item)] if isinstance(unresolved, list) else []
        if set(supported_ids).intersection(unresolved_ids):
            continue
        certificates.append({
            "evidence_id": evidence_id,
            "status": status,
            "supported_obligation_ids": supported_ids,
            "unresolved_obligation_ids": unresolved_ids,
        })
    return certificates


def normalized_closure_attempts(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list):
        return []
    attempts: list[dict[str, object]] = []
    for item in value[:3]:
        if not isinstance(item, dict) or not isinstance(item.get("accepted"), bool):
            continue
        raw_units = item.get("units")
        if not isinstance(raw_units, list) or not 0 < len(raw_units) <= 12:
            continue
        units: list[dict[str, object]] = []
        for raw_unit in raw_units:
            if not isinstance(raw_unit, dict):
                break
            request_unit = raw_unit.get("request_unit")
            state = raw_unit.get("state")
            issue = raw_unit.get("issue")
            recovery_action = raw_unit.get("recovery_action")
            unresolved = raw_unit.get("unresolved_obligation_ids")
            if (
                isinstance(request_unit, bool)
                or not isinstance(request_unit, int)
                or not 0 <= request_unit < 12
                or state not in CLOSURE_STATES
                or issue not in CLOSURE_ISSUES
                or recovery_action not in CLOSURE_RECOVERY_ACTIONS
            ):
                break
            unresolved_ids = [entry for entry in unresolved[:8] if isinstance(entry, str) and OBLIGATION_ID_RE.fullmatch(entry)] if isinstance(unresolved, list) else []
            units.append({
                "request_unit": request_unit,
                "state": state,
                "unresolved_obligation_ids": unresolved_ids,
                "issue": issue,
                "recovery_action": recovery_action,
            })
        if len(units) == len(raw_units):
            attempts.append({"accepted": item.get("accepted") is True, "units": units})
    return attempts


def parse_answer_envelope(output: str) -> tuple[str, dict[str, object] | None]:
    stripped = output.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if lines and lines[0].strip().lower() in {"```json", "```"} and lines[-1].strip() == "```":
            stripped = "\n".join(lines[1:-1]).strip()
    try:
        value = json.loads(stripped)
    except json.JSONDecodeError:
        return output, None
    if not isinstance(value, dict):
        return output, None
    answer = value.get("answer")
    if not isinstance(answer, str) or not answer.strip():
        return output, None
    trace = value.get("evidence_trace")
    return answer, trace if isinstance(trace, dict) else None


def packed_citation_detail_fields(details, answer):
    if not details:
        return {}
    result = {"citation_details": details,
              "citation_details_body_sha256": hashlib.sha256(answer.encode()).hexdigest()}
    if len(json.dumps(result, ensure_ascii=False).encode()) <= 32768:
        return result
    quotes, quote_ids, rows = [], {}, []
    for row in details:
        uses = []
        for use in row["uses"]:
            quote = use["quote"]
            if quote not in quote_ids:
                quote_ids[quote] = len(quotes)
                quotes.append(quote)
            item = {key: value for key, value in use.items() if key not in {"quote", "assertion"}}
            item["quote_ref"] = quote_ids[quote]
            assertion = use.get("assertion")
            if assertion is not None:
                item["assertion_range"] = [answer.index(assertion), len(assertion)]
            uses.append(item)
        rows.append({**row, "uses": uses})
    return {**result, "citation_details": rows, "citation_detail_quotes": quotes}


def expanded_citation_detail_use(use, quotes, answer):
    if not isinstance(use, dict):
        return {}
    result = {key: value for key, value in use.items() if key not in {"quote_ref", "assertion_range"}}
    if "quote_ref" in use:
        ref = use["quote_ref"]
        if "quote" in use or type(ref) is not int or not 0 <= ref < len(quotes):
            return {}
        result["quote"] = quotes[ref]
    if "assertion_range" in use:
        span = use["assertion_range"]
        if ("assertion" in use or not isinstance(span, list) or len(span) != 2
                or any(type(n) is not int for n in span) or span[0] < 0
                or not 0 < span[1] <= 1600 or sum(span) > len(answer)):
            return {}
        result["assertion"] = answer[span[0]:sum(span)]
    return result


def rebind_projected_citation_details(trace, source_answer, answer, source_parts, parts, retained_ids):
    """Rebind optional excerpts through the exact saved projection, without new authority."""
    if (not isinstance(trace.get("citation_details"), list)
            or trace.get("citation_details_body_sha256") != hashlib.sha256(source_answer.encode()).hexdigest()
            or len(source_parts) != len(retained_ids) or len(set(retained_ids)) != len(retained_ids)
            or "\n\n".join(source_parts) != source_answer or "\n\n".join(parts) != answer):
        return {}
    offsets, total = [], 0
    for part in parts:
        offsets.append(total)
        total += len(FINAL_CITATION_RE.findall(part))
    occurrences, old = {}, 0
    for source, index in zip(source_parts, retained_ids):
        if type(index) is not int or not 0 <= index < len(parts) or parts[index] != source:
            return {}
        for local, evidence_id in enumerate(FINAL_CITATION_RE.findall(source)):
            occurrences[old] = (offsets[index] + local, evidence_id)
            old += 1
    details = []
    quotes = trace.get("citation_detail_quotes", [])
    for row in trace["citation_details"]:
        target = occurrences.get(row["occurrence"])
        if target is None or target[1] != row["evidence_id"]:
            continue
        item = {**row, "occurrence": target[0], "uses": [
            expanded_citation_detail_use(use, quotes, source_answer) for use in row["uses"]]}
        details.append(item)
    return packed_citation_detail_fields(details, answer)


def normalized_citation_anchors(trace, answer):
    """Bind host-inserted source links to their exact UTF-16 positions, independently of quote availability."""
    raw = trace.get("citation_anchors")
    if (type(trace.get("answer_presentation_version")) is not int or trace["answer_presentation_version"] != 2
            or not isinstance(answer, str) or len(answer) > 65536 or type(raw) is not dict
            or set(raw) != {"body_sha256", "occurrences"} or type(raw["occurrences"]) is not list
            or not 1 <= len(raw["occurrences"]) <= 512):
        return {}
    if not ((trace.get("sufficiency") == "sufficient" and sufficient_trace_is_verifiable(trace, answer))
            or reviewed_limited_answer_is_deliverable(trace, answer)):
        return {}
    try:
        encoded = answer.encode()
        if len(encoded) > 65536 or hashlib.sha256(encoded).hexdigest() != raw["body_sha256"]:
            return {}
        view = answer.encode("utf-16-le")
    except UnicodeError:
        return {}
    allowed = {x for k in ("citation_ids", "external_citation_ids") if isinstance(trace.get(k), list)
               for x in trace[k] if isinstance(x, str)}
    previous_end = 0
    for row in raw["occurrences"]:
        if type(row) is not dict or set(row) != {"start", "evidence_id"}:
            return {}
        pos, eid = row["start"], row["evidence_id"]
        if type(pos) is not int or not previous_end <= pos < len(view) // 2 or type(eid) is not str or eid not in allowed:
            return {}
        token = f"[{eid}]"
        if not FINAL_CITATION_RE.fullmatch(token) or not view.startswith(token.encode("utf-16-le"), 2 * pos):
            return {}
        previous_end = pos + len(token)
    return {"citation_anchors": raw}


def normalized_citation_detail_fields(trace: dict[str, object], answer: str | None) -> dict[str, object]:
    return {**normalized_citation_anchors(trace, answer), **_normalized_quote_details(trace, answer)}


def _normalized_quote_details(trace: dict[str, object], answer: str | None) -> dict[str, object]:
    """Explanatory excerpts only; these never grant citation or review authority."""
    digest = trace.get("citation_details_body_sha256")
    raw = trace.get("citation_details")
    quotes = trace.get("citation_detail_quotes", [])
    if (not isinstance(answer, str) or not isinstance(digest, str)
        or re.fullmatch(r"[0-9a-f]{64}", digest) is None or not isinstance(raw, list)
        or not isinstance(quotes, list) or len(quotes) > MAX_DOCUMENT_CITATIONS * 4):
        return {}
    try:
        if hashlib.sha256(answer.encode("utf-8")).hexdigest() != digest:
            return {}
    except UnicodeEncodeError:
        return {}
    markers = [match.group(1) for match in FINAL_CITATION_RE.finditer(answer)]
    allowed = {item for key in ("citation_ids", "external_citation_ids")
        for item in (trace.get(key) if isinstance(trace.get(key), list) else []) if isinstance(item, str)}
    details: list[dict[str, object]] = []
    seen: set[int] = set()
    for item in raw[:MAX_DOCUMENT_CITATIONS]:
        if not isinstance(item, dict):
            continue
        occurrence, evidence_id, raw_uses = item.get("occurrence"), item.get("evidence_id"), item.get("uses")
        if (type(occurrence) is not int or not 0 <= occurrence < len(markers) or occurrence in seen
            or not isinstance(evidence_id, str) or evidence_id not in allowed or markers[occurrence] != evidence_id
            or not isinstance(raw_uses, list)):
            continue
        uses: list[dict[str, object]] = []
        detail = {"occurrence": occurrence, "evidence_id": evidence_id, "uses": uses}
        for raw_use in raw_uses[:4]:
            use = expanded_citation_detail_use(raw_use, quotes, answer)
            if not isinstance(use, dict):
                continue
            kind, quote = use.get("kind"), use.get("quote")
            if (kind not in ("direct_fact", "derivation_premise") or not isinstance(quote, str)
                or not quote.strip() or len(quote) > 1600 or PRIVATE_CITATION_QUOTE_RE.search(quote)
                or redact_auth_credentials(quote, "[redacted secret]") != quote):
                continue
            normalized_use: dict[str, object] = {"kind": kind, "quote": quote}
            assertion = use.get("assertion")
            if assertion is not None:
                if (not isinstance(assertion, str) or not assertion.strip() or len(assertion) > 1600
                    or assertion not in answer or PRIVATE_CITATION_QUOTE_RE.search(assertion)
                    or redact_auth_credentials(assertion, "[redacted secret]") != assertion):
                    continue
                normalized_use["assertion"] = assertion
            start, end = use.get("page_start"), use.get("page_end")
            if start is not None or end is not None:
                if type(start) is not int or type(end) is not int or not 1 <= start <= end <= 10000:
                    continue
                normalized_use.update(page_start=start, page_end=end)
            uses.append(normalized_use)
        if uses:
            details.append(detail)
            seen.add(occurrence)
    return packed_citation_detail_fields(details, answer)


def normalized_worker_evidence_trace(trace: dict[str, object], answer: str | None = None) -> dict[str, object]:
    normalized = {key: value for key, value in trace.items() if key not in CITATION_TRANSPORT_FIELDS | PRESENTATION_FIELDS}
    sufficiency = str(normalized.get("sufficiency") or "tool_unavailable").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "sufficient": "sufficient",
        "yes": "sufficient",
        "complete": "sufficient",
        "green": "sufficient",
        "enough": "sufficient",
        "adequate": "sufficient",
        "insufficient": "insufficient",
        "partial": "insufficient",
        "partially_sufficient": "insufficient",
        "limited": "insufficient",
        "not_enough": "insufficient",
        "not_ready": "not_ready",
        "pending": "not_ready",
        "preparing": "not_ready",
        "tool_unavailable": "tool_unavailable",
        "tools_unavailable": "tool_unavailable",
        "tool_unavailable_or_not_used": "tool_unavailable",
        "processing_failed": "processing_failed",
    }
    normalized["sufficiency"] = aliases.get(sufficiency, "insufficient")
    passes = normalized.get("inspection_passes")
    normalized["inspection_passes"] = min(max(passes, 0), 4) if isinstance(passes, int) else 0
    normalized["expansion_exhausted"] = normalized.get("expansion_exhausted") is True
    normalized["retry_recommended"] = normalized.get("retry_recommended") is True
    normalized["external_search_performed"] = normalized.get("external_search_performed") is True
    requirements = normalized.get("planned_external_requirements")
    normalized["planned_external_requirements"] = [
        item for item in requirements[:12]
        if isinstance(item, str) and item in EXTERNAL_REQUIREMENTS
    ] if isinstance(requirements, list) else []
    visual_requirements = normalized.get("planned_visual_requirements")
    normalized["planned_visual_requirements"] = [
        {
            "required_obligation_ids": [
                item for item in unit.get("required_obligation_ids", [])[:8]
                if isinstance(item, str) and OBLIGATION_ID_RE.fullmatch(item)
            ],
            "conditional_obligation_ids": [
                item for item in unit.get("conditional_obligation_ids", [])[:8]
                if isinstance(item, str) and OBLIGATION_ID_RE.fullmatch(item)
            ],
        }
        for unit in visual_requirements[:12]
        if isinstance(unit, dict)
        and isinstance(unit.get("required_obligation_ids"), list)
        and isinstance(unit.get("conditional_obligation_ids"), list)
    ] if isinstance(visual_requirements, list) else []
    visual_attempts = normalized.get("visual_obligation_attempts")
    normalized["visual_obligation_attempts"] = [
        {
            "evidence_id": item["evidence_id"],
            "obligation_ids": [
                obligation_id for obligation_id in item.get("obligation_ids", [])[:8]
                if isinstance(obligation_id, str) and OBLIGATION_ID_RE.fullmatch(obligation_id)
            ],
        }
        for item in visual_attempts[:MAX_VISUAL_ANCHORS]
        if isinstance(item, dict)
        and isinstance(item.get("evidence_id"), str)
        and STRUCTURE_ID_RE.fullmatch(item["evidence_id"])
        and isinstance(item.get("obligation_ids"), list)
    ] if isinstance(visual_attempts, list) else []
    normalized["visual_certificates"] = normalized_visual_certificates(normalized.get("visual_certificates"))
    normalized["closure_attempts"] = normalized_closure_attempts(normalized.get("closure_attempts"))
    fetch_count = normalized.get("external_fetch_count")
    normalized["external_fetch_count"] = min(max(fetch_count, 0), 3) if isinstance(fetch_count, int) else 0
    normalized["claim_evidence_verified"] = normalized.get("claim_evidence_verified") is True
    normalized["boundary_only_verified"] = normalized.get("boundary_only_verified") is True
    normalized["request_fulfillment_verified"] = normalized.get("request_fulfillment_verified") is True
    normalized["finalization_observed"] = normalized.get("finalization_observed") is True
    claim_count = normalized.get("claim_evidence_count")
    normalized["claim_evidence_count"] = min(max(claim_count, 0), 24) if isinstance(claim_count, int) else 0
    request_count = normalized.get("request_fulfillment_count")
    normalized["request_fulfillment_count"] = min(max(request_count, 0), 12) if isinstance(request_count, int) else 0
    for key, limit in (
        ("selected_evidence_ids", MAX_SELECTED_EVIDENCE),
        ("visual_evidence_ids", MAX_VISUAL_ANCHORS),
        ("citation_ids", MAX_DOCUMENT_CITATIONS),
    ):
        value = normalized.get(key)
        normalized[key] = [item for item in value[:limit] if isinstance(item, str) and item] if isinstance(value, list) else []
    external_ids = normalized.get("external_citation_ids")
    normalized["external_citation_ids"] = [item for item in external_ids[:3] if isinstance(item, str) and item] if isinstance(external_ids, list) else []
    external_sources = normalized.get("external_sources")
    normalized["external_sources"] = [
        {"id": item["id"], "title": item["title"], "url": item["url"]}
        for item in external_sources[:3]
        if isinstance(item, dict)
        and all(isinstance(item.get(key), str) and item[key] for key in ("id", "title", "url"))
    ] if isinstance(external_sources, list) else []
    semantic_review = normalized.get("semantic_review")
    review_keys = (
        "request_fulfilled",
        "requested_evidence_available",
        "evidence_supported",
        "scope_proportionate",
        "explanation_complete",
    )
    normalized["semantic_review"] = {
        "performed": isinstance(semantic_review, dict) and semantic_review.get("performed") is True,
        **{
            key: isinstance(semantic_review, dict) and semantic_review.get(key) is True
            for key in review_keys
        },
    }
    failure_code = normalized.get("request_failure_code")
    if not isinstance(failure_code, str) and isinstance(semantic_review, dict):
        failure_code = semantic_review.get("failure_code")
    normalized["request_failure_code"] = (
        failure_code if failure_code == "none" or failure_code in REQUEST_FAILURE_CODES else ""
    )
    normalized.update(normalized_citation_detail_fields({**trace, **normalized}, answer))
    if answer is not None:
        normalized.update(normalized_presentation_fields(trace, answer))
    return normalized


def evidence_trace_messages(trace: dict[str, object] | None) -> list[str]:
    if not isinstance(trace, dict):
        return []
    messages: list[str] = []
    for key in ("evidence_fetch_errors", "external_source_errors", "missing_evidence", "warnings"):
        value = trace.get(key)
        if isinstance(value, list):
            messages.extend(str(item) for item in value if isinstance(item, str))
    return messages


def carry_forward_attempt_activity(
    previous: dict[str, object] | None,
    current: dict[str, object] | None,
) -> dict[str, object] | None:
    if current is None or previous is None:
        return current
    merged = dict(current)
    merged["external_search_performed"] = (
        previous.get("external_search_performed") is True
        or current.get("external_search_performed") is True
    )
    current_requirements = current.get("planned_external_requirements")
    previous_requirements = previous.get("planned_external_requirements")
    merged["planned_external_requirements"] = (
        current_requirements if isinstance(current_requirements, list) and current_requirements
        else previous_requirements if isinstance(previous_requirements, list)
        else []
    )
    for key in ("planned_visual_requirements", "visual_obligation_attempts"):
        current_value = current.get(key)
        previous_value = previous.get(key)
        merged[key] = (
            current_value if isinstance(current_value, list) and current_value
            else previous_value if isinstance(previous_value, list)
            else []
        )
    for key, limit in (("visual_certificates", MAX_VISUAL_ANCHORS), ("closure_attempts", 3)):
        previous_value = previous.get(key)
        current_value = current.get(key)
        combined = (
            (previous_value if isinstance(previous_value, list) else [])
            + (current_value if isinstance(current_value, list) else [])
        )
        merged[key] = combined[-limit:]
    previous_fetches = previous.get("external_fetch_count")
    current_fetches = current.get("external_fetch_count")
    merged["external_fetch_count"] = min(
        3,
        (previous_fetches if isinstance(previous_fetches, int) else 0)
        + (current_fetches if isinstance(current_fetches, int) else 0),
    )
    return merged


def trace_mentions_structure_missing(trace: dict[str, object] | None) -> bool:
    if not isinstance(trace, dict):
        return False
    errors = trace.get("evidence_fetch_errors")
    if not isinstance(errors, list):
        return False
    return any(
        marker in error
        for error in errors
        if isinstance(error, str)
        for marker in ("paper_agent_structure_missing", "paper_agent_inventory_missing")
    )


def trace_has_observed_citation_gap(trace: dict[str, object] | None) -> bool:
    if not isinstance(trace, dict):
        return False
    selected_ids = trace.get("selected_evidence_ids")
    citation_ids = trace.get("citation_ids")
    missing = trace.get("missing_evidence")
    citation_limit_exceeded = isinstance(missing, list) and "citation_limit_exceeded" in missing
    claim_evidence_gap = isinstance(missing, list) and any(
        item in {
            "claim_evidence_missing",
            "claim_evidence_incomplete",
            "claim_evidence_invalid",
            "claim_evidence_not_observed",
            "claim_evidence_citation_mismatch",
        }
        for item in missing
    )
    return citation_limit_exceeded or claim_evidence_gap or (
        trace.get("sufficiency") == "insufficient"
        and trace.get("inventory_inspected") is True
        and isinstance(selected_ids, list)
        and bool(selected_ids)
        and isinstance(citation_ids, list)
        and not citation_ids
        and trace.get("boundary_only_verified") is not True
    )


def trace_has_citation_limit_gap(trace: dict[str, object] | None) -> bool:
    if not isinstance(trace, dict) or trace.get("sufficiency") != "insufficient":
        return False
    missing = trace.get("missing_evidence")
    return isinstance(missing, list) and "citation_limit_exceeded" in missing


def attach_readiness_probe(trace: dict[str, object] | None, probe: dict[str, object] | None, retried: bool = False) -> dict[str, object] | None:
    if trace is None or probe is None:
        return trace
    trace = dict(trace)
    compact = {
        key: value
        for key, value in probe.items()
        if key
        in {
            "base_url",
            "source_id",
            "status_checked",
            "status",
            "ready_level",
            "readiness_state",
            "inventory_capable",
            "evidence_capable",
            "inventory_ok",
            "evidence_probe_ok",
            "ready",
            "error",
            "status_error",
            "inventory_error",
            "evidence_probe_error",
        }
        and isinstance(value, (str, bool))
    }
    compact["retried_after_probe"] = retried
    trace["readiness_probe"] = compact
    return trace


def should_retry_after_readiness_probe(trace: dict[str, object] | None, probe: dict[str, object] | None) -> bool:
    if not isinstance(trace, dict) or not isinstance(probe, dict):
        return False
    if probe.get("ready") is not True:
        return False
    if trace.get("sufficiency") not in {
        "insufficient",
        "not_ready",
        "tool_unavailable",
        "processing_failed",
    }:
        return False
    return trace_mentions_structure_missing(trace)


def should_probe_after_evidence_result(trace: dict[str, object] | None) -> bool:
    if not isinstance(trace, dict):
        return False
    sufficiency = trace.get("sufficiency")
    if trace_mentions_structure_missing(trace):
        return True
    return sufficiency in {"not_ready", "tool_unavailable"}


def should_retry_after_actionable_gap(trace: dict[str, object] | None) -> bool:
    if not isinstance(trace, dict):
        return False
    if trace_has_observed_citation_gap(trace):
        return True
    return (
        trace.get("sufficiency") == "insufficient"
        and trace.get("retry_recommended") is True
        and trace.get("expansion_exhausted") is not True
        and isinstance(trace.get("inspection_passes"), int)
        and int(trace["inspection_passes"]) > 0
    )


def claim_requires_evidence_trace(claim: dict[str, object]) -> bool:
    return claim.get("chat_mode") == "evidence" or isinstance(claim.get("paper_research_prompt"), str)


def unverifiable_evidence_trace(reason: str) -> dict[str, object]:
    return {
        "mode": "evidence",
        "inventory_inspected": False,
        "inspection_passes": 0,
        "expansion_exhausted": False,
        "retry_recommended": False,
        "selected_evidence_ids": [],
        "visual_evidence_ids": [],
        "citation_ids": [],
        "external_citation_ids": [],
        "external_sources": [],
        "external_search_performed": False,
        "planned_external_requirements": [],
        "visual_certificates": [],
        "closure_attempts": [],
        "external_fetch_count": 0,
        "claim_evidence_verified": False,
        "claim_evidence_count": 0,
        "sufficiency": "tool_unavailable",
        "missing_evidence": ["A verifiable evidence_trace envelope was not returned."],
        "warnings": [reason],
        "truncated": False,
    }


def insufficient_evidence_trace(reason: str) -> dict[str, object]:
    return {
        "mode": "evidence",
        "inventory_inspected": False,
        "inspection_passes": 0,
        "expansion_exhausted": False,
        "retry_recommended": False,
        "selected_evidence_ids": [],
        "visual_evidence_ids": [],
        "citation_ids": [],
        "external_citation_ids": [],
        "external_sources": [],
        "external_search_performed": False,
        "planned_external_requirements": [],
        "visual_certificates": [],
        "closure_attempts": [],
        "external_fetch_count": 0,
        "claim_evidence_verified": False,
        "claim_evidence_count": 0,
        "sufficiency": "insufficient",
        "missing_evidence": ["A sufficient Evidence answer must cite fetched evidence ids."],
        "warnings": [reason],
        "truncated": False,
    }


def raw_trace_is_bounded(trace: dict[str, object]) -> bool:
    lists_bounded = all(
        not isinstance(trace.get(key), list) or len(trace[key]) <= limit
        for key, limit in (
            ("selected_evidence_ids", MAX_SELECTED_EVIDENCE),
            ("visual_evidence_ids", MAX_VISUAL_ANCHORS),
            ("citation_ids", MAX_DOCUMENT_CITATIONS),
            ("external_citation_ids", 3),
            ("external_sources", 3),
            ("planned_visual_requirements", 12),
            ("visual_obligation_attempts", MAX_VISUAL_ANCHORS),
            ("visual_certificates", MAX_VISUAL_ANCHORS),
            ("closure_attempts", 3),
        )
    )
    return lists_bounded


def answer_structure_ids(answer: str) -> list[str]:
    return ordered_structure_ids(answer)


def answer_provenance_is_verifiable(trace: dict[str, object], answer: str = "") -> bool:
    selected = trace.get("selected_evidence_ids")
    visual = trace.get("visual_evidence_ids")
    citations = trace.get("citation_ids")
    external_citations = trace.get("external_citation_ids")
    external_sources = trace.get("external_sources")
    selected_ids = {item for item in selected if isinstance(item, str) and item} if isinstance(selected, list) else set()
    citation_ids = [item for item in citations if isinstance(item, str) and item] if isinstance(citations, list) else []
    base_valid = (
        trace.get("inventory_inspected") is True
        and bool(selected_ids)
        and all(item in selected_ids for item in citation_ids)
    )
    if isinstance(visual, list) and not all(isinstance(item, str) and item in selected_ids for item in visual):
        return False
    external_citation_ids = [item for item in external_citations if isinstance(item, str) and item] if isinstance(external_citations, list) else []
    external_source_ids = {
        item["id"]
        for item in external_sources
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    } if isinstance(external_sources, list) else set()
    reviewer_sessions = trace.get("reviewer_sessions")
    reviewer_completed = (
        any(reviewer_session_completed(session) for session in reviewer_sessions)
        if isinstance(reviewer_sessions, list)
        else False
    )
    external_audit = trace.get("external_source_audit")
    audited_sources = external_audit.get("sources") if isinstance(external_audit, dict) else None
    external_authority_verified = not external_citation_ids or (
        isinstance(external_audit, dict)
        and external_audit.get("complete") is True
        and isinstance(audited_sources, list)
        and {item.get("source_id") for item in audited_sources if isinstance(item, dict)} == set(external_citation_ids)
        and all(
            isinstance(item, dict)
            and item.get("acceptable") is True
            and (
                (item.get("support_scope", "direct") == "direct" and item.get("authority") in {"primary", "official"})
                or (
                    item.get("support_scope") == "orientation"
                    and item.get("authority") in {"primary", "official", "secondary"}
                )
            )
            for item in audited_sources
        )
    )
    answer_ids = answer_structure_ids(answer)
    answer_external_ids = ordered_external_ids(answer)
    citation_set = set(citation_ids)
    external_only_supported = (
        not answer_ids and bool(answer_external_ids)
        and (trace.get("sufficiency") == "sufficient" or (
            trace.get("sufficiency") == "insufficient"
            and normalized_reviewed_delivery(trace) is not None
            and isinstance(trace.get("semantic_review"), dict)
            and all(type(trace["semantic_review"].get(key)) is bool
                    for key in ("request_fulfilled", "explanation_complete"))
        ))
        and type(trace.get("external_fetch_count")) is int and 1 <= trace["external_fetch_count"] <= 3
        and external_authority_verified and isinstance(audited_sources, list)
        and len(audited_sources) == len(answer_external_ids)
        and all(isinstance(item, dict) and item.get("support_scope", "direct") == "direct" for item in audited_sources)
    )
    return (
        (base_valid or external_only_supported)
        and (bool(answer_ids) or external_only_supported or (
            trace.get("boundary_only_verified") is True
            and trace.get("inventory_inspected") is True and bool(selected_ids)
            and not answer_external_ids
            and isinstance(trace.get("semantic_review"), dict)
            and trace["semantic_review"].get("requested_evidence_available") is False
        ))
        and len(answer_ids) <= MAX_DOCUMENT_CITATIONS
        and set(answer_ids) == citation_set
        and all(item in selected_ids for item in answer_ids)
        and trace.get("claim_evidence_verified") is True
        and isinstance(trace.get("claim_evidence_count"), int)
        and int(trace["claim_evidence_count"]) > 0
        and answer_external_ids == external_citation_ids
        and all(item in external_source_ids for item in answer_external_ids)
        and reviewer_completed
        and external_authority_verified
        and trace.get("finalization_observed") is True
    )


def sufficient_trace_is_verifiable(trace: dict[str, object], answer: str = "") -> bool:
    semantic_review = trace.get("semantic_review")
    return trace.get("delivery_status") != "reviewed_limited" and trace.get("request_failure_code") == "none" and trace.get("request_fulfillment_verified") is True and trace.get("scope_audit_verified") is True and answer_provenance_is_verifiable(trace, answer) and isinstance(semantic_review, dict) and all(
        semantic_review.get(key) is True
        for key in (
            "performed",
            "request_fulfilled",
            "requested_evidence_available",
            "evidence_supported",
            "scope_proportionate",
            "explanation_complete",
        )
    )


def grounded_partial_answer_is_verifiable(trace: dict[str, object], answer: str) -> bool:
    semantic_review = trace.get("semantic_review")
    return trace.get("request_failure_code") in REQUEST_FAILURE_CODES and trace.get("scope_audit_verified") is True and answer_provenance_is_verifiable(trace, answer) and isinstance(semantic_review, dict) and semantic_review.get("requested_evidence_available") is False and all(
        semantic_review.get(key) is True
        for key in ("performed", "evidence_supported", "scope_proportionate", "explanation_complete")
    )


def reviewed_limited_answer_is_deliverable(trace: dict[str, object], answer: str) -> bool:
    delivery = normalized_reviewed_delivery(trace)
    semantic = trace.get("semantic_review")
    sessions = trace.get("reviewer_sessions")
    return (
        delivery is not None and trace.get("sufficiency") == "insufficient"
        and delivery["delivery_receipt"]["answer_receipt"] == answer_receipt(answer)
        and isinstance(semantic, dict) and semantic.get("performed") is True
        and semantic.get("evidence_supported") is True
        and isinstance(sessions, list) and len(sessions) == 1
        and isinstance(sessions[0], dict)
        and sessions[0].get("generation") == delivery["delivery_receipt"]["reviewer_generation"]
        and sessions[0].get("accepted") is False and reviewer_session_completed(sessions[0])
        and raw_trace_is_bounded(trace) and answer_citations_match_trace(trace, answer)
        and answer_provenance_is_verifiable(trace, answer)
        and redact_auth_credentials(answer, "[redacted secret]") == answer
    )


def answer_citations_match_trace(trace: dict[str, object], answer: str) -> bool:
    citations = trace.get("citation_ids")
    external_citations = trace.get("external_citation_ids")
    trace_ids = [item for item in citations if isinstance(item, str) and item] if isinstance(citations, list) else []
    trace_external_ids = [item for item in external_citations if isinstance(item, str) and item] if isinstance(external_citations, list) else []
    return ordered_structure_ids(answer) == trace_ids and ordered_external_ids(answer) == trace_external_ids


def citation_mismatch_trace(trace: dict[str, object]) -> dict[str, object]:
    trace = {key: value for key, value in trace.items() if key not in CITATION_TRANSPORT_FIELDS | PRESENTATION_FIELDS}
    missing = trace.get("missing_evidence")
    bounded_missing = [item for item in missing if isinstance(item, str) and item] if isinstance(missing, list) else []
    if "answer_citation_trace_mismatch" not in bounded_missing:
        bounded_missing.insert(0, "answer_citation_trace_mismatch")
    trace.update({
        "sufficiency": "insufficient",
        "citation_ids": [],
        "external_citation_ids": [],
        "missing_evidence": bounded_missing[:8],
    })
    return trace


def processing_failed_trace(trace: dict[str, object]) -> dict[str, object]:
    failed = {key: value for key, value in trace.items() if key not in CITATION_TRANSPORT_FIELDS | PRESENTATION_FIELDS}
    for key in ("delivery_status", "quality_notes", "delivery_receipt"):
        failed.pop(key, None)
    warnings = failed.get("warnings")
    bounded_warnings = [
        item for item in warnings
        if isinstance(item, str) and item
    ] if isinstance(warnings, list) else []
    if "answer_pipeline_incomplete" not in bounded_warnings:
        bounded_warnings.insert(0, "answer_pipeline_incomplete")
    failed.update({
        "sufficiency": "processing_failed",
        "retry_recommended": True,
        "missing_evidence": [],
        "warnings": bounded_warnings[:8],
    })
    return failed


def result_from_raw_answer(
    claim: dict[str, object],
    raw_answer: str,
    readiness_probe: dict[str, object] | None = None,
    retried_after_probe: bool = False,
) -> tuple[str, str, dict[str, object] | None]:
    if not claim_requires_evidence_trace(claim):
        return "processed", raw_answer, None
    answer, evidence_trace = parse_answer_envelope(raw_answer)
    if claim_requires_evidence_trace(claim) and evidence_trace is None:
        return (
            "processed",
            "Evidence mode could not verify an evidence-backed answer because the worker did not return the required evidence_trace envelope. Retry Evidence after the document evidence tools are available, or use Quick for a non-evidence answer.",
            attach_readiness_probe(
                unverifiable_evidence_trace("Worker output was plain text instead of {answer, evidence_trace}."),
                readiness_probe,
                retried_after_probe,
            ),
        )
    if evidence_trace is not None:
        raw_trace_bounded = raw_trace_is_bounded(evidence_trace)
        evidence_trace = normalized_worker_evidence_trace(evidence_trace, answer)
        if any(key in evidence_trace for key in ("delivery_status", "quality_notes", "delivery_receipt")):
            if not raw_trace_bounded or not reviewed_limited_answer_is_deliverable(evidence_trace, answer):
                return "failed", EVIDENCE_PROCESSING_FAILED_MESSAGE, processing_failed_trace(evidence_trace)
            return "processed", answer, attach_readiness_probe(evidence_trace, readiness_probe, retried_after_probe)
        if claim_requires_evidence_trace(claim) and not answer_citations_match_trace(evidence_trace, answer):
            return (
                "processed",
                "이번 Evidence 답변은 확인된 근거와 인용을 완전히 연결하지 못했습니다. 같은 질문을 Evidence로 다시 보내 주세요.",
                attach_readiness_probe(
                    citation_mismatch_trace(evidence_trace),
                    readiness_probe,
                    retried_after_probe,
                ),
            )
        if (
            claim_requires_evidence_trace(claim)
            and evidence_trace.get("sufficiency") == "sufficient"
            and (not raw_trace_bounded or not sufficient_trace_is_verifiable(evidence_trace, answer))
        ):
            return (
                "processed",
                "Evidence mode could not verify an evidence-backed answer because the worker marked the answer sufficient without inspected inventory, selected evidence ids, and citation ids. Retry Evidence after document evidence is ready, or use Quick for a non-evidence answer.",
                attach_readiness_probe(
                    insufficient_evidence_trace("Worker returned sufficiency=sufficient without verifiable evidence ids."),
                    readiness_probe,
                    retried_after_probe,
                ),
            )
        evidence_trace = attach_readiness_probe(evidence_trace, readiness_probe, retried_after_probe)
        if (
            evidence_trace.get("sufficiency") != "sufficient"
            and (not raw_trace_bounded or not grounded_partial_answer_is_verifiable(evidence_trace, answer))
        ):
            return (
                "failed",
                EVIDENCE_PROCESSING_FAILED_MESSAGE,
                processing_failed_trace(evidence_trace),
            )
    safe_answer = redact_auth_credentials(answer, "[redacted secret]")
    if isinstance(evidence_trace, dict) and safe_answer != answer:
        for key in CITATION_TRANSPORT_FIELDS:
            evidence_trace.pop(key, None)
        if PRESENTATION_FIELDS.intersection(evidence_trace):
            evidence_trace.update(normalized_presentation_fields(evidence_trace, safe_answer))
    return "processed", safe_answer, evidence_trace
