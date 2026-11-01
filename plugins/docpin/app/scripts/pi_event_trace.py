from __future__ import annotations

# noqa: SIZE_OK - one bounded event-stream state machine owns ordering, provenance, and trace emission.

import json
import hashlib
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Final, TypedDict
from urllib.parse import urlparse

if __package__:
    from .credential_boundary import contains_auth_credential
    from .additional_context import normalize_additional_context
    from .live_research_progress import PHASES as LIVE_RESEARCH_PHASES, TOOLS as LIVE_RESEARCH_TOOLS, research_progress_text
    from .pi_errors import PiExecutionError
else:
    from credential_boundary import contains_auth_credential
    from additional_context import normalize_additional_context
    from live_research_progress import PHASES as LIVE_RESEARCH_PHASES, TOOLS as LIVE_RESEARCH_TOOLS, research_progress_text
    from pi_errors import PiExecutionError

MAX_PI_EVENT_LINE_BYTES: Final = 16 * 1024 * 1024
MAX_PI_EVENT_STREAM_BYTES: Final = 256 * 1024 * 1024
MAX_TOOL_TEXT_BYTES: Final = 256 * 1024
MAX_TRACE_TEXT: Final = 320
MAX_ANSWER_ENVELOPE_DEPTH: Final = 3
FENCED_JSON_RE: Final = re.compile(r"```[ \t]*(?:json)?[ \t]*\n(?P<body>.*?)\n?[ \t]*```", re.IGNORECASE | re.DOTALL)
PRIVATE_MODEL_JSON_KEYS: Final = frozenset(
    {
        "citation_ids",
        "claim_evidence",
        "evidence_trace",
        "external_citation_ids",
        "external_sources",
        "missing_evidence",
        "raw_docling_json",
        "request_fulfillment",
        "selected_evidence_ids",
        "selected_images",
        "semantic_review",
        "scope_audit",
        "visual_evidence_ids",
    }
)
MAX_CLAIM_EVIDENCE_ITEMS: Final = 24
MAX_CLAIM_EVIDENCE_TEXT: Final = 1200
MAX_RENDERED_CLAIM_EVIDENCE_TEXT: Final = MAX_CLAIM_EVIDENCE_TEXT + 512
MAX_DOCUMENT_CITATIONS_PER_BLOCK: Final = 16
MAX_DRAFT_BLOCKS: Final = 12
MAX_DOCUMENT_CITATIONS: Final = MAX_DOCUMENT_CITATIONS_PER_BLOCK * MAX_DRAFT_BLOCKS
MAX_VISUAL_ANCHORS: Final = 12
MAX_SELECTED_EVIDENCE: Final = MAX_DOCUMENT_CITATIONS + MAX_VISUAL_ANCHORS
MAX_CLOSURE_TRACE_ATTEMPTS: Final = 3
MAX_CLOSURE_TRACE_UNITS: Final = 12
MAX_EXTERNAL_SEARCH_TRACE_ATTEMPTS: Final = 6
VISUAL_CERTIFICATE_STATUSES: Final = frozenset({"resolved", "partial", "unresolved"})
CLOSURE_STATES: Final = frozenset({"closed", "open", "contested"})
CLOSURE_ISSUES: Final = frozenset({
    "none",
    "closed_support_incomplete",
    "open_gap_unjustified",
    "contested_gap_unjustified",
    "state_inconsistent",
    "paper_evidence_missing",
    "external_prerequisite_missing",
    "visual_support_missing",
})
CLOSURE_RECOVERY_ACTIONS: Final = frozenset({
    "none",
    "revise_closure",
    "continue_document",
    "inspect_visual",
    "search_external",
})
REQUEST_FAILURE_CODES: Final = frozenset(
    {
        "missing_document_evidence",
        "missing_external_evidence",
        "unsupported_requested_detail",
        "invalid_scope_plan",
    }
)
MAX_REQUEST_FULFILLMENT_ITEMS: Final = 24
MAX_REQUEST_FULFILLMENT_TEXT: Final = 1200
MAX_REQUEST_ANSWER_TEXT: Final = 2400
MAX_FINAL_ANSWER_CHARS: Final = 64 * 1024
MAX_KNOWLEDGE_NODES: Final = 24
MAX_KNOWLEDGE_EDGES: Final = 48
PRIVATE_STATIC_TEXT_RE: Final = re.compile(r"(?:data:image|/(?:Users|private|tmp)/)", re.IGNORECASE)
AUDIT_RECEIPT_RE: Final = re.compile(r"[0-9a-f]{64}")
STRUCTURE_ID_RE: Final = re.compile(r"\b(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}\b")
OBLIGATION_ID_RE: Final = re.compile(r"unit-\d+-obligation-\d+")
CITATION_RE: Final = re.compile(r"\[((?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8})\]")
EXTERNAL_ID_RE: Final = re.compile(r"web-[0-9a-f]{12}")
KNOWLEDGE_KEY_RE: Final = re.compile(r"[A-Za-z0-9._:-]{1,64}")
KNOWLEDGE_NODE_ID_RE: Final = re.compile(r"kg-[0-9a-f]{16}")
KNOWLEDGE_SOURCE_RE: Final = re.compile(r"[A-Za-z0-9._:-]{1,160}")
KNOWLEDGE_KINDS: Final = frozenset(
    "concept claim method result equation table figure dataset limitation finding unknown".split()
)
KNOWLEDGE_RELATIONS: Final = frozenset(
    "defines supports contradicts qualifies uses implements derives evaluates produces measures compares extends cites part_of related".split()
)
EXTERNAL_CITATION_RE: Final = re.compile(r"\[(web-[0-9a-f]{12})\]")
TRACE_CODE_RE: Final = re.compile(r"[a-z][a-z0-9_]{0,63}")
EXTERNAL_REQUIREMENTS: Final = frozenset({"none", "explicit_source_required", "prerequisite_if_gap"})
INSPECTION_TOOLS: Final = frozenset({"docpin_inventory", "docpin_spine", "docpin_neighbors", "docpin_evidence_candidates"})
PROGRAM_EXECUTOR_TOOL: Final = "docpin_execute_program"
EXTERNAL_RESEARCH_TOOL: Final = "docpin_external_research"
EXTERNAL_TOOLS: Final = frozenset({"docpin_web_search", "docpin_web_select_candidates", "docpin_web_fetch", EXTERNAL_RESEARCH_TOOL})
SCOUT_TOOLS: Final = frozenset({"docpin_structure_scout", "docpin_visual_scout"})
FINALIZE_TOOL: Final = "docpin_submit_answer"
HISTORY_FINALIZE_TOOL: Final = "docpin_submit_history_answer"
HISTORY_RELATION_REVIEW_TOOL: Final = "docpin_request_history_relation_review"
DRAFT_TOOL: Final = "docpin_submit_draft"
REVIEW_TOOL: Final = "docpin_review_draft"
CLOSE_TOOL: Final = "docpin_close_evidence"
COMPOSITION_TOOL: Final = "docpin_composition_packet"
PUBLIC_PROGRESS_TOOL: Final = "docpin_public_progress"
PUBLIC_PROGRESS_TARGETS: Final = frozenset({
    "docpin_state",
    "docpin_status",
    "docpin_prepare",
    "docpin_experience",
    "docpin_begin_evidence",
    PROGRAM_EXECUTOR_TOOL,
    "docpin_spine",
    "docpin_inventory",
    "docpin_neighbors",
    "docpin_evidence_candidates",
    "docpin_structure_scout",
    "docpin_evidence",
    "docpin_visual_evidence",
    "docpin_visual_scout",
    "docpin_retrieval",
    EXTERNAL_RESEARCH_TOOL,
    CLOSE_TOOL,
    COMPOSITION_TOOL,
    DRAFT_TOOL,
    REVIEW_TOOL,
    FINALIZE_TOOL,
})
PUBLIC_PROGRESS_PRIVATE_RE: Final = re.compile(
    r"(?:\b(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}\b|"
    r"\bweb-[0-9a-f]{12}\b|https?://|data:image|authorization\s*:|x-api-key\s*:|"
    r"\bbearer\s+|\b(?:app|openai)_token\b|/(?:Users|private|tmp|var|home)/)",
    re.IGNORECASE,
)
SOURCE_BOUND_TOOLS: Final = frozenset({
    "docpin_state",
    "docpin_status",
    "docpin_prepare",
    "docpin_experience",
    PROGRAM_EXECUTOR_TOOL,
    "docpin_inventory",
    "docpin_spine",
    "docpin_neighbors",
    "docpin_evidence_candidates",
    "docpin_structure_scout",
    "docpin_evidence",
    "docpin_visual_evidence",
    "docpin_visual_scout",
    "docpin_retrieval",
})


@dataclass(frozen=True, slots=True)
class ToolCall:
    name: str
    args: dict[str, object]
    progress_kind: str


@dataclass(frozen=True, slots=True)
class PublicProgressNote:
    next_tool: str
    headline: str
    detail: str

    def text(self) -> str:
        return json.dumps(
            {"headline": self.headline, "detail": self.detail},
            ensure_ascii=True,
            separators=(",", ":"),
        )


class EvidenceProgress(TypedDict):
    kind: str
    status: str
    text: str


ProgressCallback = Callable[[EvidenceProgress], None]


class LiveEvidenceProgressTracker:
    def __init__(self, callback: ProgressCallback | None, expected_source_id: str = "") -> None:
        self.callback = callback
        self.expected_source_id = expected_source_id
        self.calls: dict[str, ToolCall] = {}
        self.inspection_passes = 0
        self.draft_completions = 0
        self.review_completions = 0
        self.pending_public_progress: PublicProgressNote | None = None
        self.active_public_progress: dict[str, PublicProgressNote] = {}
        self.live_calls: set[str] = set()
        self.live_owner = ""
        self.live_text = ""

    def observe_line(self, line: str) -> None:
        event = json_object(line)
        if event is None:
            return
        event_type = event.get("type")
        if event_type == "tool_execution_start":
            self._observe_start(event)
        elif event_type == "tool_execution_end":
            self._observe_end(event)
        elif event_type == "tool_execution_update":
            call_id = string_value(event.get("toolCallId"))
            call = self.calls.get(call_id)
            if call_id not in self.live_calls or call is None or call_id != self.live_owner:
                return
            if call.name not in LIVE_RESEARCH_TOOLS:
                return
            result = event.get("partialResult")
            details = result.get("details") if isinstance(result, dict) else None
            text = research_progress_text(details.get("research_live")) if isinstance(details, dict) else None
            if text is not None:
                progress = json.loads(text)
                note = self.active_public_progress.get(call_id)
                summary = note.detail if note else LIVE_RESEARCH_PHASES["planning"] if progress["phase"] == "planning" else ""
                progress.update(step=call.progress_kind, summary=summary if not progress["targets"] else "")
                if not progress["targets"] and not progress["summary"]:
                    if self.live_text:
                        emit_progress(self.callback, "research_live", "complete")
                    self.live_text = ""
                    return
                text = research_progress_text(progress, bound=True)
                if text is not None and text != self.live_text:
                    self.live_text = text
                    emit_progress(self.callback, "research_live", "active", text)

    def _observe_start(self, event: dict[str, object]) -> None:
        call_id = string_value(event.get("toolCallId"))
        name = string_value(event.get("toolName"))
        args = event.get("args") if isinstance(event.get("args"), dict) else {}
        if not call_id or not name:
            return
        if name == PUBLIC_PROGRESS_TOOL:
            self.calls[call_id] = ToolCall(name, args, "")
            return
        if name == DRAFT_TOOL:
            progress_kind = "answer_drafted" if self.draft_completions == 0 else "answer_revised"
        elif name == REVIEW_TOOL:
            progress_kind = "semantic_reviewed" if self.review_completions == 0 else "revision_reviewed"
        else:
            progress_kind = tool_progress_kind(name, self.inspection_passes)
        self.calls[call_id] = ToolCall(name, args, progress_kind)
        self.live_calls.add(call_id)
        if self.live_text:
            emit_progress(self.callback, "research_live", "complete")
        self.live_owner, self.live_text = call_id, ""
        emit_progress(self.callback, progress_kind, "active")
        pending = self.pending_public_progress
        self.pending_public_progress = None
        if pending is not None and pending.next_tool == name:
            self.active_public_progress[call_id] = pending
            emit_progress(self.callback, "public_progress", "active", pending.text())

    def _observe_end(self, event: dict[str, object]) -> None:
        call_id = string_value(event.get("toolCallId"))
        call = self.calls.get(call_id)
        if call is None:
            return
        self.live_calls.discard(call_id)
        if self.live_owner == call_id:
            if self.live_text:
                emit_progress(self.callback, "research_live", "complete")
            self.live_owner, self.live_text = "", ""
        result = event.get("result")
        payloads = tool_text_payloads(result)
        error = tool_error(call.name, event.get("isError") is True, payloads)
        if call.name in SOURCE_BOUND_TOOLS:
            ensure_tool_source_argument(call.name, call.args, self.expected_source_id, payloads if error else [])
        if call.name == PUBLIC_PROGRESS_TOOL:
            self.pending_public_progress = None if error else public_progress_note(call, payloads)
            return
        public_note = self.active_public_progress.pop(call_id, None)
        if public_note is not None:
            emit_progress(self.callback, "public_progress", "complete", public_note.text())
        if error:
            if expected_composition_handoff(call.name, error):
                emit_progress(self.callback, call.progress_kind, "complete")
                return
            emit_progress(self.callback, call.progress_kind, "warning", error)
            if call.name in EXTERNAL_TOOLS:
                emit_progress(self.callback, "external_source_issue", "warning", error)
            elif call.name not in {DRAFT_TOOL, REVIEW_TOOL, FINALIZE_TOOL, CLOSE_TOOL, COMPOSITION_TOOL}:
                emit_progress(self.callback, "evidence_fetch_errors", "warning", error)
            return
        if call.name in SOURCE_BOUND_TOOLS:
            ensure_tool_source_result(call, payloads, self.expected_source_id)
        if call.name == PROGRAM_EXECUTOR_TOOL:
            returned_ids = program_executor_result_ids(payloads)
            if not returned_ids:
                emit_progress(self.callback, call.progress_kind, "warning", "evidence_program_receipt_invalid")
                return
            returned_external = program_executor_external_sources(payloads)
            self.inspection_passes = min(4, self.inspection_passes + 1)
            emit_progress(self.callback, "inventory_inspected", "complete", "1 delegated bounded pass")
            if returned_external:
                emit_progress(
                    self.callback,
                    "external_sources_verified",
                    "complete",
                    ", ".join(item["id"] for item in returned_external),
                )
            emit_progress(self.callback, call.progress_kind, "complete", ", ".join(returned_ids[:4]))
            return
        if call.name in INSPECTION_TOOLS:
            self.inspection_passes = min(4, self.inspection_passes + 1)
            detail = f"{self.inspection_passes} bounded passes" if call.progress_kind == "evidence_expanded" else ""
            emit_progress(self.callback, call.progress_kind, "complete", detail)
            return
        if call.name == "docpin_evidence":
            returned_ids = evidence_result_ids(payloads)
            emit_progress(self.callback, call.progress_kind, "complete", ", ".join(returned_ids[:4]))
            result_errors = evidence_result_errors(payloads)
            if result_errors:
                emit_progress(self.callback, "evidence_fetch_errors", "warning", "; ".join(result_errors[:2]))
            return
        if call.name == "docpin_visual_evidence":
            emit_progress(self.callback, call.progress_kind, "complete", string_value(call.args.get("evidence_id")))
            if visual_certificate_observations(payloads):
                emit_progress(self.callback, "visual_evidence_verified", "complete", string_value(call.args.get("evidence_id")))
            return
        if call.name in {"docpin_web_fetch", EXTERNAL_RESEARCH_TOOL}:
            source = external_source_from_payloads(payloads)
            emit_progress(
                self.callback,
                call.progress_kind,
                "complete" if source is not None else "warning",
                source["id"] if source is not None else "external_source_response_invalid",
            )
            return
        if call.name == DRAFT_TOOL:
            self.draft_completions += 1
        elif call.name == REVIEW_TOOL:
            self.review_completions += 1
        emit_progress(self.callback, call.progress_kind, "complete")


