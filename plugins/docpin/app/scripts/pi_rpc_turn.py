from __future__ import annotations

import base64
import hashlib
import hmac
import json
import queue
import re
import secrets
import subprocess
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from pi_docpin_harness import (
    MAX_PI_STDERR_CHARS,
    bounded_event_lines,
    pi_environment,
    pi_rpc_command,
    release_tracked_pi_process,
    start_tracked_pi_process,
    stop_pi_process,
)
from pi_errors import PiAnswerTimeoutError, PiExecutionError
from pi_event_trace import (
    EvidenceProgress,
    LiveEvidenceProgressTracker,
    ProgressCallback,
    accepted_final_submission_observed,
    evidence_envelope_from_lines,
    evidence_lifecycle_continuation,
)
from pi_stage_metrics import PiStageMetrics, attach_runtime_metrics, monotonic_now

FINAL_RESULT_PROGRESS_KINDS = frozenset({"sufficiency_checked", "citations", "external_citations"})
POST_FINALIZATION_TELEMETRY_GRACE_SECONDS = 0.25
MAX_CONTEXT_ITEMS = 25
MAX_CONTEXT_ITEM_CHARS = 8_000
MAX_PUBLIC_METADATA_ITEM_CHARS = 240
PUBLIC_METADATA_KEYS = ("origin_host", "source_name", "title")
# Eight lifecycle handoffs plus one per independently authorized recovery class.
MAX_LIFECYCLE_CONTINUATIONS = 12


def composition_dispatch_thinking(thinking: str, environment: Mapping[str, str]) -> str:
    # Only the delegated lifecycle dispatcher changes; Composer and reviewers keep their own effort.
    if environment.get("PI_DOCPIN_EVIDENCE_DAG_V2") == "1":
        return "off" if thinking == "off" else "minimal"
    return "medium" if thinking == "high" else thinking


