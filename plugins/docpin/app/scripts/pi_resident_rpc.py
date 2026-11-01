from __future__ import annotations

import json
import hashlib
import queue
import re
import secrets
import subprocess
import threading
import time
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
from pi_docpin_client import post_json
from pi_runtime import pi_extension_revision
from pi_event_trace import (
    EvidenceProgress,
    LiveEvidenceProgressTracker,
    ProgressCallback,
    accepted_final_submission_observed,
    evidence_envelope_from_lines,
    evidence_lifecycle_continuation,
    emit_progress,
)
from pi_history_trace import HistoryEventTracker
from pi_rpc_turn import COMPOSITION_PROMPT, LIFECYCLE_CONTINUATION_PROMPTS, MAX_LIFECYCLE_CONTINUATIONS, PiResearchTurn, composition_dispatch_thinking, enforce_structured_finalization, signed_composition_message, signed_context_message
from pi_stage_metrics import PiStageMetrics, attach_runtime_metrics, monotonic_now


FINAL_RESULT_PROGRESS_KINDS = frozenset({"sufficiency_checked", "citations", "external_citations"})
POST_FINALIZATION_TELEMETRY_GRACE_SECONDS = 0.25
class PiResidentRpcRuntime:
    def __init__(self, template: PiResearchTurn, *, history_mode: bool = False) -> None:
        self._template = template
        self._history_mode = history_mode
        self._context_key = secrets.token_hex(32)
        self._process: subprocess.Popen[str] | None = None
        self._records: queue.Queue[tuple[str, object]] = queue.Queue()
        self._stderr_tail: list[str] = []
        self._stdout_thread: threading.Thread | None = None
        self._stderr_thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._sequence = 0
        self._cancel_event: threading.Event | None = None
        self._extension_revision: str | None = None

    @property
    def pid(self) -> int | None:
        process = self._process
        return process.pid if process is not None and process.poll() is None else None

    @property
    def running(self) -> bool:
        return (
            self.pid is not None
            and self._stdout_thread is not None
            and self._stdout_thread.is_alive()
        )

    def start(self) -> None:
        try:
            revision = pi_extension_revision(self._template.cwd)
        except OSError as error:
            raise PiExecutionError("Pi runtime code could not be read") from error
        if self.running and self._extension_revision == revision:
            return
        self.close()
        command = pi_rpc_command(
            list(self._template.pi_cmd),
            self._template.model,
            self._template.thinking,
            history_mode=self._history_mode,
        )
        environment = pi_environment(self._template.base_url, self._template.token, reasoning_policy=self._template.reasoning_policy)
        environment.pop("DOCPIN_TRUSTED_SEARCH_CONTEXT", None)
        environment.pop("DOCPIN_TRUSTED_SEARCH_QUESTION", None)
        environment["DOCPIN_CONTEXT_KEY"] = self._context_key
        if self._history_mode:
            environment["DOCPIN_HISTORY_ANSWER_RECORD"] = "2"
        else:
            environment.pop("DOCPIN_HISTORY_ANSWER_RECORD", None)
        try:
            process = start_tracked_pi_process(
                command,
                cwd=str(self._template.cwd),
                env=environment,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
        except OSError as error:
            raise PiExecutionError("Pi resident RPC process could not start") from error
        if process.stdin is None or process.stdout is None or process.stderr is None:
            stop_pi_process(process)
            release_tracked_pi_process(process)
            raise PiExecutionError("Pi resident RPC pipes are unavailable")
        self._process = process
        self._extension_revision = revision
        self._records = queue.Queue()
        self._stderr_tail = []
        self._stdout_thread = threading.Thread(target=self._collect_stdout, daemon=True)
        self._stderr_thread = threading.Thread(target=self._collect_stderr, daemon=True)
        self._stdout_thread.start()
        self._stderr_thread.start()

    def close(self) -> None:
        process = self._process
        if process is None:
            return
        self._process = None
        self._extension_revision = None
        if process.stdin is not None:
            try:
                process.stdin.close()
            except OSError:
                pass
        process_clean = stop_pi_process(process)
        for thread in (self._stdout_thread, self._stderr_thread):
            if thread is not None:
                thread.join(timeout=10)
        release_tracked_pi_process(process)
        threads_clean = all(thread is None or not thread.is_alive() for thread in (self._stdout_thread, self._stderr_thread))
        self._stdout_thread = None
        self._stderr_thread = None
        if not process_clean or not threads_clean:
            raise PiExecutionError("Pi resident RPC cleanup failed")

    def run(self, config: PiResearchTurn, on_progress: ProgressCallback | None = None) -> str:
        if self._history_mode:
            raise PiExecutionError("History resident RPC requires run_history")
        with self._lock:
            self._configure(config)
            self._cancel_event = config.cancel_event
            try:
                self.start()
                return self._run_request(config, on_progress)
            except Exception:
                self.close()
                raise
            finally:
                self._cancel_event = None

    def run_history(self, config: PiResearchTurn, on_progress: ProgressCallback | None = None) -> str:
        if not self._history_mode:
            raise PiExecutionError("Evidence resident RPC cannot run History")
        with self._lock:
            self._configure(config)
            self._cancel_event = config.cancel_event
            metrics = PiStageMetrics()
            try:
                self.start()
                self._prepare_session(config)
                tracker = HistoryEventTracker(on_progress)
                checkpoint_context = {"request_id": config.request_id, "claim_id": config.claim_id}
                signed = bool(config.request_id and config.claim_id)
                def observe_history(line):
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        event = None
                    if (signed and isinstance(event, dict) and event.get('type') == 'tool_execution_start'
                            and event.get('toolName') == 'docpin_submit_history_answer'):
                        call_id = event.get('toolCallId')
                        if not isinstance(call_id, str) or not call_id:
                            raise PiExecutionError('History submission identity missing')
                        reserved = post_json(config.base_url, '/api/history/answer-checkpoint', {
                            **checkpoint_context, 'action': 'reserve', 'phase': 'submission',
                            'operation_id': hashlib.sha256(call_id.encode()).hexdigest()[:32],
                        }, config.token)
                        if reserved.get('reserved') is not True:
                            tracker.stop_parent = True
                    tracker.observe_line(line)
                metrics.start_stage("research")
                lines = self._prompt_lines(
                    self._next_id("history"),
                    config.initial_prompt,
                    config.timeout,
                    metrics,
                    None,
                    False,
                    observe_history,
                    stop_when=lambda: tracker.stop_parent,
                )
                metrics.finish_stage("research")
                if not accepted_final_submission_observed(lines):
                    self._request_stats("research", config.timeout, metrics)
                if tracker.final is None and signed and not tracker.submissions and not tracker.provider_failure:
                    # Spend the existing second-author allowance before freezing an unfetched ledger.
                    recovery = post_json(config.base_url, '/api/history/answer-checkpoint', {
                        **checkpoint_context, 'action': 'reserve', 'phase': 'revision',
                        'operation_id': secrets.token_hex(16),
                    }, config.token)
                    if recovery.get('reserved') is True:
                        emit_progress(on_progress, 'answer_revised', 'active',
                                      'Completing source inspection and the structured answer.')
                        metrics.start_stage('revision')
                        self._prompt_lines(
                            self._next_id('history-author-completion'),
                            'The research turn ended without submitting an answer. This is the single remaining author opportunity, not a new request. '
                            'Continue the same active question and comparison set. Existing navigation and fetch limits are unchanged. '
                            'Use the already observed graph routes and remaining document tools to fetch relevant exact source passages; '
                            'an empty fetched ledger alone does not establish that the requested material is absent. '
                            'Then submit the substantive answer exactly once with docpin_submit_history_answer. '
                            'If exploration really cannot reach relevant support, submit a bounded scope response describing only what was inspected. '
                            'Do not return planning prose or answer outside the submission tool. No additional author correction will follow.',
                            config.timeout, metrics, None, False, observe_history,
                            stop_when=lambda: tracker.stop_parent,
                        )
                        metrics.finish_stage('revision')
                if tracker.final is None and signed:
                    if tracker.provider_failure:
                        raise PiExecutionError('The AI provider could not complete this request.', code='pi_provider_failed')
                    # The host command reuses the observed ledger and the same durable author allowance.
                    emit_progress(on_progress, 'answer_revised', 'active', 'Completing the explanation from the fetched originals.')
                    recovery_id = self._next_id('history-finish')
                    metrics.start_stage('revision')
                    self._write({'id': recovery_id, 'type': 'prompt', 'message': '/docpin-history-finish'})
                    self._response(recovery_id, 'prompt', config.timeout)
                    metrics.finish_stage('revision')
                    checkpoint = post_json(config.base_url, '/api/history/answer-checkpoint',
                        {**checkpoint_context, 'action': 'read'}, config.token)
                    prepared = checkpoint.get('prepared')
                    if not isinstance(prepared, dict):
                        raise PiExecutionError('History recovery did not prepare a result', code='history_public_body_unavailable')
                    if 'review_receipts' in checkpoint and (
                        checkpoint.get('ok') is not True
                        or not metrics.record_history_checkpoint_reviews(config.request_id, config.claim_id, checkpoint['review_receipts'])
                    ):
                        raise PiExecutionError('History recovery review receipts were invalid', code='history_checkpoint_invalid')
                    return attach_runtime_metrics(json.dumps(prepared, ensure_ascii=False), metrics)
                return attach_runtime_metrics(tracker.envelope(), metrics)
            except PiAnswerTimeoutError as error:
                metrics.finish_failure()
                error.runtime_metrics = metrics.public_value()
                self.close()
                raise
            except Exception:
                self.close()
                raise
            finally:
                self._cancel_event = None

    def run_command(self, command: str, timeout: int, config: PiResearchTurn | None = None) -> None:
        if not command.startswith("/") or len(command) > 120 or any(character in command for character in "\r\n\x00"):
            raise PiExecutionError("Pi resident RPC command is invalid")
        with self._lock:
            if config is not None:
                self._configure(config)
            self.start()
            try:
                session_id = self._next_id("command-session")
                self._write({"id": session_id, "type": "new_session"})
                self._response(session_id, "new_session", timeout)
                if pi_extension_revision(self._template.cwd) != self._extension_revision:
                    raise PiExecutionError("Pi runtime code changed during session startup")
                request_id = self._next_id("command")
                self._write({"id": request_id, "type": "prompt", "message": command})
                self._response(request_id, "prompt", timeout)
            except Exception:
                self.close()
                raise

    def _collect_stdout(self) -> None:
        process = self._process
        if process is None or process.stdout is None:
            return
        try:
            for line in bounded_event_lines(process.stdout.buffer, process):
                self._records.put(("line", line))
        except PiExecutionError as error:
            self._records.put(("error", error))
        finally:
            self._records.put(("eof", None))

    def _collect_stderr(self) -> None:
        process = self._process
        if process is None or process.stderr is None:
            return
        for chunk in iter(lambda: process.stderr.read(4096), ""):
            self._stderr_tail.append(chunk)
            joined = "".join(self._stderr_tail)
            if len(joined) > MAX_PI_STDERR_CHARS:
                self._stderr_tail[:] = [joined[-MAX_PI_STDERR_CHARS:]]

    def _next_id(self, prefix: str) -> str:
        self._sequence += 1
        return f"{prefix}-{self._sequence}"

    def _write(self, value: dict[str, object]) -> None:
        process = self._process
        if process is None or process.stdin is None or process.poll() is not None:
            raise PiExecutionError("Pi resident RPC process is unavailable")
        try:
            process.stdin.write(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n")
            process.stdin.flush()
        except (BrokenPipeError, OSError) as error:
            raise PiExecutionError("Pi resident RPC command delivery failed") from error

    def _next_line(self, deadline: float) -> str:
        while True:
            cancel_event = self._cancel_event
            if cancel_event is not None and cancel_event.is_set():
                raise PiExecutionError("Pi request was cancelled", code="pi_request_cancelled")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise PiAnswerTimeoutError("Pi resident RPC command timed out")
            try:
                record_type, value = self._records.get(
                    timeout=min(remaining, 0.25) if cancel_event is not None else remaining
                )
                break
            except queue.Empty as error:
                if cancel_event is not None and remaining > 0.25:
                    continue
                raise PiAnswerTimeoutError("Pi resident RPC command timed out") from error
        if record_type == "error":
            raise value if isinstance(value, PiExecutionError) else PiExecutionError("Pi resident RPC stream failed")
        if record_type == "eof":
            raise PiExecutionError("Pi resident RPC process ended unexpectedly")
        if not isinstance(value, str):
            return self._next_line(deadline)
        return value

    def _response(self, request_id: str, command: str, timeout: int) -> dict[str, object]:
        deadline = time.monotonic() + timeout
        while True:
            line = self._next_line(deadline)
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if (self._history_mode and request_id.startswith('history-finish-')
                    and isinstance(event, dict) and event.get('type') == 'extension_error'):
                # Host command errors are not successful prompts or missing model prose.
                detail = event.get('error')
                match = re.fullmatch(r'(?:history_|pi_child_)[a-z0-9_]{1,100}', detail) if isinstance(detail, str) else None
                code = match.group(0) if match else 'history_completion_failed'
                raise PiExecutionError('History completion command failed', code=code)
            if not isinstance(event, dict) or event.get("type") != "response" or event.get("id") != request_id:
                continue
            if event.get("success") is not True or event.get("command") != command:
                raise PiExecutionError(f"Pi resident RPC {command} was rejected")
            return event

    def _set_thinking_level(self, level: str, timeout: int) -> None:
        request_id = self._next_id("thinking")
        self._write({"id": request_id, "type": "set_thinking_level", "level": level})
        self._response(request_id, "set_thinking_level", timeout)

    def _prepare_session(self, config: PiResearchTurn) -> str:
        handoff_nonce = secrets.token_hex(16)
        session_id = self._next_id("session")
        self._write({"id": session_id, "type": "new_session"})
        response = self._response(session_id, "new_session", config.timeout)
        data = response.get("data")
        if not isinstance(data, dict) or data.get("cancelled") is not False:
            raise PiExecutionError("Pi resident RPC session reset was cancelled")
        if pi_extension_revision(config.cwd) != self._extension_revision:
            raise PiExecutionError("Pi runtime code changed during session startup")
        self._set_thinking_level(config.thinking, config.timeout)
        context_id = self._next_id("context")
        self._write({
            "id": context_id,
            "type": "prompt",
            "message": signed_context_message(
                self._context_key,
                config.trusted_request_context,
                config.public_source_metadata,
                handoff_nonce,
                config.request_id,
                config.claim_id,
                config.trusted_request_documents,
                config.reference_explanations,
                config.expected_source_id,
            ),
        })
        self._response(context_id, "prompt", config.timeout)
        return handoff_nonce

    def _prepare_composition_session(self, config: PiResearchTurn, handoff_nonce: str) -> None:
        session_id = self._next_id("composition-session")
        self._write({"id": session_id, "type": "new_session"})
        response = self._response(session_id, "new_session", config.timeout)
        data = response.get("data")
        if not isinstance(data, dict) or data.get("cancelled") is not False:
            raise PiExecutionError("Pi resident RPC composition session reset was cancelled")
        composition_thinking = composition_dispatch_thinking(config.thinking, pi_environment(config.base_url, config.token))
        self._set_thinking_level(composition_thinking, config.timeout)
        claim_id = self._next_id("composition-claim")
        self._write({
            "id": claim_id,
            "type": "prompt",
            "message": signed_composition_message(self._context_key, handoff_nonce),
        })
        self._response(claim_id, "prompt", config.timeout)

    def _prompt_lines(
        self,
        request_id: str,
        message: str,
        timeout: float,
        metrics: PiStageMetrics,
        live_progress: LiveEvidenceProgressTracker | None,
        capture_research_stats: bool = True,
        line_observer=None,
        stop_after_closed_evidence: bool = False,
        stop_when=None,
    ) -> list[str]:
        self._write({"id": request_id, "type": "prompt", "message": message})
        deadline = time.monotonic() + timeout
        lines: list[str] = []
        research_stats_id = ""
        research_stats_received = False
        final_stats_id = ""
        final_stats_stage = ""
        final_stats_received = False
        settled = False
        closure_abort_id = ""
        closure_abort_received = False
        finalization_deadline: float | None = None
        while (
            not settled
            or (research_stats_id and not research_stats_received)
            or (final_stats_id and not final_stats_received)
            or (closure_abort_id and not closure_abort_received)
        ):
            read_deadline = min(deadline, finalization_deadline) if finalization_deadline is not None else deadline
            try:
                line = self._next_line(read_deadline)
            except (PiAnswerTimeoutError, PiExecutionError):
                if finalization_deadline is not None:
                    return lines
                raise
            metrics.observe_line(line, monotonic_now())
            if live_progress is not None:
                live_progress.observe_line(line)
            if line_observer is not None:
                line_observer(line)
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                event = None
            if (
                isinstance(event, dict)
                and research_stats_id
                and event.get("type") == "response"
                and event.get("id") == research_stats_id
            ):
                if event.get("success") is not True or event.get("command") != "get_session_stats":
                    research_stats_received = True
                    continue
                metrics.record_stats("research", event.get("data"))
                research_stats_received = True
                continue
            if (
                isinstance(event, dict)
                and final_stats_id
                and event.get("type") == "response"
                and event.get("id") == final_stats_id
            ):
                if event.get("success") is not True or event.get("command") != "get_session_stats":
                    final_stats_received = True
                    continue
                metrics.record_stats(final_stats_stage, event.get("data"))
                final_stats_received = True
                continue
            if (
                isinstance(event, dict)
                and closure_abort_id
                and event.get("type") == "response"
                and event.get("id") == closure_abort_id
            ):
                if event.get("success") is not True or event.get("command") != "abort":
                    raise PiExecutionError("Pi resident RPC closure handoff abort was rejected")
                closure_abort_received = True
                continue
            lines.append(line)
            if isinstance(event, dict) and event.get("type") == "response" and event.get("id") == request_id and event.get("success") is False:
                raise PiExecutionError("Pi resident RPC prompt was rejected")
            if (
                isinstance(event, dict)
                and event.get("type") == "tool_execution_start"
                and event.get("toolName") == "docpin_review_draft"
                and capture_research_stats
                and not research_stats_id
            ):
                research_stats_id = self._next_id("stats-research")
                self._write({"id": research_stats_id, "type": "get_session_stats"})
            if isinstance(event, dict) and event.get("type") == "agent_settled":
                settled = True
            if (
                stop_when is not None and stop_when() and not closure_abort_id
                and isinstance(event, dict) and event.get('type') == 'tool_execution_end'
            ):
                closure_abort_id = self._next_id('bounded-history-abort')
                self._write({'id': closure_abort_id, 'type': 'abort'})
            if (
                stop_after_closed_evidence
                and not closure_abort_id
                and isinstance(event, dict)
                and event.get("type") == "tool_execution_end"
                and evidence_lifecycle_continuation(lines)[0] == "closed_evidence_needs_composition"
            ):
                closure_abort_id = self._next_id("closure-handoff-abort")
                self._write({"id": closure_abort_id, "type": "abort"})
            if (
                isinstance(event, dict)
                and event.get("type") == "tool_execution_end"
                and finalization_deadline is None
                and accepted_final_submission_observed(lines)
            ):
                finalization_deadline = time.monotonic() + POST_FINALIZATION_TELEMETRY_GRACE_SECONDS
                if not research_stats_id:
                    final_stats_id = self._next_id("stats-final")
                    final_stats_stage = metrics.current_stage or "final_review"
                    self._write({"id": final_stats_id, "type": "get_session_stats"})
        return lines

    def _request_stats(self, stage: str, timeout: float, metrics: PiStageMetrics) -> None:
        request_id = self._next_id(f"stats-{stage}")
        self._write({"id": request_id, "type": "get_session_stats"})
        response = self._response(request_id, "get_session_stats", timeout)
        metrics.record_stats(stage, response.get("data"))

    def _run_request(self, config: PiResearchTurn, on_progress: ProgressCallback | None) -> str:
        metrics = PiStageMetrics()
        try:
            handoff_nonce = self._prepare_session(config)
            return self._run_prepared_request(config, metrics, on_progress, handoff_nonce)
        except PiAnswerTimeoutError as error:
            metrics.finish_failure()
            error.runtime_metrics = metrics.public_value()
            raise

    def _run_prepared_request(
        self,
        config: PiResearchTurn,
        metrics: PiStageMetrics,
        on_progress: ProgressCallback | None,
        handoff_nonce: str,
    ) -> str:
        all_lines: list[str] = []
        live_progress = LiveEvidenceProgressTracker(on_progress, config.expected_source_id)

        def terminal_progress(event: EvidenceProgress) -> None:
            if on_progress is not None and event["kind"] in FINAL_RESULT_PROGRESS_KINDS:
                on_progress(event)

        metrics.start_stage("research")
        research_deadline = time.monotonic() + config.timeout
        turn_lines = self._prompt_lines(
            self._next_id("research"),
            config.initial_prompt,
            config.timeout,
            metrics,
            live_progress,
            stop_after_closed_evidence=True,
        )
        all_lines.extend(turn_lines)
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
                self._request_stats("research", config.timeout, metrics)
                metrics.reset_stats_baseline()
                metrics.start_stage("final_review")
                self._prepare_composition_session(config, handoff_nonce)
                request_id = self._next_id("composition")
                capture_research_stats = False
            else:
                request_id = self._next_id("lifecycle")
                capture_research_stats = metrics.current_stage == "research"
            if metrics.current_stage == "research" and time.monotonic() >= research_deadline:
                raise PiAnswerTimeoutError("Pi Evidence RPC answer timed out")
            continuation_lines = self._prompt_lines(
                request_id,
                continuation_prompt,
                max(0, research_deadline - time.monotonic()) if metrics.current_stage == "research" else config.timeout,
                metrics,
                live_progress,
                capture_research_stats,
                stop_after_closed_evidence=metrics.current_stage == "research",
            )
            all_lines.extend(continuation_lines)
        finalization_observed = accepted_final_submission_observed(all_lines)
        if metrics.current_stage == "final_review":
            metrics.finish_stage("final_review")
            if not finalization_observed:
                self._request_stats("final_review", config.timeout, metrics)
        else:
            metrics.finish_stage("research")
            if not finalization_observed:
                self._request_stats("research", config.timeout, metrics)
        envelope = evidence_envelope_from_lines(all_lines, terminal_progress, config.expected_source_id, config.user_request_texts)
        return attach_runtime_metrics(enforce_structured_finalization(envelope), metrics)

    def _validate_config(self, config: PiResearchTurn) -> None:
        template = self._template
        if config.pi_cmd != template.pi_cmd:
            from pi_runtime import pi_cmd
            if config.pi_cmd != tuple(pi_cmd()):
                raise PiExecutionError("Pi resident RPC configuration changed")
        static_values = (
            (config.base_url, template.base_url),
            (config.token, template.token),
            (config.cwd, template.cwd),
        )
        if any(value != expected for value, expected in static_values):
            raise PiExecutionError("Pi resident RPC configuration changed")

    def _configure(self, config: PiResearchTurn) -> None:
        self._validate_config(config)
        if (config.pi_cmd, config.model, config.thinking, config.reasoning_policy) != (self._template.pi_cmd, self._template.model, self._template.thinking, self._template.reasoning_policy):
            self.close()
        self._template = config