def evidence_lifecycle_continuation(lines: Iterable[str], *, composition_started: bool = False) -> tuple[str, str]:
    lines = list(lines)
    calls: dict[str, ToolCall] = {}
    draft_order: list[str] = []
    reviews_by_draft: dict[str, dict[str, object]] = {}
    finalized = False
    composition_handoff_required = False
    pending_progress = False
    preparation_checkpoint = False
    research_checkpoint = False
    evidence_checkpoint = False
    composition_checkpoint = False
    draft_attempted = False
    closure_attempted = False
    closure_recovery = ""
    closure_recovery_reminder = False
    for line in lines:
        event = json_object(line)
        if event is None:
            continue
        if event.get("type") == "tool_execution_start":
            pending_progress = False
            call_id = string_value(event.get("toolCallId"))
            name = string_value(event.get("toolName"))
            args = event.get("args") if isinstance(event.get("args"), dict) else {}
            if name in {PROGRAM_EXECUTOR_TOOL, CLOSE_TOOL}:
                closure_attempted = True
            if name == DRAFT_TOOL:
                draft_attempted = True
            if call_id and name in INSPECTION_TOOLS | {"docpin_experience", "docpin_prepare", "docpin_status", "docpin_evidence", PUBLIC_PROGRESS_TOOL, PROGRAM_EXECUTOR_TOOL, CLOSE_TOOL, COMPOSITION_TOOL, DRAFT_TOOL, REVIEW_TOOL, FINALIZE_TOOL}:
                calls[call_id] = ToolCall(name, args, "")
            continue
        if event.get("type") != "tool_execution_end":
            continue
        call_id = string_value(event.get("toolCallId"))
        call = calls.get(call_id)
        if call is None:
            continue
        payloads = tool_text_payloads(event.get("result"))
        if call.name == CLOSE_TOOL:
            previously_authorized = closure_recovery
            closure_recovery = ""
            closure_recovery_reminder = False
            for payload in payloads:
                if (payload.get("error") == "evidence_fetch_required"
                    and payload.get("retry_available") is True
                    and payload.get("next_tool") == "docpin_evidence"
                    and event.get("isError") is not True):
                    closure_attempted = False
                audit = payload.get("closure_review")
                actions = payload.get("recovery_actions")
                units = audit.get("units") if isinstance(audit, dict) else None
                if (payload.get("error") == "evidence_closure_semantic_rejected"
                    and event.get("isError") is not True
                    and payload.get("retry_available") is True
                    and isinstance(audit, dict) and audit.get("accepted") is False
                    and isinstance(units, list)
                    and isinstance(actions, list) and len(actions) == 1
                    and isinstance(actions[0], str)
                    and actions[0] in {"continue_document", "inspect_visual", "search_external", "revise_closure"}
                    and any(isinstance(unit, dict) and unit.get("valid") is False
                            and unit.get("recovery_action") == actions[0]
                            for unit in units)):
                    closure_recovery = actions[0]
                elif (payload.get("error") == "evidence_closure_recovery_required"
                      and previously_authorized
                      and isinstance(actions, list)
                      and actions == [previously_authorized]):
                    closure_recovery = previously_authorized
                    closure_recovery_reminder = True
        if tool_error(call.name, event.get("isError") is True, payloads):
            continue
        if call.name in {"docpin_experience", "docpin_prepare", "docpin_status"}:
            preparation_checkpoint = preparation_checkpoint or any(payload.get("ok") is True for payload in payloads)
            continue
        if call.name in INSPECTION_TOOLS | {"docpin_evidence"}:
            research_checkpoint = research_checkpoint or any(payload.get("ok") is True for payload in payloads)
            if call.name == "docpin_evidence":
                evidence_checkpoint = evidence_checkpoint or bool(evidence_result_ids(payloads))
            continue
        if call.name == COMPOSITION_TOOL:
            composition_checkpoint = any(payload.get("ok") is True for payload in payloads)
            continue
        if call.name == PUBLIC_PROGRESS_TOOL:
            pending_progress = any(
                payload.get("ok") is True and payload.get("queued") is True
                and payload.get("next_tool") == call.args.get("next_tool")
                and bool(call.args.get("next_tool"))
                for payload in payloads
            )
            continue
        if call.name in {PROGRAM_EXECUTOR_TOOL, CLOSE_TOOL}:
            composition_handoff_required = any(
                payload.get("ok") is True
                and payload.get("accepted") is True
                and payload.get("composition_handoff_required") is True
                for payload in payloads
            )
            continue
        if call.name == DRAFT_TOOL:
            draft_id = response_identifier(payloads, "draft_id", "draft-")
            if draft_id and draft_id not in draft_order:
                draft_order.append(draft_id)
            continue
        if call.name == REVIEW_TOOL:
            review_id = response_identifier(payloads, "review_id", "review-")
            draft_id = response_identifier(payloads, "draft_id", "draft-")
            if review_id and draft_id:
                accepted = any(payload.get("ok") is True and payload.get("accepted") is True for payload in payloads)
                revision_contract = next(
                    (payload.get("revision_contract") for payload in payloads if isinstance(payload.get("revision_contract"), dict)),
                    None,
                )
                reviews_by_draft[draft_id] = {
                    "review_id": review_id,
                    "accepted": accepted,
                    "reviewed_limited": any(review_allows_limited_delivery(payload) for payload in payloads),
                    "revision_available": revision_contract is not None,
                }
            continue
        if call.name == FINALIZE_TOOL:
            draft_id = string_value(call.args.get("draft_id"))
            review_id = string_value(call.args.get("review_id"))
            review = reviews_by_draft.get(draft_id)
            finalized = any(
                payload.get("ok") is True
                and payload.get("accepted") is True
                and payload.get("draft_id") == draft_id
                and payload.get("review_id") == review_id
                for payload in payloads
            ) and review is not None and review.get("accepted") is True and review.get("review_id") == review_id
            if not finalized and review is not None and review.get("reviewed_limited") is True:
                finalized = accepted_final_submission_observed(lines)
    if finalized:
        return "", ""
    if composition_handoff_required and not draft_order:
        if composition_started:
            return ("composition_needs_draft", "composition_needs_draft:once") if (
                not draft_attempted and (pending_progress or composition_checkpoint)
            ) else ("", "")
        reason = "closed_evidence_needs_composition"
        return reason, f"{reason}:accepted"
    if not draft_order:
        if closure_recovery:
            suffix = ":reminder" if closure_recovery_reminder else ""
            return "closure_needs_recovery", f"closure_needs_recovery:{closure_recovery}{suffix}"
        if pending_progress:
            return "public_progress_needs_research", "public_progress_needs_research:once"
        if research_checkpoint and not closure_attempted:
            if not evidence_checkpoint:
                return "research_needs_evidence", "research_needs_evidence:once"
            return "research_needs_closure", "research_needs_closure:once"
        if preparation_checkpoint and not closure_attempted:
            return "research_needs_inventory", "research_needs_inventory:once"
        return "", ""
    latest_draft = draft_order[-1]
    latest_review = reviews_by_draft.get(latest_draft)
    if latest_review is None:
        reason = "draft_needs_review"
        return reason, f"{reason}:{latest_draft}"
    if latest_review.get("accepted") is True or latest_review.get("reviewed_limited") is True:
        reason = "accepted_review_needs_finalization"
        return reason, f"{reason}:{latest_draft}:{latest_review.get('review_id')}"
    if len(draft_order) < 2 and latest_review.get("revision_available") is True:
        reason = "rejected_review_needs_revision"
        return reason, f"{reason}:{latest_draft}:{latest_review.get('review_id')}"
    return "", ""


def evidence_lifecycle_continuation_reason(lines: Iterable[str]) -> str:
    return evidence_lifecycle_continuation(lines)[0]


def accepted_final_submission_observed(lines: Iterable[str]) -> bool:
    lines = list(lines)
    final_calls: dict[str, str] = {}
    for line in lines:
        event = json_object(line)
        if event is None:
            continue
        call_id = string_value(event.get("toolCallId"))
        tool_name = string_value(event.get("toolName"))
        if event.get("type") == "tool_execution_start" and tool_name in {
            FINALIZE_TOOL, HISTORY_FINALIZE_TOOL, HISTORY_RELATION_REVIEW_TOOL,
        } and call_id:
            final_calls[call_id] = tool_name
            continue
        if event.get("type") != "tool_execution_end" or call_id not in final_calls or event.get("isError") is True:
            continue
        payloads = tool_text_payloads(event.get("result"))
        if final_calls[call_id] == FINALIZE_TOOL and any(
            payload.get("ok") is True and payload.get("accepted") is True
            and not any(isinstance(value, dict) and any(key in value for key in ("delivery_status", "quality_notes", "delivery_receipt"))
                        for value in (payload, payload.get("audit")))
            for payload in payloads
        ):
            return True
        if final_calls[call_id] == FINALIZE_TOOL and any(
            payload.get("ok") is True and payload.get("accepted") is False
            and reviewed_limited_notes(payload) is not None for payload in payloads
        ):
            try:
                envelope = json.loads(evidence_envelope_from_lines(lines))
            except (PiExecutionError, ValueError):
                return False
            return normalized_reviewed_delivery(envelope.get("evidence_trace")) is not None
        if final_calls[call_id] == HISTORY_FINALIZE_TOOL and any(
            payload.get("ok") is True
            and isinstance(payload.get("answer"), str)
            and isinstance(payload.get("history_trace"), dict)
            and payload["history_trace"].get("mode") == "history"
            and isinstance(payload["history_trace"].get("semantic_review"), dict)
            and payload["history_trace"]["semantic_review"].get("performed") is True
            and payload["history_trace"]["semantic_review"].get("accepted") is True
            for payload in payloads
        ):
            return True
        if final_calls[call_id] == HISTORY_RELATION_REVIEW_TOOL and any(
            payload.get("ok") is True
            and isinstance(payload.get("answer"), str)
            and isinstance(payload.get("history_trace"), dict)
            and payload["history_trace"].get("mode") == "history_relation_review"
            and re.fullmatch(r"hr-[0-9a-f]{24}", string_value(payload["history_trace"].get("proposal_id"))) is not None
            for payload in payloads
        ):
            return True
    return False


def evidence_envelope_from_jsonl(
    output: str,
    on_progress: ProgressCallback | None = None,
    expected_source_id: str = "",
    expected_request_texts: tuple[str, ...] = (),
) -> str:
    return evidence_envelope_from_lines(output.splitlines(), on_progress, expected_source_id, expected_request_texts)