COMPOSITION_PROMPT = (
    "Begin the fresh Parent composition phase for the already accepted immutable Evidence Closure. "
    "Only docpin_public_progress is exposed initially. It is the phase-unlock tool: call it first with "
    "next_tool=docpin_composition_packet and a brief English result-level focus. After it succeeds, "
    "the composition tools become available on your next model turn. Their initial absence is expected, not a failure. "
    "Call docpin_composition_packet exactly once, then call docpin_submit_draft exactly once with compose=true. "
    "Do not inspect inventory, fetch document or web evidence, search, use Quick, or rely on the prior research conversation. "
    "Do not author or repeat answer blocks in this lifecycle session. The tool invokes one fresh minimal Pi Composer that sees only the closed packet and can submit only a bounded structured draft. "
    "Never expose private reasoning or source content. "
    "Keep the answer user-facing: control-plane state is not answer content. Translate any supported evidence boundary into substantive epistemic language, and never expose request-unit numbers, obligation ids, closure, ledger, certificate, parser, tool, or review mechanics unless the current user asks about the system. "
    "Stop immediately after the complete draft is stored. Do not review, revise, finalize, or print an answer in this turn."
)
LIFECYCLE_CONTINUATION_PROMPTS = {
    "research_needs_evidence": (
        "The host observed navigation results but no successful exact document evidence fetch. "
        "Continue this same session: select relevant observed Spine cards or inventory ids, then call "
        "docpin_evidence for those exact ids. If the navigation output has no selectable ids, inspect its "
        "bounded card or inventory scope first. Do not call closure before fetching evidence, repeat "
        "preparation, restart research or answer from previews. Preserve the immutable plan and then "
        "complete the existing closure and independently authorized recovery."
    ),
    "closure_needs_recovery": (
        "The independent closure certificate authorized bounded recovery that has not reached accepted closure. "
        "Continue this same research session with its immutable plan and already fetched evidence. "
        "Perform only the recovery_action authorized by the latest docpin_close_evidence result, then call closure again. "
        "For continue_document, inspect another source-bound inventory range or fetch exact observed ids; "
        "docpin_retrieval is context-only and cannot advance document recovery. "
        "Do not restart research, repeat completed fetches, substitute Quick, or change recovery budgets. "
        "Honor unavailable recovery and terminal errors. Stop when closure is accepted for separate composition and review."
    ),
    "composition_needs_draft": (
        "Continue the current composition session; its immutable closure has already been accepted. "
        "If only the progress unlock finished, call the declared docpin_composition_packet now. "
        "If the packet was already read, reuse it without fetching it again. "
        "Call docpin_submit_draft exactly once with compose=true and stop when the draft is stored. "
        "Do not start a new session, repeat research, fetch sources, review, finalize, or print an answer."
    ),
    "research_needs_closure": (
        "The research session stopped after document inspection without the required accepted closure. "
        "Continue this same research session from its observed tool results and immutable plan. "
        "Candidate previews are not fetched evidence: fetch the exact observed supporting ids if still needed, "
        "then call docpin_close_evidence and perform only its authorized bounded recovery. "
        "Do not restart the request, repeat completed fetches, invent citations, switch to Quick, or print an answer. "
        "Stop only when closure is accepted for the separate composition and independent review phases."
    ),
    "research_needs_inventory": (
        "The Evidence research session stopped after source preparation, before inspecting document evidence. "
        "Continue this same session and immutable plan. Inspect the source-bound inventory, fetch exact relevant ids, "
        "and complete the normal closure and authorized recovery. Do not restart preparation, use Quick, "
        "invent citations, or print an answer. Stop only after accepted closure."
    ),
    "public_progress_needs_research": (
        "The progress note was queued but the declared work has not started. "
        "Continue this same research session with the already declared next tool, which is now available. "
        "Do not repeat the progress note, restart research, or print an answer. "
        "Preserve the current request and fetched ledger; finish the existing authorized research and closure."
    ),
    "draft_needs_review": (
        "Continue only the stored Evidence lifecycle in this same conversation. "
        "Do not research, fetch, draft, revise, use Quick, or print an answer. "
        "Call docpin_review_draft exactly once for the latest stored unreviewed draft. "
        "Stop immediately after the review is stored, whether it is accepted or rejected. "
        "Do not finalize an accepted review or begin a rejected review's revision in this turn."
    ),
    "accepted_review_needs_finalization": (
        "Continue only the stored Evidence lifecycle in this same conversation. "
        "Do not research, fetch, draft, revise, review again, use Quick, or print an answer. "
        "Call docpin_submit_answer exactly once for the latest draft and review authorized by the host for acceptance or reviewed_limited delivery. "
        "Preserve the review's negative verdicts and quality notes; delivery does not mean full verification."
    ),
    "rejected_review_needs_revision": (
        "Continue only the stored Evidence lifecycle in this same conversation. "
        "Do not research, fetch, review, finalize, use Quick, or print an answer. "
        "Call docpin_submit_draft exactly once with compose=true. The extension supplies the latest bounded revision contract and prior complete draft to a fresh minimal Pi Composer. "
        "Do not submit answer blocks, actions, a revision id, or a partial patch from this lifecycle session. "
        "Stop after the complete replacement draft is stored."
    ),
}


