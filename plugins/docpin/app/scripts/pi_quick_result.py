from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
from collections.abc import Iterable, Iterator
from typing import BinaryIO

from pi_errors import PiExecutionError
from pi_quick_intent import QuickIntentError, normalized_quick_viewer_intent

TRANSPORT = "docpin-quick-result-v1"
SUBMIT_TOOL = "docpin_quick_submit"
MAX_RESULT_BYTES = 64 * 1024
MAX_EVENT_BYTES = 1024 * 1024
MAX_STREAM_BYTES = 64 * 1024 * 1024
MAX_EVENTS = 20_000
MAX_CALLS = 32
# Exact regression fixtures, not a second patch-version policy beside the updater.
VERIFIED_VERSIONS = frozenset({"0.80.6", "0.87.0", "0.87.1"})


def native_quick_supported(command: list[str]) -> bool:
    packages = [value.removeprefix("--package=") for index, value in enumerate(command)
                if value.startswith("--package=") or (index > 0 and command[index - 1] == "--package")]
    return len(packages) == 1 and re.fullmatch(
        r"@earendil-works/pi-coding-agent@(?:0\.80\.6|0\.87\.[0-9]{1,4})", packages[0]) is not None


def new_quick_result_context(document: dict[str, object] | None) -> dict[str, object]:
    if document is not None and (
        not isinstance(document, dict) or set(document) != {"source_id", "research_scope_id", "fingerprint", "revision"}
        or any(not isinstance(document[key], str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", document[key])
               for key in ("source_id", "research_scope_id"))
        or not isinstance(document["fingerprint"], str) or not re.fullmatch(r"[0-9a-f]{64}", document["fingerprint"])
        or type(document["revision"]) is not int or document["revision"] < 0
    ):
        raise PiExecutionError("Pi Quick document snapshot is invalid")
    return {"transport": TRANSPORT, "run_id": secrets.token_hex(16),
            "document": dict(document) if document is not None else None}


def _identity(value: object) -> str:
    wire = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    raw = wire.encode("utf-8")
    if len(raw) > MAX_RESULT_BYTES:
        raise ValueError("Quick result identity exceeds safe limit")
    return hashlib.sha256(raw).hexdigest()


def quick_event_lines(stream: BinaryIO) -> Iterator[str]:
    """Bound raw events without persisting streaming reasoning or document results."""
    total = 0
    for _ in range(MAX_EVENTS):
        raw = stream.readline(MAX_EVENT_BYTES + 1)
        if not raw:
            return
        total += len(raw)
        if len(raw) > MAX_EVENT_BYTES or total > MAX_STREAM_BYTES:
            raise PiExecutionError("Pi Quick event stream exceeded safe limit")
        try:
            yield raw.decode("utf-8")
        except UnicodeDecodeError:
            raise PiExecutionError("Pi Quick event stream was not valid UTF-8") from None
    raise PiExecutionError("Pi Quick event count exceeded safe limit")


def _answer(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 32000:
        return ""
    try:
        size = len(value.encode("utf-8"))
    except UnicodeError:
        return ""
    if size > MAX_RESULT_BYTES:
        return ""
    return value.strip()


def quick_envelope(answer: str, intent: object = None) -> str:
    result = json.dumps({"answer": answer, "viewer_intent": intent}, ensure_ascii=False, separators=(",", ":"))
    if len(result.encode("utf-8")) > MAX_RESULT_BYTES:
        raise PiExecutionError("Pi Quick answer exceeded safe limit")
    return result


class QuickResultReceiver:
    def __init__(self, context: dict[str, object], cancel_event: threading.Event | None = None) -> None:
        self.context = context
        self.cancel_event = cancel_event
        self.calls: dict[str, str] = {}
        self.started: set[str] = set()
        self.ended: set[str] = set()
        self.seen_ids: set[str] = set()
        self.arguments_id = ""
        self.sole_submit = False
        self.receipt: tuple[str, object] | None = None
        self.result: tuple[str, object] | None = None
        self.ordinary = ""
        self.transport_answer = ""
        self.broken = False
        self.settled = False
        self.turn_closed = True
        self.stop_reason: object = None
        self.submissions = 0
        self.events = 0

    def check_cancelled(self) -> None:
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise PiExecutionError("Pi request was cancelled", code="pi_request_cancelled")

    def consume(self, event: object) -> None:
        self.check_cancelled()
        self.events += 1
        if self.events > MAX_EVENTS:
            raise PiExecutionError("Pi Quick event count exceeded safe limit")
        if not isinstance(event, dict):
            raise PiExecutionError("Pi Quick event is invalid")
        kind = event.get("type")
        if kind == "message_end":
            message = event.get("message")
            if not isinstance(message, dict) or message.get("role") != "assistant":
                return
            if self.settled or not self.turn_closed or self.result is not None:
                self.broken = True
            self.turn_closed = False
            self.stop_reason = message.get("stopReason")
            self.receipt = None
            self.calls = {}
            self.started = set()
            self.ended = set()
            content = message.get("content")
            if not isinstance(content, list):
                self.broken = True
                return
            # Only ordinary assistant text is a fallback; never parse its JSON or thinking.
            text = "\n\n".join(item["text"] for item in content if isinstance(item, dict)
                               and item.get("type") == "text" and isinstance(item.get("text"), str))
            if text.strip():
                self.ordinary = _answer(text)
            for item in content:
                if not isinstance(item, dict) or item.get("type") != "toolCall":
                    continue
                call_id, name = item.get("id"), item.get("name")
                if (not isinstance(call_id, str) or not 1 <= len(call_id) <= 256
                        or not isinstance(name, str) or len(name) > 128 or call_id in self.seen_ids):
                    self.broken = True
                    continue
                self.seen_ids.add(call_id)
                self.calls[call_id] = name
                if name not in {SUBMIT_TOOL, "docpin_quick_read"}:
                    self.broken = True
                self.submissions += name == SUBMIT_TOOL
            if len(self.seen_ids) > MAX_CALLS:
                raise PiExecutionError("Pi Quick tool count exceeded safe limit")
            self.sole_submit = (len(self.calls) == 1 and list(self.calls.values()) == [SUBMIT_TOOL]
                                and self.submissions == 1 and message.get("stopReason") == "toolUse")
            if message.get("stopReason") in {"error", "aborted", "length"}:
                self.broken = True
        elif kind in {"tool_execution_start", "tool_execution_end"}:
            call_id, name = event.get("toolCallId"), event.get("toolName")
            if (not isinstance(call_id, str) or self.calls.get(call_id) != name
                    or self.settled or self.turn_closed):
                self.broken = True
                return
            if kind == "tool_execution_start":
                if call_id in self.started:
                    self.broken = True
                self.started.add(call_id)
                if name == SUBMIT_TOOL:
                    try:
                        self.arguments_id = _identity(event.get("args"))
                    except (ValueError, TypeError, RecursionError, UnicodeError):
                        self.broken = True
                return
            if call_id not in self.started or call_id in self.ended:
                self.broken = True
                return
            self.ended.add(call_id)
            if name != SUBMIT_TOOL or event.get("isError") is not False:
                return
            result = event.get("result")
            details = result.get("details") if isinstance(result, dict) else None
            required = {*self.context, "tool_call_id", "received", "answer", "viewer_intent", "intent_observed"}
            if (not isinstance(details, dict) or set(details) != required or details.get("received") is not True
                    or type(details.get("intent_observed")) is not bool
                    or details.get("tool_call_id") != call_id
                    or _identity({key: details[key] for key in self.context}) != _identity(self.context)
                    or _identity({key: details[key] for key in ("answer", "viewer_intent")}) != self.arguments_id
                    or result.get("terminate") is not True):
                self.broken = True
                return
            answer = _answer(details.get("answer"))
            if not answer:
                self.broken = True
                return
            try:
                intent = normalized_quick_viewer_intent(details.get("viewer_intent")) if details["intent_observed"] else None
                quick_envelope(answer, intent)
            except (QuickIntentError, PiExecutionError, ValueError, TypeError, RecursionError):
                intent = None
            self.ordinary = answer
            if not self.transport_answer:
                self.transport_answer = answer
            if self.sole_submit:
                self.receipt = (answer, intent)
        elif kind == "turn_end":
            message = event.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            calls = [(item.get("id"), item.get("name")) for item in content
                     if isinstance(item, dict) and item.get("type") == "toolCall"] if isinstance(content, list) else None
            if self.turn_closed or self.started != set(self.calls) or self.ended != set(self.calls):
                self.broken = True
            if (not isinstance(message, dict) or message.get("role") != "assistant"
                    or message.get("stopReason") != self.stop_reason or calls != list(self.calls.items())):
                self.broken = True
            self.turn_closed = True
            if self.receipt is not None and not self.broken:
                self.result = self.receipt
        elif kind == "agent_end":
            if self.settled or not self.turn_closed:
                self.broken = True
            self.settled = True

    def finish(self) -> str:
        self.check_cancelled()
        if self.result is not None and self.settled and not self.broken:
            return quick_envelope(*self.result)
        if self.transport_answer or self.ordinary:
            return quick_envelope(self.transport_answer or self.ordinary)
        raise PiExecutionError("Pi did not produce a Quick answer")


def quick_envelope_from_lines(lines: Iterable[str], context: dict[str, object],
                              cancel_event: threading.Event | None = None) -> str:
    receiver = QuickResultReceiver(context, cancel_event)
    total = 0
    for index, line in enumerate(lines):
        receiver.check_cancelled()
        total += len(line.encode("utf-8"))
        if index >= MAX_EVENTS or total > MAX_STREAM_BYTES:
            raise PiExecutionError("Pi Quick event stream exceeded safe limit")
        if not line.strip():
            continue
        if len(line.encode("utf-8")) > MAX_EVENT_BYTES:
            raise PiExecutionError("Pi Quick event exceeded safe limit")
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            raise PiExecutionError("Pi Quick event is invalid") from None
        receiver.consume(event)
    return receiver.finish()
