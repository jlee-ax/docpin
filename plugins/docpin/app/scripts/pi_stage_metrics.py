from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field


DURATION_STAGES = (
    "research",
    "inventory",
    "evidence",
    "visual",
    "search",
    "fetch",
    "draft",
    "review",
    "revision",
    "final_review",
)

TOOL_STAGE = {
    "docpin_connect": "inventory",
    "docpin_state": "inventory",
    "docpin_status": "inventory",
    "docpin_prepare": "inventory",
    "docpin_experience": "inventory",
    "docpin_begin_evidence": "research",
    "docpin_execute_program": "inventory",
    "docpin_inventory": "inventory",
    "docpin_spine": "inventory",
    "docpin_neighbors": "inventory",
    "docpin_evidence_candidates": "inventory",
    "docpin_retrieval": "inventory",
    "docpin_structure_scout": "inventory",
    "docpin_evidence": "evidence",
    "docpin_visual_evidence": "visual",
    "docpin_visual_scout": "visual",
    "docpin_close_evidence": "evidence",
    "docpin_composition_packet": "draft",
    "docpin_web_search": "search",
    "docpin_web_select_candidates": "search",
    "docpin_web_fetch": "fetch",
    "docpin_external_research": "search",
    "docpin_history_graph": "inventory",
    "docpin_history_find": "inventory",
    "docpin_history_community": "inventory",
    "docpin_history_associate": "inventory",
    "docpin_history_memory": "inventory",
    "docpin_history_neighbors": "inventory",
    "docpin_history_spines": "inventory",
    "docpin_history_inventory": "inventory",
    "docpin_history_evidence": "evidence",
    "docpin_submit_history_answer": "review",
    "docpin_request_history_relation_review": "review",
}
DRAFT_TOOL = "docpin_submit_draft"
REVIEW_TOOL = "docpin_review_draft"
FINALIZE_TOOL = "docpin_submit_answer"
HISTORY_SUBMISSION_TOOLS = frozenset({
    "docpin_submit_history_answer",
    "docpin_request_history_relation_review",
})
PHASE_STAGES = ("research", "final_review")
SAFE_TOOL_NAMES = frozenset((*TOOL_STAGE, DRAFT_TOOL, REVIEW_TOOL, FINALIZE_TOOL))
STOP_REASONS = frozenset({"stop", "length", "toolUse", "error", "aborted"})
SAFE_REVIEW_ISSUES = frozenset({
    "semantic_review_invalid",
    "request_fulfillment_invalid",
    "request_item_invalid",
    "request_answer_span_missing",
    "request_id_list_invalid",
    "request_citation_mismatch",
    "request_id_audit_invalid",
    "request_block_mapping_invalid",
    "request_block_coverage_mismatch",
    "current_request_unmapped",
    "claim_evidence_invalid",
    "claim_item_invalid",
    "claim_answer_span_missing",
    "claim_id_list_invalid",
    "claim_citation_mismatch",
    "claim_id_audit_invalid",
    "claim_block_unsupported",
    "claim_block_coverage_mismatch",
    "claim_span_unsupported",
    "claim_span_coverage_mismatch",
    "evidence_closure_audit_invalid",
    "evidence_closure_semantically_invalid",
    "scope_audit_invalid",
    "scope_item_invalid",
    "scope_request_span_invalid",
    "scope_id_list_invalid",
    "scope_citation_mismatch",
    "scope_id_audit_invalid",
    "scope_block_coverage_mismatch",
    "scope_claim_coverage_mismatch",
    "scope_plan_coverage_mismatch",
    "scope_plan_invalid",
    "scope_plan_semantically_invalid",
    "request_claim_mapping_invalid",
    "request_claim_coverage_mismatch",
    "claim_coverage_mismatch",
    "scope_coverage_mismatch",
    "evidence_unsupported",
    "scope_disproportionate",
    "scope_optional_claim",
    "explanation_incomplete",
    "citation_not_in_request_ledger",
    "external_support_audit_invalid",
    "external_support_audit_inconsistent",
    "external_support_recovery_required",
    "external_source_audit_invalid",
    "external_source_authority_insufficient",
    "external_source_id_audit_invalid",
    "request_fulfillment_failure_invalid",
    "revision_targets_invalid",
    "revision_targets_required",
    "revision_targets_unexpected",
    "semantic_revision_required",
    "visual_certificate_audit_invalid",
    "visual_certificate_semantically_invalid",
    "review_request_context_missing",
    "review_draft_invalid",
    "review_evidence_ledger_invalid",
    "review_evidence_ledger_missing",
    "review_evidence_ledger_too_large",
    "review_evidence_ledger_private_marker",
    "pi_child_concurrency_limit",
    "pi_child_context_unavailable",
    "pi_child_capability_violation",
    "pi_child_provider_unavailable",
    "pi_child_access_denied",
    "pi_child_quota_exhausted",
    "pi_child_context_limit",
    "pi_child_request_rejected",
    "pi_child_rate_limited",
    "pi_child_provider_error",
    "pi_child_aborted",
    "pi_child_submission_missing",
    "semantic_reviewer_failed",
})
SAFE_CLOSURE_ISSUES = frozenset({
    "none",
    "closed_support_incomplete",
    "open_gap_unjustified",
    "contested_gap_unjustified",
    "state_inconsistent",
    "paper_evidence_missing",
    "external_prerequisite_missing",
    "visual_support_missing",
})
SAFE_CLOSURE_RECOVERY_ACTIONS = frozenset({"none", "revise_closure", "continue_document", "search_external"})