def evidence_envelope_from_lines(
    lines: Iterable[str],
    on_progress: ProgressCallback | None = None,
    expected_source_id: str = "",
    expected_request_texts: tuple[str, ...] = (),
) -> str:
    calls: dict[str, ToolCall] = {}
    selected_ids: list[str] = []
    visual_ids: list[str] = []
    fetch_errors: list[str] = []
    finalization_errors: list[str] = []
    external_errors: list[str] = []
    external_sources: dict[str, dict[str, str]] = {}
    external_search_attempts: list[dict[str, object]] = []
    external_fetch_attempts: list[dict[str, object]] = []
    scout_sessions: list[dict[str, object]] = []
    reviewer_sessions: list[dict[str, object]] = []
    planned_external_requirements: list[str] = []
    planned_visual_requirements: list[dict[str, list[str]]] = []
    visual_obligation_attempts: list[dict[str, object]] = []
    visual_certificates: list[dict[str, object]] = []
    closure_attempts: list[dict[str, object]] = []
    drafts: dict[str, dict[str, str]] = {}
    reviews: dict[str, dict[str, object]] = {}
    latest_review_audit: dict[str, object] | None = None
    final_reviewer_session: dict[str, object] | None = None
    external_search_performed = False
    external_fetch_count = 0
    inventory_inspected = False
    inspection_passes = 0
    expansion_exhausted = False
    scope_continuations: dict[str, bool] = {}
    final_text = ""
    provider_failure: PiExecutionError | None = None
    final_submission: dict[str, object] | None = None
    semantic_review_progress_emitted = False
    stream_bytes = 0

    def retain_scout_session(session: dict[str, object]) -> None:
        retain_bounded_scout_session(scout_sessions, session)

    for line in lines:
        line_bytes = len(line.encode("utf-8"))
        stream_bytes += line_bytes
        if line_bytes > MAX_PI_EVENT_LINE_BYTES or stream_bytes > MAX_PI_EVENT_STREAM_BYTES:
            raise PiExecutionError(
                "Pi event aggregate exceeded the bounded Evidence limit "
                f"(line={line_bytes} bytes, total={stream_bytes} bytes)"
            )
        event = json_object(line)
        if event is None:
            continue
        event_type = event.get("type")
        if event_type == "tool_execution_start":
            call_id = string_value(event.get("toolCallId"))
            name = string_value(event.get("toolName"))
            args = event.get("args") if isinstance(event.get("args"), dict) else {}
            if call_id and name:
                if name in {"docpin_web_search", EXTERNAL_RESEARCH_TOOL}:
                    external_search_performed = True
                if name == "docpin_visual_evidence" and len(visual_obligation_attempts) < MAX_VISUAL_ANCHORS and (
                    not expected_source_id or not args.get("source_id") or args.get("source_id") == expected_source_id
                ):
                    evidence_id = string_value(args.get("evidence_id"))
                    obligation_ids = obligation_id_list(args.get("obligation_ids"))[:8]
                    if STRUCTURE_ID_RE.fullmatch(evidence_id) and obligation_ids:
                        visual_obligation_attempts.append({"evidence_id": evidence_id, "obligation_ids": obligation_ids})
                progress_kind = tool_progress_kind(name, inspection_passes)
                calls[call_id] = ToolCall(name, args, progress_kind)
                emit_progress(on_progress, progress_kind, "active")
        elif event_type == "tool_execution_end":
            call_id = string_value(event.get("toolCallId"))
            call = calls.get(call_id)
            if call is None:
                continue
            result = event.get("result")
            payloads = tool_text_payloads(result)
            executor_ids: list[str] = []
            executor_visual_ids: list[str] = []
            executor_external_sources: list[dict[str, str]] = []
            if call.name == "docpin_web_search":
                attempt, observed_scout_sessions = external_search_observation(payloads)
                if attempt is not None and len(external_search_attempts) < MAX_EXTERNAL_SEARCH_TRACE_ATTEMPTS:
                    external_search_attempts.append(attempt)
                for scout_session in observed_scout_sessions:
                    retain_scout_session(scout_session)
            elif call.name == EXTERNAL_RESEARCH_TOOL:
                observed_attempts, observed_fetches, observed_scout_sessions = external_research_observation(payloads)
                for attempt in observed_attempts:
                    if len(external_search_attempts) < MAX_EXTERNAL_SEARCH_TRACE_ATTEMPTS:
                        external_search_attempts.append(attempt)
                for scout_session in observed_scout_sessions:
                    retain_scout_session(scout_session)
                for fetch_attempt in observed_fetches:
                    if fetch_attempt not in external_fetch_attempts and len(external_fetch_attempts) < 6:
                        external_fetch_attempts.append(fetch_attempt)
            elif call.name == "docpin_web_fetch":
                candidate_session = external_candidate_scout_observation(payloads)
                if candidate_session is not None:
                    retain_scout_session(candidate_session)
                for fragment_session in external_fragment_scout_observations(payloads):
                    retain_scout_session(fragment_session)
            elif call.name in SCOUT_TOOLS or call.name == "docpin_visual_evidence":
                scout_session = document_scout_observation(payloads, call.name)
                if scout_session is not None:
                    retain_scout_session(scout_session)
            elif call.name == PROGRAM_EXECUTOR_TOOL:
                observed_attempts, observed_fetches, observed_external_sessions = external_research_observation(payloads)
                for attempt in observed_attempts:
                    if len(external_search_attempts) < MAX_EXTERNAL_SEARCH_TRACE_ATTEMPTS:
                        external_search_attempts.append(attempt)
                scout_session = document_scout_observation(payloads, "docpin_execute_program_resolver")
                if scout_session is not None:
                    retain_scout_session(scout_session)
                visual_session = document_scout_observation(payloads, "docpin_execute_program_visual")
                if visual_session is not None:
                    retain_scout_session(visual_session)
                for external_session in observed_external_sessions:
                    retain_scout_session(external_session)
                for fetch_attempt in observed_fetches:
                    if fetch_attempt not in external_fetch_attempts and len(external_fetch_attempts) < 6:
                        external_fetch_attempts.append(fetch_attempt)
                for certificate in visual_certificate_observations(payloads, "visual_certificates"):
                    if len(visual_certificates) < MAX_VISUAL_ANCHORS:
                        visual_certificates.append(certificate)
                closure_attempt = closure_attempt_observation(payloads)
                if closure_attempt is not None:
                    closure_attempts.append(closure_attempt)
                    del closure_attempts[:-MAX_CLOSURE_TRACE_ATTEMPTS]
                executor_ids = program_executor_result_ids(payloads)
                if executor_ids:
                    ensure_tool_source_result(call, payloads, expected_source_id)
                    executor_visual_ids = program_executor_visual_result_ids(payloads, executor_ids)
                    inventory_inspected = True
                    inspection_passes = min(4, inspection_passes + 1)
                    for evidence_id in executor_ids:
                        append_unique(selected_ids, evidence_id)
                    for evidence_id in executor_visual_ids:
                        append_unique(visual_ids, evidence_id)
                    if executor_visual_ids:
                        emit_progress(
                            on_progress,
                            "visual_evidence_inspected",
                            "complete",
                            ", ".join(executor_visual_ids),
                        )
                    emit_progress(on_progress, "inventory_inspected", "complete", "1 delegated bounded pass")
                    emit_progress(on_progress, call.progress_kind, "complete", ", ".join(executor_ids[:4]))
            if call.name in {"docpin_visual_scout", "docpin_visual_evidence"}:
                for certificate in visual_certificate_observations(payloads):
                    if len(visual_certificates) < MAX_VISUAL_ANCHORS:
                        visual_certificates.append(certificate)
            elif call.name == "docpin_close_evidence":
                closure_attempt = closure_attempt_observation(payloads)
                if closure_attempt is not None:
                    closure_attempts.append(closure_attempt)
                    del closure_attempts[:-MAX_CLOSURE_TRACE_ATTEMPTS]
            if call.name == PROGRAM_EXECUTOR_TOOL:
                executor_external_sources = program_executor_external_sources(payloads)
                if executor_external_sources:
                    external_search_performed = True
                    for source in executor_external_sources:
                        if source["id"] in external_sources or len(external_sources) < 3:
                            external_sources[source["id"]] = source
                    external_fetch_count = min(3, external_fetch_count + len(executor_external_sources))
                    emit_progress(
                        on_progress,
                        "external_sources_verified",
                        "complete",
                        ", ".join(item["id"] for item in executor_external_sources),
                    )
            error = tool_error(call.name, event.get("isError") is True, payloads)
            if call.name in SOURCE_BOUND_TOOLS:
                ensure_tool_source_argument(call.name, call.args, expected_source_id, payloads if error else [])
            if error:
                if call.name in {DRAFT_TOOL, REVIEW_TOOL, FINALIZE_TOOL}:
                    code = error.partition(": ")[2]
                    append_unique(finalization_errors, f"{call.name}: {code if TRACE_CODE_RE.fullmatch(code) else 'tool_execution_failed'}")
                if expected_composition_handoff(call.name, error):
                    emit_progress(on_progress, call.progress_kind, "complete")
                    continue
                emit_progress(on_progress, call.progress_kind, "warning", error)
                if call.name in {FINALIZE_TOOL, REVIEW_TOOL}:
                    emit_progress(on_progress, "semantic_reviewed", "warning")
                elif call.name in EXTERNAL_TOOLS:
                    append_unique(external_errors, error)
                    emit_progress(on_progress, "external_source_issue", "warning", error)
                else:
                    append_unique(fetch_errors, error)
                    emit_progress(on_progress, "evidence_fetch_errors", "warning", error)
                continue
            if call.name in SOURCE_BOUND_TOOLS:
                ensure_tool_source_result(call, payloads, expected_source_id)
            if call.name == PROGRAM_EXECUTOR_TOOL:
                if not executor_ids:
                    append_unique(fetch_errors, "docpin_execute_program: evidence_program_receipt_invalid")
                    emit_progress(on_progress, call.progress_kind, "warning", "evidence_program_receipt_invalid")
                    continue
            elif call.name in INSPECTION_TOOLS:
                inventory_inspected = True
                observed_requirements = inventory_external_requirements(payloads)
                if observed_requirements:
                    planned_external_requirements = observed_requirements
                observed_visual_requirements = inventory_visual_requirements(payloads)
                if observed_visual_requirements:
                    planned_visual_requirements = observed_visual_requirements
                inspection_passes = min(4, inspection_passes + 1)
                continuation = inspection_continuation(call, payloads)
                if continuation is not None:
                    scope_continuations[continuation[0]] = continuation[1]
                detail = f"{inspection_passes} bounded passes" if call.progress_kind == "evidence_expanded" else ""
                emit_progress(on_progress, call.progress_kind, "complete", detail)
            elif call.name == "docpin_evidence":
                requested_ids = string_list(call.args.get("evidence_ids"))
                returned_ids = evidence_result_ids(payloads)
                for evidence_id in returned_ids:
                    append_unique(selected_ids, evidence_id)
                result_errors = evidence_result_errors(payloads)
                for result_error in result_errors:
                    append_unique(fetch_errors, f"docpin_evidence: {result_error}"[:MAX_TRACE_TEXT])
                errored_ids = {item.split(":", 1)[0] for item in result_errors}
                for evidence_id in requested_ids:
                    if evidence_id not in returned_ids and evidence_id not in errored_ids:
                        append_unique(fetch_errors, f"docpin_evidence: {evidence_id}: not_returned"[:MAX_TRACE_TEXT])
                emit_progress(on_progress, call.progress_kind, "complete", ", ".join(returned_ids[:4]))
                if result_errors:
                    emit_progress(on_progress, "evidence_fetch_errors", "warning", "; ".join(result_errors[:2]))
            elif call.name == "docpin_visual_evidence":
                evidence_id = string_value(call.args.get("evidence_id"))
                if evidence_id:
                    append_unique(selected_ids, evidence_id)
                    append_unique(visual_ids, evidence_id)
                emit_progress(on_progress, call.progress_kind, "complete", evidence_id)
                if visual_certificate_observations(payloads):
                    emit_progress(on_progress, "visual_evidence_verified", "complete", evidence_id)
            elif call.name in SCOUT_TOOLS:
                emit_progress(on_progress, call.progress_kind, "complete")
            elif call.name == "docpin_web_search":
                emit_progress(on_progress, call.progress_kind, "complete")
            elif call.name in {"docpin_web_fetch", EXTERNAL_RESEARCH_TOOL}:
                source = external_source_from_payloads(payloads)
                if source is None:
                    append_unique(external_errors, f"{call.name}: external_source_response_invalid")
                    emit_progress(on_progress, call.progress_kind, "warning", "external_source_response_invalid")
                    emit_progress(on_progress, "external_source_issue", "warning", "external_source_response_invalid")
                    continue
                if source["id"] in external_sources or len(external_sources) < 3:
                    external_sources[source["id"]] = source
                external_fetch_count = min(3, external_fetch_count + 1)
                emit_progress(on_progress, call.progress_kind, "complete", source["id"])
            elif call.name == DRAFT_TOOL:
                draft_id = response_identifier(payloads, "draft_id", "draft-")
                answer = draft_answer_from_args(call.args)
                composed = call.args.get("compose") is True
                draft_answer_receipt = next(
                    (
                        string_value(payload.get("answer_receipt"))
                        for payload in payloads
                        if AUDIT_RECEIPT_RE.fullmatch(string_value(payload.get("answer_receipt")))
                    ),
                    "",
                )
                draft_valid = bool(
                    draft_id
                    and (answer or composed)
                    and draft_answer_receipt
                    and (not answer or answer_receipt(answer) == draft_answer_receipt)
                )
                if draft_valid:
                    drafts[draft_id] = {"answer": answer, "answer_receipt": draft_answer_receipt}
                emit_progress(on_progress, call.progress_kind, "complete" if draft_valid else "warning")
            elif call.name == REVIEW_TOOL:
                review_id = response_identifier(payloads, "review_id", "review-")
                draft_id = response_identifier(payloads, "draft_id", "draft-")
                raw_audit, audit, reviewer, audit_receipt_value, reviewed_answer_receipt = review_observation(payloads)
                draft_record = drafts.get(draft_id)
                # Terminal pruning links the original draft to a freshly reviewed answer.
                submitted_answer_receipt = next(
                    (string_value(payload["submitted_answer_receipt"])
                     for payload in payloads if "submitted_answer_receipt" in payload),
                    reviewed_answer_receipt,
                )
                review_valid = bool(
                    review_id
                    and draft_id
                    and raw_audit is not None
                    and audit is not None
                    and audit_receipt_value
                    and reviewed_answer_receipt
                    and isinstance(draft_record, dict)
                    and AUDIT_RECEIPT_RE.fullmatch(submitted_answer_receipt)
                    and draft_record.get("answer_receipt") == submitted_answer_receipt
                )
                if review_valid:
                    latest_review_audit = audit
                    limited_review = next((payload for payload in payloads if review_allows_limited_delivery(payload)), None)
                    reviews[review_id] = {
                        "draft_id": draft_id,
                        "raw_audit": raw_audit,
                        "audit": audit,
                        "accepted": any(payload.get("ok") is True and payload.get("accepted") is True for payload in payloads),
                        "reviewer": reviewer,
                        "audit_receipt": audit_receipt_value,
                        "answer_receipt": reviewed_answer_receipt,
                        "submitted_answer_receipt": submitted_answer_receipt,
                        "additional_context_receipt": next((payload.get("additional_context_receipt") for payload in payloads
                                                            if isinstance(payload.get("additional_context_receipt"), str)), ""),
                        **({"delivery_status": "reviewed_limited", "quality_notes": limited_review["quality_notes"]}
                           if limited_review is not None else {}),
                    }
                if reviewer is not None and len(reviewer_sessions) < 2:
                    reviewer_sessions.append(reviewer)
                emit_progress(
                    on_progress,
                    "semantic_reviewed",
                    "complete" if review_valid and reviewer_session_completed(reviewer) else "warning",
                )
                semantic_review_progress_emitted = True
            elif call.name in {CLOSE_TOOL, COMPOSITION_TOOL}:
                emit_progress(on_progress, call.progress_kind, "complete")
            elif call.name == FINALIZE_TOOL:
                raw_details = result.get("details") if isinstance(result, dict) else None
                details = (
                    raw_details
                    if isinstance(raw_details, dict)
                    else json_object(raw_details)
                    if isinstance(raw_details, str)
                    else None
                )
                final_submission = finalized_submission(call.args, payloads, drafts, reviews, details)
                if final_submission is not None:
                    review_id = string_value(call.args.get("review_id"))
                    review = reviews.get(review_id)
                    final_reviewer_session = review.get("reviewer") if isinstance(review, dict) else None
        elif event_type == "message_end":
            message = event.get("message")
            if isinstance(message, dict) and message.get("role") == "assistant":
                provider_failure = None
                if message.get("stopReason") == "error":
                    unavailable = "does not exist or you do not have access to it" in string_value(message.get("errorMessage"))
                    provider_failure = PiExecutionError(
                        "The configured AI model is unavailable for this account. Update the Pi model configuration before retrying."
                        if unavailable else "The AI provider could not complete this request. Please retry.",
                        code="pi_model_unavailable" if unavailable else "pi_provider_failed",
                    )
            text = assistant_text(message)
            if text:
                final_text = text

    if final_submission is not None:
        final_text = json.dumps(final_submission, ensure_ascii=False, separators=(",", ":"))
    elif provider_failure is not None:
        raise provider_failure
    expansion_exhausted = inspection_passes >= 4 or (bool(scope_continuations) and not any(scope_continuations.values()))
    answer = string_value(final_submission.get("answer")) if final_submission is not None else public_answer_text(final_text)
    semantic_review = semantic_review_from_text(final_text)
    request_failure_code = request_failure_code_from_text(final_text)
    if semantic_review is None and latest_review_audit is not None:
        semantic_review = semantic_review_from_audit(latest_review_audit)
        request_failure_code = request_failure_code_from_audit(latest_review_audit)
    citation_ids = ordered_structure_ids(answer)
    external_citation_ids = ordered_external_ids(answer)
    external_authority_audit = external_authority_audit_from_text(final_text, external_citation_ids)
    unselected_citations = [item for item in citation_ids if item not in selected_ids]
    unfetched_external_citations = [item for item in external_citation_ids if item not in external_sources]
    claim_evidence_verified, claim_evidence_count, claim_evidence_error = claim_evidence_audit_from_text(
        final_text,
        answer,
        selected_ids,
        set(external_sources),
    )
    request_fulfillment_verified, request_fulfillment_count, request_fulfillment_error = request_fulfillment_audit_from_text(
        final_text,
        answer,
        expected_request_texts,
        selected_ids,
        set(external_sources),
    )
    scope_audit_verified, scope_audit_count, scope_audit_error, external_support_audit = scope_audit_from_text(
        final_text,
        answer,
        expected_request_texts,
        selected_ids,
        set(external_sources),
    )
    boundary_only_verified = (
        final_submission is not None
        and inventory_inspected and bool(selected_ids)
        and claim_evidence_verified
        and ((request_fulfillment_verified and scope_audit_verified)
             or normalized_reviewed_delivery(final_submission) is not None)
        and not citation_ids and not external_citation_ids
        and answer == "\n\n".join(item["text"] for item in final_submission["claim_evidence"]["claims"])
        and all(audited_support_boundary(final_submission, item["text"]) for item in final_submission["claim_evidence"]["claims"])
    )
    public_citation_ids = citation_ids[:MAX_DOCUMENT_CITATIONS]
    public_selected_ids: list[str] = []
    prioritized_selected_ids = [item for item in public_citation_ids if item in selected_ids]
    prioritized_selected_ids.extend(item for item in visual_ids if item in selected_ids)
    for evidence_id in [*prioritized_selected_ids, *selected_ids]:
        append_unique(public_selected_ids, evidence_id)
    public_selected_ids = public_selected_ids[:MAX_SELECTED_EVIDENCE]
    public_trace_complete = (
        len(citation_ids) <= MAX_DOCUMENT_CITATIONS
        and all(item in public_selected_ids for item in public_citation_ids)
        and all(item in public_selected_ids for item in visual_ids[:MAX_VISUAL_ANCHORS])
    )
    public_external_citation_ids = external_citation_ids[:3]
    public_external_sources = list(external_sources.values())[:3]
    external_search_outcome = external_outcome(
        external_search_performed,
        external_search_attempts,
        external_fetch_count,
        external_errors,
        public_external_citation_ids,
    )
    public_external_trace_complete = len(external_citation_ids) <= 3 and not unfetched_external_citations
    external_authority_verified = not external_citation_ids or (
        isinstance(external_authority_audit, dict)
        and external_authority_audit.get("complete") is True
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
            for item in external_authority_audit.get("sources", [])
        )
    )
    external_support_requested = (
        isinstance(external_support_audit, dict)
        and external_support_audit.get("requested") is True
    )
    fresh_reviewer_completed = reviewer_session_completed(final_reviewer_session)
    reviewer_sessions = [final_reviewer_session] if fresh_reviewer_completed else reviewer_sessions[-2:]
    resolved_error_prefixes = tuple(f"docpin_evidence: {evidence_id}:" for evidence_id in selected_ids)
    if resolved_error_prefixes:
        fetch_errors = [error for error in fetch_errors if not error.startswith(resolved_error_prefixes)]
    fetched = bool(selected_ids)
    provenance_verifiable = (
        inventory_inspected
        and fetched
        and (bool(citation_ids) or boundary_only_verified)
        and not unselected_citations
        and claim_evidence_verified
        and fresh_reviewer_completed
        and final_submission is not None
        and public_trace_complete
        and public_external_trace_complete
        and external_authority_verified
    )
    verifiable = (
        provenance_verifiable
        and request_fulfillment_verified
        and scope_audit_verified
        and (
            not external_support_requested
            or (external_fetch_count > 0 and bool(public_external_citation_ids))
        )
    )
    semantic_review_passed = semantic_review is not None and all(
        semantic_review.get(key) is True
        for key in ("request_fulfilled", "evidence_supported", "scope_proportionate", "explanation_complete")
    )
    requested_evidence_available = (
        semantic_review is not None and semantic_review.get("requested_evidence_available") is True
    )
    reviewed_delivery = normalized_reviewed_delivery(final_submission)
    limited_delivery = (
        reviewed_delivery is not None and provenance_verifiable
        and semantic_review is not None and semantic_review.get("evidence_supported") is True
    )
    sufficient = verifiable and semantic_review_passed and requested_evidence_available and reviewed_delivery is None

    missing: list[str] = []
    if not inventory_inspected:
        missing.append("No successful inventory inspection was observed.")
    if not selected_ids:
        missing.append("No explicit evidence id was fetched successfully.")
    if not citation_ids and not boundary_only_verified:
        missing.append("answer_missing_citations")
    if claim_evidence_error:
        missing.append(claim_evidence_error)
    if request_fulfillment_error:
        missing.append(request_fulfillment_error)
    if scope_audit_error:
        missing.append(scope_audit_error)
    if unselected_citations:
        missing.append("Citation ids were not explicitly fetched: " + ", ".join(unselected_citations[:8]))
    if len(citation_ids) > MAX_DOCUMENT_CITATIONS:
        missing.append("citation_limit_exceeded")
    if not public_trace_complete and len(citation_ids) <= MAX_DOCUMENT_CITATIONS:
        missing.append("The bounded public evidence trace cannot preserve every cited or visual evidence id.")
    if unfetched_external_citations:
        missing.append("External citation ids were not explicitly fetched: " + ", ".join(unfetched_external_citations[:3]))
    if len(external_citation_ids) > 3:
        missing.append("The answer cites more than the bounded three-source external trace can verify.")
    if external_support_requested and (external_fetch_count == 0 or not public_external_citation_ids):
        missing.append("external_support_unverified")
    if not fresh_reviewer_completed:
        missing.append("semantic_reviewer_failed")
    if final_submission is None:
        missing.append("answer_finalization_unobserved")
    if external_citation_ids and not external_authority_verified:
        missing.append("external_support_audit_invalid")
    if semantic_review is None:
        missing.append("semantic_review_missing")
    elif not semantic_review_passed:
        missing.append("semantic_review_failed")
    elif not requested_evidence_available:
        missing.append("requested_evidence_unavailable")
    trace = {
        "mode": "evidence",
        "inventory_inspected": inventory_inspected,
        "inspection_passes": inspection_passes,
        "expansion_exhausted": expansion_exhausted,
        "retry_recommended": not verifiable and not limited_delivery and inventory_inspected and not expansion_exhausted,
        "selected_evidence_ids": public_selected_ids,
        "visual_evidence_ids": visual_ids[:MAX_VISUAL_ANCHORS],
        "citation_ids": public_citation_ids,
        "external_citation_ids": public_external_citation_ids,
        "external_sources": public_external_sources,
        "external_source_errors": external_errors[:4],
        "external_search_performed": external_search_performed,
        "planned_external_requirements": planned_external_requirements,
        "planned_visual_requirements": planned_visual_requirements,
        "visual_obligation_attempts": visual_obligation_attempts,
        "visual_certificates": visual_certificates,
        "closure_attempts": closure_attempts,
        "external_search_attempts": external_search_attempts,
        "external_fetch_attempts": external_fetch_attempts,
        "external_search_outcome": external_search_outcome,
        "scout_sessions": scout_sessions,
        "reviewer_sessions": reviewer_sessions,
        "external_fetch_count": external_fetch_count,
        "claim_evidence_verified": claim_evidence_verified,
        "boundary_only_verified": boundary_only_verified,
        "claim_evidence_count": claim_evidence_count,
        "request_fulfillment_verified": request_fulfillment_verified,
        "request_fulfillment_count": request_fulfillment_count,
        "scope_audit_verified": scope_audit_verified,
        "scope_audit_count": scope_audit_count,
        "external_support_audit": external_support_audit,
        "request_failure_code": request_failure_code,
        "external_source_audit": external_authority_audit,
        "finalization_observed": final_submission is not None,
        "semantic_review": semantic_review or {
            "performed": False,
            "request_fulfilled": False,
            "requested_evidence_available": False,
            "evidence_supported": False,
            "scope_proportionate": False,
            "explanation_complete": False,
        },
        "sufficiency": "sufficient" if sufficient else "insufficient",
        "missing_evidence": missing[:8],
        "evidence_fetch_errors": fetch_errors[:8],
        "warnings": finalization_errors[-8:],
        "truncated": False,
        **(reviewed_delivery if limited_delivery else {}),
    }
    knowledge_failure_code = (
        final_submission.get("knowledge_failure_code")
        if isinstance(final_submission, dict)
        else None
    )
    if isinstance(knowledge_failure_code, str):
        trace["knowledge_failure_code"] = knowledge_failure_code
    if expected_source_id:
        trace["source_id"] = expected_source_id
    if not answer:
        trace["sufficiency"] = "processing_failed"
        issues = finalization_errors[-1:] or (reviewer_sessions[-1].get("issues", []) if reviewer_sessions else [])
        detail = ", ".join(issues[:4]) or "answer_finalization_unobserved"
        raise PiExecutionError(f"Pi Evidence finalization failed: {detail}",
                               code="pi_finalization_failed", evidence_trace=trace)
    if not semantic_review_progress_emitted:
        emit_progress(on_progress, "semantic_reviewed", "complete" if semantic_review_passed and request_fulfillment_verified else "warning")
    emit_progress(on_progress, "sufficiency_checked", "complete" if sufficient else "warning", trace["sufficiency"])
    if public_citation_ids:
        emit_progress(on_progress, "citations", "complete", ", ".join(public_citation_ids[:4]))
    if public_external_citation_ids:
        emit_progress(on_progress, "external_citations", "complete", ", ".join(public_external_citation_ids))
    knowledge_patch = final_submission.get("knowledge_patch") if isinstance(final_submission, dict) else None
    return json.dumps(
        {
            "answer": answer,
            "evidence_trace": trace,
            **({"additional_context": final_submission["additional_context"]}
               if isinstance(final_submission, dict) and final_submission.get("additional_context") else {}),
            **({"knowledge_patch": knowledge_patch} if isinstance(knowledge_patch, dict) else {}),
        },
        ensure_ascii=False,
    )


