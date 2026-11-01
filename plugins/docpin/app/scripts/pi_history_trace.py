from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from paper_agent.history_answer import validate_history_answer_trace
from paper_agent.history_retention import validate_history_retention

from credential_boundary import redact_auth_credentials
from pi_errors import PiExecutionError
from live_research_progress import research_progress_text
from pi_event_trace import (
    MAX_PI_EVENT_STREAM_BYTES,
    ProgressCallback,
    STRUCTURE_ID_RE,
    emit_progress,
    json_object,
    string_value,
    tool_error,
    tool_text_payloads,
)

FINAL_TOOL = "docpin_submit_history_answer"
RELATION_REVIEW_TOOL = "docpin_request_history_relation_review"
MAX_ANSWER_BYTES = 64 * 1024
MAX_SOURCES = 8
RUNTIME_DURATION_STAGES = {
    "research", "inventory", "evidence", "visual", "search", "fetch",
    "draft", "review", "revision", "final_review",
}
NODE_ID_RE = re.compile(r"(?:kg|src)-[0-9a-f]{16}")
PRIVATE_TEXT_RE = re.compile(
    r"data:image|\b(?:app|openai)_token\b|/(?:Users|private|tmp|var|home)/",
    re.IGNORECASE,
)
SAFE_ERROR_CODE_RE = re.compile(r"[a-z][a-z0-9_]{0,79}")
PROGRESS_KINDS = {
    "docpin_history_graph": "inventory_inspected",
    "docpin_history_find": "evidence_expanded",
    "docpin_history_community": "evidence_expanded",
    "docpin_history_associate": "evidence_expanded",
    "docpin_history_memory": "evidence_expanded",
    "docpin_history_neighbors": "evidence_expanded",
    "docpin_history_spines": "evidence_expanded",
    "docpin_history_inventory": "evidence_expanded",
    "docpin_history_evidence": "evidence_selected",
    FINAL_TOOL: "sufficiency_checked",
    RELATION_REVIEW_TOOL: "sufficiency_checked",
}