TOKEN_FIELDS = {
    "input": "input",
    "output": "output",
    "cacheRead": "cache_read",
    "cacheWrite": "cache_write",
    "total": "total",
}
SAFE_TOOL_ERROR_CODE_RE = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
SAFE_CANDIDATE_ID_RE = re.compile(r"candidate-[0-9a-f]{12}\Z", flags=re.IGNORECASE)
MAX_EXTERNAL_CANDIDATE_EVENTS = 12
MAX_CLOSURE_CONTROLLER_TURNS = 12
MAX_SAFE_USAGE_VALUE = 100_000_000
MAX_HISTORY_REVIEW_RECEIPTS = 2
MAX_HISTORY_REVIEW_DURATION_MS = 24 * 60 * 60 * 1000
PROGRAM_TRANSACTION_FIELDS = ("certification", "structure", "evidence_fetch", "external", "visual", "closure", "total")
SAFE_EXTERNAL_AUTHORITIES = frozenset({"primary", "official", "secondary", "unclear"})
SAFE_EXTERNAL_CLAIM_RELATIONS = frozenset({"direct", "official", "downstream", "unclear"})


def monotonic_now() -> float:
    return time.monotonic()


def nonnegative_int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return max(0, int(value))


def bounded_nonnegative_int(value: object, maximum: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = int(value)
    if number != value or not 0 <= number <= maximum:
        return None
    return number


def tool_event_payloads(event: dict[str, object]) -> list[dict[str, object]]:
    result = event.get("result")
    if not isinstance(result, dict):
        return []
    payloads: list[dict[str, object]] = []
    details = result.get("details")
    if isinstance(details, dict):
        payloads.append(details)
    content = result.get("content")
    if isinstance(content, list):
        for item in content:
            if not isinstance(item, dict) or item.get("type") != "text" or not isinstance(item.get("text"), str):
                continue
            try:
                payload = json.loads(item["text"])
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                payloads.append(payload)
    return payloads


def tool_event_error_code(event: dict[str, object]) -> str:
    for payload in tool_event_payloads(event):
        error = payload.get("error")
        if payload.get("ok") is not False and not isinstance(error, str):
            continue
        if isinstance(error, str) and SAFE_TOOL_ERROR_CODE_RE.fullmatch(error):
            return error
        return "tool_error"
    if event.get("isError") is True:
        return "tool_execution_failed"
    return ""


def tool_event_failure_stage(event: dict[str, object]) -> str:
    for payload in tool_event_payloads(event):
        stage = payload.get("failure_stage")
        if isinstance(stage, str) and SAFE_TOOL_ERROR_CODE_RE.fullmatch(stage):
            return stage
    return ""


def tool_event_failed(event: dict[str, object]) -> bool:
    return bool(tool_event_error_code(event))


def normalized_history_review_receipts(raw: object) -> list[dict[str, object]] | None:
    if not isinstance(raw, list) or len(raw) > MAX_HISTORY_REVIEW_RECEIPTS:
        return None
    receipts: dict[int, dict[str, object]] = {}
    for row in raw:
        if (
            not isinstance(row, dict) or set(row) != {"generation", "duration_ms", "accepted"}
            or type(row["generation"]) is not int or not 0 <= row["generation"] <= 2**53 - 1
            or type(row["duration_ms"]) is not int
            or not 0 <= row["duration_ms"] <= MAX_HISTORY_REVIEW_DURATION_MS
            or type(row["accepted"]) is not bool
        ):
            return None
        generation = row["generation"]
        if generation in receipts and receipts[generation] != row:
            return None
        receipts[generation] = dict(row)
    return list(receipts.values())


def history_review_telemetry(event: dict[str, object]) -> list[dict[str, object]] | None:
    for payload in tool_event_payloads(event):
        if "history_review_receipts" in payload:
            return normalized_history_review_receipts(payload["history_review_receipts"])
    return None


def program_transaction_telemetry(event: dict[str, object]) -> dict[str, int] | None:
    for payload in tool_event_payloads(event):
        raw = payload.get("transaction_timings_ms")
        if not isinstance(raw, dict):
            continue
        transaction: dict[str, int] = {}
        for field_name in PROGRAM_TRANSACTION_FIELDS:
            value = bounded_nonnegative_int(raw.get(field_name), 24 * 60 * 60 * 1000)
            if value is None:
                transaction = {}
                break
            transaction[field_name] = value
        if len(transaction) != len(PROGRAM_TRANSACTION_FIELDS):
            continue
        total = transaction["total"]
        if any(transaction[field_name] > total for field_name in PROGRAM_TRANSACTION_FIELDS[:-1]):
            continue
        diagnostics = payload.get("transaction_diagnostics")
        if isinstance(diagnostics, dict):
            resolver_runs = bounded_nonnegative_int(diagnostics.get("resolver_selection_runs"), 2)
            resolver_duration = bounded_nonnegative_int(
                diagnostics.get("resolver_selection_duration_ms"),
                7_200_000,
            )
            if (
                resolver_runs is not None
                and resolver_runs >= 1
                and resolver_duration is not None
                and resolver_duration <= transaction["structure"]
            ):
                transaction["resolver_selection_runs"] = resolver_runs
                transaction["resolver_selection_duration_ms"] = resolver_duration
        return transaction
    return None


def closure_review_telemetry(event: dict[str, object]) -> tuple[bool | None, list[str], list[str]]:
    for payload in tool_event_payloads(event):
        review = payload.get("closure_review")
        if not isinstance(review, dict) or not isinstance(review.get("accepted"), bool):
            continue
        issues: list[str] = []
        actions: list[str] = []
        units = review.get("units")
        if isinstance(units, list):
            for unit in units[:12]:
                if not isinstance(unit, dict):
                    continue
                issue = unit.get("issue")
                if isinstance(issue, str) and issue in SAFE_CLOSURE_ISSUES and issue != "none" and issue not in issues:
                    issues.append(issue)
                action = unit.get("recovery_action")
                if isinstance(action, str) and action in SAFE_CLOSURE_RECOVERY_ACTIONS and action != "none" and action not in actions:
                    actions.append(action)
        return review["accepted"], issues[:8], actions[:8]
    return None, [], []


def closure_controller_telemetry(event: dict[str, object]) -> dict[str, object] | None:
    for payload in tool_event_payloads(event):
        reviewer = payload.get("reviewer")
        if not isinstance(reviewer, dict) or reviewer.get("role") != "closure_certifier":
            continue
        usage = reviewer.get("usage")
        if not isinstance(usage, dict):
            continue
        controller = usage.get("controller")
        model_usage = usage.get("model_usage")
        if not isinstance(controller, dict) or not isinstance(model_usage, dict):
            continue
        turn = bounded_nonnegative_int(controller.get("turn"), MAX_CLOSURE_CONTROLLER_TURNS)
        reused = controller.get("reused")
        if turn is None or turn < 1 or not isinstance(reused, bool) or reused is not (turn > 1):
            continue
        safe_model_usage: dict[str, int] = {}
        for key in ("input", "output", "cache_read"):
            value = bounded_nonnegative_int(model_usage.get(key), MAX_SAFE_USAGE_VALUE)
            if value is None:
                break
            safe_model_usage[key] = value
        if len(safe_model_usage) != 3:
            continue
        context_usage = bounded_nonnegative_int(usage.get("context_usage"), MAX_SAFE_USAGE_VALUE)
        if context_usage is None:
            continue
        return {
            "turn": turn,
            "reused": reused,
            "model_usage": safe_model_usage,
            "context_usage": context_usage,
        }
    return None


def external_authority_telemetry(payload: dict[str, object]) -> dict[str, object]:
    review = payload.get("authority_review")
    if not isinstance(review, dict):
        return {
            "authority_reviewed": False,
            "authority": "",
            "claim_relation": "",
            "acceptable": False,
            "support_span_count": 0,
            "recovery_candidate_count": 0,
        }
    authority = review.get("authority")
    claim_relation = review.get("claim_relation")
    acceptable = review.get("acceptable")
    support_spans = review.get("support_spans")
    recovery = review.get("recovery_candidate_ids")
    if (
        authority not in SAFE_EXTERNAL_AUTHORITIES
        or claim_relation not in SAFE_EXTERNAL_CLAIM_RELATIONS
        or not isinstance(acceptable, bool)
        or not isinstance(support_spans, list)
        or not isinstance(recovery, list)
    ):
        return {
            "authority_reviewed": False,
            "authority": "",
            "claim_relation": "",
            "acceptable": False,
            "support_span_count": 0,
            "recovery_candidate_count": 0,
        }
    return {
        "authority_reviewed": True,
        "authority": authority,
        "claim_relation": claim_relation,
        "acceptable": acceptable,
        "support_span_count": min(len(support_spans), 12),
        "recovery_candidate_count": min(len(recovery), 2),
    }


@dataclass(slots=True)
class PiStageMetrics:
    durations: dict[str, float] = field(default_factory=lambda: {key: 0.0 for key in DURATION_STAGES})
    usage: dict[str, dict[str, int]] = field(default_factory=dict)
    _stage_started: dict[str, float] = field(default_factory=dict)
    _tool_started: dict[tuple[str, str], tuple[str, float, str, float]] = field(default_factory=dict)
    _tool_metrics: dict[str, dict[str, dict[str, float | int]]] = field(
        default_factory=lambda: {phase: {} for phase in PHASE_STAGES}
    )
    _current_stage: str = ""
    _last_research_tool_end: float | None = None
    _last_review_end: float | None = None
    _draft_count: int = 0
    _review_count: int = 0
    _history_reviews_seen: set[tuple[str, int]] = field(default_factory=set)
    _history_checkpoint_scope: tuple[str, str] | None = None
    _history_checkpoint_receipts: tuple[tuple[int, int, bool], ...] | None = None
    _external_fetch_candidates: dict[str, str] = field(default_factory=dict)
    _external_candidate_events: list[dict[str, object]] = field(default_factory=list)
    _closure_controller_turns: list[dict[str, object]] = field(default_factory=list)
    _program_transactions: list[dict[str, int]] = field(default_factory=list)
    _previous_tokens: dict[str, int] = field(default_factory=lambda: {key: 0 for key in TOKEN_FIELDS})
    _phase_outcomes: dict[str, dict[str, object]] = field(
        default_factory=lambda: {
            phase: {
                "assistant_stop_reason": "",
                "tool_starts": 0,
                "tool_completions": 0,
                "tool_errors": 0,
                "tool_error_codes": [],
                "tool_failure_stages": [],
                "draft_submitted": False,
                "review_completed": False,
                "review_attempts": 0,
                "review_acceptances": 0,
                "review_rejections": 0,
                "review_issue_codes": [],
                "closure_attempts": 0,
                "closure_acceptances": 0,
                "closure_rejections": 0,
                "closure_issue_codes": [],
                "closure_recovery_actions": [],
                "finalization_completed": False,
                "agent_settled": False,
            }
            for phase in PHASE_STAGES
        }
    )

    @property
    def current_stage(self) -> str:
        return self._current_stage

    def _record_history_reviews(self, receipts: list[dict[str, object]], identity: str, phase: str, now: float) -> None:
        outcome = self._phase_outcomes[phase]
        for receipt in receipts:
            review_key = (identity, receipt["generation"])
            if review_key in self._history_reviews_seen:
                continue
            self._history_reviews_seen.add(review_key)
            self._review_count += 1
            outcome["review_completed"] = True
            outcome["review_attempts"] = int(outcome["review_attempts"]) + 1
            counter = "review_acceptances" if receipt["accepted"] else "review_rejections"
            outcome[counter] = int(outcome[counter]) + 1
            self.durations["review"] += receipt["duration_ms"] / 1000.0
        if receipts:
            self._last_review_end = now

    def record_history_checkpoint_reviews(self, request_id: str, claim_id: str, receipts: object) -> bool:
        """Account only receipts read by the host from its private prepared checkpoint."""
        if any(not isinstance(value, str) or re.fullmatch(r"[A-Za-z0-9._:-]{1,160}", value) is None
               for value in (request_id, claim_id)):
            return False
        normalized = normalized_history_review_receipts(receipts)
        scope = (request_id, claim_id)
        if (normalized is None or normalized != receipts
                or (self._history_checkpoint_scope is not None and self._history_checkpoint_scope != scope)):
            return False
        sealed = tuple((row["generation"], row["duration_ms"], row["accepted"]) for row in normalized)
        if self._history_checkpoint_receipts is not None and self._history_checkpoint_receipts != sealed:
            return False
        self._history_checkpoint_scope = scope
        self._history_checkpoint_receipts = sealed
        # A native final result may have been lost after its review receipts arrived.
        observed_generations = {generation for _, generation in self._history_reviews_seen}
        unseen = [row for row in normalized if row["generation"] not in observed_generations]
        self._record_history_reviews(unseen, "checkpoint", "research", monotonic_now())
        return True

    def start_stage(self, stage: str, at: float | None = None) -> None:
        if stage not in {"research", "review", "revision", "final_review"}:
            raise ValueError(f"unsupported Pi stage: {stage}")
        now = monotonic_now() if at is None else at
        self._current_stage = stage
        self._stage_started[stage] = now
        if stage == "research":
            self._last_research_tool_end = None

    def finish_stage(self, stage: str, at: float | None = None) -> None:
        now = monotonic_now() if at is None else at
        started = self._stage_started.pop(stage, None)
        if started is not None:
            self.durations[stage] += max(0.0, now - started)
            if stage == "research":
                draft_started = self._last_research_tool_end if self._last_research_tool_end is not None else started
                self.durations["draft"] += max(0.0, now - draft_started)
        if self._current_stage == stage:
            self._current_stage = ""

    def observe_line(self, line: str, at: float | None = None) -> None:
        now = monotonic_now() if at is None else at
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            return
        if not isinstance(event, dict):
            return
        event_type = event.get("type")
        tool_name = event.get("toolName")
        call_id = event.get("toolCallId")
        if (
            event_type == "tool_execution_start"
            and tool_name == REVIEW_TOOL
            and isinstance(call_id, str)
            and self._current_stage == "research"
        ):
            self.finish_stage("research", now)
            self.start_stage("final_review", now)
        phase_outcome = self._phase_outcomes.get(self._current_stage)
        if event_type == "message_end" and phase_outcome is not None:
            message = event.get("message")
            stop_reason = message.get("stopReason") if isinstance(message, dict) and message.get("role") == "assistant" else None
            if stop_reason in STOP_REASONS:
                phase_outcome["assistant_stop_reason"] = stop_reason
            return
        if event_type == "agent_settled" and phase_outcome is not None:
            phase_outcome["agent_settled"] = True
            return
        if not isinstance(tool_name, str) or not isinstance(call_id, str):
            return
        error_code = tool_event_error_code(event) if event_type == "tool_execution_end" else ""
        failure_stage = tool_event_failure_stage(event) if error_code else ""
        failed = bool(error_code)
        if phase_outcome is not None:
            if event_type == "tool_execution_start":
                phase_outcome["tool_starts"] = int(phase_outcome["tool_starts"]) + 1
            elif event_type == "tool_execution_end":
                if tool_name == "docpin_close_evidence":
                    controller_turn = closure_controller_telemetry(event)
                    if controller_turn is not None:
                        prior_turn = self._closure_controller_turns[-1]["turn"] if self._closure_controller_turns else 0
                        if controller_turn["turn"] > prior_turn:
                            self._closure_controller_turns.append(controller_turn)
                    accepted, issues, actions = closure_review_telemetry(event)
                    if accepted is not None:
                        phase_outcome["closure_attempts"] = int(phase_outcome["closure_attempts"]) + 1
                        counter = "closure_acceptances" if accepted else "closure_rejections"
                        phase_outcome[counter] = int(phase_outcome[counter]) + 1
                        observed_issues = phase_outcome["closure_issue_codes"]
                        observed_actions = phase_outcome["closure_recovery_actions"]
                        if isinstance(observed_issues, list):
                            for issue in issues:
                                if issue not in observed_issues and len(observed_issues) < 8:
                                    observed_issues.append(issue)
                        if isinstance(observed_actions, list):
                            for action in actions:
                                if action not in observed_actions and len(observed_actions) < 8:
                                    observed_actions.append(action)
                if failed:
                    phase_outcome["tool_errors"] = int(phase_outcome["tool_errors"]) + 1
                    observed_errors = phase_outcome["tool_error_codes"]
                    if (
                        isinstance(observed_errors, list)
                        and error_code not in observed_errors
                        and len(observed_errors) < 8
                    ):
                        observed_errors.append(error_code)
                    observed_stages = phase_outcome["tool_failure_stages"]
                    if (
                        failure_stage
                        and isinstance(observed_stages, list)
                        and failure_stage not in observed_stages
                        and len(observed_stages) < 8
                    ):
                        observed_stages.append(failure_stage)
                else:
                    phase_outcome["tool_completions"] = int(phase_outcome["tool_completions"]) + 1
                    if tool_name == DRAFT_TOOL:
                        phase_outcome["draft_submitted"] = True
                    elif tool_name == REVIEW_TOOL:
                        phase_outcome["review_completed"] = True
                        phase_outcome["review_attempts"] = int(phase_outcome["review_attempts"]) + 1
                        result = event.get("result")
                        details = result.get("details") if isinstance(result, dict) else None
                        if isinstance(details, dict) and details.get("accepted") is True:
                            phase_outcome["review_acceptances"] = int(phase_outcome["review_acceptances"]) + 1
                        elif isinstance(details, dict) and details.get("accepted") is False:
                            phase_outcome["review_rejections"] = int(phase_outcome["review_rejections"]) + 1
                        issues = details.get("issues") if isinstance(details, dict) else None
                        if isinstance(issues, list):
                            observed = phase_outcome["review_issue_codes"]
                            if isinstance(observed, list):
                                for issue in issues:
                                    if issue in SAFE_REVIEW_ISSUES and issue not in observed and len(observed) < 8:
                                        observed.append(issue)
                        error_code = details.get("error") if isinstance(details, dict) else None
                        observed = phase_outcome["review_issue_codes"]
                        if (
                            isinstance(error_code, str)
                            and error_code in SAFE_REVIEW_ISSUES
                            and isinstance(observed, list)
                            and error_code not in observed
                            and len(observed) < 8
                        ):
                            observed.append(error_code)
                    elif tool_name == FINALIZE_TOOL or tool_name in HISTORY_SUBMISSION_TOOLS:
                        phase_outcome["finalization_completed"] = True
        stage = TOOL_STAGE.get(tool_name)
        if tool_name == DRAFT_TOOL:
            stage = "draft" if self._draft_count == 0 else "revision"
        elif tool_name == REVIEW_TOOL:
            stage = "review"
        if stage is None and tool_name not in SAFE_TOOL_NAMES:
            return
        key = (call_id, tool_name)
        if event_type == "tool_execution_start":
            if tool_name == "docpin_web_fetch":
                args = event.get("args")
                candidate_id = args.get("candidate_id") if isinstance(args, dict) else None
                self._external_fetch_candidates[call_id] = (
                    candidate_id
                    if isinstance(candidate_id, str) and SAFE_CANDIDATE_ID_RE.fullmatch(candidate_id)
                    else ""
                )
            event_started_at = now
            started_at = now
            if tool_name == DRAFT_TOOL:
                if self._draft_count == 0 and self._last_research_tool_end is not None:
                    started_at = self._last_research_tool_end
                elif self._draft_count > 0 and self._last_review_end is not None:
                    started_at = self._last_review_end
                self._draft_count += 1
            elif tool_name in HISTORY_SUBMISSION_TOOLS:
                response_stage = "draft" if self._draft_count == 0 else "revision"
                response_started = self._last_research_tool_end
                if response_started is None:
                    response_started = self._stage_started.get("research", now)
                self.durations[response_stage] += max(0.0, now - response_started)
                self._draft_count += 1
            elif tool_name == REVIEW_TOOL:
                self._review_count += 1
            phase = "research" if self._current_stage == "research" else "final_review"
            if tool_name in SAFE_TOOL_NAMES:
                metric = self._tool_metrics[phase].setdefault(
                    tool_name,
                    {"calls": 0, "errors": 0, "duration": 0.0, "max": 0.0},
                )
                metric["calls"] = int(metric["calls"]) + 1
            self._tool_started[key] = (stage or "", started_at, phase, event_started_at)
            return
        if event_type != "tool_execution_end":
            return
        if tool_name == "docpin_execute_program" and not failed and len(self._program_transactions) < 2:
            transaction = program_transaction_telemetry(event)
            if transaction is not None:
                self._program_transactions.append(transaction)
        if tool_name == "docpin_web_fetch" and len(self._external_candidate_events) < MAX_EXTERNAL_CANDIDATE_EVENTS:
            attempted_id = self._external_fetch_candidates.pop(call_id, "")
            payload = next((item for item in tool_event_payloads(event) if isinstance(item, dict)), {})
            next_action = payload.get("next_action") if isinstance(payload, dict) else None
            next_id = next_action.get("candidate_id") if isinstance(next_action, dict) else None
            authority_review = payload.get("authority_review") if isinstance(payload, dict) else None
            recovery_ids = authority_review.get("recovery_candidate_ids") if isinstance(authority_review, dict) else None
            linked_candidates = payload.get("linked_candidates") if isinstance(payload, dict) else None
            self._external_candidate_events.append({
                "sequence": len(self._external_candidate_events) + 1,
                "candidate_id": attempted_id,
                "outcome": error_code or "complete",
                "next_candidate_id": next_id
                if isinstance(next_id, str) and SAFE_CANDIDATE_ID_RE.fullmatch(next_id)
                else "",
                "linked_candidate_count": min(len(linked_candidates), 32) if isinstance(linked_candidates, list) else 0,
                "semantic_route": (
                    isinstance(recovery_ids, list)
                    and next_id in recovery_ids
                ),
                **external_authority_telemetry(payload),
            })
        started = self._tool_started.pop(key, None)
        if started is None:
            return
        observed_stage, started_at, phase, event_started_at = started
        elapsed = max(0.0, now - started_at)
        if tool_name == "docpin_submit_history_answer" and call_id:
            receipts = history_review_telemetry(event)
            if receipts is not None:
                # Review receipts exclude host correction time; tool metrics retain the full native interval.
                observed_stage = ""
                self._record_history_reviews(receipts, "native:" + call_id, phase, now)
        if tool_name in {"docpin_external_research", "docpin_execute_program"}:
            payload = next((item for item in tool_event_payloads(event) if isinstance(item, dict)), {})
            external_research = payload.get("external_research") if isinstance(payload, dict) else None
            if isinstance(external_research, dict):
                search_ms = min(nonnegative_int(external_research.get("search_duration_ms")), 30 * 60 * 1000)
                fetch_ms = min(nonnegative_int(external_research.get("fetch_duration_ms")), 30 * 60 * 1000)
                if search_ms or fetch_ms:
                    self.durations["search"] += search_ms / 1000.0
                    self.durations["fetch"] += fetch_ms / 1000.0
                    if tool_name == "docpin_external_research":
                        observed_stage = ""
        if observed_stage in self.durations:
            self.durations[observed_stage] += elapsed
        metric = self._tool_metrics[phase].get(tool_name)
        if metric is not None:
            tool_elapsed = max(0.0, now - event_started_at)
            metric["duration"] = float(metric["duration"]) + tool_elapsed
            metric["max"] = max(float(metric["max"]), tool_elapsed)
            if failed:
                metric["errors"] = int(metric["errors"]) + 1
        if tool_name == REVIEW_TOOL:
            self._last_review_end = now
        if self._current_stage == "research":
            self._last_research_tool_end = now

    def record_stats(self, stage: str, data: object) -> None:
        if not isinstance(data, dict):
            return
        raw_tokens = data.get("tokens")
        tokens = raw_tokens if isinstance(raw_tokens, dict) else {}
        stage_usage: dict[str, int] = {}
        for source_key, public_key in TOKEN_FIELDS.items():
            cumulative = nonnegative_int(tokens.get(source_key))
            previous = self._previous_tokens[source_key]
            stage_usage[public_key] = max(0, cumulative - previous)
            self._previous_tokens[source_key] = max(previous, cumulative)
        context = data.get("contextUsage")
        if isinstance(context, dict):
            stage_usage["context_usage"] = nonnegative_int(context.get("tokens"))
            stage_usage["context_window"] = nonnegative_int(context.get("contextWindow"))
            stage_usage["context_percent"] = min(100, nonnegative_int(context.get("percent")))
        else:
            stage_usage.update({"context_usage": 0, "context_window": 0, "context_percent": 0})
        self.usage[stage] = stage_usage

    def reset_stats_baseline(self) -> None:
        self._previous_tokens = {key: 0 for key in TOKEN_FIELDS}

    def finish_failure(self, at: float | None = None) -> None:
        now = monotonic_now() if at is None else at
        active_research_tool = False
        for (_call_id, tool_name), (stage, stage_started, phase, event_started) in list(self._tool_started.items()):
            elapsed = max(0.0, now - stage_started)
            if stage in self.durations:
                self.durations[stage] += elapsed
            metric = self._tool_metrics[phase].get(tool_name)
            if metric is not None:
                tool_elapsed = max(0.0, now - event_started)
                metric["duration"] = float(metric["duration"]) + tool_elapsed
                metric["max"] = max(float(metric["max"]), tool_elapsed)
                metric["errors"] = int(metric["errors"]) + 1
            outcome = self._phase_outcomes.get(phase)
            if outcome is not None:
                outcome["tool_errors"] = int(outcome["tool_errors"]) + 1
                codes = outcome["tool_error_codes"]
                if isinstance(codes, list) and "pi_answer_timeout" not in codes and len(codes) < 8:
                    codes.append("pi_answer_timeout")
            if phase == "research":
                active_research_tool = True
        self._tool_started.clear()
        self._external_fetch_candidates.clear()
        if active_research_tool:
            self._last_research_tool_end = now
        if self._current_stage in {"research", "final_review"}:
            self.finish_stage(self._current_stage, now)

    def public_value(self) -> dict[str, object]:
        def milliseconds(seconds: float) -> int:
            if seconds <= 0:
                return 0
            return max(1, int(round(seconds * 1000)))

        return {
            "clock": "monotonic",
            "duration_semantics": "nested_non_additive",
            "durations_ms": {
                key: milliseconds(self.durations[key])
                for key in DURATION_STAGES
            },
            "pi_usage": {key: dict(value) for key, value in self.usage.items()},
            "tool_calls": {
                phase: {
                    tool_name: {
                        "calls": int(metric["calls"]),
                        "errors": int(metric["errors"]),
                        "duration_ms": milliseconds(float(metric["duration"])),
                        "max_ms": milliseconds(float(metric["max"])),
                    }
                    for tool_name, metric in sorted(self._tool_metrics[phase].items())
                }
                for phase in PHASE_STAGES
            },
            "phase_outcomes": {
                phase: dict(self._phase_outcomes[phase])
                for phase in PHASE_STAGES
            },
            "external_candidate_events": [dict(item) for item in self._external_candidate_events],
            "closure_controller_turns": [
                {
                    **item,
                    "model_usage": dict(item["model_usage"]),
                }
                for item in self._closure_controller_turns
            ],
            "program_transactions": [dict(item) for item in self._program_transactions],
        }


def attach_runtime_metrics(envelope: str, metrics: PiStageMetrics) -> str:
    value = json.loads(envelope)
    if not isinstance(value, dict) or not isinstance(value.get("evidence_trace"), dict):
        raise ValueError("Evidence envelope has no trace")
    value["evidence_trace"]["runtime_metrics"] = metrics.public_value()
    return json.dumps(value, ensure_ascii=False)