def tool_progress_kind(name: str, inspection_passes: int) -> str:
    if name in INSPECTION_TOOLS:
        return "inventory_inspected" if inspection_passes == 0 else "evidence_expanded"
    if name == "docpin_evidence":
        return "evidence_selected"
    if name == PROGRAM_EXECUTOR_TOOL:
        return "evidence_selected"
    if name == "docpin_visual_evidence":
        return "visual_evidence_inspected"
    if name == "docpin_structure_scout":
        return "evidence_expanded"
    if name == "docpin_visual_scout":
        return "visual_evidence_verified"
    if name == "docpin_close_evidence":
        return "evidence_closed"
    if name == COMPOSITION_TOOL:
        return "composition_prepared"
    if name == DRAFT_TOOL:
        return "answer_drafted"
    if name == REVIEW_TOOL:
        return "semantic_reviewed"
    if name == "docpin_web_search":
        return "external_sources_searched"
    if name in {"docpin_web_fetch", EXTERNAL_RESEARCH_TOOL}:
        return "external_sources_verified"
    return ""


def public_progress_note(call: ToolCall, payloads: list[dict[str, object]]) -> PublicProgressNote | None:
    if set(call.args) != {"next_tool", "headline", "detail"}:
        return None
    next_tool = string_value(call.args.get("next_tool"))
    headline = string_value(call.args.get("headline")).strip()
    detail = string_value(call.args.get("detail")).strip()
    if (
        next_tool not in PUBLIC_PROGRESS_TARGETS
        or not 1 <= len(headline) <= 80
        or not 1 <= len(detail) <= 200
        or not headline.isascii()
        or not detail.isascii()
        or any(character in "\r\n" for character in headline + detail)
        or PUBLIC_PROGRESS_PRIVATE_RE.search(f"{headline}\n{detail}") is not None
    ):
        return None
    accepted = any(
        payload.get("ok") is True
        and payload.get("queued") is True
        and payload.get("next_tool") == next_tool
        for payload in payloads
    )
    return PublicProgressNote(next_tool, headline, detail) if accepted else None


def emit_progress(callback: ProgressCallback | None, kind: str, status: str, text: str = "") -> None:
    if callback is None or not kind:
        return
    callback({"kind": kind, "status": status, "text": text[:800 if kind == "research_live" else MAX_TRACE_TEXT]})


def json_object(text: str) -> dict[str, object] | None:
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def private_model_text_detected(value: str) -> bool:
    return PRIVATE_STATIC_TEXT_RE.search(value) is not None or contains_auth_credential(value)


def assistant_text(value: object) -> str:
    if not isinstance(value, dict) or value.get("role") != "assistant":
        return ""
    content = value.get("content")
    if not isinstance(content, list):
        return ""
    return "".join(
        string_value(item.get("text"))
        for item in content
        if isinstance(item, dict) and item.get("type") == "text"
    )


def draft_answer_from_args(args: dict[str, object]) -> str:
    blocks = args.get("blocks")
    if not isinstance(blocks, list) or not 1 <= len(blocks) <= 12:
        return ""
    texts: list[str] = []
    for block in blocks:
        if not isinstance(block, dict):
            return ""
        text = string_value(block.get("text")).strip()
        if not text or len(text) > MAX_CLAIM_EVIDENCE_TEXT or text in texts:
            return ""
        texts.append(text)
    return "\n\n".join(texts)


def public_answer_text(text: str) -> str:
    candidate = text
    extracted = False
    for _depth in range(MAX_ANSWER_ENVELOPE_DEPTH):
        normalized = unwrap_json_fence(candidate.strip())
        try:
            value = json.loads(normalized)
        except json.JSONDecodeError:
            return public_prose_without_embedded_json(candidate, extracted)
        if not isinstance(value, dict):
            raise PiExecutionError("Pi Evidence run returned a non-answer JSON value")
        answer = value.get("answer")
        if not isinstance(answer, str) or not answer.strip():
            if extracted:
                return candidate.strip()
            raise PiExecutionError("Pi Evidence run returned JSON without a final answer")
        candidate = answer
        extracted = True
    try:
        json.loads(unwrap_json_fence(candidate))
    except json.JSONDecodeError:
        return candidate
    raise PiExecutionError("Pi Evidence answer envelope nesting exceeded the safe limit")


def semantic_review_from_text(text: str) -> dict[str, object] | None:
    try:
        value = json.loads(unwrap_json_fence(text.strip()))
    except json.JSONDecodeError:
        return None
    if not isinstance(value, dict) or not isinstance(value.get("answer"), str):
        return None
    return semantic_review_from_audit(value)


def semantic_review_from_audit(value: dict[str, object]) -> dict[str, object] | None:
    review = value.get("semantic_review")
    if not isinstance(review, dict):
        return None
    keys = (
        "request_fulfilled",
        "requested_evidence_available",
        "evidence_supported",
        "scope_proportionate",
        "explanation_complete",
    )
    if not all(isinstance(review.get(key), bool) for key in keys):
        return None
    request_fulfilled = review["request_fulfilled"]
    requested_evidence_available = review["requested_evidence_available"]
    failure_code = review.get("failure_code")
    if (
        not isinstance(failure_code, str)
        or failure_code not in {"none", *REQUEST_FAILURE_CODES}
        or (request_fulfilled is True and requested_evidence_available is True
            and review["explanation_complete"] is True and failure_code != "none")
        or ((request_fulfilled is False or requested_evidence_available is False) and failure_code == "none")
    ):
        return None
    return {"performed": True, **{key: review[key] for key in keys}}


def request_failure_code_from_text(text: str) -> str:
    allowed = {"none", *REQUEST_FAILURE_CODES}
    try:
        value = json.loads(unwrap_json_fence(text.strip()))
    except json.JSONDecodeError:
        return ""
    review = value.get("semantic_review") if isinstance(value, dict) else None
    code = review.get("failure_code") if isinstance(review, dict) else None
    return code if code in allowed else ""


def request_failure_code_from_audit(value: dict[str, object]) -> str:
    allowed = {"none", *REQUEST_FAILURE_CODES}
    review = value.get("semantic_review")
    code = review.get("failure_code") if isinstance(review, dict) else None
    return code if code in allowed else ""


def external_authority_audit_from_text(text: str, cited_ids: list[str]) -> dict[str, object] | None:
    try:
        value = json.loads(unwrap_json_fence(text.strip()))
    except json.JSONDecodeError:
        return None
    audit = value.get("external_source_audit") if isinstance(value, dict) else None
    if not isinstance(audit, dict):
        return None
    sources = audit.get("sources") if isinstance(audit, dict) else None
    if audit.get("complete") is not True or not isinstance(sources, list):
        return None
    normalized: list[dict[str, object]] = []
    seen: set[str] = set()
    for item in sources:
        source_id = item.get("source_id") if isinstance(item, dict) else None
        authority = item.get("authority") if isinstance(item, dict) else None
        acceptable = item.get("acceptable") if isinstance(item, dict) else None
        support_scope = item.get("support_scope", "direct") if isinstance(item, dict) else None
        if (
            not isinstance(source_id, str)
            or source_id not in cited_ids
            or source_id in seen
            or authority not in {"primary", "official", "secondary", "unclear"}
            or not isinstance(acceptable, bool)
            or support_scope not in {"direct", "orientation"}
            or (acceptable and support_scope == "direct" and authority not in {"primary", "official"})
            or (acceptable and support_scope == "orientation" and authority not in {"primary", "official", "secondary"})
        ):
            return None
        seen.add(source_id)
        source: dict[str, object] = {"source_id": source_id, "authority": authority, "acceptable": acceptable}
        if support_scope == "orientation" or "support_scope" in item:
            source["support_scope"] = support_scope
        normalized.append(source)
    if seen != set(cited_ids):
        return None
    return {"complete": True, "sources": normalized}