def _validated_runtime_metrics(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    try:
        encoded = json.dumps(value, ensure_ascii=False).encode("utf-8")
    except (TypeError, ValueError):
        return False
    if len(encoded) > 128 * 1024:
        return False
    if set(value) != {
        "clock", "duration_semantics", "durations_ms", "pi_usage", "tool_calls",
        "phase_outcomes", "external_candidate_events", "closure_controller_turns",
        "program_transactions",
    }:
        return False
    durations = value.get("durations_ms")
    return bool(
        value.get("clock") == "monotonic"
        and value.get("duration_semantics") == "nested_non_additive"
        and isinstance(durations, dict)
        and set(durations) == RUNTIME_DURATION_STAGES
        and all(
            isinstance(duration, int) and not isinstance(duration, bool) and 0 <= duration <= 24 * 60 * 60 * 1000
            for duration in durations.values()
        )
        and isinstance(value.get("pi_usage"), dict)
        and isinstance(value.get("tool_calls"), dict)
        and isinstance(value.get("phase_outcomes"), dict)
        and all(
            isinstance(value.get(key), list)
            for key in ("external_candidate_events", "closure_controller_turns", "program_transactions")
        )
    )


def _validated_trace(value: object, answer: str | None = None) -> dict[str, object] | None:
    relation = _validated_relation_trace(value)
    if relation is not None:
        return relation
    if isinstance(value, dict) and 'retention' in value:
        try:
            normalized = validate_history_retention(value, answer)
        except (ValueError, TypeError):
            return None
        if 'runtime_metrics' in normalized and not _validated_runtime_metrics(normalized['runtime_metrics']):
            return None
        return normalized
    if isinstance(value, dict) and {"answer_record", "delivery_status"}.intersection(value):
        try:
            normalized = validate_history_answer_trace(value, answer)
        except ValueError:
            return None
        if "runtime_metrics" in normalized and not _validated_runtime_metrics(normalized["runtime_metrics"]):
            return None
        return normalized
    required = {
        "mode",
        "graph_revision",
        "node_ids",
        "source_ids",
        "citation_map",
        "citation_ids",
        "sufficiency",
        "semantic_review",
    }
    keys = set(value) if isinstance(value, dict) else set()
    if (
        not isinstance(value, dict)
        or keys not in (required, required | {"runtime_metrics"})
        or value.get("mode") != "history"
        or ("runtime_metrics" in value and not _validated_runtime_metrics(value.get("runtime_metrics")))
    ):
        return None
    revision = value.get("graph_revision")
    node_ids = value.get("node_ids")
    source_ids = value.get("source_ids")
    citation_map = value.get("citation_map")
    citation_ids = value.get("citation_ids")
    semantic_review = value.get("semantic_review")
    if (
        isinstance(revision, bool)
        or not isinstance(revision, int)
        or revision < 0
        or not isinstance(node_ids, list)
        or not 1 <= len(node_ids) <= 32
        or len(node_ids) != len(set(node_ids))
        or any(not isinstance(node_id, str) or NODE_ID_RE.fullmatch(node_id) is None for node_id in node_ids)
        or not isinstance(source_ids, list)
        or not 1 <= len(source_ids) <= MAX_SOURCES
        or len(source_ids) != len(set(source_ids))
        or any(not isinstance(source_id, str) or not source_id for source_id in source_ids)
        or not isinstance(citation_map, list)
        or len(citation_map) != len(source_ids)
        or value.get("sufficiency") not in {"sufficient", "insufficient"}
        or not isinstance(semantic_review, dict)
        or set(semantic_review) != {
            "performed",
            "accepted",
            "request_fulfilled",
            "requested_evidence_available",
            "evidence_supported",
            "scope_proportionate",
            "explanation_complete",
            "reviewer_generation",
            "duration_ms",
        }
        or semantic_review.get("performed") is not True
        or semantic_review.get("accepted") is not True
        or any(
            not isinstance(semantic_review.get(key), bool)
            for key in (
                "request_fulfilled",
                "requested_evidence_available",
                "evidence_supported",
                "scope_proportionate",
                "explanation_complete",
            )
        )
        or not all(
            semantic_review.get(key) is True
            for key in ("request_fulfilled", "evidence_supported", "scope_proportionate", "explanation_complete")
        )
        or isinstance(semantic_review.get("reviewer_generation"), bool)
        or not isinstance(semantic_review.get("reviewer_generation"), int)
        or semantic_review["reviewer_generation"] < 0
        or isinstance(semantic_review.get("duration_ms"), bool)
        or not isinstance(semantic_review.get("duration_ms"), int)
        or semantic_review["duration_ms"] < 0
    ):
        return None
    flattened: list[str] = []
    mapped_sources: list[str] = []
    for item in citation_map:
        if not isinstance(item, dict) or set(item) != {"source_id", "evidence_ids"}:
            return None
        source_id = item.get("source_id")
        evidence_ids = item.get("evidence_ids")
        if (
            not isinstance(source_id, str)
            or source_id not in source_ids
            or source_id in mapped_sources
            or not isinstance(evidence_ids, list)
            or not 1 <= len(evidence_ids) <= 16
            or len(evidence_ids) != len(set(evidence_ids))
            or any(not isinstance(evidence_id, str) or STRUCTURE_ID_RE.fullmatch(evidence_id) is None for evidence_id in evidence_ids)
        ):
            return None
        mapped_sources.append(source_id)
        for evidence_id in evidence_ids:
            if evidence_id not in flattened:
                flattened.append(evidence_id)
    if set(mapped_sources) != set(source_ids) or citation_ids != flattened:
        return None
    return dict(value)


def _validated_relation_trace(value: object) -> dict[str, object] | None:
    required = {"mode", "proposal_id", "status", "graph_revision", "node_ids"}
    keys = set(value) if isinstance(value, dict) else set()
    if (
        not isinstance(value, dict)
        or keys not in (required, required | {"runtime_metrics"})
        or ("runtime_metrics" in value and not _validated_runtime_metrics(value.get("runtime_metrics")))
    ):
        return None
    revision = value.get("graph_revision")
    node_ids = value.get("node_ids")
    if (
        value.get("mode") != "history_relation_review"
        or re.fullmatch(r"hr-[0-9a-f]{24}", str(value.get("proposal_id") or "")) is None
        or value.get("status") != "queued"
        or isinstance(revision, bool)
        or not isinstance(revision, int)
        or revision < 0
        or not isinstance(node_ids, list)
        or not 2 <= len(node_ids) <= 8
        or len(node_ids) != len(set(node_ids))
        or any(not isinstance(node_id, str) or NODE_ID_RE.fullmatch(node_id) is None for node_id in node_ids)
    ):
        return None
    return dict(value)


class HistoryEventTracker:
    def __init__(self, on_progress: ProgressCallback | None) -> None:
        self.on_progress = on_progress
        self.calls: dict[str, tuple[str, dict[str, object]]] = {}
        self.final: dict[str, object] | None = None
        self.error_codes: list[str] = []
        self.total_bytes = 0
        self.live_owner = ""
        self.live_text = ""
        self.call_steps: dict[str, str] = {}
        self.submissions = 0
        self.stop_parent = False
        self.provider_failure = False

    def _live(self, step: str, phase: str, label: str, detail: str, state: str = "reading") -> None:
        text = research_progress_text({"phase": phase, "step": step, "summary": "",
            "targets": [{"label": label, "detail": detail, "state": state}]}, bound=True)
        if text and text != self.live_text:
            self.live_text = text
            emit_progress(self.on_progress, "research_live", "active", text)

    def _clear_live(self) -> None:
        if self.live_text:
            emit_progress(self.on_progress, "research_live", "complete")
        self.live_text = ""

    def observe_line(self, line: str) -> None:
        self.total_bytes += len(line.encode("utf-8"))
        if self.total_bytes > MAX_PI_EVENT_STREAM_BYTES:
            raise PiExecutionError("Pi History event stream exceeded its bounded limit")
        event = json_object(line)
        if event is None:
            return
        event_type = event.get("type")
        if event_type == 'message_end' and isinstance(event.get('message'), dict):
            message = event['message']
            if message.get('role') == 'assistant' and message.get('stopReason') == 'error':
                self.provider_failure = True
        call_id = string_value(event.get("toolCallId"))
        if event_type == "tool_execution_update":
            if call_id != self.live_owner or call_id not in self.calls:
                return
            partial = event.get("partialResult")
            details = partial.get("details") if isinstance(partial, dict) else None
            text = research_progress_text(details.get("research_live")) if isinstance(details, dict) else None
            if text is not None:
                progress = json.loads(text)
                # One managed submission owns its correction and second review.
                if self.calls[call_id][0] == FINAL_TOOL:
                    step = self.call_steps[call_id]
                    if step == "semantic_reviewed" and progress["phase"] == "drafting":
                        emit_progress(self.on_progress, step, "warning", "revision_needed")
                        self.call_steps[call_id] = "answer_revised"
                        emit_progress(self.on_progress, "answer_revised", "active")
                    elif step == "answer_revised" and progress["phase"] == "reviewing":
                        emit_progress(self.on_progress, "answer_revised", "complete")
                        self.call_steps[call_id] = "revision_reviewed"
                        emit_progress(self.on_progress, "revision_reviewed", "active")
                text = research_progress_text({**progress, "step": self.call_steps[call_id], "summary": ""}, bound=True)
                if text and progress["targets"] and text != self.live_text:
                    self.live_text = text
                    emit_progress(self.on_progress, "research_live", "active", text)
            return
        if event_type == "tool_execution_start":
            name = string_value(event.get("toolName"))
            args = event.get("args") if isinstance(event.get("args"), dict) else {}
            if call_id and name in PROGRESS_KINDS:
                if call_id in self.calls:
                    return
                self._clear_live()
                self.live_owner = call_id
                self.calls[call_id] = (name, args)
                step = PROGRESS_KINDS[name]
                if name == FINAL_TOOL:
                    self.submissions += 1
                    if (isinstance(args.get("answer"), str) and args["answer"].strip()) or args.get('blocks') or args.get('edits'):
                        emit_progress(self.on_progress, "answer_drafted" if self.submissions == 1 else "answer_revised", "complete")
                    step = "semantic_reviewed" if self.submissions == 1 else "revision_reviewed"
                self.call_steps[call_id] = step
                emit_progress(self.on_progress, step, "active")
                labels = {
                    "docpin_history_graph": ("structure", "Knowledge graph", "Reading verified nodes and relationships"),
                    "docpin_history_find": ("selecting", "Graph node search", "Finding matching knowledge nodes"),
                    "docpin_history_community": ("structure", "Knowledge community", "Reading community topology"),
                    "docpin_history_associate": ("selecting", "Associated knowledge", "Following observed graph seeds"),
                    "docpin_history_memory": ("structure", "Research route memory", "Reading navigation hints, not source evidence"),
                    "docpin_history_neighbors": ("structure", "Connected knowledge", "Reading neighboring nodes and typed relations"),
                    "docpin_history_spines": ("structure", "Source document guides", "Opening graph-reached source structure"),
                    "docpin_history_inventory": ("structure", "Source inventory", "Reading exact source evidence candidates"),
                    "docpin_history_evidence": ("reading", "Selected source evidence", "Reading exact generation-bound source passages"),
                    FINAL_TOOL: ("verifying", "Submitted History answer", "Checking source bindings and independent review"),
                    RELATION_REVIEW_TOOL: ("verifying", "Requested relationship review", "Preparing an evidence-backed review proposal"),
                }
                phase, label, detail = labels[name]
                for key, bound, noun in (("evidence_ids", 16, "source items"), ("node_ids", 32, "graph seeds"), ("source_ids", 8, "source guides")):
                    values = args.get(key)
                    if isinstance(values, list) and 0 < len(values) <= bound:
                        detail = f"Reading {len(values)} requested {noun}"
                        break
                self._live(step, phase, label, detail, "checking" if name in {FINAL_TOOL, RELATION_REVIEW_TOOL} else "reading")
            return
        if event_type != "tool_execution_end" or call_id not in self.calls:
            return
        name, args = self.calls.pop(call_id)
        step = self.call_steps.pop(call_id)
        if call_id == self.live_owner:
            self._clear_live()
            self.live_owner = ""
        payloads = tool_text_payloads(event.get("result"))
        error = tool_error(name, event.get("isError") is True, payloads)
        if error:
            if name == FINAL_TOOL and self.submissions >= 2:
                self.stop_parent = True
            cause = next(
                (
                    payload.get("cause") for payload in payloads
                    if isinstance(payload.get("cause"), str)
                    and SAFE_ERROR_CODE_RE.fullmatch(payload["cause"])
                ),
                "",
            )
            code = cause or error.rpartition(": ")[2]
            if code == "tool_execution_failed":
                code = f"{name}_tool_execution_failed"
            if SAFE_ERROR_CODE_RE.fullmatch(code) and code not in self.error_codes:
                self.error_codes.append(code)
            status = "complete" if error == f"{name}: history_navigation_complete" else "warning"
            emit_progress(self.on_progress, step, status, "revision_needed" if name == FINAL_TOOL and code == "history_semantic_review_rejected" else "" if status == "complete" else error)
            return
        if name == FINAL_TOOL and self.submissions == 1 and any(
            payload.get('ok') is True and payload.get('correction_required') is True
            and isinstance(payload.get('research_targets'), list)
            and not payload.get('answer') for payload in payloads
        ):
            # Source suggestions are optional; the reserved correction is still nonterminal.
            emit_progress(self.on_progress, 'answer_revised', 'active',
                          'Correcting the explanation and checking any needed original passages.')
            return
        if name == "docpin_history_evidence":
            raw_ids = args.get("evidence_ids")
            partial = next((payload for payload in payloads
                            if payload.get("ok") is True and payload.get("partial") is True), None)
            if partial is not None:
                details = partial.get("selected_details", partial.get("evidence", []))
                raw_ids = [row.get("id") for row in details if isinstance(row, dict)] if isinstance(details, list) else []
            ids = [
                item for item in raw_ids
                if isinstance(item, str) and STRUCTURE_ID_RE.fullmatch(item)
            ] if isinstance(raw_ids, list) else []
            emit_progress(self.on_progress, "evidence_selected", "complete", ", ".join(ids[:4]))
        else:
            valid_submission = name != FINAL_TOOL or any(payload.get("ok") is True
                and isinstance(payload.get("answer"), str)
                and _validated_trace(payload.get("history_trace"), payload["answer"]) is not None for payload in payloads)
            # A retained earlier candidate does not mean the attempted revision finished.
            completed_step = valid_submission and not (name == FINAL_TOOL and step == "answer_revised")
            emit_progress(self.on_progress, step, "complete" if completed_step else "warning")
            if name == FINAL_TOOL and not valid_submission and "history_submission_invalid" not in self.error_codes:
                self.error_codes.append("history_submission_invalid")
            if name == FINAL_TOOL and not valid_submission and self.submissions >= 2:
                self.stop_parent = True
        if name in {FINAL_TOOL, RELATION_REVIEW_TOOL}:
            self.final = next(
                (
                    payload for payload in payloads
                    if payload.get("ok") is True
                    and isinstance(payload.get("answer"), str)
                    and isinstance(payload.get("history_trace"), dict)
                    and _validated_trace(payload['history_trace'], payload['answer']) is not None
                ),
                None,
            )
            if self.final is not None:
                self.stop_parent = True
            if name == FINAL_TOOL and self.final is not None:
                trace = _validated_trace(self.final.get("history_trace"), self.final["answer"])
                if trace is not None:
                    sufficiency = trace.get("sufficiency")
                    emit_progress(self.on_progress, "sufficiency_checked", "complete" if sufficiency == "sufficient" else "warning", str(sufficiency))

    def envelope(self) -> str:
        final = self.final
        if final is None:
            raise PiExecutionError(
                "Pi History run did not complete its validated submission",
                code=self.error_codes[-1] if self.error_codes else "history_submission_missing",
            )
        trace = _validated_trace(final["history_trace"], final["answer"])
        v2 = trace is not None and ("answer_record" in trace or 'retention' in trace)
        answer = final["answer"] if v2 else redact_auth_credentials(final["answer"], "[redacted secret]")
        if (
            trace is None
            or not isinstance(answer, str)
            or not answer.strip()
            or len(answer.encode("utf-8")) > MAX_ANSWER_BYTES
            or (not v2 and PRIVATE_TEXT_RE.search(answer))
        ):
            raise PiExecutionError("Pi History submission was invalid", code="history_submission_invalid")
        return json.dumps({"answer": answer, "evidence_trace": trace}, ensure_ascii=False, separators=(",", ":"))


def history_envelope_from_lines(
    lines: Iterable[str],
    on_progress: ProgressCallback | None,
) -> str:
    tracker = HistoryEventTracker(on_progress)
    for line in lines:
        tracker.observe_line(line)
    return tracker.envelope()


def history_result_from_raw_answer(raw_answer: str) -> tuple[str, str, dict[str, object]]:
    try:
        envelope = json.loads(raw_answer)
    except json.JSONDecodeError as error:
        raise PiExecutionError("Pi History envelope was not valid JSON") from error
    if (
        not isinstance(envelope, dict)
        or set(envelope) != {"answer", "evidence_trace"}
        or not isinstance(envelope.get("answer"), str)
    ):
        raise PiExecutionError("Pi History envelope shape was invalid")
    trace = _validated_trace(envelope.get("evidence_trace"), envelope["answer"])
    if trace is None:
        raise PiExecutionError("Pi History envelope shape was invalid")
    return "processed", envelope["answer"], trace