def signed_context_message(
    context_key: str,
    values: tuple[str, ...],
    public_source_metadata: tuple[tuple[str, str], ...] = (),
    handoff_nonce: str = "",
    request_id: str = "",
    claim_id: str = "",
    document_contexts: tuple[str, ...] = (),
    reference_explanations: tuple[dict[str, str], ...] = (),
    expected_source_id: str = "",
) -> str:
    texts = [value.strip() for value in values[-MAX_CONTEXT_ITEMS:] if isinstance(value, str) and value.strip()]
    if not context_key or not texts or any(len(value) > MAX_CONTEXT_ITEM_CHARS for value in texts):
        raise PiExecutionError("Pi trusted request context is invalid")
    documents = list(document_contexts[-MAX_CONTEXT_ITEMS:])
    if document_contexts and (
        len(document_contexts) != len(values) or len(documents) != len(texts)
        or any(not isinstance(value, str) or re.fullmatch(r"current|unknown|other-[1-9][0-9]{0,3}", value) is None for value in documents)
        or documents[-1] not in {"current", "unknown"}
    ):
        raise PiExecutionError("Pi request document context is invalid")
    metadata: dict[str, str] = {}
    for key, raw_value in public_source_metadata:
        value = raw_value.strip() if isinstance(raw_value, str) else ""
        if key not in PUBLIC_METADATA_KEYS or not value or len(value) > MAX_PUBLIC_METADATA_ITEM_CHARS:
            raise PiExecutionError("Pi public source metadata is invalid")
        metadata[key] = value
    if handoff_nonce and (len(handoff_nonce) != 32 or any(character not in "0123456789abcdef" for character in handoff_nonce.lower())):
        raise PiExecutionError("Pi composition handoff nonce is invalid")
    if bool(request_id) != bool(claim_id) or any(
        not value or len(value) > 160 or any(character not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-" for character in value)
        for value in (request_id, claim_id)
        if request_id or claim_id
    ):
        raise PiExecutionError("Pi completion context is invalid")
    payload_value: dict[str, object] = {
        "version": 5 if documents else (4 if request_id else (3 if handoff_nonce else (2 if metadata else 1))),
        "texts": texts,
    }
    if reference_explanations:
        from additional_context import context_references
        references = context_references(list(reference_explanations))
        if references and documents:
            payload_value["version"] = 6
            payload_value["reference_explanations"] = references
    if documents:
        payload_value["document_contexts"] = documents
    if metadata:
        payload_value["public_source_metadata"] = {key: metadata[key] for key in PUBLIC_METADATA_KEYS if key in metadata}
    if handoff_nonce:
        payload_value["handoff_nonce"] = handoff_nonce.lower()
    if request_id:
        if not handoff_nonce:
            raise PiExecutionError("Pi completion context requires a composition handoff")
        payload_value["completion_context"] = {"request_id": request_id, "claim_id": claim_id}
        if expected_source_id:
            if re.fullmatch(r"[A-Za-z0-9._-]{1,160}", expected_source_id) is None:
                raise PiExecutionError("Pi request source is invalid")
            payload_value["completion_context"]["source_id"] = expected_source_id
    while True:
        payload = json.dumps(payload_value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        encoded = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
        if len(encoded) + 65 <= 48 * 1024 or "reference_explanations" not in payload_value:
            break
        # Optional recall must not crowd the original signed user context out of the envelope.
        payload_value["reference_explanations"].pop()
        if not payload_value["reference_explanations"]:
            del payload_value["reference_explanations"]
            payload_value["version"] = 5
    signature = hmac.new(context_key.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).hexdigest()
    return f"/docpin-context {encoded}.{signature}"


def signed_composition_message(context_key: str, handoff_nonce: str) -> str:
    if (
        not context_key
        or len(handoff_nonce) != 32
        or any(character not in "0123456789abcdef" for character in handoff_nonce.lower())
    ):
        raise PiExecutionError("Pi composition handoff claim is invalid")
    payload = json.dumps(
        {"version": 1, "purpose": "composition", "handoff_nonce": handoff_nonce.lower()},
        separators=(",", ":"),
    ).encode("utf-8")
    encoded = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    signature = hmac.new(context_key.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).hexdigest()
    return f"/docpin-composition {encoded}.{signature}"


@dataclass(frozen=True, slots=True)
class PiResearchTurn:
    pi_cmd: tuple[str, ...]
    initial_prompt: str
    model: str
    thinking: str
    timeout: int
    base_url: str
    token: str | None
    cwd: Path
    trusted_search_context: tuple[str, ...]
    trusted_request_context: tuple[str, ...] = ()
    trusted_request_documents: tuple[str, ...] = ()
    reference_explanations: tuple[dict[str, str], ...] = ()
    public_source_metadata: tuple[tuple[str, str], ...] = ()
    expected_source_id: str = ""
    user_request_texts: tuple[str, ...] = ()
    request_id: str = ""
    claim_id: str = ""
    cancel_event: threading.Event | None = None
    reasoning_policy: tuple[tuple[str, str], ...] = ()


def enforce_structured_finalization(envelope: str) -> str:
    """Require one observed final submission for the deployed RPC transport."""

    try:
        value = json.loads(envelope)
    except json.JSONDecodeError as error:
        raise PiExecutionError("Pi Evidence RPC final envelope was invalid") from error
    trace = value.get("evidence_trace") if isinstance(value, dict) else None
    if not isinstance(trace, dict):
        raise PiExecutionError("Pi Evidence RPC final trace was invalid")
    if trace.get("finalization_observed") is True:
        return envelope
    missing = trace.get("missing_evidence")
    bounded_missing = [item for item in missing if isinstance(item, str)] if isinstance(missing, list) else []
    if "finalization_submission_missing" not in bounded_missing:
        bounded_missing.insert(0, "finalization_submission_missing")
    trace["sufficiency"] = "insufficient"
    trace["missing_evidence"] = bounded_missing[:8]
    return json.dumps(value, ensure_ascii=False)


def run_pi_research_turn(
    config: PiResearchTurn,
    on_progress: ProgressCallback | None = None,
    on_finalized: Callable[[str], None] | None = None,
) -> str:
    """Run research and semantic review in one ephemeral Pi RPC conversation."""

    command = pi_rpc_command(list(config.pi_cmd), config.model, config.thinking)
    context_key = secrets.token_hex(32)
    handoff_nonce = secrets.token_hex(16)
    environment = pi_environment(config.base_url, config.token, reasoning_policy=config.reasoning_policy)
    environment["DOCPIN_CONTEXT_KEY"] = context_key
    try:
        process = start_tracked_pi_process(
            command,
            cwd=str(config.cwd),
            env=environment,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
    except OSError as error:
        raise PiExecutionError("Pi Evidence RPC process could not start") from error
    if process.stdin is None or process.stdout is None or process.stderr is None:
        stop_pi_process(process)
        release_tracked_pi_process(process)
        raise PiExecutionError("Pi Evidence RPC pipes are unavailable")

    records: queue.Queue[tuple[str, object]] = queue.Queue()
    stderr_tail: list[str] = []
    all_lines: list[str] = []
    metrics = PiStageMetrics()
    live_progress = LiveEvidenceProgressTracker(on_progress, config.expected_source_id)
    research_stats_requested = False
    research_stats_received = False

    def collect_stdout() -> None:
        try:
            for line in bounded_event_lines(process.stdout.buffer, process):
                metrics.observe_line(line, monotonic_now())
                records.put(("line", line))
        except PiExecutionError as error:
            records.put(("error", error))
        finally:
            records.put(("eof", None))

    def collect_stderr() -> None:
        for chunk in iter(lambda: process.stderr.read(4096), ""):
            stderr_tail.append(chunk)
            joined = "".join(stderr_tail)
            if len(joined) > MAX_PI_STDERR_CHARS:
                stderr_tail[:] = [joined[-MAX_PI_STDERR_CHARS:]]

    stdout_thread = threading.Thread(target=collect_stdout, daemon=True)
    stderr_thread = threading.Thread(target=collect_stderr, daemon=True)
    stdout_thread.start()
    stderr_thread.start()
    def send_prompt(request_id: str, message: str) -> None:
        try:
            process.stdin.write(
                json.dumps(
                    {"id": request_id, "type": "prompt", "message": message},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                + "\n"
            )
            process.stdin.flush()
        except (BrokenPipeError, OSError) as error:
            raise PiExecutionError("Pi Evidence RPC prompt delivery failed") from error

    def send_stats_request(request_id: str) -> None:
        try:
            process.stdin.write(
                json.dumps(
                    {"id": request_id, "type": "get_session_stats"},
                    separators=(",", ":"),
                )
                + "\n"
            )
            process.stdin.flush()
        except (BrokenPipeError, OSError) as error:
            raise PiExecutionError("Pi Evidence RPC statistics request failed") from error

    def send_abort(request_id: str) -> None:
        try:
            process.stdin.write(json.dumps({"id": request_id, "type": "abort"}, separators=(",", ":")) + "\n")
            process.stdin.flush()
        except (BrokenPipeError, OSError) as error:
            raise PiExecutionError("Pi Evidence RPC closure handoff abort failed") from error

    def next_record(deadline: float, timeout_message: str) -> tuple[str, object]:
        while True:
            if config.cancel_event is not None and config.cancel_event.is_set():
                raise PiExecutionError("Pi request was cancelled", code="pi_request_cancelled")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise PiAnswerTimeoutError(timeout_message)
            try:
                return records.get(timeout=min(remaining, 0.25) if config.cancel_event is not None else remaining)
            except queue.Empty as error:
                if config.cancel_event is not None and remaining > 0.25:
                    continue
                raise PiAnswerTimeoutError(timeout_message) from error

    def start_composition_session() -> None:
        commands = [{"id": "composition-session", "type": "new_session"}]
        if environment.get("PI_DOCPIN_EVIDENCE_DAG_V2") == "1":
            commands.append({"id": "composition-thinking", "type": "set_thinking_level",
                             "level": composition_dispatch_thinking(config.thinking, environment)})
        for command in commands:
            try:
                process.stdin.write(json.dumps(command, separators=(",", ":")) + "\n")
                process.stdin.flush()
            except (BrokenPipeError, OSError) as error:
                raise PiExecutionError("Pi Evidence RPC composition setup failed") from error
            deadline = time.monotonic() + config.timeout
            while True:
                record_type, raw_value = next_record(deadline, "Pi Evidence RPC composition setup timed out")
                if record_type == "error":
                    raise raw_value if isinstance(raw_value, PiExecutionError) else PiExecutionError("Pi Evidence RPC stream failed")
                if record_type == "eof":
                    raise PiExecutionError("Pi Evidence RPC process ended before composition handoff")
                if not isinstance(raw_value, str):
                    continue
                try:
                    event = json.loads(raw_value)
                except json.JSONDecodeError:
                    continue
                if not isinstance(event, dict) or event.get("type") != "response" or event.get("id") != command["id"]:
                    continue
                data = event.get("data")
                if (event.get("success") is not True or event.get("command") != command["type"]
                    or (command["type"] == "new_session"
                        and (not isinstance(data, dict) or data.get("cancelled") is not False))):
                    raise PiExecutionError("Pi Evidence RPC composition setup was rejected")
                break
        claim_id = "composition-claim"
        send_prompt(claim_id, signed_composition_message(context_key, handoff_nonce))
        deadline = time.monotonic() + config.timeout
        while True:
            record_type, raw_value = next_record(deadline, "Pi Evidence RPC composition claim timed out")
            if record_type == "error":
                raise raw_value if isinstance(raw_value, PiExecutionError) else PiExecutionError("Pi Evidence RPC stream failed")
            if record_type == "eof":
                raise PiExecutionError("Pi Evidence RPC process ended before composition claim")
            if not isinstance(raw_value, str):
                continue
            try:
                event = json.loads(raw_value)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict) or event.get("type") != "response" or event.get("id") != claim_id:
                continue
            if event.get("success") is not True or event.get("command") != "prompt":
                raise PiExecutionError("Pi Evidence RPC composition claim was rejected")
            return

    def request_stage_stats(stage: str, timeout_seconds: float | None = None) -> None:
        request_id = f"stats-{stage}"
        deadline = time.monotonic() + (config.timeout if timeout_seconds is None else timeout_seconds)
        send_stats_request(request_id)
        while True:
            record_type, raw_value = next_record(deadline, "Pi Evidence RPC statistics timed out")
            if record_type == "error":
                raise raw_value if isinstance(raw_value, PiExecutionError) else PiExecutionError("Pi Evidence RPC stream failed")
            if record_type == "eof":
                raise PiExecutionError("Pi Evidence RPC process ended before statistics arrived")
            if not isinstance(raw_value, str):
                continue
            try:
                event = json.loads(raw_value)
            except json.JSONDecodeError:
                all_lines.append(raw_value)
                continue
            if not isinstance(event, dict) or event.get("type") != "response" or event.get("id") != request_id:
                all_lines.append(raw_value)
                continue
            if event.get("success") is not True or event.get("command") != "get_session_stats":
                raise PiExecutionError("Pi Evidence RPC statistics were rejected")
            metrics.record_stats(stage, event.get("data"))
            return

    def install_request_context() -> None:
        request_id = "context"
        send_prompt(
            request_id,
            signed_context_message(
                context_key,
                config.trusted_request_context,
                config.public_source_metadata,
                handoff_nonce,
                config.request_id,
                config.claim_id,
                config.trusted_request_documents,
                config.reference_explanations,
                config.expected_source_id,
            ),
        )
        deadline = time.monotonic() + config.timeout
        while True:
            record_type, raw_value = next_record(deadline, "Pi Evidence RPC context installation timed out")
            if record_type == "error":
                raise raw_value if isinstance(raw_value, PiExecutionError) else PiExecutionError("Pi Evidence RPC stream failed")
            if record_type == "eof":
                raise PiExecutionError("Pi Evidence RPC process ended before context installation")
            if not isinstance(raw_value, str):
                continue
            try:
                event = json.loads(raw_value)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict) or event.get("type") != "response" or event.get("id") != request_id:
                continue
            if event.get("success") is not True or event.get("command") != "prompt":
                raise PiExecutionError("Pi Evidence RPC trusted context was rejected")
            return

    def prompt_lines(request_id: str, *, stop_after_closed_evidence: bool = False):
        nonlocal research_stats_requested, research_stats_received
        deadline = research_deadline if stop_after_closed_evidence else time.monotonic() + config.timeout
        settled = False
        finalization_deadline: float | None = None
        final_stats_requested = False
        final_stats_received = False
        final_stats_stage = ""
        closure_abort_id = f"{request_id}-closure-abort"
        closure_abort_requested = False
        closure_abort_received = False
        while (
            not settled
            or (research_stats_requested and not research_stats_received)
            or (final_stats_requested and not final_stats_received)
            or (closure_abort_requested and not closure_abort_received)
        ):
            read_deadline = min(deadline, finalization_deadline) if finalization_deadline is not None else deadline
            try:
                record_type, value = next_record(read_deadline, "Pi Evidence RPC answer timed out")
            except PiAnswerTimeoutError:
                if finalization_deadline is not None:
                    return
                raise
            if record_type == "error":
                if finalization_deadline is not None:
                    return
                raise value if isinstance(value, PiExecutionError) else PiExecutionError("Pi Evidence RPC stream failed")
            if record_type == "eof":
                if finalization_deadline is not None:
                    return
                raise PiExecutionError("Pi Evidence RPC process ended before the turn settled")
            if not isinstance(value, str):
                continue
            live_progress.observe_line(value)
            try:
                event = json.loads(value)
            except json.JSONDecodeError:
                event = None
            if isinstance(event, dict):
                if (
                    event.get("type") == "response"
                    and event.get("id") == "stats-research"
                ):
                    if event.get("success") is not True or event.get("command") != "get_session_stats":
                        research_stats_received = True
                        continue
                    metrics.record_stats("research", event.get("data"))
                    research_stats_received = True
                    continue
                if event.get("type") == "response" and event.get("id") == "stats-final":
                    if event.get("success") is not True or event.get("command") != "get_session_stats":
                        final_stats_received = True
                        continue
                    metrics.record_stats(final_stats_stage, event.get("data"))
                    final_stats_received = True
                    continue
                if event.get("type") == "response" and event.get("id") == closure_abort_id:
                    if event.get("success") is not True or event.get("command") != "abort":
                        raise PiExecutionError("Pi Evidence RPC closure handoff abort was rejected")
                    closure_abort_received = True
                    continue
                if (
                    event.get("type") == "response"
                    and event.get("id") == request_id
                    and event.get("success") is False
                ):
                    raise PiExecutionError("Pi Evidence RPC prompt was rejected")
                if (
                    event.get("type") == "tool_execution_start"
                    and event.get("toolName") == "docpin_review_draft"
                    and not research_stats_requested
                ):
                    research_stats_requested = True
                    send_stats_request("stats-research")
                if event.get("type") == "agent_settled":
                    settled = True
            all_lines.append(value)
            yield value
            if (
                stop_after_closed_evidence
                and not closure_abort_requested
                and isinstance(event, dict)
                and event.get("type") == "tool_execution_end"
                and evidence_lifecycle_continuation(all_lines)[0] == "closed_evidence_needs_composition"
            ):
                closure_abort_requested = True
                send_abort(closure_abort_id)
            if (
                isinstance(event, dict)
                and event.get("type") == "tool_execution_end"
                and finalization_deadline is None
                and accepted_final_submission_observed(all_lines)
            ):
                finalization_deadline = time.monotonic() + POST_FINALIZATION_TELEMETRY_GRACE_SECONDS
                if metrics.current_stage == "final_review" or not research_stats_requested:
                    final_stats_requested = True
                    final_stats_stage = metrics.current_stage or "final_review"
                    send_stats_request("stats-final")

    def terminal_progress(event: EvidenceProgress) -> None:
        if on_progress is not None and event["kind"] in FINAL_RESULT_PROGRESS_KINDS:
            on_progress(event)

    finalization_observed = False
    try:
        install_request_context()
        metrics.start_stage("research")
        research_deadline = time.monotonic() + config.timeout
        send_prompt("research", config.initial_prompt)
        turn_lines = list(prompt_lines("research", stop_after_closed_evidence=True))
        observed_lifecycle_states: set[str] = set()
        for continuation_index in range(1, MAX_LIFECYCLE_CONTINUATIONS + 1):
            continuation_reason, continuation_state = evidence_lifecycle_continuation(
                all_lines, composition_started=metrics.current_stage == "final_review",
            )
            continuation_prompt = (
                COMPOSITION_PROMPT
                if continuation_reason == "closed_evidence_needs_composition"
                else LIFECYCLE_CONTINUATION_PROMPTS.get(continuation_reason)
            )
            if not continuation_prompt or not continuation_state or continuation_state in observed_lifecycle_states:
                break
            observed_lifecycle_states.add(continuation_state)
            if continuation_reason == "closed_evidence_needs_composition":
                metrics.finish_stage("research")
                request_stage_stats("research")
                metrics.reset_stats_baseline()
                research_stats_requested = True
                research_stats_received = True
                metrics.start_stage("final_review")
                start_composition_session()
                request_id = "composition"
            else:
                request_id = f"lifecycle-{continuation_index}"
            if metrics.current_stage == "research" and time.monotonic() >= research_deadline:
                raise PiAnswerTimeoutError("Pi Evidence RPC answer timed out")
            send_prompt(request_id, continuation_prompt)
            turn_lines.extend(prompt_lines(request_id, stop_after_closed_evidence=metrics.current_stage == "research"))
        finalization_observed = accepted_final_submission_observed(all_lines)
        if metrics.current_stage == "final_review":
            metrics.finish_stage("final_review")
            if not finalization_observed:
                request_stage_stats("final_review")
        else:
            metrics.finish_stage("research")
            if not finalization_observed:
                request_stage_stats("research")
        envelope = evidence_envelope_from_lines(
            all_lines,
            terminal_progress,
            config.expected_source_id,
            config.user_request_texts,
        )
        envelope = attach_runtime_metrics(enforce_structured_finalization(envelope), metrics)
        if finalization_observed and on_finalized is not None:
            on_finalized(envelope)
    except PiAnswerTimeoutError as error:
        metrics.finish_failure()
        error.runtime_metrics = metrics.public_value()
        raise
    finally:
        try:
            process.stdin.close()
        except OSError:
            pass
        process_clean = stop_pi_process(process, 0.0 if finalization_observed else 1.0)
        stdout_thread.join(timeout=10)
        stderr_thread.join(timeout=10)
        release_tracked_pi_process(process)
        if (not process_clean or stdout_thread.is_alive() or stderr_thread.is_alive()) and not finalization_observed:
            raise PiExecutionError("Pi Evidence RPC cleanup failed")
    return envelope