def audited_support_boundary(value: dict[str, object], text: str) -> bool:
    closure = value.get("evidence_closure")
    semantic = value.get("semantic_review")
    if not isinstance(closure, dict) or closure.get("complete") is not True:
        return False
    if not isinstance(semantic, dict) or semantic.get("requested_evidence_available") is not False or semantic.get("evidence_supported") is not True:
        return False
    boundaries = closure.get("boundaries")
    units = closure.get("units")
    if not isinstance(boundaries, list) or not 1 <= len(boundaries) <= 12 or not isinstance(units, list):
        return False
    matches = [item for item in boundaries if isinstance(item, dict) and item.get("text") == text]
    if len(matches) != 1:
        return False
    boundary = matches[0]
    index = boundary.get("request_unit")
    ids = boundary.get("obligation_ids")
    if type(index) is not int or not 0 <= index < len(units) or not isinstance(ids, list) or not 1 <= len(ids) <= 8:
        return False
    unit = units[index]
    if not isinstance(unit, dict) or unit.get("request_unit") != index or unit.get("declared_state") not in ("open", "contested") or unit.get("valid") is not True or unit.get("issue") != "none":
        return False
    unresolved = unit.get("unresolved_obligation_ids")
    return (
        isinstance(unresolved, list)
        and all(isinstance(item, str) and re.fullmatch(rf"unit-{index}-obligation-[0-7]", item) and item in unresolved for item in ids)
        and len(set(ids)) == len(ids)
        and not ordered_structure_ids(text)
        and not ordered_external_ids(text)
    )


def claim_evidence_audit_from_text(
    text: str,
    answer: str,
    selected_ids: list[str],
    external_source_ids: set[str],
) -> tuple[bool, int, str]:
    """Verify Pi's semantic claim audit against evidence observed in this run."""

    try:
        value = json.loads(unwrap_json_fence(text.strip()))
    except json.JSONDecodeError:
        return False, 0, "claim_evidence_missing"
    if not isinstance(value, dict):
        return False, 0, "claim_evidence_missing"
    audit = value.get("claim_evidence")
    if not isinstance(audit, dict):
        return False, 0, "claim_evidence_missing"
    if audit.get("complete") is not True:
        return False, 0, "claim_evidence_incomplete"
    claims = audit.get("claims")
    if not isinstance(claims, list) or not claims or len(claims) > MAX_CLAIM_EVIDENCE_ITEMS:
        return False, 0, "claim_evidence_invalid"

    observed_document_ids = set(selected_ids)
    audited_document_ids: set[str] = set()
    audited_external_ids: set[str] = set()
    audited_texts: set[str] = set()
    for item in claims:
        if not isinstance(item, dict):
            return False, 0, "claim_evidence_invalid"
        claim_text = item.get("text")
        document_ids = item.get("document_ids")
        external_ids = item.get("external_ids")
        if (
            not isinstance(claim_text, str)
            or not claim_text.strip()
            or len(claim_text) > MAX_RENDERED_CLAIM_EVIDENCE_TEXT
            or claim_text not in answer
            or claim_text in audited_texts
            or not isinstance(document_ids, list)
            or len(document_ids) > 16
            or not isinstance(external_ids, list)
            or (not document_ids and not external_ids and not audited_support_boundary(value, claim_text))
            or len(external_ids) > 3
        ):
            return False, 0, "claim_evidence_invalid"
        if (
            not all(isinstance(item_id, str) and STRUCTURE_ID_RE.fullmatch(item_id) for item_id in document_ids)
            or len(set(document_ids)) != len(document_ids)
            or not all(isinstance(item_id, str) and EXTERNAL_ID_RE.fullmatch(item_id) for item_id in external_ids)
            or len(set(external_ids)) != len(external_ids)
        ):
            return False, 0, "claim_evidence_invalid"
        if ordered_structure_ids(claim_text) != document_ids or ordered_external_ids(claim_text) != external_ids:
            return False, 0, "claim_evidence_citation_mismatch"
        if any(item_id not in observed_document_ids for item_id in document_ids):
            return False, 0, "claim_evidence_not_observed"
        if any(item_id not in external_source_ids for item_id in external_ids):
            return False, 0, "claim_evidence_not_observed"
        audited_texts.add(claim_text)
        audited_document_ids.update(document_ids)
        audited_external_ids.update(external_ids)

    if set(ordered_structure_ids(answer)) != audited_document_ids:
        return False, 0, "claim_evidence_citation_mismatch"
    if set(ordered_external_ids(answer)) != audited_external_ids:
        return False, 0, "claim_evidence_citation_mismatch"
    return True, len(claims), ""


def request_fulfillment_audit_from_text(
    text: str,
    answer: str,
    expected_request_texts: tuple[str, ...],
    selected_ids: list[str],
    external_source_ids: set[str],
) -> tuple[bool, int, str]:
    """Verify Pi's request-to-answer audit without judging request semantics in Python."""

    expected = tuple(item.strip() for item in expected_request_texts if isinstance(item, str) and item.strip())
    if not expected:
        return True, 0, ""
    try:
        value = json.loads(unwrap_json_fence(text.strip()))
    except json.JSONDecodeError:
        return False, 0, "request_fulfillment_missing"
    if not isinstance(value, dict):
        return False, 0, "request_fulfillment_missing"
    audit = value.get("request_fulfillment")
    if not isinstance(audit, dict):
        return False, 0, "request_fulfillment_missing"
    if audit.get("complete") is not True:
        return False, 0, "request_fulfillment_incomplete"
    items = audit.get("items")
    if not isinstance(items, list) or not items or len(items) > MAX_REQUEST_FULFILLMENT_ITEMS:
        return False, 0, "request_fulfillment_invalid"

    observed_document_ids = set(selected_ids)
    current_request = expected[-1]
    current_request_covered = False
    audited_pairs: set[tuple[str, str]] = set()
    for item in items:
        if not isinstance(item, dict):
            return False, 0, "request_fulfillment_invalid"
        request_text = item.get("request_text")
        answer_text = item.get("answer_text")
        document_ids = item.get("document_ids")
        external_ids = item.get("external_ids")
        if (
            not isinstance(request_text, str)
            or not request_text.strip()
            or len(request_text) > MAX_REQUEST_FULFILLMENT_TEXT
            or not any(request_text in source for source in expected)
            or not isinstance(answer_text, str)
            or not answer_text.strip()
            or len(answer_text) > MAX_REQUEST_ANSWER_TEXT
            or answer_text not in answer
            or (request_text, answer_text) in audited_pairs
            or not isinstance(document_ids, list)
            or len(document_ids) > 16
            or not isinstance(external_ids, list)
            or (not document_ids and not external_ids and not audited_support_boundary(value, answer_text))
            or len(external_ids) > 3
        ):
            return False, 0, "request_fulfillment_invalid"
        if (
            not all(isinstance(item_id, str) and STRUCTURE_ID_RE.fullmatch(item_id) for item_id in document_ids)
            or len(set(document_ids)) != len(document_ids)
            or not all(isinstance(item_id, str) and EXTERNAL_ID_RE.fullmatch(item_id) for item_id in external_ids)
            or len(set(external_ids)) != len(external_ids)
            or ordered_structure_ids(answer_text) != document_ids
            or ordered_external_ids(answer_text) != external_ids
        ):
            return False, 0, "request_fulfillment_citation_mismatch"
        if any(item_id not in observed_document_ids for item_id in document_ids):
            return False, 0, "request_fulfillment_not_observed"
        if any(item_id not in external_source_ids for item_id in external_ids):
            return False, 0, "request_fulfillment_not_observed"
        current_request_covered = current_request_covered or request_text in current_request
        audited_pairs.add((request_text, answer_text))

    if not current_request_covered:
        return False, 0, "request_fulfillment_current_request_missing"
    return True, len(items), ""


def scope_audit_from_text(
    text: str,
    answer: str,
    expected_request_texts: tuple[str, ...],
    selected_ids: list[str],
    external_source_ids: set[str],
) -> tuple[bool, int, str, dict[str, object]]:
    empty_external = {"requested": False, "status": "missing", "failure_recorded": False}
    try:
        value = json.loads(unwrap_json_fence(text.strip()))
    except json.JSONDecodeError:
        return False, 0, "scope_audit_missing", empty_external
    if not isinstance(value, dict) or not isinstance(value.get("scope_audit"), dict):
        return False, 0, "scope_audit_missing", empty_external
    audit = value["scope_audit"]
    items = audit.get("items")
    external = audit.get("external_support")
    if audit.get("complete") is not True or not isinstance(items, list) or not items or len(items) > MAX_CLAIM_EVIDENCE_ITEMS:
        return False, 0, "scope_audit_invalid", empty_external
    expected = tuple(item.strip() for item in expected_request_texts if isinstance(item, str) and item.strip())
    observed_document_ids = set(selected_ids)
    audited_spans: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            return False, 0, "scope_audit_invalid", empty_external
        answer_text = item.get("answer_text")
        relation = item.get("relation")
        request_text = item.get("request_text")
        document_ids = item.get("document_ids")
        external_ids = item.get("external_ids")
        if (
            not isinstance(answer_text, str)
            or not answer_text.strip()
            or len(answer_text) > MAX_REQUEST_ANSWER_TEXT
            or answer_text not in answer
            or answer_text in audited_spans
            or relation not in {"requested", "required_prerequisite"}
            or not isinstance(request_text, str)
            or len(request_text) > MAX_REQUEST_FULFILLMENT_TEXT
            or not isinstance(document_ids, list)
            or len(document_ids) > 16
            or not isinstance(external_ids, list)
            or (not document_ids and not external_ids and not audited_support_boundary(value, answer_text))
            or len(external_ids) > 3
        ):
            return False, 0, "scope_audit_invalid", empty_external
        if relation == "requested" and (not request_text or (expected and not any(request_text in source for source in expected))):
            return False, 0, "scope_audit_request_span_invalid", empty_external
        if request_text and expected and not any(request_text in source for source in expected):
            return False, 0, "scope_audit_request_span_invalid", empty_external
        if (
            not all(isinstance(item_id, str) and STRUCTURE_ID_RE.fullmatch(item_id) for item_id in document_ids)
            or len(set(document_ids)) != len(document_ids)
            or not all(isinstance(item_id, str) and EXTERNAL_ID_RE.fullmatch(item_id) for item_id in external_ids)
            or len(set(external_ids)) != len(external_ids)
            or ordered_structure_ids(answer_text) != document_ids
            or ordered_external_ids(answer_text) != external_ids
        ):
            return False, 0, "scope_audit_citation_mismatch", empty_external
        if any(item_id not in observed_document_ids for item_id in document_ids):
            return False, 0, "scope_audit_not_observed", empty_external
        if any(item_id not in external_source_ids for item_id in external_ids):
            return False, 0, "scope_audit_not_observed", empty_external
        audited_spans.append(answer_text)
    claims = value.get("claim_evidence")
    claim_items = claims.get("claims") if isinstance(claims, dict) else None
    if not isinstance(claim_items, list) or any(
        not isinstance(claim, dict)
        or not isinstance(claim.get("text"), str)
        or not any(claim["text"] in span or span in claim["text"] for span in audited_spans)
        for claim in claim_items
    ):
        return False, 0, "scope_audit_coverage_mismatch", empty_external
    if not isinstance(external, dict):
        return False, 0, "external_support_audit_invalid", empty_external
    requested = external.get("requested")
    status = external.get("status")
    failure = external.get("failure")
    public_external = {
        "requested": requested is True,
        "status": status if status in {"not_requested", "satisfied", "unavailable"} else "invalid",
        "failure_recorded": isinstance(failure, str) and bool(failure.strip()),
    }
    semantic = value.get("semantic_review")
    requested_evidence_available = semantic.get("requested_evidence_available") if isinstance(semantic, dict) else None
    if (
        not isinstance(requested, bool)
        or status not in {"not_requested", "satisfied", "unavailable"}
        or not isinstance(failure, str)
        or len(failure) > MAX_TRACE_TEXT
        or (requested is False and status != "not_requested")
        or (status == "satisfied" and not ordered_external_ids(answer))
        or (status == "unavailable" and (not failure.strip() or requested_evidence_available is not False))
    ):
        return False, 0, "external_support_audit_invalid", public_external
    return True, len(items), "", public_external


def public_prose_without_embedded_json(text: str, strip_outer_whitespace: bool) -> str:
    removed = False

    def remove_json_fence(match: re.Match[str]) -> str:
        nonlocal removed
        try:
            value = json.loads(match.group("body").strip())
        except json.JSONDecodeError:
            return match.group(0)
        if not isinstance(value, (dict, list)) or not embedded_json_is_private(value, match.group("body")):
            return match.group(0)
        removed = True
        return "\n"

    candidate = FENCED_JSON_RE.sub(remove_json_fence, text)
    decoder = json.JSONDecoder()
    visible: list[str] = []
    cursor = 0
    index = 0
    while index < len(candidate):
        if candidate[index] not in "[{":
            index += 1
            continue
        try:
            value, end = decoder.raw_decode(candidate, index)
        except json.JSONDecodeError:
            index += 1
            continue
        if not isinstance(value, (dict, list)) or not embedded_json_is_private(value, candidate[index:end]):
            index = end
            continue
        visible.append(candidate[cursor:index])
        cursor = end
        index = end
        removed = True
    if not removed:
        return text.strip() if strip_outer_whitespace else text
    visible.append(candidate[cursor:])
    public = "".join(visible)
    public = re.sub(r"[ \t]{2,}", " ", public)
    public = re.sub(r"[ \t]+\n", "\n", public)
    public = re.sub(r"\n{3,}", "\n\n", public)
    return public.strip()


def embedded_json_is_private(value: object, source: str) -> bool:
    if STRUCTURE_ID_RE.search(source) or EXTERNAL_ID_RE.search(source) or private_model_text_detected(source):
        return True
    if isinstance(value, dict):
        if any(str(key).casefold() in PRIVATE_MODEL_JSON_KEYS for key in value):
            return True
        return any(embedded_json_is_private(item, "") for item in value.values())
    if isinstance(value, list):
        return any(embedded_json_is_private(item, "") for item in value)
    return False


def unwrap_json_fence(text: str) -> str:
    lines = text.splitlines()
    if len(lines) < 3 or lines[-1].strip() != "```":
        return text
    opening = lines[0].strip().lower()
    if opening == "```json":
        return "\n".join(lines[1:-1]).strip()
    if opening == "```":
        body = "\n".join(lines[1:-1]).strip()
        try:
            json.loads(body)
        except json.JSONDecodeError:
            return text
        return body
    return text


def tool_text_payloads(result: object) -> list[dict[str, object]]:
    if not isinstance(result, dict):
        return []
    content = result.get("content")
    if not isinstance(content, list):
        return []
    payloads: list[dict[str, object]] = []
    for item in content:
        if not isinstance(item, dict) or item.get("type") != "text":
            continue
        text = string_value(item.get("text"))
        if not text or len(text.encode("utf-8")) > MAX_TOOL_TEXT_BYTES:
            continue
        payload = json_object(text)
        if payload is not None:
            payloads.append(payload)
    return payloads


def response_identifier(payloads: list[dict[str, object]], key: str, prefix: str) -> str:
    pattern = re.compile(re.escape(prefix) + r"[0-9a-f]{16}")
    for payload in payloads:
        value = string_value(payload.get(key))
        if pattern.fullmatch(value):
            return value
    return ""


def review_observation(
    payloads: list[dict[str, object]],
) -> tuple[dict[str, object] | None, dict[str, object] | None, dict[str, object] | None, str, str]:
    for payload in payloads:
        raw_audit = payload.get("audit")
        if not isinstance(raw_audit, dict):
            continue
        audit_receipt_value = string_value(payload.get("audit_receipt"))
        answer_receipt_value = string_value(payload.get("answer_receipt"))
        if AUDIT_RECEIPT_RE.fullmatch(audit_receipt_value) is None:
            audit_receipt_value = ""
        if AUDIT_RECEIPT_RE.fullmatch(answer_receipt_value) is None:
            answer_receipt_value = ""
        reviewer = payload.get("reviewer")
        if not isinstance(reviewer, dict) or reviewer.get("role") != "semantic_reviewer":
            return raw_audit, raw_audit, None, audit_receipt_value, answer_receipt_value
        generation = bounded_integer(reviewer.get("generation"), 0, 1_000_000)
        events = safe_child_events(
            reviewer.get("events"),
            generation,
            "semantic_reviewer",
            "docpin_submit_review",
        )
        if generation is None or not events:
            return raw_audit, raw_audit, None, audit_receipt_value, answer_receipt_value
        accepted = payload.get("accepted")
        issues = [
            item
            for item in payload.get("issues", [])[:8]
            if isinstance(item, str) and TRACE_CODE_RE.fullmatch(item)
        ] if isinstance(payload.get("issues"), list) else []
        duration_ms = bounded_integer(reviewer.get("duration_ms"), 0, 3_600_000)
        observation: dict[str, object] = {
            "role": "semantic_reviewer",
            "generation": generation,
            "events": events,
            "usage": safe_scout_usage(reviewer.get("usage")),
        }
        if duration_ms is not None:
            observation["duration_ms"] = duration_ms
        if isinstance(accepted, bool):
            observation["accepted"] = accepted
        if issues:
            observation["issues"] = issues
        return raw_audit, raw_audit, observation, audit_receipt_value, answer_receipt_value
    return None, None, None, "", ""


def audit_receipt(value: object) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def answer_receipt(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def reviewed_limited_notes(value: object) -> list[str] | None:
    if not isinstance(value, dict) or value.get("delivery_status") != "reviewed_limited":
        return None
    notes = value.get("quality_notes")
    if not isinstance(notes, list) or not 1 <= len(notes) <= 8 or any(
        not isinstance(note, str) or TRACE_CODE_RE.fullmatch(note) is None for note in notes
    ) or len(set(notes)) != len(notes):
        return None
    return list(notes)


def review_allows_limited_delivery(payload: dict[str, object]) -> bool:
    notes = reviewed_limited_notes(payload)
    audit = payload.get("audit")
    reviewer = review_observation([payload])[2]
    return (
        payload.get("ok") is True and payload.get("accepted") is False
        and notes is not None and reviewed_limited_notes(audit) == notes
        and isinstance(audit, dict) and isinstance(audit.get("semantic_review"), dict)
        and audit["semantic_review"].get("evidence_supported") is True
        and reviewer_session_completed(reviewer)
    )


def normalized_reviewed_delivery(value: object) -> dict[str, object] | None:
    notes = reviewed_limited_notes(value)
    receipt = value.get("delivery_receipt") if isinstance(value, dict) else None
    if notes is None or not isinstance(receipt, dict) or set(receipt) != {
        "draft_id", "review_id", "audit_receipt", "answer_receipt", "reviewer_generation",
    }:
        return None
    if any(not isinstance(receipt.get(key), str) or re.fullmatch(pattern, receipt[key]) is None for key, pattern in (
        ("draft_id", r"draft-[0-9a-f]{16}"), ("review_id", r"review-[0-9a-f]{16}"),
        ("audit_receipt", r"[0-9a-f]{64}"), ("answer_receipt", r"[0-9a-f]{64}"),
    )) or type(receipt.get("reviewer_generation")) is not int or not 0 <= receipt["reviewer_generation"] <= 1_000_000:
        return None
    return {"delivery_status": "reviewed_limited", "quality_notes": notes, "delivery_receipt": dict(receipt)}


def validated_knowledge_patch(value: object) -> tuple[dict[str, object] | None, str]:
    if not isinstance(value, dict) or set(value) != {
        "version",
        "source_id",
        "artifact_generation",
        "nodes",
        "edges",
    }:
        return None, "knowledge_patch_shape_invalid"
    source_id = value.get("source_id")
    generation = value.get("artifact_generation")
    nodes = value.get("nodes")
    edges = value.get("edges")
    if value.get("version") != 1:
        return None, "knowledge_patch_version_invalid"
    if not isinstance(source_id, str) or KNOWLEDGE_SOURCE_RE.fullmatch(source_id) is None:
        return None, "knowledge_patch_source_invalid"
    if (
        not isinstance(generation, str)
        or not generation
        or len(generation) > 160
        or private_model_text_detected(generation)
    ):
        return None, "knowledge_patch_generation_invalid"
    if not isinstance(nodes, list) or not 1 <= len(nodes) <= MAX_KNOWLEDGE_NODES:
        return None, "knowledge_patch_nodes_invalid"
    if not isinstance(edges, list) or len(edges) > MAX_KNOWLEDGE_EDGES:
        return None, "knowledge_patch_edges_invalid"
    keys: set[str] = set()
    safe_nodes: list[dict[str, object]] = []
    for item in nodes:
        allowed = {"key", "node_id", "label", "kind", "summary", "aliases", "evidence_ids"}
        if not isinstance(item, dict) or set(item) not in (allowed, allowed - {"node_id"}):
            return None, "knowledge_patch_node_shape_invalid"
        key = item.get("key")
        node_id = item.get("node_id")
        label = item.get("label")
        kind = item.get("kind")
        summary = item.get("summary")
        aliases = item.get("aliases")
        evidence_ids = item.get("evidence_ids")
        if not isinstance(key, str) or KNOWLEDGE_KEY_RE.fullmatch(key) is None or key in keys:
            return None, "knowledge_patch_node_key_invalid"
        if node_id is not None and (
            not isinstance(node_id, str) or KNOWLEDGE_NODE_ID_RE.fullmatch(node_id) is None
        ):
            return None, "knowledge_patch_node_id_invalid"
        if not isinstance(label, str) or not 1 <= len(label) <= 120:
            return None, "knowledge_patch_node_label_invalid"
        if not isinstance(summary, str) or not 1 <= len(summary) <= 800:
            return None, "knowledge_patch_node_summary_invalid"
        if kind not in KNOWLEDGE_KINDS:
            return None, "knowledge_patch_node_kind_invalid"
        if (
            not isinstance(aliases, list)
            or len(aliases) > 8
            or any(not isinstance(alias, str) or not 1 <= len(alias) <= 120 for alias in aliases)
        ):
            return None, "knowledge_patch_node_aliases_invalid"
        if (
            not isinstance(evidence_ids, list)
            or not 1 <= len(evidence_ids) <= 24
            or len(set(evidence_ids)) != len(evidence_ids)
            or any(
                not isinstance(evidence_id, str)
                or STRUCTURE_ID_RE.fullmatch(evidence_id) is None
                for evidence_id in evidence_ids
            )
        ):
            return None, "knowledge_patch_node_evidence_invalid"
        if private_model_text_detected(f"{label}\n{summary}\n{' '.join(aliases)}"):
            return None, "knowledge_patch_node_private_invalid"
        keys.add(key)
        safe_nodes.append(dict(item))
    safe_edges: list[dict[str, object]] = []
    for item in edges:
        if not isinstance(item, dict) or set(item) != {
            "source",
            "target",
            "relation",
            "status",
            "evidence_ids",
        }:
            return None, "knowledge_patch_edge_shape_invalid"
        evidence_ids = item.get("evidence_ids")
        source = item.get("source")
        target = item.get("target")
        if (
            not isinstance(source, str)
            or not isinstance(target, str)
            or (source not in keys and KNOWLEDGE_NODE_ID_RE.fullmatch(source) is None)
            or (target not in keys and KNOWLEDGE_NODE_ID_RE.fullmatch(target) is None)
            or source == target
        ):
            return None, "knowledge_patch_edge_endpoint_invalid"
        if item.get("relation") not in KNOWLEDGE_RELATIONS:
            return None, "knowledge_patch_edge_relation_invalid"
        if item.get("status") not in {"supported", "contested"}:
            return None, "knowledge_patch_edge_status_invalid"
        if (
            not isinstance(evidence_ids, list)
            or not 1 <= len(evidence_ids) <= 24
            or len(set(evidence_ids)) != len(evidence_ids)
            or any(
                not isinstance(evidence_id, str)
                or STRUCTURE_ID_RE.fullmatch(evidence_id) is None
                for evidence_id in evidence_ids
            )
        ):
            return None, "knowledge_patch_edge_evidence_invalid"
        safe_edges.append(dict(item))
    return ({
        "version": 1,
        "source_id": source_id,
        "artifact_generation": generation,
        "nodes": safe_nodes,
        "edges": safe_edges,
    }, "")


def safe_knowledge_patch(value: object) -> dict[str, object] | None:
    return validated_knowledge_patch(value)[0]


def finalized_submission(
    args: dict[str, object],
    payloads: list[dict[str, object]],
    drafts: dict[str, dict[str, str]],
    reviews: dict[str, dict[str, object]],
    details: dict[str, object] | None,
) -> dict[str, object] | None:
    draft_id = string_value(args.get("draft_id"))
    review_id = string_value(args.get("review_id"))
    response_draft_id = response_identifier(payloads, "draft_id", "draft-")
    response_review_id = response_identifier(payloads, "review_id", "review-")
    accepted = any(payload.get("ok") is True and payload.get("accepted") is True for payload in payloads)
    review = reviews.get(review_id)
    reviewer = review.get("reviewer") if isinstance(review, dict) else None
    draft = drafts.get(draft_id)
    audit = next((payload.get("audit") for payload in payloads if isinstance(payload.get("audit"), dict)), None)
    final_audit_receipt = next(
        (string_value(payload.get("audit_receipt")) for payload in payloads if string_value(payload.get("audit_receipt"))),
        "",
    )
    final_answer_receipt = next(
        (string_value(payload.get("answer_receipt")) for payload in payloads if string_value(payload.get("answer_receipt"))),
        "",
    )
    limited_payload = next((payload for payload in payloads if payload.get("ok") is True
                            and payload.get("accepted") is False and reviewed_limited_notes(payload) is not None), None)
    limited = (
        limited_payload is not None and isinstance(review, dict) and review.get("accepted") is False
        and isinstance(reviewer, dict) and reviewer.get("accepted") is False
        and reviewed_limited_notes(limited_payload) == reviewed_limited_notes(review)
        == reviewed_limited_notes(review.get("raw_audit")) == reviewed_limited_notes(audit)
        and all(isinstance(value, dict) and isinstance(value.get("semantic_review"), dict)
                and value["semantic_review"].get("evidence_supported") is True
                for value in (review.get("raw_audit"), audit))
    )
    delivery_marked = any(isinstance(value, dict) and any(key in value for key in ("delivery_status", "quality_notes", "delivery_receipt"))
                          for value in (review, review.get("raw_audit") if isinstance(review, dict) else None,
                                        audit, details, *payloads))
    if (
        not (accepted or limited)
        or (delivery_marked and (not limited or accepted))
        or draft_id != response_draft_id
        or review_id != response_review_id
        or not isinstance(draft, dict)
        or not isinstance(review, dict)
        or review.get("draft_id") != draft_id
        or (review.get("accepted") is not True and not limited)
        or review.get("audit_receipt") != final_audit_receipt
        or audit_receipt({"raw_audit": review.get("raw_audit"), "materialized_audit": audit}) != final_audit_receipt
        or review.get("answer_receipt") != final_answer_receipt
        or draft.get("answer_receipt") != review.get("submitted_answer_receipt", final_answer_receipt)
        or AUDIT_RECEIPT_RE.fullmatch(final_audit_receipt) is None
        or AUDIT_RECEIPT_RE.fullmatch(final_answer_receipt) is None
        or not reviewer_session_completed(reviewer)
        or (reviewer.get("accepted") is not True and not limited)
        or not isinstance(audit, dict)
    ):
        return None
    if details is None or not isinstance(details.get("answer"), str):
        return None
    answer = details["answer"]
    if (
        details.get("ok") is not True
        or details.get("accepted") is not (not limited)
        or (limited and reviewed_limited_notes(details) != reviewed_limited_notes(limited_payload))
        or details.get("draft_id") != draft_id
        or details.get("review_id") != review_id
        or details.get("audit") != audit
        or details.get("audit_receipt") != final_audit_receipt
        or details.get("answer_receipt") != final_answer_receipt
        or not answer
        or len(answer) > MAX_FINAL_ANSWER_CHARS
        or PRIVATE_STATIC_TEXT_RE.search(answer) is not None
        or answer_receipt(answer) != final_answer_receipt
        or (draft.get("answer") and draft.get("answer_receipt") == final_answer_receipt
            and draft.get("answer") != answer)
    ):
        return None
    patch_candidates = [
        value
        for value in (
            details.get("knowledge_patch") if details is not None else None,
            *(payload.get("knowledge_patch") for payload in payloads),
        )
        if value is not None
    ]
    knowledge_patch = None
    knowledge_patch_issue = ""
    for candidate in patch_candidates:
        patch, issue = validated_knowledge_patch(candidate)
        if patch is not None:
            knowledge_patch = patch
            knowledge_patch_issue = ""
            break
        if not knowledge_patch_issue:
            knowledge_patch_issue = issue
    knowledge_failure_code = next(
        (
            string_value(payload.get("knowledge_failure_code"))
            for payload in payloads
            if string_value(payload.get("knowledge_failure_code"))
        ),
        string_value(details.get("knowledge_failure_code")) if details is not None else "",
    )
    if not knowledge_failure_code and knowledge_patch is None:
        knowledge_failure_code = knowledge_patch_issue
    if knowledge_failure_code and TRACE_CODE_RE.fullmatch(knowledge_failure_code) is None:
        knowledge_failure_code = ""
    additional_context = normalize_additional_context(details.get("additional_context"), answer)
    if additional_context and (
        additional_context["review_receipt"] != review.get("additional_context_receipt")
        or additional_context["review_receipt"] != details.get("additional_context_receipt")
    ):
        additional_context = None
    result = {
        "answer": answer,
        **audit,
        **({"additional_context": additional_context} if additional_context else {}),
        **({"knowledge_patch": knowledge_patch} if knowledge_patch is not None else {}),
        **({"knowledge_failure_code": knowledge_failure_code} if knowledge_failure_code else {}),
    }
    for key in ("delivery_status", "quality_notes", "delivery_receipt"):
        result.pop(key, None)
    if limited:
        result.update({
            "delivery_status": "reviewed_limited",
            "quality_notes": reviewed_limited_notes(limited_payload),
            "delivery_receipt": {
                "draft_id": draft_id, "review_id": review_id,
                "audit_receipt": final_audit_receipt, "answer_receipt": final_answer_receipt,
                "reviewer_generation": reviewer.get("generation"),
            },
        })
        result.pop("knowledge_patch", None)
    return result


def payload_source_ids(payloads: list[dict[str, object]]) -> set[str]:
    source_ids: set[str] = set()
    for payload in payloads:
        for value in (
            payload,
            payload.get("source"),
            payload.get("paper_agent"),
            payload.get("preparation"),
        ):
            if not isinstance(value, dict):
                continue
            source_id = string_value(value.get("source_id"))
            if source_id:
                source_ids.add(source_id)
    return source_ids


def ensure_tool_source_argument(
    name: str, args: dict[str, object], expected_source_id: str,
    rejection: list[dict[str, object]] | None = None,
) -> None:
    argument_source_id = string_value(args.get("source_id"))
    if expected_source_id and argument_source_id and argument_source_id != expected_source_id:
        if rejection and len(rejection) == 1:
            receipt = rejection[0]
            if (set(receipt) <= {"ok", "error", "source_id", "message"}
                and receipt.get("ok") is False and receipt.get("error") == "request_source_mismatch"
                and receipt.get("source_id") == expected_source_id):
                return
        raise PiExecutionError(f"{name} used evidence from a different document")


def ensure_tool_source_result(
    call: ToolCall,
    payloads: list[dict[str, object]],
    expected_source_id: str,
) -> None:
    argument_source_id = string_value(call.args.get("source_id"))
    if expected_source_id and argument_source_id and argument_source_id != expected_source_id:
        raise PiExecutionError(f"{call.name} used evidence from a different document")
    target_source_id = expected_source_id or argument_source_id
    if not target_source_id:
        return
    result_source_ids = payload_source_ids(payloads)
    if not result_source_ids or result_source_ids != {target_source_id}:
        raise PiExecutionError(f"{call.name} returned evidence from a different document")


def tool_error(name: str, is_error: bool, payloads: list[dict[str, object]]) -> str:
    for payload in payloads:
        if payload.get("ok") is False or isinstance(payload.get("error"), str):
            code = string_value(payload.get("error")) or "tool_error"
            return f"{name}: {code}"[:MAX_TRACE_TEXT]
    if is_error:
        return f"{name}: tool_execution_failed"
    return ""


def expected_composition_handoff(name: str, error: str) -> bool:
    return name == COMPOSITION_TOOL and error == f"{COMPOSITION_TOOL}: composition_handoff_required"


def inspection_continuation(call: ToolCall, payloads: list[dict[str, object]]) -> tuple[str, bool] | None:
    for payload in payloads:
        navigation = payload.get("navigation") if isinstance(payload.get("navigation"), dict) else payload
        has_more = navigation.get("has_more")
        if not isinstance(has_more, bool) and navigation.get("expansion_exhausted") is True:
            has_more = False
        if not isinstance(has_more, bool):
            continue
        filters = navigation.get("filter") if isinstance(navigation.get("filter"), dict) else {}
        scope = string_value(navigation.get("scope")) or string_value(call.args.get("scope")) or "document"
        kind = string_value(filters.get("kind")) or string_value(call.args.get("kind"))
        section_id = string_value(filters.get("section_id")) or string_value(call.args.get("section_id"))
        page_value = filters.get("page") if isinstance(filters.get("page"), int) else call.args.get("page")
        page = page_value if isinstance(page_value, int) else 0
        return f"{scope}|{kind}|{page}|{section_id}", has_more
    return None


def inventory_external_requirements(payloads: list[dict[str, object]]) -> list[str]:
    for payload in payloads:
        scope_plan = payload.get("scope_plan")
        if not isinstance(scope_plan, dict) or scope_plan.get("accepted") is not True:
            continue
        units = scope_plan.get("units")
        unit_count = scope_plan.get("unit_count")
        if (
            not isinstance(units, list)
            or not 1 <= len(units) <= 12
            or unit_count != len(units)
        ):
            continue
        requirements = [unit.get("external_requirement") if isinstance(unit, dict) else None for unit in units]
        if all(isinstance(item, str) and item in EXTERNAL_REQUIREMENTS for item in requirements):
            return [item for item in requirements if isinstance(item, str)]
    return []


def inventory_visual_requirements(payloads: list[dict[str, object]]) -> list[dict[str, list[str]]]:
    for payload in payloads:
        scope_plan = payload.get("scope_plan")
        if not isinstance(scope_plan, dict) or scope_plan.get("accepted") is not True:
            continue
        units = scope_plan.get("units")
        unit_count = scope_plan.get("unit_count")
        if not isinstance(units, list) or not 1 <= len(units) <= 12 or unit_count != len(units):
            continue
        policies: list[dict[str, list[str]]] = []
        valid = True
        for unit in units:
            policy = unit.get("visual_policy") if isinstance(unit, dict) else None
            if not isinstance(policy, dict):
                valid = False
                break
            required_ids = obligation_id_list(policy.get("required_obligation_ids"))
            conditional_ids = obligation_id_list(policy.get("conditional_obligation_ids"))
            if (
                len(required_ids) > 8
                or len(conditional_ids) > 8
                or len(set(required_ids)) != len(required_ids)
                or len(set(conditional_ids)) != len(conditional_ids)
                or any(not OBLIGATION_ID_RE.fullmatch(item) for item in required_ids + conditional_ids)
                or set(required_ids).intersection(conditional_ids)
            ):
                valid = False
                break
            policies.append({
                "required_obligation_ids": required_ids,
                "conditional_obligation_ids": conditional_ids,
            })
        if valid:
            return policies
    return []


def evidence_result_ids(payloads: list[dict[str, object]]) -> list[str]:
    values: list[str] = []
    for payload in payloads:
        for key in ("selected_details", "evidence"):
            details = payload.get(key)
            if not isinstance(details, list):
                continue
            for detail in details:
                if not isinstance(detail, dict):
                    continue
                evidence_id = string_value(detail.get("id"))
                if STRUCTURE_ID_RE.fullmatch(evidence_id):
                    append_unique(values, evidence_id)
    return values


def program_executor_result_ids(payloads: list[dict[str, object]]) -> list[str]:
    for payload in payloads:
        if (
            payload.get("ok") is not True
            and payload.get("evidence_fetch_complete") is not True
        ) or payload.get("structure_scout_delegated") is not True:
            continue
        evidence_ids = string_list(payload.get("evidence_ids"))
        selected_count = bounded_integer(payload.get("selected_count"), 1, MAX_SELECTED_EVIDENCE)
        if (
            selected_count is None
            or len(evidence_ids) != selected_count
            or len(set(evidence_ids)) != len(evidence_ids)
            or any(STRUCTURE_ID_RE.fullmatch(evidence_id) is None for evidence_id in evidence_ids)
        ):
            return []
        return evidence_ids
    return []


def program_executor_visual_result_ids(
    payloads: list[dict[str, object]],
    evidence_ids: list[str],
) -> list[str]:
    observed_ids = set(evidence_ids)
    certificates = visual_certificate_observations(payloads, "visual_certificates")
    certificate_ids = {item["evidence_id"] for item in certificates}
    for payload in payloads:
        visual_ids = string_list(payload.get("visual_evidence_ids"))
        if not visual_ids:
            continue
        if (
            len(visual_ids) > MAX_VISUAL_ANCHORS
            or len(set(visual_ids)) != len(visual_ids)
            or any(STRUCTURE_ID_RE.fullmatch(evidence_id) is None for evidence_id in visual_ids)
            or any(evidence_id not in observed_ids for evidence_id in visual_ids)
            or set(visual_ids) != certificate_ids
        ):
            return []
        return visual_ids
    return []


def program_executor_external_sources(payloads: list[dict[str, object]]) -> list[dict[str, str]]:
    for payload in payloads:
        values = payload.get("external_sources")
        if payload.get("external_fetch_complete") is not True:
            if values not in (None, []):
                return []
            continue
        if not isinstance(values, list) or not 1 <= len(values) <= 3:
            return []
        sources: list[dict[str, str]] = []
        seen: set[str] = set()
        for value in values:
            if not isinstance(value, dict) or not set(value).issubset({"id", "title", "url", "authority", "support_scope"}) or not {"id", "title", "url", "authority"}.issubset(value):
                return []
            source_id = string_value(value.get("id"))
            title = clean_external_title(string_value(value.get("title")))
            url = safe_external_url(string_value(value.get("url")))
            authority = string_value(value.get("authority"))
            support_scope = string_value(value.get("support_scope")) or "direct"
            if (
                EXTERNAL_ID_RE.fullmatch(source_id) is None
                or source_id in seen
                or not title
                or not url
                or support_scope not in {"direct", "orientation"}
                or (support_scope == "direct" and authority not in {"primary", "official"})
                or (support_scope == "orientation" and authority not in {"primary", "official", "secondary"})
            ):
                return []
            seen.add(source_id)
            sources.append({"id": source_id, "title": title, "url": url})
        return sources
    return []


def evidence_result_errors(payloads: list[dict[str, object]]) -> list[str]:
    values: list[str] = []
    for payload in payloads:
        errors = payload.get("errors")
        if not isinstance(errors, list):
            continue
        for error in errors:
            if not isinstance(error, dict):
                continue
            evidence_id = string_value(error.get("id"))
            code = string_value(error.get("error")) or "evidence_error"
            if STRUCTURE_ID_RE.fullmatch(evidence_id):
                append_unique(values, f"{evidence_id}: {code}"[:MAX_TRACE_TEXT])
    return values


def external_source_from_payloads(payloads: list[dict[str, object]]) -> dict[str, str] | None:
    for payload in payloads:
        source_id = string_value(payload.get("source_id"))
        title = clean_external_title(string_value(payload.get("title")))
        url = safe_external_url(string_value(payload.get("display_url")))
        if EXTERNAL_ID_RE.fullmatch(source_id) and title and url and payload.get("untrusted_external_content") is True:
            return {"id": source_id, "title": title, "url": url}
    return None


def external_search_observation(
    payloads: list[dict[str, object]],
) -> tuple[dict[str, object] | None, list[dict[str, object]]]:
    statuses = {"candidates", "no_candidates", "no_citable_candidate", "failed", "scout_failed", "anchor_missing", "authority_scout_failed", "blocked"}
    for payload in payloads:
        search = payload.get("search")
        if not isinstance(search, dict):
            continue
        attempt = bounded_integer(search.get("attempt"), 1, MAX_EXTERNAL_SEARCH_TRACE_ATTEMPTS)
        status = string_value(search.get("status"))
        if attempt is None or status not in statuses:
            continue
        candidate_count = bounded_integer(search.get("candidate_count"), 0, 8)
        generation = bounded_integer(search.get("scout_generation"), 0, 1_000_000)
        observation: dict[str, object] = {"attempt": attempt, "status": status}
        lane = string_value(search.get("lane"))
        if lane in {"canonical_identity", "claim_relation"}:
            observation["lane"] = lane
        source_strategy = string_value(search.get("source_strategy"))
        if source_strategy in {"canonical_then_relation", "official_relation_only"}:
            observation["source_strategy"] = source_strategy
        if search.get("resolution") == "trusted_identifier":
            observation["resolution"] = "trusted_identifier"
        target_obligation_ids = obligation_id_list(search.get("target_obligation_ids"))[:24]
        if target_obligation_ids:
            observation["target_obligation_ids"] = target_obligation_ids
        if candidate_count is not None:
            observation["candidate_count"] = candidate_count
        if generation is not None:
            observation["scout_generation"] = generation
        if isinstance(search.get("metadata_used"), bool):
            observation["metadata_used"] = search["metadata_used"]
        selection_status = string_value(search.get("selection_status"))
        if selection_status in {"selected", "none", "failed"}:
            observation["selection_status"] = selection_status
        selected_authority = string_value(search.get("selected_authority"))
        if selected_authority in {"primary", "official"}:
            observation["selected_authority"] = selected_authority
        sessions: list[dict[str, object]] = []
        events = safe_scout_events(search.get("scout_events"), generation)
        if events and generation is not None:
            session: dict[str, object] = {
                "role": "search_scout",
                "generation": generation,
                "events": events,
                "usage": safe_scout_usage(search.get("scout_usage")),
            }
            duration_ms = bounded_integer(search.get("scout_duration_ms"), 0, 3_600_000)
            if duration_ms is not None:
                session["duration_ms"] = duration_ms
            sessions.append(session)
        candidate_generation = bounded_integer(search.get("candidate_scout_generation"), 0, 1_000_000)
        candidate_events = safe_child_events(
            search.get("candidate_scout_events"),
            candidate_generation,
            "search_candidate_scout",
            "docpin_submit_external_candidate_selection",
        )
        if candidate_events and candidate_generation is not None:
            candidate_session: dict[str, object] = {
                "role": "search_candidate_scout",
                "generation": candidate_generation,
                "events": candidate_events,
                "usage": safe_scout_usage(search.get("candidate_scout_usage")),
            }
            candidate_duration = bounded_integer(search.get("candidate_scout_duration_ms"), 0, 3_600_000)
            if candidate_duration is not None:
                candidate_session["duration_ms"] = candidate_duration
            sessions.append(candidate_session)
        authority_generation = bounded_integer(search.get("authority_scout_generation"), 0, 1_000_000)
        authority_events = safe_child_events(
            search.get("authority_scout_events"),
            authority_generation,
            "authority_scout",
            "docpin_submit_external_candidate",
        )
        if authority_events and authority_generation is not None:
            authority_session: dict[str, object] = {
                "role": "authority_scout",
                "generation": authority_generation,
                "events": authority_events,
                "usage": safe_scout_usage(search.get("authority_scout_usage")),
            }
            authority_duration = bounded_integer(search.get("authority_scout_duration_ms"), 0, 3_600_000)
            if authority_duration is not None:
                authority_session["duration_ms"] = authority_duration
            sessions.append(authority_session)
        return observation, sessions
    return None, []


def retain_bounded_scout_session(sessions: list[dict[str, object]], session: dict[str, object]) -> None:
    if session in sessions:
        return
    role = session.get("role")
    fragment_indexes = [index for index, item in enumerate(sessions) if item.get("role") == "external_fragment_scout"]
    if role == "external_fragment_scout" and len(fragment_indexes) >= 2:
        sessions.pop(fragment_indexes[0])
        sessions.append(session)
        return
    if len(sessions) < 4:
        sessions.append(session)
        return
    search_indexes = [index for index, item in enumerate(sessions) if item.get("role") == "search_scout"]
    authority_indexes = [index for index, item in enumerate(sessions) if item.get("role") == "external_authority_reviewer"]
    candidate = next((index for index, item in enumerate(sessions) if item.get("role") == "search_candidate_scout"), None)
    replace = None
    if role == "search_scout":
        if search_indexes:
            return
        replace = next((index for index, item in enumerate(sessions)
                        if item.get("role") in {"search_candidate_scout", "external_authority_reviewer", "external_fragment_scout"}), None)
    elif role in {"external_authority_reviewer", "external_fragment_scout"}:
        replace = candidate
        if replace is None and len(search_indexes) > 1:
            replace = search_indexes[-1]
        if replace is None and authority_indexes and (role == "external_authority_reviewer" or len(authority_indexes) > 1):
            replace = authority_indexes[0]
        if replace is None and role == "external_fragment_scout":
            replace = fragment_indexes[0] if fragment_indexes else (authority_indexes[0] if authority_indexes else None)
    # Document/visual sessions and the sole search scout are never evicted for external summaries.
    if replace is not None:
        sessions.pop(replace)
        sessions.append(session)


def external_research_observation(
    payloads: list[dict[str, object]],
) -> tuple[list[dict[str, object]], list[dict[str, object]], list[dict[str, object]]]:
    for payload in payloads:
        research = payload.get("external_research")
        if not isinstance(research, dict):
            continue
        attempts: list[dict[str, object]] = []
        fetches: list[dict[str, object]] = []
        sessions: list[dict[str, object]] = []
        searches = research.get("searches")
        if isinstance(searches, list):
            for search in searches[:MAX_EXTERNAL_SEARCH_TRACE_ATTEMPTS]:
                if not isinstance(search, dict):
                    continue
                attempt, search_sessions = external_search_observation([{"search": search}])
                if attempt is not None:
                    attempts.append(attempt)
                sessions.extend(search_sessions)
        raw_fetches = research.get("fetches")
        if isinstance(raw_fetches, list):
            for raw_fetch in raw_fetches[:6]:
                fetch = external_fetch_observation(raw_fetch)
                if fetch is not None:
                    fetches.append(fetch)
        authority_reviews = research.get("authority_reviews")
        if isinstance(authority_reviews, list):
            for review in authority_reviews[:4]:
                session = external_authority_reviewer_observation(review)
                if session is not None:
                    sessions.append(session)
        fragment_scouts = research.get("fragment_scouts")
        if isinstance(fragment_scouts, list):
            for expansion in fragment_scouts[:6]:
                if isinstance(expansion, dict):
                    sessions.extend(external_fragment_scout_observations([{"fragment_expansion": expansion}]))
        bounded_sessions: list[dict[str, object]] = []
        for session in sessions:
            retain_bounded_scout_session(bounded_sessions, session)
        return attempts, fetches, bounded_sessions
    return [], [], []


def external_fetch_observation(value: object) -> dict[str, object] | None:
    if not isinstance(value, dict):
        return None
    attempt = bounded_integer(value.get("attempt"), 1, 6)
    search_attempt = bounded_integer(value.get("search_attempt"), 1, MAX_EXTERNAL_SEARCH_TRACE_ATTEMPTS)
    lane = value.get("lane")
    status = value.get("status")
    failure = value.get("failure")
    if (
        attempt is None
        or search_attempt is None
        or lane not in {"canonical_identity", "claim_relation"}
        or status not in {"accepted", "authority_rejected", "authority_failed", "duplicate", "fetch_failed"}
        or not isinstance(failure, str)
        or TRACE_CODE_RE.fullmatch(failure) is None
    ):
        return None
    receipt: dict[str, object] = {
        "attempt": attempt,
        "search_attempt": search_attempt,
        "lane": lane,
        "status": status,
        "failure": failure,
    }
    duration_ms = bounded_integer(value.get("duration_ms"), 0, 3_600_000)
    if duration_ms is not None:
        receipt["duration_ms"] = duration_ms
    return receipt


def external_authority_reviewer_observation(value: object) -> dict[str, object] | None:
    if not isinstance(value, dict) or value.get("role") != "external_authority_reviewer":
        return None
    generation = bounded_integer(value.get("generation"), 0, 1_000_000)
    events = safe_child_events(
        value.get("events"),
        generation,
        "external_authority_reviewer",
        "docpin_submit_external_authority_review",
    )
    if generation is None or not events:
        return None
    session: dict[str, object] = {
        "role": "external_authority_reviewer",
        "generation": generation,
        "events": events,
        "usage": safe_scout_usage(value.get("usage")),
        "accepted": value.get("accepted") is True,
    }
    duration_ms = bounded_integer(value.get("duration_ms"), 0, 3_600_000)
    if duration_ms is not None:
        session["duration_ms"] = duration_ms
    search_lane = value.get("search_lane")
    source_role = value.get("source_role")
    support_scope = value.get("support_scope")
    if search_lane in {"canonical_identity", "claim_relation"}:
        session["search_lane"] = search_lane
    if source_role in {"canonical_artifact", "direct_claim_artifact", "institutional_reference", "orientation_reference", "downstream_use", "unclear"}:
        session["source_role"] = source_role
    if support_scope in {"direct", "orientation", "discovery_only"}:
        session["support_scope"] = support_scope
    return session


def external_candidate_scout_observation(payloads: list[dict[str, object]]) -> dict[str, object] | None:
    for payload in payloads:
        generation = bounded_integer(payload.get("candidate_scout_generation"), 0, 1_000_000)
        events = safe_child_events(
            payload.get("candidate_scout_events"),
            generation,
            "search_candidate_scout",
            "docpin_submit_external_candidate_selection",
        )
        if not events or generation is None:
            continue
        session: dict[str, object] = {
            "role": "search_candidate_scout",
            "generation": generation,
            "events": events,
            "usage": safe_scout_usage(payload.get("candidate_scout_usage")),
        }
        duration_ms = bounded_integer(payload.get("candidate_scout_duration_ms"), 0, 3_600_000)
        if duration_ms is not None:
            session["duration_ms"] = duration_ms
        return session
    return None


def external_fragment_scout_observation(payloads: list[dict[str, object]]) -> dict[str, object] | None:
    for payload in payloads:
        expansion = payload.get("fragment_expansion")
        if not isinstance(expansion, dict):
            continue
        status = expansion.get("status")
        if not isinstance(status, str) or status not in {"selected", "no_selection", "scout_failed", "fetch_failed"}:
            continue
        generation = bounded_integer(expansion.get("scout_generation"), 0, 1_000_000)
        events = safe_child_events(
            expansion.get("scout_events"),
            generation,
            "external_fragment_scout",
            "docpin_submit_external_fragment_selection",
        )
        selected_count = bounded_integer(expansion.get("selected_count"), 0, 6)
        if not events or generation is None or selected_count is None:
            continue
        session: dict[str, object] = {
            "role": "external_fragment_scout",
            "generation": generation,
            "events": events,
            "usage": safe_scout_usage(expansion.get("scout_usage")),
            "selected_count": selected_count,
        }
        if status in {"scout_failed", "fetch_failed"}:
            session["status"] = status
        duration_ms = bounded_integer(expansion.get("scout_duration_ms"), 0, 3_600_000)
        if duration_ms is not None:
            session["duration_ms"] = duration_ms
        return session
    return None


def external_fragment_scout_observations(payloads: list[dict[str, object]]) -> list[dict[str, object]]:
    sessions: list[dict[str, object]] = []
    initial = external_fragment_scout_observation(payloads)
    if initial is not None:
        sessions.append(initial)
    refinements = [
        {"fragment_expansion": expansion["refinement"]}
        for payload in payloads
        if isinstance(expansion := payload.get("fragment_expansion"), dict)
        and isinstance(expansion.get("refinement"), dict)
    ]
    refined = external_fragment_scout_observation(refinements)
    if refined is not None:
        sessions.append(refined)
    return sessions


def safe_scout_events(value: object, generation: int | None) -> list[dict[str, object]]:
    return safe_child_events(value, generation, "search_scout", "docpin_submit_search_plan")


def document_scout_observation(
    payloads: list[dict[str, object]],
    tool_name: str,
) -> dict[str, object] | None:
    contracts = {
        "docpin_structure_scout": ("structure_scout", "docpin_submit_structure_scout", "scout"),
        "docpin_execute_program_resolver": ("evidence_resolver", "docpin_submit_evidence_resolution", "scout"),
        "docpin_visual_scout": ("visual_scout", "docpin_submit_visual_scout", "scout"),
        "docpin_visual_evidence": ("visual_scout", "docpin_submit_visual_scout", "scout"),
        "docpin_execute_program_visual": ("visual_scout", "docpin_submit_visual_scout", "visual_scout"),
    }
    contract = contracts.get(tool_name)
    if contract is None:
        return None
    role, submit_tool, scout_key = contract
    for payload in payloads:
        scout = payload.get(scout_key)
        if not isinstance(scout, dict) or scout.get("role") != role:
            continue
        generation = bounded_integer(scout.get("generation"), 0, 1_000_000)
        events = safe_child_events(scout.get("events"), generation, role, submit_tool)
        if generation is None or not events:
            return None
        observation: dict[str, object] = {
            "role": role,
            "generation": generation,
            "events": events,
            "usage": safe_scout_usage(scout.get("usage")),
        }
        duration_ms = bounded_integer(scout.get("duration_ms"), 0, 3_600_000)
        if duration_ms is not None:
            observation["duration_ms"] = duration_ms
        if role == "evidence_resolver":
            selection_runs = bounded_integer(scout.get("selection_runs"), 1, 2)
            selection_duration_ms = bounded_integer(scout.get("selection_duration_ms"), 0, 7_200_000)
            if selection_runs is not None and selection_duration_ms is not None:
                observation["selection_runs"] = selection_runs
                observation["selection_duration_ms"] = selection_duration_ms
        return observation
    return None


def visual_certificate_observations(
    payloads: list[dict[str, object]],
    key: str = "certificates",
) -> list[dict[str, object]]:
    observations: list[dict[str, object]] = []
    for payload in payloads:
        certificates = payload.get(key)
        if not isinstance(certificates, list):
            continue
        for item in certificates[:MAX_VISUAL_ANCHORS]:
            if not isinstance(item, dict):
                continue
            evidence_id = string_value(item.get("evidence_id"))
            status = string_value(item.get("status"))
            supported_ids = obligation_id_list(item.get("supported_obligation_ids"))[:8]
            unresolved_ids = obligation_id_list(item.get("unresolved_obligation_ids"))[:8]
            if (
                STRUCTURE_ID_RE.fullmatch(evidence_id) is None
                or status not in VISUAL_CERTIFICATE_STATUSES
                or set(supported_ids).intersection(unresolved_ids)
            ):
                continue
            observations.append({
                "evidence_id": evidence_id,
                "status": status,
                "supported_obligation_ids": supported_ids,
                "unresolved_obligation_ids": unresolved_ids,
            })
            if len(observations) >= MAX_VISUAL_ANCHORS:
                return observations
    return observations


def closure_attempt_observation(payloads: list[dict[str, object]]) -> dict[str, object] | None:
    for payload in payloads:
        review = payload.get("closure_review")
        if not isinstance(review, dict) or not isinstance(review.get("accepted"), bool):
            continue
        review_units = review.get("units")
        if not isinstance(review_units, list) or not 0 < len(review_units) <= MAX_CLOSURE_TRACE_UNITS:
            continue
        closure = payload.get("closure")
        closure_units = closure.get("units") if isinstance(closure, dict) else None
        states = payload.get("states")
        state_units = closure_units if isinstance(closure_units, list) else states if isinstance(states, list) else []
        units: list[dict[str, object]] = []
        for index, review_unit in enumerate(review_units):
            if not isinstance(review_unit, dict):
                break
            request_unit = bounded_integer(review_unit.get("request_unit"), 0, MAX_CLOSURE_TRACE_UNITS - 1)
            state = string_value(review_unit.get("declared_state"))
            unresolved_ids: list[str] = []
            matching_state = next((
                item for item in state_units
                if isinstance(item, dict) and item.get("request_unit") == request_unit
            ), state_units[index] if index < len(state_units) and isinstance(state_units[index], dict) else None)
            if isinstance(matching_state, dict):
                state = string_value(matching_state.get("state")) or state
                unresolved_ids = obligation_id_list(matching_state.get("unresolved_obligation_ids"))[:8]
            issue = string_value(review_unit.get("issue"))
            recovery_action = string_value(review_unit.get("recovery_action"))
            if (
                request_unit is None
                or state not in CLOSURE_STATES
                or issue not in CLOSURE_ISSUES
                or recovery_action not in CLOSURE_RECOVERY_ACTIONS
            ):
                break
            units.append({
                "request_unit": request_unit,
                "state": state,
                "unresolved_obligation_ids": unresolved_ids,
                "issue": issue,
                "recovery_action": recovery_action,
            })
        if len(units) == len(review_units):
            return {"accepted": review.get("accepted") is True, "units": units}
    return None


def safe_child_events(
    value: object,
    generation: int | None,
    role: str,
    tool_name: str,
) -> list[dict[str, object]]:
    if not isinstance(value, list) or generation is None:
        return []
    events: list[dict[str, object]] = []
    last_sequence = 0
    for item in value[:12]:
        if not isinstance(item, dict):
            return []
        sequence = bounded_integer(item.get("sequence"), 1, 32)
        event = string_value(item.get("event"))
        tool = string_value(item.get("tool"))
        if (
            item.get("role") != role
            or item.get("generation") != generation
            or sequence is None
            or sequence <= last_sequence
            or event not in {"tool_execution_start", "tool_execution_end"}
            or tool != tool_name
        ):
            return []
        safe_event: dict[str, object] = {
            "role": role,
            "generation": generation,
            "sequence": sequence,
            "event": event,
            "tool": tool,
        }
        status = string_value(item.get("status"))
        if event == "tool_execution_end" and status in {"complete", "error"}:
            safe_event["status"] = status
        events.append(safe_event)
        last_sequence = sequence
    return events


def reviewer_session_completed(value: object) -> bool:
    if not isinstance(value, dict) or value.get("role") != "semantic_reviewer":
        return False
    events = value.get("events")
    if not isinstance(events, list):
        return False
    start_seen = False
    for event in events:
        if not isinstance(event, dict) or event.get("tool") != "docpin_submit_review":
            continue
        if event.get("event") == "tool_execution_start":
            start_seen = True
        elif event.get("event") == "tool_execution_end" and event.get("status") == "complete":
            return start_seen
    return False


def safe_scout_usage(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        return {}
    source_model_usage = value.get("model_usage")
    model_usage: dict[str, int] = {}
    if isinstance(source_model_usage, dict):
        for source_key, public_key in (("input", "input"), ("output", "output"), ("cache_read", "cache_read")):
            number = bounded_integer(source_model_usage.get(source_key), 0, 100_000_000)
            if number is not None:
                model_usage[public_key] = number
    usage: dict[str, object] = {}
    if model_usage:
        usage["model_usage"] = model_usage
    context_usage = bounded_integer(value.get("context_usage"), 0, 100_000_000)
    if context_usage is not None:
        usage["context_usage"] = context_usage
    source_review_input = value.get("review_input")
    if isinstance(source_review_input, dict):
        review_input: dict[str, int] = {}
        for key in (
            "request_chars",
            "draft_chars",
            "ledger_chars",
            "ledger_items",
            "visual_items",
            "claim_items",
            "citation_bindings",
            "scope_unit_count",
            "scope_mapping_count",
        ):
            number = bounded_integer(source_review_input.get(key), 0, 10_000_000)
            if number is not None:
                review_input[key] = number
        if review_input:
            usage["review_input"] = review_input
    return usage


def external_outcome(
    search_performed: bool,
    attempts: list[dict[str, object]],
    fetch_count: int,
    errors: list[str],
    citation_ids: list[str],
) -> str:
    if citation_ids and fetch_count > 0:
        return "citation_succeeded"
    if fetch_count > 0:
        return "fetched_not_cited"
    if any(error.startswith(("docpin_web_fetch:", f"{EXTERNAL_RESEARCH_TOOL}:")) for error in errors):
        return "fetch_failed"
    if attempts:
        status = string_value(attempts[-1].get("status"))
        if status == "no_candidates":
            return "no_candidates"
        if status == "no_citable_candidate":
            return "no_citable_candidate"
        if status == "candidates":
            return "candidates_unfetched"
        if status in {"failed", "scout_failed", "anchor_missing", "authority_scout_failed", "blocked"}:
            return "search_failed"
    return "search_incomplete" if search_performed else "not_searched"


def bounded_integer(value: object, lower: int, upper: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < lower or value > upper:
        return None
    return value


def clean_external_title(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()[:180]


def safe_external_url(value: str) -> str:
    try:
        parsed = urlparse(value)
        valid = (
            parsed.scheme in {"http", "https"}
            and not re.search(r"[\x00-\x20\x7f\\]", value)
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and not parsed.query
            and not parsed.fragment
        )
    except ValueError:
        valid = False
    if not valid:
        return ""
    return value[:2048]


def ordered_structure_ids(text: str) -> list[str]:
    values: list[str] = []
    for match in CITATION_RE.finditer(visible_answer_text(text)):
        append_unique(values, match.group(1))
    return values


def visible_answer_text(text: str) -> str:
    visible: list[str] = []
    index = 0
    hidden_closer = ""
    while index < len(text):
        if hidden_closer:
            if text.startswith(hidden_closer, index):
                index += len(hidden_closer)
                hidden_closer = ""
            else:
                if text[index] == "\n":
                    visible.append("\n")
                index += 1
            continue
        if text.startswith("```", index):
            hidden_closer = "```"
            index += 3
            continue
        if text.startswith("$$", index):
            hidden_closer = "$$"
            index += 2
            continue
        if text.startswith("\\[", index):
            hidden_closer = "\\]"
            index += 2
            continue
        if text.startswith("\\(", index):
            hidden_closer = "\\)"
            index += 2
            continue
        if text[index] == "`":
            hidden_closer = "`"
            index += 1
            continue
        visible.append(text[index])
        index += 1
    return "".join(visible)


def ordered_external_ids(text: str) -> list[str]:
    values: list[str] = []
    for match in EXTERNAL_CITATION_RE.finditer(visible_answer_text(text)):
        append_unique(values, match.group(1))
    return values


def string_value(value: object) -> str:
    return value if isinstance(value, str) else ""


def string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and STRUCTURE_ID_RE.fullmatch(item)]


def obligation_id_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and OBLIGATION_ID_RE.fullmatch(item)]


def append_unique(values: list[str], value: str) -> None:
    if value and value not in values:
        values.append(value)
