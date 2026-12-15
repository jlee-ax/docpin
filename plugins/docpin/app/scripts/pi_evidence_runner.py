"""Private subprocess boundary for one frozen, already claimed Evidence job.

The host owns input_receipt: SHA-256 of UTF-8 JSON with sorted keys, compact
separators, ensure_ascii=False and no input_receipt field. JS echoes it, never
rehashes JSON.stringify(spec). Checkpoint frames carry value=job; only that value
is sent as resume_checkpoint. A prepared payload is durable before it is returned.
No claim, heartbeat, delivery HTTP or pi_worker import belongs here.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import queue
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from credential_boundary import contains_auth_credential
from additional_context import normalize_additional_context
from answer_layout import FIELDS as PRESENTATION_FIELDS, valid_presentation
from live_research_progress import PRIVATE as PRIVATE_PROGRESS, research_progress_text
from pi_docpin_harness import pi_process_group_exists, release_tracked_pi_process, start_tracked_pi_process, stop_pi_process
from pi_docpin_harness import start_tracked_pi_process as _start_verifier_process
from pi_errors import PiCompanionError, PiExecutionError
from math_review_transport import validate_math_partition, _assemble as _math_partition_assemble
from pi_evidence_input import MAX_INPUT_BYTES, validated_source_public_identity
from research_suggestions import normalize_research_followup
from research_continuation import normalize_continuation
from pi_evidence_trace import (
    answer_citations_match_trace,
    raw_trace_is_bounded,
    rebind_projected_citation_details,
)
from pi_event_trace import EvidenceProgress, ProgressCallback, STRUCTURE_ID_RE, normalized_reviewed_delivery

ROOT = Path(__file__).resolve().parents[1]
MAX_CHECKPOINT_BYTES = 8 * 1024 * 1024
MAX_STDOUT_BYTES = 256 * 1024 * 1024
MAX_STDERR_BYTES = 4 * 1024 * 1024
MAX_ENTRY_FAILURE_BYTES = 1024
MAX_OUTPUT_EVENTS = 4096
MAX_BODY_BYTES = 65536
MAX_SOURCE_REVIEW_BRIDGE_BYTES = 1024 * 1024
READONLY_VERIFIER_TIMEOUT_SECONDS = 120.0
_verifier_control = threading.local()
# Five exact fetches plus the existing three-record source-boundary fallback.
MAX_DOCUMENT_RECORDS = 5 * (24 + 32) + 3
MAX_EXTERNAL_RECORDS = 3
_TRANSPORT_FAILURES = {"pi_evidence_missing_result", "pi_evidence_process_exited", "pi_evidence_pipe_interrupted",
                       "pi_evidence_verifier_unavailable"}
# Entry/reader failures can hide buffered stdout vetoes, so they forbid prepared replay.
_REPLAY_VETOES = {"pi_evidence_binding_lost", "pi_evidence_protocol_invalid", "pi_request_cancelled",
                  "pi_evidence_cleanup_failed", "pi_evidence_entry_failed", "pi_evidence_reader_failed"}
# This text is part of the JS candidate packet's hash, not a Python truth judgment.
_DERIVED_REVIEW_GUIDANCE = (
    "The derived_review_candidates authorize evaluation only, not source or citation approval. Independently evaluate "
    "the named planned derivations from their exact already-joined observed native local premises, authority-certified "
    "direct external premises and the literal answer's explicit conditional assumptions. An external premise is restricted "
    "to its binding's exact support_spans indexes for that obligation; other passages or results in the same source and "
    "orientation sources are not premises. A valid deduction need not be printed in the paper. Never infer an unavailable "
    "empirical, implementation, external or visual fact. Preserve the original closure and partial/unavailable "
    "source-obligation availability. Positive content must name its actual derivation ids and exact original premise "
    "bindings. Only joint body-bound semantic and mathematical approval can admit that individual claim; candidate "
    "eligibility alone resolves nothing."
)
_IDENTITY_KEYS = {"request_id", "claim_id", "source_id", "artifact_generation"}
_IDENTIFIER = re.compile(r"[A-Za-z0-9._-]{1,120}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_ECMA_SPACE = r"[\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]"
_PACKAGE = re.compile(r"@earendil-works/pi-coding-agent@\d+\.\d+\.\d+")
_PROFILES = {"parent", "planner", "scout", "closure", "composition", "review", "visual"}
_LEVELS = {"medium", "high"}
_PROGRESS_KINDS = {
    "research_finished",
    "research_live", "public_progress", "inventory_inspected", "evidence_expanded", "evidence_selected",
    "visual_evidence_inspected", "visual_evidence_verified", "evidence_closed", "composition_prepared",
    "answer_drafted", "evidence_fetch_errors", "answer_revised", "revision_reviewed", "semantic_reviewed",
    "sufficiency_checked", "citations", "external_sources_searched", "external_sources_verified",
    "external_source_issue", "external_citations",
}
_ID_PROGRESS = {"evidence_selected": 4, "visual_evidence_inspected": 1, "visual_evidence_verified": 1,
                "citations": 4, "external_sources_verified": 3, "external_citations": 3}
_EXTERNAL_ID = re.compile(r"web-[0-9a-f]{12}")
_PRIVATE_KEYS = {
    "auth", "authentication", "authorization", "credentials", "credential", "password", "passwd",
    "secret", "secrets", "privatekey", "token", "apptoken", "docpinapptoken", "apikey", "openaiapikey",
    "authdata", "authstore", "oauth", "bearer", "headers",
    "accesstoken", "refreshtoken", "idtoken", "authtoken", "selectedimages", "rawimages",
    "imagedata", "imagebase64", "base64", "datauri", "rawdoclingjson",
}
_PRIVATE_TEXT = re.compile(
    r"data:[^\s,;]*(?:[;,]base64|image)|(?:iVBORw0KGgo|/9j/|R0lGODlh|UklGR)[A-Za-z0-9+/]{24,}|"
    r"/(?:Users|home|private|tmp|var|etc|Applications|Volumes)/|(?:^|[\s\"'(])[A-Za-z]:[\\/]|"
    r"https?://[^/\s]+@|\bauthorization\s*:|\bbearer\s+", re.I,
)
_ENV_KEYS = {
    "PATH", "HOME", "USER", "LOGNAME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "SYSTEMROOT", "WINDIR",
    "COMSPEC", "PATHEXT", "APPDATA", "LOCALAPPDATA", "TMPDIR", "TMP", "TEMP", "LANG", "LC_ALL", "LC_CTYPE",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY",
    "PI_CODING_AGENT_DIR", "DATA_DIR", "DOCPIN_PYTHON", "DOCPIN_SEARCH_BASE_URL", "DOCPIN_SCHOLARLY_SEARCH",
    "OPENALEX_API_KEY", "PAPER_AGENT_DOCLING_BASE_URL", "PAPER_AGENT_DOCLING_API_KEY",
    "PAPER_AGENT_DOCLING_TIMEOUT_SECONDS", "PAPER_AGENT_DOCLING_FORMULA_ENRICHMENT",
    "PAPER_AGENT_DOCLING_VISUAL_ENRICHMENT", "PAPER_AGENT_DOCLING_REQUIRE_ENRICHMENTS",
    "PAPER_AGENT_DOCLING_CHART_EXTRACTION", "PAPER_AGENT_DOCLING_VISUAL_EVIDENCE", "PAPER_AGENT_DOCLING_VISUAL_SCALE",
}


def _error(message: str) -> PiExecutionError:
    return PiExecutionError(message, code="pi_evidence_protocol_invalid")


def _binding_error(message: str) -> PiExecutionError:
    return PiExecutionError(message, code="pi_evidence_binding_lost")


def _run_readonly_verifier(script: str, raw_input: bytes, environment: dict[str, str]) -> subprocess.CompletedProcess:
    check = getattr(_verifier_control, "check", None)
    if check is not None:
        check()
    process = None
    incoming = None
    command = ["node", "--input-type=module", "--eval", script]
    try:
        # Python 3.11 cannot resume a partially written PIPE input after communicate times out.
        incoming = tempfile.TemporaryFile()
        incoming.write(raw_input)
        incoming.seek(0)
        process = _start_verifier_process(command, cwd=ROOT, env=environment, stdin=incoming,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        deadline = time.monotonic() + READONLY_VERIFIER_TIMEOUT_SECONDS
        while True:
            if check is not None:
                check()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise PiExecutionError("Evidence read-only verifier timed out.", code="pi_evidence_verifier_unavailable")
            try:
                stdout, stderr = process.communicate(timeout=min(0.1, remaining))
                if process.returncode < 0:
                    raise PiExecutionError("Evidence read-only verifier was interrupted.", code="pi_evidence_verifier_unavailable")
                return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
            except subprocess.TimeoutExpired:
                pass
    except (OSError, subprocess.SubprocessError):
        raise PiExecutionError("Evidence read-only verifier is unavailable.", code="pi_evidence_verifier_unavailable") from None
    finally:
        try:
            if process is not None:
                clean = not (process.poll() is None or pi_process_group_exists(process.pid)) or stop_pi_process(process, grace_seconds=0.1)
                if not clean:
                    raise PiExecutionError("Pi Evidence verifier cleanup failed", code="pi_evidence_cleanup_failed")
                try:
                    for stream in (process.stdin, process.stdout, process.stderr):
                        if stream is not None:
                            stream.close()
                except OSError:
                    raise PiExecutionError("Pi Evidence verifier cleanup failed", code="pi_evidence_cleanup_failed") from None
                release_tracked_pi_process(process)
        finally:
            if incoming is not None:
                incoming.close()


def _encoded(value: object, *, canonical: bool = True) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=canonical, separators=(",", ":"),
                          allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeError, RecursionError) as error:
        raise _error("Evidence JSON is invalid.") from error


def _object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    value: dict[str, object] = {}
    for key, item in pairs:
        if key in value:
            raise _error("Evidence JSON contains a duplicate key.")
        value[key] = item
    return value


def _decode(raw: bytes | str) -> object:
    def invalid_constant(_value: str) -> None:
        raise _error("Evidence JSON contains a non-finite number.")
    try:
        return json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw,
                          object_pairs_hook=_object, parse_constant=invalid_constant)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise _error("Evidence output is not valid JSON/UTF-8.") from error


def _entry_failure_line(raw: bytes) -> bool:
    if len(raw) > MAX_ENTRY_FAILURE_BYTES:
        return False
    try:
        value = _decode(raw)
    except PiExecutionError:
        return False
    if (not isinstance(value, dict)
            or set(value) != {"event", "version", "entry", "code", "error_type", "location"}
            or value["event"] != "evidence_entry_failure"
            or type(value["version"]) is not int or value["version"] != 1
            or value["entry"] not in ("managed", "observed", "fault")
            or value["code"] not in ("evidence_entry_failed", "ERR_ASSERTION", "EPIPE", "ERR_STREAM_DESTROYED",
                                      "ERR_STREAM_PREMATURE_CLOSE", "ERR_STREAM_WRITE_AFTER_END")
            or value["error_type"] not in ("Error", "AssertionError", "TypeError", "SyntaxError", "RangeError")):
        return False
    location = value["location"]
    return location is None or (isinstance(location, dict)
        and set(location) == {"module", "line", "column"}
        and location["module"] in ("scripts/pi_evidence_answer.mjs", "extensions/evidence-checkpoint-transport.js",
            "extensions/math-review-transport.js", "extensions/fixed-local-review.js", "extensions/answer-quality.js",
            "qa/evidence-final-quality-2026-10-14/observed_entry.mjs",
            "qa/evidence-final-quality-2026-10-14/fault_entry.mjs")
        and all(type(location[key]) is int and 1 <= location[key] <= 9999999 for key in ("line", "column")))


def _checkpoint_delta(frame: dict, previous: dict, sequence: int) -> tuple[dict, int]:
    current, base = frame["sequence"], frame["base_sequence"]
    updates, removed, order = frame["set"], frame["remove"], frame["order"]
    if (type(current) is not int or type(base) is not int
            or current != sequence + 1 or base != sequence
            or not isinstance(updates, dict) or not isinstance(removed, list) or not isinstance(order, list)
            or any(not isinstance(key, str) or key in {"__proto__", "prototype", "constructor"}
                   for key in [*updates, *removed, *order])
            or len(set(removed)) != len(removed) or len(set(order)) != len(order)
            or not set(removed).issubset(previous) or set(removed).intersection(updates)):
        raise _error("Evidence checkpoint delta is invalid or out of order.")
    value = {key: item for key, item in previous.items() if key not in removed}
    value.update(updates)
    if set(order) != set(value):
        raise _error("Evidence checkpoint delta has an invalid field order.")
    value = {key: value[key] for key in order}
    if len(_encoded(value, canonical=False)) > MAX_CHECKPOINT_BYTES:
        raise _error("Evidence checkpoint delta exceeds the complete-state bound.")
    return value, current


def _private_check(value: object, token: str | None, *, request_question: str | None = None) -> None:
    checked_strings: set[str] = set()
    pending = [(value, 0)]
    while pending:
        item, depth = pending.pop()
        if depth > 64:
            raise _error("Evidence JSON nesting exceeds its safe limit.")
        if isinstance(item, dict):
            if item.get("type") == "image":
                raise _error("Evidence output contains private image content.")
            for key, child in item.items():
                if not isinstance(key, str) or re.sub(r"[^a-z0-9]", "", key.lower()) in _PRIVATE_KEYS:
                    raise _error("Evidence output contains private metadata.")
                pending.extend(((key, depth + 1), (child, depth + 1)))
        elif isinstance(item, list):
            pending.extend((child, depth + 1) for child in item)
        elif isinstance(item, str):
            if type(item) is str and item in checked_strings:
                continue
            compact = re.sub(r"\s+", "", item) if len(item) >= 256 else item
            if ((token and (token == item or (len(token) >= 4 and token in item)))
                    or (item != request_question and (_PRIVATE_TEXT.search(item) or contains_auth_credential(item)))
                    or re.match(r"(?:iVBORw0KGgo|/9j/|R0lGODlh|UklGR)[A-Za-z0-9+/]{24,}", compact)):
                raise _error("Evidence output contains private content.")
            if type(item) is str:
                checked_strings.add(item)
        elif item is not None and type(item) not in (int, float, bool):
            raise _error("Evidence JSON contains an invalid value.")


def evidence_input_receipt(spec: dict[str, object]) -> str:
    """Compute the host receipt before adding resume_checkpoint to stdin."""
    if not isinstance(spec, dict) or "resume_checkpoint" in spec:
        raise _error("Evidence input must be a packet without resume_checkpoint.")
    return hashlib.sha256(_encoded({key: value for key, value in spec.items() if key != "input_receipt"})).hexdigest()


def _citation_format_binding(snapshot: dict[str, object]) -> tuple[bool, str | None]:
    present = "citation_decision_format" in snapshot
    value = snapshot.get("citation_decision_format")
    if present and (not isinstance(value, str) or value not in ("legacy-v1", "total-v1")):
        raise _error("Evidence citation decision format is invalid.")
    # Absence is a legacy snapshot, not permission to stamp or migrate it.
    return present, value


def _answer_retention_binding(snapshot: dict[str, object]) -> tuple[bool, int | None]:
    present = "answer_retention_contract" in snapshot
    value = snapshot.get("answer_retention_contract")
    if present and (type(value) is not int or value != 1
            or type(snapshot.get("source_review_contract")) is not int or snapshot["source_review_contract"] != 2):
        raise _binding_error("Evidence answer retention requires contract 1 and source review contract 2.")
    return present, value


def _counterexample_validation_binding(snapshot: dict[str, object]) -> tuple[bool, int | None]:
    present = "counterexample_validation_contract" in snapshot
    value = snapshot.get("counterexample_validation_contract")
    if present and (type(value) is not int or value != 1
            or type(snapshot.get("source_review_contract")) is not int or snapshot["source_review_contract"] != 2):
        raise _binding_error("Evidence counterexample validation requires contract 1 and source review contract 2.")
    return present, value


def _independent_correction_binding(snapshot: dict[str, object]) -> tuple[bool, int | None]:
    present = "independent_correction_contract" in snapshot
    value = snapshot.get("independent_correction_contract")
    if present and (type(value) is not int or value != 1
            or type(snapshot.get("source_review_contract")) is not int or snapshot["source_review_contract"] != 2):
        raise _binding_error("Evidence independent correction requires contract 1 and source review contract 2.")
    return present, value


def _source_literal_binding(snapshot: dict[str, object]) -> tuple[bool, int | None]:
    present, value = "source_literal_contract" in snapshot, snapshot.get("source_literal_contract")
    if present and (type(value) is not int or value != 1
            or type(snapshot.get("source_review_contract")) is not int or snapshot["source_review_contract"] != 2):
        raise _binding_error("Evidence literal sources require contract 1 and source review contract 2.")
    return present, value


def _math_notation_binding(snapshot: dict[str, object]) -> tuple[bool, int | None]:
    present, value = "math_notation_contract" in snapshot, snapshot.get("math_notation_contract")
    if present and (type(value) is not int or value != 1
            or type(snapshot.get("source_review_contract")) is not int or snapshot["source_review_contract"] != 2):
        raise _binding_error("Evidence math notation requires contract 1 and source review contract 2.")
    return present, value


def _bounded_answer_binding(snapshot: dict[str, object]) -> tuple[bool, int | None]:
    present, value = "bounded_answer_contract" in snapshot, snapshot.get("bounded_answer_contract")
    if present and (type(value) is not int or value != 1
            or type(snapshot.get("source_review_contract")) is not int or snapshot["source_review_contract"] != 2
            or type(snapshot.get("source_literal_contract")) is not int or snapshot["source_literal_contract"] != 1):
        raise _binding_error("Evidence bounded answers require contract 1, source review 2 and literal sources 1.")
    return present, value


def _grounded_authoring_binding(snapshot: dict[str, object]) -> tuple[bool, int | None]:
    present, value = "grounded_authoring_contract" in snapshot, snapshot.get("grounded_authoring_contract")
    if present and (type(value) is not int or value != 1 or _bounded_answer_binding(snapshot) != (True, 1)):
        raise _binding_error("Evidence grounded authoring requires bounded answer contract 1.")
    return present, value


def _frozen_spec(spec: dict[str, object], package: str, token: str | None) -> dict[str, object]:
    receipt = evidence_input_receipt(spec)
    packet = _decode(_encoded(spec))
    identity = packet.get("identity")
    settings = packet.get("settings")
    runtime = packet.get("runtime")
    if (type(packet.get("version")) is not int or packet["version"] != 1
            or not isinstance(identity, dict) or set(identity) != _IDENTITY_KEYS
            or any(not isinstance(value, str) or not _IDENTIFIER.fullmatch(value) for value in identity.values())):
        raise _error("Evidence request identity is invalid.")
    if (not isinstance(package, str) or not _PACKAGE.fullmatch(package)
            or not isinstance(runtime, dict) or {"package", "code_revision"} - set(runtime)
            or set(runtime) - {"package", "code_revision", "source_review_contract", "source_reading_contract",
                               "answer_retention_contract", "citation_decision_format", "counterexample_validation_contract",
                               "independent_correction_contract", "source_literal_contract", "math_notation_contract",
                               "bounded_answer_contract", "grounded_authoring_contract"}
            or "source_review_contract" in runtime and (
                type(runtime["source_review_contract"]) is not int or runtime["source_review_contract"] not in (1, 2))
            or "source_reading_contract" in runtime and (
                type(runtime["source_reading_contract"]) is not int or runtime["source_reading_contract"] != 1)
            or runtime["package"] != package or not isinstance(runtime["code_revision"], str)
            or not _SHA256.fullmatch(runtime["code_revision"])):
        raise _error("Evidence runtime snapshot is invalid.")
    _citation_format_binding(runtime)
    _answer_retention_binding(runtime)
    _counterexample_validation_binding(runtime)
    _independent_correction_binding(runtime)
    _source_literal_binding(runtime)
    _math_notation_binding(runtime)
    _bounded_answer_binding(runtime)
    _grounded_authoring_binding(runtime)
    if "source_public_identity" in packet:
        try:
            validated_source_public_identity(packet["source_public_identity"],
                                             identity["source_id"], identity["artifact_generation"])
        except PiCompanionError:
            raise _error("Evidence public source identity is invalid.") from None
    if not isinstance(settings, dict) or set(settings) != {"model", "modes"}:
        raise _error("Evidence model snapshot is invalid.")
    model = settings["model"]
    modes = settings["modes"]
    policy = modes.get("evidence") if isinstance(modes, dict) and set(modes) == {"evidence"} else None
    if (not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9._:/-]{1,160}", model)
            or not isinstance(policy, dict) or set(policy) != _PROFILES
            or any(not isinstance(level, str) or level not in _LEVELS for level in policy.values())):
        raise _error("Evidence reasoning snapshot is invalid.")
    question = packet.get("question")
    focus = packet.get("selected_focus")
    if (not isinstance(question, str) or not question.strip() or len(question) > 8000
            or not isinstance(focus, dict) or focus.get("source_id") != identity["source_id"]):
        raise _error("Evidence request context is invalid.")
    requests = packet.get("requests")
    search_texts = packet.get("trusted_search_texts")
    search_documents = packet.get("trusted_search_documents")
    if (not isinstance(requests, list) or not 1 <= len(requests) <= 25
            or any(not isinstance(item, dict) for item in requests)
            or sum(item.get("current") is True for item in requests) != 1
            or requests[-1].get("current") is not True or requests[-1].get("text") != question
            or not isinstance(search_texts, list) or len(search_texts) > 4
            or any(not isinstance(text, str) or len(text) > 500 for text in search_texts)):
        raise _error("Evidence request search context is invalid.")
    if search_documents is not None and (
            not isinstance(search_documents, list) or len(search_documents) != len(search_texts)
            or any(not isinstance(label, str) or not re.fullmatch(r"current|other-[1-9][0-9]*|unknown", label)
                   for label in search_documents)):
        raise _error("Evidence trusted search document labels are invalid.")
    if "input_receipt" in packet and packet["input_receipt"] != receipt:
        raise _error("Evidence input receipt does not match the frozen packet.")
    packet["input_receipt"] = receipt
    # User strings are data, not runtime credentials or a filesystem instruction.
    if token and token in _encoded(packet).decode("utf-8"):
        raise _error("Evidence input contains the host connection credential.")
    if len(_encoded(packet)) > MAX_INPUT_BYTES:
        raise _error("Evidence request exceeds its safe limit.")
    return packet


def _validate_payload(payload: object, spec: dict[str, object], token: str | None) -> dict[str, object]:
    required = {"request_id", "claim_id", "status", "message", "evidence_trace"}
    if not isinstance(payload, dict) or required - set(payload) or set(payload) - required - {"additional_context"}:
        raise _error("Evidence result payload shape is invalid.")
    optional_context = payload.get("additional_context")
    payload = {key: value for key, value in payload.items() if key != "additional_context"}
    identity = spec["identity"]
    if any(payload[key] != identity[key] for key in ("request_id", "claim_id")):
        raise _binding_error("Evidence result belongs to another claim.")
    status, message, trace = payload["status"], payload["message"], payload["evidence_trace"]
    if isinstance(trace, dict) and any(trace.get(key) != identity[key] for key in ("source_id", "artifact_generation")):
        raise _binding_error("Evidence result belongs to another source or generation.")
    body_bytes = b""
    if isinstance(message, str):
        try:
            body_bytes = message.encode("utf-8")
        except UnicodeError as error:
            raise _error("Evidence result body is not valid UTF-8.") from error
    if (not isinstance(status, str) or status not in {"processed", "failed"}
            or not isinstance(message, str) or not message.strip() or len(body_bytes) > MAX_BODY_BYTES
            or not isinstance(trace, dict) or trace.get("mode") != "evidence"):
        raise _error("Evidence result identity or body is invalid.")
    _private_check(payload, token)
    if not raw_trace_is_bounded(trace):
        raise _error("Evidence result trace exceeds its safe limit.")
    for key, limit, pattern in (("selected_evidence_ids", 204, STRUCTURE_ID_RE),
                                ("citation_ids", 192, STRUCTURE_ID_RE),
                                ("visual_evidence_ids", 12, STRUCTURE_ID_RE),
                                ("external_citation_ids", 3, _EXTERNAL_ID)):
        ids = trace.get(key, [])
        if (not isinstance(ids, list) or len(ids) > limit
                or any(not isinstance(item, str) or not pattern.fullmatch(item) for item in ids)
                or len(set(ids)) != len(ids)):
            raise _error("Evidence result ids are invalid.")
    selected = set(trace.get("selected_evidence_ids", []))
    unreviewed = (trace.get("sufficiency") == "processing_failed"
                  and isinstance(trace.get("semantic_review"), dict)
                  and trace["semantic_review"].get("performed") is False)
    if (not set(trace.get("citation_ids", [])).issubset(selected)
            or not set(trace.get("visual_evidence_ids", [])).issubset(selected)
            or not unreviewed and not answer_citations_match_trace(trace, message)):
        raise _error("Evidence result citations do not match their trace.")
    external = trace.get("external_sources", [])
    if (not isinstance(external, list) or len(external) > 3
            or any(not isinstance(item, dict) or not isinstance(item.get("id"), str)
                   or not _EXTERNAL_ID.fullmatch(item["id"]) for item in external)
            or not set(trace.get("external_citation_ids", [])).issubset({item["id"] for item in external})):
        raise _error("Evidence external citations have no source provenance.")
    for key in ("claim_evidence_verified", "request_fulfillment_verified", "scope_audit_verified", "finalization_observed"):
        if key in trace and type(trace[key]) is not bool:
            raise _error("Evidence review flags are invalid.")
    sufficiency = trace.get("sufficiency")
    if not isinstance(sufficiency, str) or sufficiency not in {"sufficient", "insufficient", "processing_failed", "not_ready", "tool_unavailable"}:
        raise _error("Evidence result classification is invalid.")
    semantic = trace.get("semantic_review")
    if sufficiency in {"sufficient", "insufficient"} and status == "processed":
        if not isinstance(semantic, dict) or semantic.get("performed") is not True:
            raise _error("Evidence result claims unverified sufficiency.")
        if any(type(semantic.get(key)) is not bool for key in (
                "request_fulfilled", "requested_evidence_available", "evidence_supported", "scope_proportionate", "explanation_complete")):
            raise _error("Evidence semantic review flags are invalid.")
        if semantic["evidence_supported"] is not True:
            raise _error("Evidence reviewed delivery has negative factual support.")
    if sufficiency == "sufficient" and status != "processed":
        raise _error("Evidence failure is mislabeled as sufficient.")
    elif sufficiency == "processing_failed":
        # Retained public text is deliverable, but is neither approval nor History input.
        if (trace.get("delivery_status") == "reviewed_limited"
                or any(key in trace for key in ("delivery_receipt", "quality_notes"))
                or trace.get("request_fulfillment_verified") is True
                or trace.get("scope_audit_verified") is True or trace.get("claim_evidence_verified") is True
                or not isinstance(trace.get("semantic_review"), dict)
                or trace["semantic_review"].get("performed") is not False):
            raise _error("Evidence processing failure is mislabeled as reviewed.")
    context = normalize_additional_context(optional_context, message, trace) if status == "processed" else None
    if context is not None:
        try:
            _private_check(context, token)
        except PiExecutionError:
            context = None
    if context is not None:
        payload["additional_context"] = context
    return payload


def _hash_body(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


_SOURCE_REVIEW_AUTHORITY = object()


class _ReviewedComponents(dict):
    source_review = None


class _VerifiedSourceReview:
    __slots__ = ("_authority", "job_sha256", "component_sha256", "value_sha256", "proof_sha256", "value", "withdrawals",
                 "receipt_sha256", "citable_ids", "retain_content_eligible", "native",
                 "working_dependencies", "working_dependencies_sha256", "literal_source_bindings", "literal_source_bindings_sha256")

    def __init__(self, authority, job, native, result, citable_ids, retain_content_eligible, working_dependencies=None,
                 literal_source_bindings=None):
        if authority is not _SOURCE_REVIEW_AUTHORITY:
            raise _binding_error("Evidence effective mathematical review has no host bridge authority.")
        self._authority = authority
        self.job_sha256, self.component_sha256 = _hash_json(job), _hash_json(native)
        self.value, self.value_sha256 = result["value"], _hash_json(result["value"])
        self.withdrawals = tuple(result["withdrawn_native_negatives"])
        self.receipt_sha256, self.native = result["receipt_sha256"], native
        self.citable_ids, self.retain_content_eligible = frozenset(citable_ids), retain_content_eligible
        self.working_dependencies = working_dependencies
        self.working_dependencies_sha256 = _hash_json(working_dependencies)
        self.literal_source_bindings = literal_source_bindings
        self.literal_source_bindings_sha256 = _hash_json(literal_source_bindings)
        self.proof_sha256 = _hash_json({"receipt": self.receipt_sha256, "withdrawals": self.withdrawals,
            "citable_ids": sorted(self.citable_ids), "retain_content_eligible": self.retain_content_eligible})


def _checked_source_review(job: dict, components: dict) -> _VerifiedSourceReview | None:
    verified = getattr(components, "source_review", None)
    if verified is None:
        return None
    if (not isinstance(verified, _VerifiedSourceReview) or verified._authority is not _SOURCE_REVIEW_AUTHORITY
            or verified.job_sha256 != _hash_json(job)
            or verified.component_sha256 != _hash_json(components["math_fidelity_reviewer"])
            or verified.value_sha256 != _hash_json(verified.value)
            or verified.working_dependencies_sha256 != _hash_json(verified.working_dependencies)
            or verified.literal_source_bindings_sha256 != _hash_json(verified.literal_source_bindings)
            or verified.proof_sha256 != _hash_json({"receipt": verified.receipt_sha256, "withdrawals": verified.withdrawals,
                "citable_ids": sorted(verified.citable_ids), "retain_content_eligible": verified.retain_content_eligible})):
        raise _binding_error("Evidence effective mathematical review changed after its exact source bridge.")
    return verified


def _mathematical_value(job: dict, components: dict) -> dict:
    verified = _checked_source_review(job, components)
    return verified.value if verified is not None else components["math_fidelity_reviewer"]["value"]


def _mathematical_negative_settled(job: dict, entry: dict, statement_id: str,
                                 verified: _VerifiedSourceReview | None) -> bool:
    # Only an ephemeral result of the host-owned Node source/receipt verifier can
    # settle a negative. Stored booleans, annotations and statement-only matches cannot.
    if (not isinstance(verified, _VerifiedSourceReview) or verified._authority is not _SOURCE_REVIEW_AUTHORITY
            or verified.job_sha256 != _hash_json(job) or verified.component_sha256 != _hash_json(verified.native)
            or verified.value_sha256 != _hash_json(verified.value) or verified.receipt_sha256 is None
            or verified.proof_sha256 != _hash_json({"receipt": verified.receipt_sha256, "withdrawals": verified.withdrawals,
                "citable_ids": sorted(verified.citable_ids), "retain_content_eligible": verified.retain_content_eligible})):
        return False
    native = verified.native
    if (entry.get("role") != "math_fidelity_reviewer" or any(entry.get(key) != native.get(key)
            for key in ("answer_sha256", "input_sha256", "generation", "review_context_sha256"))):
        return False
    original = native.get("value", {}).get("claims", {}).get(statement_id)
    effective = verified.value.get("claims", {}).get(statement_id)
    if (not isinstance(original, dict) or original.get("faithful") is not False
            or original.get("negative_basis") != "contradicted" or not isinstance(effective, dict)
            or effective.get("faithful") is not True or effective.get("negative_basis") != "none"):
        return False
    for descriptor in verified.withdrawals:
        if descriptor["statement_id"] != statement_id or descriptor["canonical_row_sha256"] != _hash_json(original):
            continue
        matching = [part for part in native.get("math_partition", {}).get("accepted", [])
                    if part.get("native_submission_sha256") == descriptor["native_submission_sha256"]
                    and statement_id in part.get("raw_value", {}).get("claims", {})
                    and _hash_json(part["raw_value"]["claims"][statement_id]) == descriptor["native_row_sha256"]]
        if not matching:
            continue
        if _hash_json(entry) == verified.component_sha256:
            return True
        if (entry.get("rejected") is True and entry.get("submission_sha256") == descriptor["native_submission_sha256"]
                and entry.get("value", {}).get("claims", {}).get(statement_id)
                    == {"faithful": False, "negative_basis": "contradicted"}):
            return True
    return False


def _later_draft_veto(job: dict, body_hash: str) -> bool:
    """A whole, unreviewed draft has no certified independent subset."""
    if job.get("bounded_answer_contract") != 1:
        return False
    positions = {}
    for index, body in enumerate(job.get("bodies", [])):
        positions.setdefault(body["sha256"], index)
    if body_hash not in positions and job.get("quality") == "source_boundary_unreviewed":
        return False  # An original-source extract is not an authored draft.
    index = positions.get(body_hash, -1)
    for row in job.get("audits", []) + job.get("quality_components", []):
        other = row.get("answer_sha256")
        value = row.get("value")
        value = value if isinstance(value, dict) else {}
        math = value if row.get("role") == "math_fidelity_reviewer" else value.get("independent_math")
        math = math if isinstance(math, dict) else {}
        proofs = math.get("derivations")
        invalid = isinstance(proofs, dict) and any(isinstance(p, dict) and p.get("valid_as_written") is False
                                                  for p in proofs.values())
        if other == body_hash:
            if invalid:
                return True
            continue  # _known_negative checks same-body claim contradictions.
        if other in positions and positions[other] < index:
            continue
        claims, findings = value.get("claims"), math.get("claims")
        if (invalid or value.get("quality") in ("refusal", "unusable") or value.get("evidence_supported") is False
                or row.get("role") in ("quality_fixed_local_negative", "quality_fixed_binding_negative")
                or isinstance(claims, list) and any(isinstance(c, dict) and c.get("verdict") in ("contradicted", "unverified")
                                                  for c in claims)
                or isinstance(findings, dict) and any(isinstance(c, dict) and c.get("faithful") is False
                                                     for c in findings.values())):
            return True
    return False


def _known_negative(job: dict[str, object], body_hash: str, *, verified_math: dict | None = None,
                    verified_review: _VerifiedSourceReview | None = None) -> bool:
    literal_bindings = None
    if verified_review is not None:
        checked = _ReviewedComponents(math_fidelity_reviewer=verified_review.native)
        checked.source_review = verified_review
        literal_bindings = _checked_source_review(job, checked).literal_source_bindings
    def negative_semantic(value: object) -> bool:
        return isinstance(value, dict) and (value.get("quality") in {"refusal", "unusable"}
            or any(isinstance(claim, dict) and claim.get("verdict") == "contradicted"
                   for claim in value.get("claims", []) if isinstance(value.get("claims"), list)))

    for audit in job.get("audits", []) + job.get("quality_components", []):
        if not isinstance(audit, dict) or audit.get("answer_sha256") != body_hash:
            continue
        role, value = audit.get("role", "semantic_reviewer"), audit.get("value")
        if role == "semantic_reviewer" and negative_semantic(value):
            return True
        if role == "math_fidelity_reviewer" and isinstance(value, dict) and isinstance(value.get("claims"), dict):
            if any(not _mathematical_negative_settled(job, audit, key, verified_review)
                   and _mathematical_finding_contradicted(claim,
                       uncertainty_verified=_verified_uncertainty(audit, key, verified_math, literal_bindings))
                   for key, claim in value["claims"].items()):
                return True
    return False


def _mathematical_finding_unverified(finding: object) -> bool:
    return (isinstance(finding, dict) and finding.get("faithful") is False
            and finding.get("negative_basis") == "unverified")


def _mathematical_finding_contradicted(finding: object, *, uncertainty_verified: bool = False) -> bool:
    # Missing or malformed legacy assessment metadata retains the old veto.
    return (isinstance(finding, dict) and (finding.get("negative_basis") == "contradicted"
            or finding.get("faithful") is False
            and not (uncertainty_verified and _mathematical_finding_unverified(finding))))


def _source_facet_rows(value, literal_bindings=None):
    if isinstance(value, list):
        return value
    fields = ("referent", "relation", "quantities", "conditions")
    if (isinstance(value, dict) and set(value) == set(fields) and isinstance(literal_bindings, list)
            and all(isinstance(row, dict) and set(row) == {"answer", "binding"}
                    and (isinstance(row["binding"], str)
                         or type(row["binding"]) is int and 0 <= row["binding"] < len(literal_bindings))
                    for row in value.values())
            and any(type(row["binding"]) is int for row in value.values())):
        restored = {}
        for facet, row in value.items():
            binding = row["binding"]
            if type(binding) is int:
                binding = literal_bindings[binding]
                parts = binding.split("|")
                if len(parts) == 5 and parts[1] == "record.support_spans" and parts[2].startswith("web-"):
                    binding = "|".join(parts[:3])
            restored[facet] = {**row, "binding": binding}
        value = restored
    if (isinstance(value, dict) and set(value) == set(fields)
            and all(isinstance(row, dict) and set(row) == {"answer", "source_id", "source", "status"}
                    for row in value.values())):
        return [{"facet": facet, **value[facet]} for facet in fields]
    if (isinstance(value, dict) and set(value) == set(fields)
            and all(isinstance(row, dict) and set(row) == {"answer", "binding"}
                    and isinstance(row["binding"], str) and len(row["binding"].split("|")) == 3
                    and all(row["binding"].split("|")) for row in value.values())):
        return [{"facet": facet, "source": value[facet]["binding"].split("|")[1],
                 "answer": value[facet]["answer"], "status": value[facet]["binding"].split("|")[0],
                 "source_id": value[facet]["binding"].split("|")[2]} for facet in fields]
    if (isinstance(value, dict) and set(value) == set(fields)
            and all(isinstance(row, dict) and set(row) == {"answer", "source", "binding"}
                    and isinstance(row["binding"], str) and len(row["binding"].split("|")) == 2
                    and all(row["binding"].split("|")) for row in value.values())):
        return [{"facet": facet, "source": value[facet]["source"], "answer": value[facet]["answer"],
                 "status": value[facet]["binding"].split("|")[0],
                 "source_id": value[facet]["binding"].split("|")[1]} for facet in fields]
    return []


def _verified_uncertainty(component: dict, key: str, verified_math: dict | None, literal_bindings=None) -> bool:
    # The strict source projection must validate this component before this exception is usable.
    if (not isinstance(verified_math, dict)
            or not _mathematical_finding_unverified(verified_math.get("value", {}).get("claims", {}).get(key))
            or not _mathematical_finding_unverified(verified_math.get("review_observations", {}).get("claims", {}).get(key))):
        return False
    if _encoded(component, canonical=False) == _encoded(verified_math, canonical=False):
        return True
    if (component.get("rejected") is not True
            or any(field not in verified_math or component.get(field) != verified_math[field]
                   for field in ("answer_sha256", "input_sha256", "generation", "review_context_sha256"))
            or not isinstance(component.get("submission_sha256"), str)
            or not _SHA256.fullmatch(component["submission_sha256"])):
        return False
    if "math_partition" in verified_math:
        return any(part.get("native_submission_sha256") == component["submission_sha256"]
                   and (_mathematical_finding_unverified(part.get("raw_value", {}).get("claims", {}).get(key))
                        or part.get("raw_value", {}).get("claims", {}).get(key, {}).get("faithful") is True
                        and part["raw_value"]["claims"][key].get("negative_basis") == "none"
                        and any(isinstance(row, dict) and row.get("status") == "unverified" for row in
                            _source_facet_rows(part["raw_value"]["claims"][key].get("source_comparison", {}).get("source_meaning"), literal_bindings))
                        and not any(isinstance(row, dict) and row.get("status") == "contradicted" for row in
                            _source_facet_rows(part["raw_value"]["claims"][key].get("source_comparison", {}).get("source_meaning"), literal_bindings)))
                   for part in verified_math["math_partition"]["accepted"])
    return (verified_math.get("admitted_submission_sha256") == component["submission_sha256"]
            and verified_math["review_observations"].get("submission_sha256") == component["submission_sha256"])


def _partition_math_observation_claims(raw: dict, canonical: dict, statement_ids: list[str], literal_bindings=None) -> dict:
    result = {}
    for statement_id in statement_ids:
        native = raw.get("claims", {}).get(statement_id, {})
        if not isinstance(native, dict):
            raise _binding_error("Evidence partitioned observation has no native statement record.")
        comparison = native.get("source_comparison")
        if not isinstance(comparison, dict) or not isinstance(comparison.get("applicability_check"), dict):
            continue
        projected = {**comparison["applicability_check"]}
        facets = _source_facet_rows(comparison.get("source_meaning"), literal_bindings)
        aligned = (isinstance(facets, list) and len(facets) == 4
                   and {row.get("facet") for row in facets if isinstance(row, dict)}
                   == {"referent", "relation", "quantities", "conditions"}
                   and all(isinstance(row, dict) and row.get("status")
                           in ("supported", "derived", "unverified", "contradicted", "not_asserted") for row in facets))
        if aligned:
            projected["source_alignment"] = {"version": 1, "judgments": {
                row["facet"]: row["status"] for row in facets}}
        if "negative_basis" in native:
            admitted = canonical.get("claims", {}).get(statement_id, {})

            def valid(row):
                return (isinstance(row, dict) and (row.get("faithful") is True and row.get("negative_basis") == "none"
                        or row.get("faithful") is False and row.get("negative_basis") in ("unverified", "contradicted")))

            if (not valid(native) or not valid(admitted)
                    or (native["faithful"], native["negative_basis"]) != (admitted["faithful"], admitted["negative_basis"])
                    and not (admitted["faithful"] is False and (admitted["negative_basis"] == "contradicted"
                             or aligned and admitted["negative_basis"] == "unverified"
                             and native["negative_basis"] != "contradicted"
                             and any(row["status"] == "unverified" for row in facets)
                             and all(row["status"] != "contradicted" for row in facets)))):
                raise _binding_error("Evidence partitioned observation changed its admitted negative basis.")
            # The exact admitted JS judgment already includes domain/numeric counterexample precedence.
            projected.update(faithful=admitted["faithful"], negative_basis=admitted["negative_basis"])
        if "numeric_checks" in comparison:
            projected["numeric_checks"] = comparison["numeric_checks"]
        result[statement_id] = projected
    return result


def _last_completed_review_pair(events: object, role: str, generation: int) -> list[dict[str, object]] | None:
    tool = "docpin_submit_review" if role == "semantic_reviewer" else "docpin_submit_math_fidelity"
    if (role not in {"semantic_reviewer", "math_fidelity_reviewer"}
            or type(generation) is not int or not 0 <= generation <= 1_000_000
            or not isinstance(events, list) or not 1 <= len(events) <= 32):
        return None
    start, completed = None, None
    last_sequence = 0
    # Validate the whole logical session, including the tail after a completed submit.
    for event in events:
        if (not isinstance(event, dict) or event.get("role") != role
                or type(event.get("generation")) is not int or event["generation"] != generation
                or type(event.get("sequence")) is not int or not last_sequence < event["sequence"] <= 32
                or event.get("tool") != tool or event.get("event") not in {"tool_execution_start", "tool_execution_end"}
                or event.get("event") == "tool_execution_end" and event.get("status") not in {"complete", "error"}):
            return None
        last_sequence = event["sequence"]
        if event["event"] == "tool_execution_start":
            start = event
        elif start is not None and event["status"] == "complete":
            completed = [start, event]
    return completed


def _completed_review(events: object, role: str, generation: int) -> bool:
    return _last_completed_review_pair(events, role, generation) is not None


def _render_bound_citations(text: str, claims: object, ledger: dict[str, object], *, _parts: list | None = None, v2: bool = False) -> str:
    # Repeat the JS citation-only transform to bind public bytes to the audited body.
    parts = _projection_ranges(text) if v2 and _parts is None else _parts
    if parts is None:
        parts = []
        start = 0
        for match in re.finditer(r"\n\s*\n", text):
            if text[start:match.start()].strip():
                parts.append((start, match.start(), text[start:match.start()]))
            start = match.end()
        if text[start:].strip():
            parts.append((start, len(text), text[start:]))
    if (not isinstance(claims, list) or len(claims) != len(parts)
            or any(not isinstance(claim, dict) or type(claim.get("segment_id")) is not int for claim in claims)
            or {claim["segment_id"] for claim in claims} != set(range(len(parts)))):
        raise _error("Evidence audit segments do not bind the stored body.")
    answer = text
    citation = re.compile(r"\[((?:doc|pg|sec|txt|eq|fig|tbl|cap|ref|unk)-\d{4,8}-[0-9a-f]{8}|web-[0-9a-f]{12})\]")
    for claim in sorted(claims, key=lambda item: item["segment_id"], reverse=True):
        ids = claim.get("evidence_ids")
        if (claim.get("verdict") not in {"supported", "conditional"} or not isinstance(ids, list)
                or any(not isinstance(item, str) or item not in ledger for item in ids)):
            raise _error("Evidence audit claim has unbound or negative support.")
        _start, end, part = parts[claim["segment_id"]]
        heading = rf"{_ECMA_SPACE}*#{{1,6}}{_ECMA_SPACE}[^\n]+{_ECMA_SPACE}*" if v2 or _parts is not None else r"\s*#{1,6}\s[^\n]+\s*"
        if not re.fullmatch(heading, part):
            existing = set(citation.findall(part))
            suffix = " ".join(f"[{item}]" for item in ids if v2 or item not in existing)
            if suffix:
                answer = answer[:end] + " " + suffix + answer[end:]
    return answer


def _observed_document_ids(job: dict[str, object], identity: dict[str, object],
                           *, tool: str = "docpin_evidence") -> set[str]:
    events = job.get("native_tools", [])
    if not isinstance(events, list) or len(events) > MAX_OUTPUT_EVENTS:
        raise _error("Evidence native fetch receipts are invalid.")
    starts: set[str] = set()
    observed: set[str] = set()
    for event in events:
        if not isinstance(event, dict) or event.get("tool") != tool:
            continue
        call_id = event.get("tool_call_id")
        if not isinstance(call_id, str) or not call_id:
            continue
        if event.get("event") == "tool_execution_start":
            starts.add(call_id)
        elif event.get("event") == "tool_execution_end" and call_id in starts:
            starts.remove(call_id)
            if (event.get("status") != "complete" or event.get("source_id") != identity["source_id"]
                    or event.get("generation") != identity["artifact_generation"]):
                continue
            ids = event.get("result_ids", [])
            if (not isinstance(ids, list) or len(ids) > 204
                    or any(not isinstance(item, str) or not STRUCTURE_ID_RE.fullmatch(item) for item in ids)):
                raise _error("Evidence native fetch ids are invalid.")
            observed.update(ids)
    return observed


def _math_partition_component(component: dict, binding: dict, *, committed: bool) -> None:
    try:
        validate_math_partition(component, request_binding=binding, committed=committed)
        observations = component.get("review_observations")
        if committed and observations is not None:
            state = component["math_partition"]
            fields = {"schema_version", "aggregate_sha256", "manifest_sha256", "observations_sha256"}
            if (not isinstance(observations, dict) or type(observations.get("schema_version")) is not int
                    or observations["schema_version"] != 2
                    or observations.get("aggregate_sha256") != state["raw_assembly_sha256"]
                    or observations.get("manifest_sha256") != state["manifest_sha256"]
                    or observations.get("observations_sha256") != _hash_json({key: value for key, value in observations.items()
                        if key not in fields})):
                raise ValueError("math_partition_observations_invalid")
    except (ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError):
        raise _binding_error("Evidence partitioned math review lost its exact native lineage.") from None


def _review_component_generation(audit: dict, role: str) -> int:
    generation = audit["generation"]
    contract = audit.get("value", {}).get("citation_attribution")
    if contract is None:
        return generation
    if (not isinstance(contract, dict) or set(contract) != {
            "version", "owner", "base_generation", "semantic_component_sha256", "math_component_sha256"}
            or type(contract.get("version")) is not int or contract["version"] != 1
            or contract.get("owner") != "math_fidelity_reviewer"
            or type(contract.get("base_generation")) is not int or not 0 < contract["base_generation"] < generation
            or any(not isinstance(contract.get(key), str) or not _SHA256.fullmatch(contract[key])
                   for key in ("semantic_component_sha256", "math_component_sha256"))):
        raise _binding_error("Evidence citation attribution generation is invalid.")
    # The source bridge independently verifies the referenced native components.
    return contract["base_generation"] if role == "semantic_reviewer" else generation


def _native_review_carrier(matches: list[dict], role: str) -> dict:
    if not matches:
        raise _binding_error("Evidence independent review has no native carrier.")
    if len(matches) == 1:
        return matches[0]
    if role != "math_fidelity_reviewer":
        raise _binding_error("Evidence independent review has conflicting native carriers.")
    native_core, previous = None, None
    for component in matches:
        core = _encoded({key: value for key, value in component.items() if key != "passage_attribution"}, canonical=False)
        if native_core is None:
            native_core = core
        if core != native_core:
            raise _binding_error("Evidence independent review changed its native finding.")
        if "passage_attribution" not in component:
            if previous is not None:
                raise _binding_error("Evidence independent review removed its passage state.")
            continue
        state = component["passage_attribution"]
        if (not isinstance(state, dict)
                or set(state) != {"version", "plan_sha256", "status", "unavailable_reason", "reservations", "receipts"}
                or type(state.get("version")) is not int or state["version"] != 2
                or not isinstance(state.get("plan_sha256"), str) or not _SHA256.fullmatch(state["plan_sha256"])
                or state.get("status") not in ("pending", "complete", "unavailable")
                or not isinstance(state.get("reservations"), list) or not isinstance(state.get("receipts"), list)
                or (state["status"] == "unavailable" and (not isinstance(state.get("unavailable_reason"), str)
                    or not re.fullmatch(r"[a-z][a-z0-9_]{0,79}", state["unavailable_reason"])))
                or (state["status"] != "unavailable" and state.get("unavailable_reason") is not None)):
            raise _binding_error("Evidence independent review passage state is invalid.")
        if previous is not None and (state["plan_sha256"] != previous["plan_sha256"]
                or any(_encoded(state[key][:len(previous[key])]) != _encoded(previous[key]) for key in ("reservations", "receipts"))
                or previous["status"] != "pending" and _encoded(state) != _encoded(previous)):
            raise _binding_error("Evidence independent review rewrote its passage history.")
        previous = state
    if previous is None:
        raise _binding_error("Evidence independent review has duplicate native findings.")
    # Only append-only passage receipts may enrich one unchanged native review.
    return matches[-1]


def _reviewed_pair(job: dict[str, object], body_index: int | None = None, audit_index: int | None = None,
                   *, allow_negative: bool = False) -> tuple[dict, dict, dict]:
    bodies, audits = job.get("bodies"), job.get("audits")
    if not isinstance(bodies, list) or not bodies or not isinstance(audits, list) or not audits:
        raise _error("Evidence reviewed payload has no private body/audit pair.")
    body_index = job.get("delivery_body_index", len(bodies) - 1) if body_index is None else body_index
    audit_index = job.get("delivery_audit_index", len(audits) - 1) if audit_index is None else audit_index
    if (type(body_index) is not int or not 0 <= body_index < len(bodies)
            or type(audit_index) is not int or not 0 <= audit_index < len(audits)):
        raise _error("Evidence private delivery indexes are invalid.")
    body, audit = bodies[body_index], audits[audit_index]
    if not isinstance(body, dict) or not isinstance(body.get("text"), str) or not isinstance(audit, dict):
        raise _error("Evidence private body/audit pair is invalid.")
    body_hash = _hash_body(body["text"])
    frozen_hash = job.get("frozen_sha256")
    if (body.get("sha256") != body_hash or audit.get("answer_sha256") != body_hash
            or not isinstance(frozen_hash, str) or not _SHA256.fullmatch(frozen_hash)
            or audit.get("ledger_sha256") != frozen_hash):
        raise _binding_error("Evidence private body/ledger audit binding is invalid or negative.")
    generation, reviewed = audit.get("generation"), audit.get("value")
    components, sessions = job.get("quality_components"), audit.get("component_sessions")
    if (type(generation) is not int or not isinstance(reviewed, dict) or not isinstance(components, list)
            or not isinstance(sessions, list) or len(sessions) != 2
            or any(not isinstance(session, dict) for session in sessions)
            or {session.get("role") for session in sessions} != {"semantic_reviewer", "math_fidelity_reviewer"}
            or not isinstance(audit.get("input_sha256"), str) or not _SHA256.fullmatch(audit["input_sha256"])):
        raise _error("Evidence private independent reviews are incomplete.")
    opted_in = _counterexample_validation_binding(job)[0]
    paired = _ReviewedComponents()
    for session in sessions:
        role = session["role"]
        component_generation = _review_component_generation(audit, role)
        if (type(session.get("generation")) is not int or session["generation"] != component_generation
                or not _completed_review(session.get("events"), role, component_generation)):
            raise _error("Evidence independent review did not complete.")
        matches = [item for item in components if isinstance(item, dict) and item.get("rejected") is not True and item.get("role") == role
                   and item.get("answer_sha256") == body_hash and item.get("input_sha256") == audit["input_sha256"]
                   and item.get("events") == session["events"]]
        carrier = _native_review_carrier(matches, role)
        if carrier.get("generation") != component_generation or not _completed_review(
                carrier.get("events"), role, component_generation) or (role == "math_fidelity_reviewer"
                and not opted_in and carrier.get("value") != reviewed.get("independent_math")):
            raise _error("Evidence independent review lost its exact input/body lineage.")
        if "math_partition" in carrier:
            if role != "math_fidelity_reviewer":
                raise _binding_error("Evidence partitioned review has the wrong reviewer role.")
            _math_partition_component(carrier, _review_binding(job), committed=True)
        paired[role] = carrier
    if opted_in:
        _validate_source_review_input(job, body, audit, paired)
    if not allow_negative and _known_negative(job, body_hash, verified_review=paired.source_review):
        raise _binding_error("Evidence private body/ledger audit binding is invalid or negative.")
    return body, audit, paired


def _validate_reviewed_job(job: dict[str, object], payload: dict[str, object]) -> None:
    body, audit, _paired = _reviewed_pair(job)
    if job.get("source_review_contract") in (1, 2):
        _validate_source_review_input(job, body, audit, _paired)
        statements = set(_paired["math_fidelity_reviewer"]["statement_ids"])
        parts = _projection_parts(body["text"])
        legacy_excerpt = (not body.get("origin") and job.get("used_source_excerpt_fallback")
                          and not any(isinstance(row, dict) and row.get("phase") in ("initial", "fresh_recovery")
                                      and row.get("text") == body["text"] for row in job.get("public_emissions", [])))
        # Ordinary delivery retains the whole body, so no same-body negative may be pruned away.
        if (_projection_negatives(job, body["sha256"], len(parts), statements, verified_review=_paired.source_review)
                or body.get("origin") == "source_excerpt" or legacy_excerpt
                or any(claim.get("verdict") not in ("supported", "conditional") or claim.get("rejected_statement_ids")
                       for value in (audit["value"], _paired["semantic_reviewer"]["value"]) for claim in value["claims"])
                or any(row.get("faithful") is not True
                       for row in _mathematical_value(job, _paired)["claims"].values())
                or not any(claim.get("support_type") == "content" and claim["evidence_ids"]
                           and not re.fullmatch(rf"{_ECMA_SPACE}*#{{1,6}}{_ECMA_SPACE}[^\n]+{_ECMA_SPACE}*", parts[claim["segment_id"]])
                           for claim in audit["value"]["claims"])):
            raise _binding_error("Evidence source reviewed delivery has unresolved native factual findings.")
    _validate_blind_delivery(job, body, audit)
    body_hash = _hash_body(body["text"])
    generation, reviewed, sessions = audit["generation"], audit["value"], audit["component_sessions"]
    trace = payload["evidence_trace"]
    semantic = trace["semantic_review"]
    fallback = job.get("reviewed_pair_fallback")
    if fallback is not None:
        _validate_blind_edit_permissions(job)
    view = {**reviewed, **fallback["view"]} if fallback is not None else reviewed
    for key in ("request_fulfilled", "requested_evidence_available", "evidence_supported", "scope_proportionate", "explanation_complete"):
        if type(view.get(key)) is not bool or semantic.get(key) is not view[key]:
            raise _error("Evidence public review flags differ from the private audit.")
    if _render_bound_citations(body["text"], reviewed.get("claims"), job.get("ledger", {}),
                               v2=job.get("answer_presentation_version") == 2) != payload["message"]:
        raise _binding_error("Evidence public body differs from its audited citation rendering.")
    closure = job.get("closure")
    closed = isinstance(closure, dict) and isinstance(closure.get("audit"), dict) and closure["audit"].get("accepted") is True
    complete = (fallback is None and closed and body.get("origin") != "source_excerpt" and reviewed.get("quality") == "useful_complete"
                and reviewed.get("revision_required") is False
                and all(reviewed[key] is True for key in semantic if key != "performed"))
    if trace["sufficiency"] != ("sufficient" if complete else "insufficient"):
        raise _error("Evidence classification differs from its host audit/closure receipt.")
    semantic_session = next(session for session in sessions if session["role"] == "semantic_reviewer")
    semantic_generation = _review_component_generation(audit, "semantic_reviewer")
    public_sessions = trace.get("reviewer_sessions")
    if (not isinstance(public_sessions, list) or len(public_sessions) != 1
            or not isinstance(public_sessions[0], dict) or public_sessions[0].get("role") != "semantic_reviewer"
            or type(public_sessions[0].get("generation")) is not int or public_sessions[0]["generation"] != semantic_generation
            or public_sessions[0].get("accepted") is not complete
            or not _completed_review(public_sessions[0].get("events"), "semantic_reviewer", semantic_generation)
            or public_sessions[0].get("events") != _last_completed_review_pair(
                semantic_session["events"], "semantic_reviewer", semantic_generation)):
        raise _binding_error("Evidence public review receipt is not its exact private completed submit pair.")
    if trace["sufficiency"] == "insufficient":
        delivery = normalized_reviewed_delivery(trace)
        audit_hash = hashlib.sha256(_encoded(fallback if fallback is not None else reviewed, canonical=False)).hexdigest()
        if (delivery is None or delivery["delivery_receipt"] != {
                "draft_id": f"draft-{body_hash[:16]}", "review_id": f"review-{audit_hash[:16]}",
                "audit_receipt": audit_hash, "answer_receipt": _hash_body(payload["message"]), "reviewer_generation": semantic_generation}):
            raise _binding_error("Evidence limited delivery receipt does not bind its exact body/audit.")


def _with_research_followup(job: dict[str, object], payload: dict[str, object]) -> dict[str, object]:
    try:
        # This runs only after the existing prepared-result/source validation.
        retained = job.get("retained_public_body") or {}
        marker = None
        if payload.get("status") != "processed" or any(job.get(k) for k in ("source_integrity_lost", "binding_lost", "claim_lost")):
            return payload
        if (job.get("quality") == "answer_unreviewed" and isinstance(retained, dict)
            and retained.get("origin") in ("stored_draft", "sdk_initial", "sdk_fresh_recovery")
            and retained.get("sha256") == _hash_body(payload["message"])):
            marker = normalize_continuation({"version": 1, "origin": "authored",
                "answer_sha256": retained["sha256"], "source_id": job["source_id"],
                "generation": job["generation"]}, payload["message"], payload.get("evidence_trace"))
        elif job.get("quality") == "useful_limited" and isinstance(job.get("reviewed_content_retention"), dict):
            from research_continuation import retained_continuation
            marker = retained_continuation(job, payload, _review_binding(job))
        if marker:
            payload = {**payload, "research_continuation": marker}
        return _project_research_followup(job, payload)
    except Exception:
        # Optional navigation cannot revoke a durably validated answer or its replay.
        return payload


def _project_research_followup(job: dict[str, object], payload: dict[str, object]) -> dict[str, object]:
    """Project already validated final-review gaps, never review prose or new claims."""
    if (payload.get("status") != "processed" or job.get("terminal_projection")
            or job.get("reviewed_content_retention") or job.get("reviewed_pair_fallback")):
        return payload
    trace = payload.get("evidence_trace") or {}
    review = trace.get("semantic_review") or {}
    if (normalized_reviewed_delivery(trace) is None or review.get("performed") is not True
            or review.get("evidence_supported") is not True or review.get("scope_proportionate") is not True
            or review.get("explanation_complete") is not False):
        return payload
    bodies, audits = job["bodies"], job["audits"]
    body = bodies[job.get("delivery_body_index", len(bodies) - 1)]
    audit = audits[job.get("delivery_audit_index", len(audits) - 1)]
    if (body["sha256"] != _hash_body(body["text"]) or audit["answer_sha256"] != body["sha256"]
            or audit["ledger_sha256"] != job["frozen_sha256"]
            or _hash_json(audit["value"]) != trace["delivery_receipt"]["audit_receipt"]
            or _render_bound_citations(body["text"], audit["value"].get("claims"), job["ledger"],
                                       v2=job.get("answer_presentation_version") == 2) != payload["message"]):
        return payload
    value, items, covered = audit["value"], [], set()
    units = (job.get("plan") or {}).get("units", [])
    for unit in units:
        for task in unit.get("derivations", []):
            checked = (value.get("independent_math") or {}).get("derivations", {}).get(task["id"], {})
            if checked.get("complete") is False and type(checked.get("premises_available")) is bool:
                items.append({"kind": "derivation", "task": task["description"],
                              "availability": "available" if checked["premises_available"] else "unavailable"})
                covered.update(task.get("depends_on", []))
    for unit in units:
        for task in unit.get("obligations", []):
            checked = value.get("obligations", {}).get(task["id"], {})
            if task["id"] not in covered and checked.get("explanation") in {"partial", "absent"}:
                items.append({"kind": "evidence", "task": task["description"],
                              "availability": checked.get("availability")})
    followup = normalize_research_followup({"version": 1, "answer_sha256": _hash_body(payload["message"]),
        "source_id": trace.get("source_id"), "generation": trace.get("artifact_generation"),
        "review_sha256": (trace.get("delivery_receipt") or {}).get("audit_receipt"), "items": items[:3]},
        payload["message"], trace)
    return {**payload, "research_followup": followup} if followup else payload


def _hash_json(value: object) -> str:
    return hashlib.sha256(_encoded(value, canonical=False)).hexdigest()


def _render_blind_construction(text: str, input_sha256: str, *, native_check: bool = True) -> str:
    try:
        def native_matches(expected):
            script = '''import fs from "node:fs";
import {renderBlindConstruction} from "./extensions/blind-reconstruction-input.js";
try {process.stdout.write(JSON.stringify(renderBlindConstruction(fs.readFileSync(0, "utf8"))));}
catch {process.exitCode = 1;}'''
            environment = {key: item for key, item in os.environ.items() if key not in {"NODE_OPTIONS", "NODE_PATH"}}
            environment["UV_THREADPOOL_SIZE"] = "1"
            result = _run_readonly_verifier(script, text.encode("utf-8"), environment)
            if result.returncode != 0 or json.loads(result.stdout) != expected:
                raise ValueError

        value = json.loads(text)
        if isinstance(value, dict) and type(value.get("schema_version")) is int and value["schema_version"] == 2:
            answer = value.get("answer")
            if (set(value) != {"schema_version", "input_sha256", "answer"}
                    or value["input_sha256"] != input_sha256 or not isinstance(answer, str)
                    or not re.sub(rf"^{_ECMA_SPACE}+|{_ECMA_SPACE}+$", "", answer)
                    or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", answer)
                    or len(text.encode("utf-8")) > MAX_BODY_BYTES
                    or len(answer.encode("utf-8")) > MAX_BODY_BYTES
                    or not 1 <= len(_projection_parts(answer)) <= 96):
                raise ValueError
            if not native_check:
                return answer  # Host withdrawal is rederived by the prepared/replay permission gate.
            native_matches(answer)
            return answer
        if (not isinstance(value, dict) or set(value) != {"schema_version", "input_sha256", "arguments"}
                or type(value["schema_version"]) is not int or value["schema_version"] not in (1, 4)
                or value["input_sha256"] != input_sha256
                or not isinstance(value["arguments"], list) or not value["arguments"]):
            raise ValueError
        paragraphs = []
        for argument in value["arguments"]:
            if (not isinstance(argument, dict) or any(not isinstance(argument.get(key), list)
                    for key in ("steps", "checks", "missing_premises"))):
                raise ValueError
            fields, cells = [], []
            for key, names in (("steps", ("relation", "justification")), ("checks", ("condition", "calculation"))):
                for index, row in enumerate(argument[key]):
                    if not isinstance(row, dict):
                        raise ValueError
                    pair = [row.get(name) for name in names]
                    fields.extend(pair)
                    if value["schema_version"] == 4:
                        if key == "steps":
                            previous = row.get("previous_step_indexes")
                            if (not isinstance(previous, list) or any(type(ref) is not int
                                    or not 0 <= ref < index for ref in previous)
                                    or len(set(previous)) != len(previous)):
                                raise ValueError
                        cells.append("\n".join(pair))
            fields.extend(argument["missing_premises"])
            if (not fields or any(not isinstance(field, str) or not re.sub(rf"^{_ECMA_SPACE}+|{_ECMA_SPACE}+$", "", field)
                    or len(field.encode("utf-16-le")) // 2 > 2400
                    or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", field) for field in fields)):
                raise ValueError
            if value["schema_version"] == 4:
                paragraphs.extend([*cells, *argument["missing_premises"]])
            else:
                paragraphs.append("\n".join(fields))
        count = min(len(paragraphs), 96)
        rendered = "".join(("" if index == 0 else "\n" if index * count // len(paragraphs)
            == (index - 1) * count // len(paragraphs) else "\n\n") + paragraph
            for index, paragraph in enumerate(paragraphs))
        if len(rendered.encode("utf-8")) > MAX_BODY_BYTES or not 1 <= len(_projection_parts(rendered)) <= 96:
            raise ValueError
        if value["schema_version"] == 4 and native_check:
            native_matches(rendered)
        return rendered
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError, OSError, subprocess.SubprocessError):
        raise _binding_error("Evidence blind construction render changed its exact public strings.") from None


def _review_binding(job: dict[str, object]) -> dict[str, object]:
    binding = {"request_id": job["request_id"], "claim_sha256": _hash_body(job["claim_id"]),
               **{key: job[key] for key in ("source_id", "generation", "input_receipt", "code_sha256", "model", "package")}}
    if _source_literal_binding(job)[0]:
        binding["source_literal_contract"] = 1
    if _independent_correction_binding(job)[0]:
        binding["independent_correction_contract"] = 1
    if _counterexample_validation_binding(job)[0]:
        try:
            revision = hashlib.sha256((ROOT / "extensions/math-counterexample-validation.js").read_bytes()).hexdigest()
        except OSError:
            raise _binding_error("Evidence counterexample producer revision is unavailable.") from None
        binding["counterexample_validation"] = {"contract": "docpin-counterexample-literal-v1",
            "producer_revision": revision, "extra_fresh_reviews": 1}
    if _math_notation_binding(job)[0]:
        binding["math_notation_contract"] = 1
    return binding


def _validate_blind_edit_plan(job: dict, state: dict, audit: dict, components: dict) -> str | None:
    plan = state.get("edit_plan")
    fields = {"version", "offset_unit", "parent_sha256", "proposal_sha256", "review", "merge_plan_sha256",
              "history", "targets", "immutable_positive_statement_ids", "application_order", "sha256"}
    history = plan.get("history") if isinstance(plan, dict) else None
    if (not isinstance(plan, dict) or set(plan) != fields or type(plan["version"]) is not int or plan["version"] != 1
            or plan["offset_unit"] != "utf16_code_units" or plan["parent_sha256"] != state["rendered"]["sha256"]
            or plan["proposal_sha256"] != state["proposal"]["sha256"] or plan["review"] != state["rendered_review"]
            or plan["merge_plan_sha256"] != state["merge_plan_sha256"]
            or plan["sha256"] != _hash_json({key: value for key, value in plan.items() if key != "sha256"})
            or not isinstance(history, dict) or set(history) != {
                "audit_count", "component_count", "audits_sha256", "components_sha256"}
            or type(history["audit_count"]) is not int or not 1 <= history["audit_count"] <= len(job["audits"])
            or type(history["component_count"]) is not int
            or not 1 <= history["component_count"] <= len(job["quality_components"])):
        raise _binding_error("Evidence blind edit plan shape or parent/review binding changed.")
    audits = job["audits"][:history["audit_count"]]
    retained = job["quality_components"][:history["component_count"]]
    if (history["audits_sha256"] != _hash_json(audits) or history["components_sha256"] != _hash_json(retained)
            or audits[-1] != audit or any(component not in retained for component in components.values())
            or any(not isinstance(row, dict) or "generation" in row and (
                type(row["generation"]) is not int or row["generation"] <= audit["generation"])
                for row in job["audits"][history["audit_count"]:] + job["quality_components"][history["component_count"]:])):
        raise _binding_error("Evidence blind edit plan lost its complete native B review prefix.")
    statements = components["math_fidelity_reviewer"].get("statement_ids")
    immutable = plan["immutable_positive_statement_ids"]
    if (not isinstance(statements, list) or not 1 <= len(statements) <= 256
            or not _projection_refs(statements, statements)
            or any(not re.fullmatch(r"(?:0|[1-9][0-9]*):(?:0|[1-9][0-9]*)", key) for key in statements)
            or not _projection_refs(immutable, statements)):
        raise _binding_error("Evidence blind edit plan changed original literal identities.")
    native, mathematical = components["semantic_reviewer"]["value"], _mathematical_value(job, components)
    for key in immutable:
        segment = int(key.split(":")[0])
        claim = next((row for row in native.get("claims", [])
                      if isinstance(row, dict) and row.get("segment_id") == segment), {})
        rejected = claim.get("rejected_statement_ids")
        # Exact negative scope freezes sibling bytes; it does not approve their content.
        scoped_sibling = (job.get("source_literal_contract") == 1
            and job.get("independent_correction_contract") == 1
            and state.get("version") == 3 and state.get("independent_correction", {}).get("version") == 7
            and claim.get("verdict") in ("contradicted", "unverified")
            and isinstance(rejected, list) and bool(rejected) and _projection_refs(rejected, statements)
            and all(int(item.split(":")[0]) == segment for item in rejected) and key not in rejected
            and not any(row.get("role") == "math_fidelity_reviewer"
                        and row.get("answer_sha256") == audit["answer_sha256"]
                        and row.get("input_sha256") == audit["input_sha256"]
                        and isinstance(row.get("value"), dict)
                        and row["value"].get("claims", {}).get(key, {}).get("faithful") is False
                        for row in retained))
        if (claim.get("verdict") not in ("supported", "conditional") and not scoped_sibling
                or mathematical.get("claims", {}).get(key, {}).get("faithful") is not True):
            raise _binding_error("Evidence blind edit plan invented a protected positive literal.")
    body = state["rendered"]["text"]
    positions, units = {0: 0}, 0
    for index, character in enumerate(body):
        units += 2 if ord(character) > 0xFFFF else 1
        positions[units] = index + 1
    parts = _projection_ranges(body)
    targets = plan["targets"]
    if not isinstance(targets, list) or not 1 <= len(targets) <= 96:
        raise _binding_error("Evidence blind edit plan has no bounded targets.")
    by_id = {}
    for target in targets:
        if (not isinstance(target, dict) or set(target) != {
                "target_id", "kind", "segment_id", "statement_id", "start", "end", "text_sha256"}
                or not isinstance(target["target_id"], str) or not 1 <= len(target["target_id"]) <= 180
                or target["target_id"] in by_id or target["kind"] not in ("replace", "insert_after")
                or target["segment_id"] is not None and type(target["segment_id"]) is not int
                or target["statement_id"] is not None and not isinstance(target["statement_id"], str)
                or type(target["start"]) is not int or type(target["end"]) is not int
                or target["start"] not in positions or target["end"] not in positions or target["start"] > target["end"]):
            raise _binding_error("Evidence blind edit plan has invalid UTF16 boundaries or duplicate targets.")
        key, kind = target["target_id"], target["kind"]
        start, end = positions[target["start"]], positions[target["end"]]
        segment = target["segment_id"]
        part = parts[segment] if type(segment) is int and 0 <= segment < len(parts) else None
        if target["text_sha256"] != _hash_body(body[start:end]):
            raise _binding_error("Evidence blind edit plan changed its exact original target text.")
        if kind == "insert_after":
            valid = (re.fullmatch(r"insert:[A-Za-z0-9._:-]+", key) and part is not None
                     and start == end == part[1] and target["statement_id"] is None)
        elif key == "answer":
            valid = (start == 0 and end == len(body) and target["statement_id"] is None
                     and (segment == 0 if len(parts) == 1 else segment is None) and not immutable)
        elif re.fullmatch(r"segment-(?:0|[1-9][0-9]*)", key):
            valid = (part is not None and key == f"segment-{segment}" and (start, end) == part[:2]
                     and target["statement_id"] is None and not any(int(item.split(":")[0]) == segment for item in immutable))
        else:
            valid = (key in statements and target["statement_id"] == key and key not in immutable and part is not None
                     and segment == int(key.split(":")[0]) and part[0] <= start < end <= part[1])
        if not valid:
            raise _binding_error("Evidence blind edit plan targets an unknown operation or protected literal.")
        by_id[key] = target
    if any(left["end"] > right["start"] and right["end"] > left["start"]
           for index, left in enumerate(targets) for right in targets[index + 1:]):
        raise _binding_error("Evidence blind edit plan ranges overlap.")
    order = plan["application_order"]
    if (not _projection_refs(order, by_id) or len(order) != len(by_id)
            or [(by_id[key]["start"], by_id[key]["end"]) for key in order]
                != sorted(((row["start"], row["end"]) for row in targets), reverse=True)):
        raise _binding_error("Evidence blind edit plan application order changed.")
    if state.get("assembly") is None:
        return None
    patches = state.get("patches")
    if (not isinstance(patches, dict) or set(patches) != {"patches"} or not isinstance(patches["patches"], list)
            or len(patches["patches"]) != len(targets) or any(not isinstance(row, dict) or set(row) != {"target_id", "replacement"}
                or not isinstance(row["target_id"], str) or row["target_id"] not in by_id
                or not isinstance(row["replacement"], str) or not re.sub(rf"^{_ECMA_SPACE}+|{_ECMA_SPACE}+$", "", row["replacement"])
                or len(row["replacement"].encode("utf-8")) > MAX_BODY_BYTES for row in patches["patches"])
            or len({row["target_id"] for row in patches["patches"]}) != len(targets)):
        raise _binding_error("Evidence blind edit plan patches changed their exact target set.")
    replacements = {row["target_id"]: row["replacement"] for row in patches["patches"]}
    result = body
    for key in order:
        target = by_id[key]
        result = result[:positions[target["start"]]] + ("\n\n" if target["kind"] == "insert_after" else "") \
            + replacements[key] + result[positions[target["end"]]:]
    return result


def _validate_blind_edit_permissions(job: dict) -> None:
    # Reuse the existing exact planner/Intl boundary only for prepared C or replay, not streaming checkpoints.
    script = '''import fs from "node:fs";
globalThis.fetch = () => {throw Error("blind_permission_network_forbidden");};
try {
  const runtime = await import("./scripts/pi_evidence_answer.mjs");
  const job = JSON.parse(fs.readFileSync(0,"utf8"));
  runtime.blindReconstructionState(job);
  if (job.reviewed_pair_fallback) runtime.validateReviewedPairFallback(job);
  if (job.fresh_recovery?.negative_projection) {
    if (typeof runtime.validatePostCorrectionProjection !== "function") throw Error("projection_validator_missing");
    runtime.validatePostCorrectionProjection(job);
  }
  process.stdout.write("verified\\n");
} catch {process.exitCode = 1;}'''
    environment = {key: value for key, value in os.environ.items() if key not in {"NODE_OPTIONS", "NODE_PATH"}}
    environment["UV_THREADPOOL_SIZE"] = "1"
    result = _run_readonly_verifier(script, _encoded(job, canonical=False), environment)
    if result.returncode != 0 or result.stdout != b"verified\n":
        raise _binding_error("Evidence blind edit permissions differ from the exact native review/source plan.")


def _independent_partial_review_challenge(job: dict, state: dict) -> dict | None:
    rendered = state.get("rendered")
    generation = state.get("rendered_review_generation")
    if state.get("rendered_review") is not None or rendered is None or type(generation) is not int:
        return None
    binding = _review_binding(job)
    source = state.get("binding", {})
    body = rendered.get("text") if isinstance(rendered, dict) else None
    if (not isinstance(body, str) or rendered.get("sha256") != _hash_body(body)
            or source.get("ledger_sha256") != job.get("frozen_sha256")
            or job.get("frozen_sha256") != _hash_json({"ledger": job.get("ledger", {}), "visuals": job.get("visuals", [])})
            or _encoded(source.get("request_binding"), canonical=False) != _encoded(binding, canonical=False)):
        raise _binding_error("Evidence partial correction changed its exact body/source/request binding.")
    parts = _projection_ranges(body)
    # Streaming mirrors native input references; prepared delivery/replay recomputes qualityInputs in JS.
    retained = (state.get("independent_correction") or {}).get("challenge")
    input_hash = retained.get("input_sha256") if isinstance(retained, dict) else None
    rows = [row for row in job.get("quality_components", []) if isinstance(row, dict)
            and not row.get("rejected") and row.get("role") == "semantic_reviewer"
            and type(row.get("generation")) is int and row["generation"] == generation
            and row.get("answer_sha256") == rendered["sha256"]
            and (input_hash is None or row.get("input_sha256") == input_hash)
            and _encoded(row.get("request_binding"), canonical=False) == _encoded(binding, canonical=False)]
    if len(rows) > 1:
        raise _binding_error("Evidence partial correction has ambiguous native semantic context.")
    component = rows[0] if rows else None
    claims = component.get("value", {}).get("claims") if component and isinstance(component.get("value"), dict) else []
    events = component.get("events") if component else None
    if component and (any(not isinstance(component.get(key), str) or not _SHA256.fullmatch(component[key])
            for key in ("input_sha256", "review_context_sha256"))
            or not _completed_review(events, "semantic_reviewer", generation)
            or events[-1].get("event") != "tool_execution_end" or events[-1].get("status") != "complete"
            or not isinstance(claims, list) or len(claims) != len(parts)
            or any(not isinstance(claim, dict) or type(claim.get("segment_id")) is not int
                   or claim["segment_id"] != index for index, claim in enumerate(claims))):
        raise _binding_error("Evidence partial correction lost its completed native semantic paragraph context.")
    partitions = [row for row in job.get("quality_components", []) if isinstance(row, dict)
                  and row.get("role") == "quality_math_partition_state"
                  and type(row.get("generation")) is int and row["generation"] == generation
                  and row.get("answer_sha256") == rendered["sha256"]
                  and (input_hash is None or row.get("input_sha256") == input_hash)
                  and (component is None or all(row.get(key) == component[key] for key in (
                      "input_sha256", "review_context_sha256")))
                  and _encoded(row.get("request_binding"), canonical=False) == _encoded(binding, canonical=False)]
    if len(partitions) > 1:
        raise _binding_error("Evidence partial correction has ambiguous native math context.")
    if component is None and not partitions:
        return None
    context = component or partitions[0]
    if any(not isinstance(context.get(key), str) or not _SHA256.fullmatch(context[key])
           for key in ("input_sha256", "review_context_sha256")):
        raise _binding_error("Evidence partial correction has an invalid native input/context reference.")
    result = {"version": 3, "source_sha256": source["reconstruction_source_sha256"],
              "answer_sha256": rendered["sha256"], "input_sha256": context["input_sha256"], "generation": generation,
              "semantic_component_sha256": _hash_json(component) if component else None,
              "review_context_sha256": context["review_context_sha256"], "items": []}

    def bounded(text, reason):
        return (isinstance(text, str) and isinstance(reason, str)
                and re.fullmatch(rf"{_ECMA_SPACE}*", reason) is None
                and len(reason.encode("utf-16-le")) // 2 <= 600
                and len(reason.encode("utf-8")) <= 2400 and len(text.encode("utf-8")) <= 4096)

    def append(item):
        try:
            _private_check(item, None)
        except PiExecutionError:
            return True  # Private observations are omitted, never truncated into an admissible task.
        candidate = {**result, "items": result["items"] + [item]}
        if len(result["items"]) == 8 or len(_encoded({**candidate, "sha256": "0" * 64}, canonical=False)) > 12000:
            return False
        result["items"].append(item)
        return True

    if partitions:
        partition = partitions[0]
        _math_partition_component(partition, binding, committed=False)
        native = partition["math_partition"]
        for receipt in native["accepted"]:
            for key in ("raw_value", "value"):
                if len(_encoded(receipt[key], canonical=False)) > 512 * 1024:
                    raise _binding_error("Evidence partial correction exceeds its native phase bound.")
                _private_check(receipt[key], None)
        result["math_partition_sha256"] = _hash_json(partition)
        result["math_manifest_sha256"] = native["manifest_sha256"]
        negatives = {}
        for receipt in native["accepted"]:
            for key, row in receipt["raw_value"].get("claims", {}).items():
                if key in receipt["phase"]["claim_keys"] and isinstance(row, dict) and row.get("faithful") is False:
                    negatives[key] = row
        for key, row in negatives.items():
            match = re.fullmatch(r"(0|[1-9][0-9]*):(?:0|[1-9][0-9]*)", key)
            comparison = row.get("source_comparison")
            if match is None or int(match[1]) >= len(parts) or not isinstance(comparison, dict):
                continue
            segment = int(match[1])
            text, issue = comparison.get("literal_assertion"), row.get("issue")
            if (comparison.get("statement_id") != key or not bounded(text, issue)
                    or not text or text not in parts[segment][2]):
                continue
            item = {"id": f"m{key}", "kind": "claim_check", "segment_id": segment, "task": issue, "assertion": text}
            if isinstance(comparison.get("applicability_check"), dict):
                item["source_check"] = comparison["applicability_check"]
            if not append(item):
                break
    obligations = {row["id"] for unit in (job.get("plan") or {}).get("units", [])
                   for row in unit.get("obligations", [])}
    for claim in claims:
        if claim.get("verdict") != "contradicted" or claim.get("support_type") != "content":
            continue
        segment = claim["segment_id"]
        text, reason = parts[segment][2], claim.get("reason")
        evidence, targets = claim.get("evidence_ids"), claim.get("obligation_ids")
        if (not bounded(text, reason) or not isinstance(evidence, list)
                or any(not isinstance(key, str) or key not in job.get("ledger", {}) for key in evidence)
                or not isinstance(targets, list) or any(not isinstance(key, str) or key not in obligations for key in targets)):
            continue
        if not append({"id": f"n{segment}", "kind": "claim_check", "segment_id": segment,
                       "task": reason, "assertion": text, "evidence_ids": list(evidence), "obligation_ids": list(targets)}):
            break
    return {**result, "sha256": _hash_json(result)} if result["items"] else None


def _independent_correction_challenge(job: dict, state: dict) -> dict | None:
    review = state.get("rendered_review")
    retain_findings = state.get("independent_correction", {}).get("version") == 4
    if review is None:
        return _independent_partial_review_challenge(job, state) if retain_findings else None
    semantic_work = state.get("independent_correction", {}).get("version") in (3, 4)
    native_rows = [row for row in job.get("quality_components", []) if isinstance(row, dict)
                   and row.get("role") == "math_fidelity_reviewer" and row.get("rejected") is not True
                   and row.get("generation") == review.get("generation")
                   and row.get("answer_sha256") == review.get("answer_sha256")
                   and row.get("input_sha256") == review.get("input_sha256")]
    has_observations = any("review_observations" in row for row in native_rows)
    if (semantic_work and not native_rows) or (not semantic_work and not has_observations):
        return None
    body_index = next((index for index, row in enumerate(job.get("bodies", []))
                       if row.get("sha256") == review.get("answer_sha256")
                       and row.get("phase") == "fresh_recovery"), None)
    audit_index = next((index for index, row in enumerate(job.get("audits", []))
                       if row.get("generation") == review.get("generation")
                       and row.get("answer_sha256") == review.get("answer_sha256")
                       and row.get("input_sha256") == review.get("input_sha256")
                       and _hash_json(row.get("value")) == review.get("audit_sha256")), None)
    if body_index is None or audit_index is None:
        raise _binding_error("Evidence correction challenge lost its exact construction review.")
    _body, audit, components = _reviewed_pair(job, body_index, audit_index, allow_negative=True)
    mathematical = components["math_fidelity_reviewer"]
    observations = mathematical.get("review_observations")
    binding = _review_binding(job)
    context = components["semantic_reviewer"].get("review_context_sha256")
    if (audit.get("request_binding") != binding
            or not isinstance(context, str) or not _SHA256.fullmatch(context)
            or any(row.get("request_binding") != binding or type(row.get("generation")) is not int
                   or row["generation"] != review["generation"] or row.get("review_context_sha256") != context
                   for row in components.values())
            or has_observations and not isinstance(observations, dict)):
        raise _binding_error("Evidence correction challenge changed its native review context.")
    if not has_observations:
        observations = {"claims": {}, "derivations": {}}
    elif "math_partition" in mathematical:
        if "submission_sha256" in observations:
            raise _binding_error("Evidence partitioned challenge cannot substitute a legacy observation receipt.")
        _math_partition_component(mathematical, binding, committed=True)
    elif (type(observations.get("schema_version")) is not int or observations["schema_version"] != 1
            or "aggregate_sha256" in observations or "manifest_sha256" in observations
            or not isinstance(mathematical.get("admitted_submission_sha256"), str)
            or not _SHA256.fullmatch(mathematical["admitted_submission_sha256"])
            or observations.get("submission_sha256") != mathematical["admitted_submission_sha256"]
            or observations.get("observations_sha256") != _hash_json({key: value for key, value in observations.items()
                if key not in ("schema_version", "submission_sha256", "observations_sha256")})):
        raise _binding_error("Evidence correction challenge changed its admitted native observations.")
    statement_ids = mathematical.get("statement_ids")
    if (not isinstance(statement_ids, list) or any(not isinstance(item, str) for item in statement_ids)
            or len(set(statement_ids)) != len(statement_ids)
            or set(statement_ids) != set(mathematical.get("value", {}).get("claims", {}))
            or any(not re.fullmatch(r"(?:0|[1-9][0-9]*):(?:0|[1-9][0-9]*)", item) for item in statement_ids)
            or statement_ids != sorted(statement_ids, key=lambda item: tuple(map(int, item.split(":"))))):
        raise _binding_error("Evidence correction challenge changed its native statement identities.")
    if has_observations and "math_partition" in mathematical:
        partition = mathematical["math_partition"]
        raw = _math_partition_assemble(partition["frame"], partition["accepted"])
        verified = _checked_source_review(job, components)
        projected_claims = _partition_math_observation_claims(raw, mathematical["value"], statement_ids,
            verified.literal_source_bindings if verified is not None else None)
        projected_derivations = {}
        for derivation_id, row in raw.get("derivations", {}).items():
            steps = row.get("derivation_check")
            if not isinstance(steps, list):
                continue
            restored = []
            for step in steps:
                if isinstance(step, dict) and "statement_refs" in step:
                    refs = step["statement_refs"]
                    if (not isinstance(refs, list) or any(type(ref) is not int or not 0 <= ref < len(statement_ids)
                                                         for ref in refs)):
                        raise _binding_error("Evidence correction challenge changed native step ordinals.")
                    restored.append({key: value for key, value in step.items() if key != "statement_refs"}
                                    | {"statement_ids": [statement_ids[ref] for ref in refs]})
                else:
                    restored.append(step)
            projected_derivations[derivation_id] = restored
        if (_hash_json(raw) != partition["raw_assembly_sha256"]
                or _encoded(projected_claims) != _encoded(observations.get("claims"))
                or _encoded(projected_derivations) != _encoded(observations.get("derivations"))):
            raise _binding_error("Evidence correction challenge observations differ from their native partition projection.")
    result = {"version": 4 if retain_findings else 2 if semantic_work else 1,
              "source_sha256": state["binding"]["reconstruction_source_sha256"],
              "review": {key: review[key] for key in ("generation", "answer_sha256", "input_sha256", "audit_sha256")},
              "math_component_sha256": _hash_json(mathematical)}
    if semantic_work:
        result["semantic_component_sha256"] = _hash_json(components["semantic_reviewer"])
    result["items"] = []

    budget_full = False

    def append(item):
        nonlocal budget_full
        if budget_full or len(result["items"]) >= 8:
            return
        try:
            if any(not isinstance(value, str) or not re.sub(rf"^{_ECMA_SPACE}+|{_ECMA_SPACE}+$", "", value)
                   or len(value.encode("utf-8")) > (2400 if item.get("kind") == "obligation" and key == "task" else 1000)
                   or item.get("kind") == "obligation" and key == "task"
                       and len(value.encode("utf-16-le")) // 2 > 600
                   for key, value in item.items()):
                return
            _private_check(item, None)
            candidate = {**result, "items": result["items"] + [item]}
            if len(_encoded({**candidate, "sha256": _hash_json(candidate)}, canonical=False)) <= 12000:
                result["items"].append(item)
            else:
                budget_full = True
        except (PiExecutionError, UnicodeError):
            return  # Do not truncate an oversized or private mathematical challenge.

    def bounded(value):
        try:
            if (not isinstance(value, str) or re.fullmatch(rf"{_ECMA_SPACE}*", value)
                    or len(value.encode("utf-8")) > 1000):
                return False
            _private_check(value, None)
            return True
        except (PiExecutionError, UnicodeError):
            return False

    if retain_findings:
        parts = _projection_ranges(state["rendered"]["text"])
        challenge = state["independent_correction"].get("challenge")
        retained = challenge.get("items", []) if isinstance(challenge, dict) else []
        if not isinstance(retained, list):
            raise _binding_error("Evidence correction finding references are malformed.")
        native = (_math_partition_assemble(mathematical["math_partition"]["frame"], mathematical["math_partition"]["accepted"])
                  if "math_partition" in mathematical else mathematical["value"])
        for key in statement_ids:
            row = _mathematical_value(job, components)["claims"][key]
            if not isinstance(row, dict) or row.get("faithful") is not False or not bounded(row.get("issue")):
                continue
            segment = int(key.split(":")[0])
            comparison = native.get("claims", {}).get(key, {}).get("source_comparison", {})
            # The terminal JS gate verifies exact Intl statement boundaries, not just this paragraph reference.
            text = next((item.get("assertion") for item in retained
                         if isinstance(item, dict) and item.get("id") == f"m{key}"), None)
            if text is None:
                text = comparison.get("literal_assertion") if isinstance(comparison, dict) else None
            if text is None and sum(item.split(":")[0] == str(segment) for item in statement_ids) == 1 and segment < len(parts):
                text = parts[segment][2]
            if not bounded(text):
                continue
            if not 0 <= segment < len(parts) or text not in parts[segment][2]:
                raise _binding_error("Evidence correction finding changed its exact paragraph reference.")
            append({"id": f"m{key}", "kind": "claim_check", "task": row["issue"], "assertion": text})

    tasks = [task for unit in (job.get("plan") or {}).get("units", []) for task in unit.get("derivations", [])]
    derivations, claims = observations.get("derivations", {}), observations.get("claims", {})
    if not isinstance(derivations, dict) or not isinstance(claims, dict):
        raise _binding_error("Evidence correction challenge observations are malformed.")
    for task_index, task in enumerate(tasks):
        if not isinstance(task, dict) or not isinstance(task.get("id"), str):
            raise _binding_error("Evidence correction challenge has no immutable derivation identity.")
        steps = derivations.get(task["id"], [])
        if not isinstance(steps, list):
            raise _binding_error("Evidence correction challenge derivation observations are malformed.")
        for step_index, step in enumerate(steps):
            if isinstance(step, dict) and step.get("status") in ("missing", "asserted_only"):
                item = {"id": f"d{task_index}-s{step_index}", "kind": "derivation",
                        "derivation_id": task["id"], "task": step.get("required_step")}
                if retain_findings:
                    item["status"] = step["status"]
                    row = mathematical["value"].get("derivations", {}).get(task["id"])
                    finding = row.get("issue") if isinstance(row, dict) else None
                    if bounded(finding):
                        item["finding"] = finding
                append(item)
    for statement_id in statement_ids:
        if _mathematical_negative_settled(job, mathematical, statement_id, getattr(components, "source_review", None)):
            continue
        claim = claims.get(statement_id, {})
        if not isinstance(claim, dict) or not isinstance(claim.get("cases", []), list):
            raise _binding_error("Evidence correction challenge domain observations are malformed.")
        for case_index, case in enumerate(claim.get("cases", [])):
            if isinstance(case, dict) and case.get("claim_holds") is False:
                append({"id": f"c{statement_id}-{case_index}", "kind": "domain",
                        "task": "Check the valid source domain and boundary case.",
                        "source_domain": claim.get("source_domain"),
                        "substitution": case.get("substitution"), "result": case.get("result")})
    if semantic_work:
        obligations = [row for unit in (job.get("plan") or {}).get("units", [])
                       for row in unit.get("obligations", [])]
        rows = components["semantic_reviewer"].get("value", {}).get("obligations", {})
        if not isinstance(rows, dict):
            raise _binding_error("Evidence correction challenge obligation observations are malformed.")
        for index, obligation in enumerate(obligations):
            if not isinstance(obligation, dict) or not isinstance(obligation.get("id"), str):
                raise _binding_error("Evidence correction challenge has no immutable obligation identity.")
            row = rows.get(obligation["id"])
            if (isinstance(row, dict) and row.get("availability") == "available"
                    and row.get("explanation") in ("partial", "absent")):
                append({"id": f"o{index}", "kind": "obligation", "obligation_id": obligation["id"],
                        "task": row.get("issue")})
    return {**result, "sha256": _hash_json(result)} if result["items"] else None


def _post_correction_citation(job: dict, stage: dict) -> dict | None:
    relink = job.get("citation_relink")
    if relink is None:
        return None
    keys = {"status", "answer_sha256", "base_generation", "generation",
            "semantic_component_sha256", "math_component_sha256"}
    review = stage.get("review")
    if (stage.get("status") != "reviewed" or not isinstance(review, dict)
            or not isinstance(relink, dict) or set(relink) != keys
            or relink.get("status") not in {"reserved", "dispatched", "reviewed"}
            or type(relink.get("base_generation")) is not int
            or type(relink.get("generation")) is not int
            or relink["base_generation"] != stage["generation"]
            or relink["generation"] != stage["generation"] + 1
            or relink.get("answer_sha256") != stage["candidate"]["sha256"]
            or type(job.get("review_attempt_count")) is not int
            or job["review_attempt_count"] != (stage["generation"] if relink["status"] == "reserved"
                                              else relink["generation"])):
        raise _binding_error("Evidence post-correction citation reservation is invalid.")
    if any(not isinstance(row, dict) or type(row.get("generation")) is not int
           for key in ("audits", "quality_components") for row in job[key]):
        raise _binding_error("Evidence post-correction citation has malformed review history.")
    # New citation negatives cannot rewrite the immutable original D proof.
    base = {**job, **{key: [row for row in job[key] if isinstance(row, dict)
                            and type(row.get("generation")) is int and row["generation"] <= stage["generation"]]
                     for key in ("audits", "quality_components")}}
    bodies = [index for index, row in enumerate(job["bodies"]) if row.get("sha256") == relink["answer_sha256"]]
    audits = [index for index, row in enumerate(base["audits"]) if row.get("generation") == review.get("generation")
              and row.get("answer_sha256") == relink["answer_sha256"]
              and row.get("input_sha256") == review.get("input_sha256")
              and _hash_json(row.get("value")) == review.get("audit_sha256")]
    if len(bodies) != 1 or len(audits) != 1:
        raise _binding_error("Evidence post-correction citation lost its original D review.")
    body, original, pair = _reviewed_pair(base, bodies[0], audits[0], allow_negative=True)
    _validate_source_review_input(base, body, original, pair)
    semantic, mathematical = pair["semantic_reviewer"], pair["math_fidelity_reviewer"]
    if (original["generation"] != stage["generation"] or original["value"].get("citation_attribution") is not None
            or not original["value"].get("citation_rejected_statement_ids")
            or any(_hash_json(pair[role]) != relink[key] for role, key in (
                ("semantic_reviewer", "semantic_component_sha256"), ("math_fidelity_reviewer", "math_component_sha256")))
            or not semantic["value"].get("claims")
            or any(not isinstance(row, dict) or row.get("verdict") not in {"supported", "conditional"}
                   or row.get("rejected_statement_ids")
                   for row in semantic["value"]["claims"])
            or not isinstance(mathematical["value"].get("claims"), dict) or not mathematical["value"]["claims"]
            or any(not isinstance(row, dict) or row.get("faithful") is not True
                   for row in mathematical["value"]["claims"].values())):
        raise _binding_error("Evidence post-correction citation has no positive original D factual pair.")
    binding, context = _review_binding(job), mathematical["review_context_sha256"]
    if (original.get("request_binding") != binding or original.get("ledger_sha256") != job["frozen_sha256"]
            or any(row.get("request_binding") != binding or row.get("generation") != stage["generation"]
                   or row.get("review_context_sha256") != context for row in pair.values())):
        raise _binding_error("Evidence post-correction citation changed its original D context.")
    contract = {"version": 1, "owner": "math_fidelity_reviewer", "base_generation": stage["generation"],
                **{key: relink[key] for key in ("semantic_component_sha256", "math_component_sha256")}}
    extra_audits = [row for row in job["audits"] if row.get("generation") == relink["generation"]]
    extra_components = [row for row in job["quality_components"] if row.get("generation") == relink["generation"]]
    if (len(extra_audits) > 1 or relink["status"] == "reserved" and (extra_audits or extra_components)
            or relink["status"] == "reviewed" and len(extra_audits) != 1):
        raise _binding_error("Evidence post-correction citation exceeds its single receipt.")
    counts = {}
    for row in extra_components:
        role = row.get("role")
        if (type(row.get("generation")) is not int or row.get("answer_sha256") != body["sha256"]
                or row.get("input_sha256") != original["input_sha256"]
                or role not in {"math_fidelity_reviewer", "quality_math_partition_state", "quality_review_guidance",
                                "quality_validation_diagnostic"}
                or "review_context_sha256" in row and row["review_context_sha256"] != context
                or "request_binding" in row and row["request_binding"] != binding
                or role == "quality_validation_diagnostic" and row.get("reviewer_role") != "math_fidelity_reviewer"):
            raise _binding_error("Evidence post-correction citation added an unrelated review record.")
        if role in {"math_fidelity_reviewer", "quality_math_partition_state"}:
            if row.get("review_context_sha256") != context:
                raise _binding_error("Evidence post-correction citation changed its math context.")
            if "math_partition" in row:
                _math_partition_component(row, binding, committed=role == "math_fidelity_reviewer")
            if role == "quality_math_partition_state" or row.get("rejected") is not True:
                counts[role] = counts.get(role, 0) + 1
                if (counts[role] > 1 or row.get("request_binding") != binding
                        or role == "math_fidelity_reviewer" and (row.get("citation_attribution") != contract
                            or row.get("source_claim_groups_sha256") != mathematical.get("source_claim_groups_sha256"))):
                    raise _binding_error("Evidence post-correction citation duplicated or unbound its math review.")
    for extra in extra_audits:
        if (type(extra.get("generation")) is not int or extra.get("answer_sha256") != body["sha256"]
                or extra.get("input_sha256") != original["input_sha256"]
                or extra.get("request_binding") != binding or extra.get("ledger_sha256") != job["frozen_sha256"]
                or not isinstance(extra.get("value"), dict)
                or extra.get("value", {}).get("citation_attribution") != contract):
            raise _binding_error("Evidence post-correction citation receipt changed its D binding.")
        checked_body, checked_audit, checked_pair = _reviewed_pair(
            job, bodies[0], job["audits"].index(extra), allow_negative=True)
        _validate_source_review_input(job, checked_body, checked_audit, checked_pair)
    return relink


def _validate_partition_advance(before: dict, after: dict) -> None:
    arrays = ("dispatches", "accepted", "repairs", "failures") if before["version"] >= 2 else ("dispatches", "accepted")
    if (before["version"] != after["version"] or before["frame"] != after["frame"]
            or before["frame_sha256"] != after["frame_sha256"]
            or any(_encoded(after.get(key, [])[:len(before.get(key, []))]) != _encoded(before.get(key, [])) for key in arrays)
            or before["version"] == 1 and any(before.get(key) is not None and before[key] != after.get(key)
                for key in ("correction", "assembly_failure"))
            or before["status"] == "assembly_failed" and after["status"] == "pending"
            or before["status"] == "committed" and before != after):
        raise _binding_error("Evidence review reset its bounded partition.")


def _validate_post_correction_citation_transition(previous: dict, job: dict, stage: dict, relink: dict) -> None:
    prior = previous.get("citation_relink")
    if prior is None:
        if relink["status"] != "reserved" or previous.get("review_attempt_count") != stage["generation"]:
            raise _binding_error("Evidence post-correction citation skipped its only reservation.")
    elif (not isinstance(prior, dict) or {key: value for key, value in prior.items() if key != "status"}
            != {key: value for key, value in relink.items() if key != "status"}
            or relink["status"] not in {"reserved": {"reserved", "dispatched"},
                "dispatched": {"dispatched", "reviewed"}, "reviewed": {"reviewed"}}.get(prior.get("status"), set())):
        raise _binding_error("Evidence post-correction citation renewed or changed its slot.")
    for key in ("bodies", "author_source_contexts", "author_terminals", "public_emissions", "corrections"):
        if previous.get(key) != job.get(key):
            raise _binding_error("Evidence post-correction citation reopened its immutable body or author.")
    if (job["audits"][:len(previous["audits"])] != previous["audits"]
            or prior is not None and prior["status"] == "reviewed"
                and any(previous.get(key) != job.get(key) for key in (
                    "audits", "quality_components", "calls", "review_attempt_count"))):
        raise _binding_error("Evidence post-correction citation changed its completed review history.")
    old_components, components = previous["quality_components"], job["quality_components"]
    split = next((index for index, row in enumerate(old_components)
                  if row.get("generation") == relink["generation"]), len(old_components))
    if (components[:split] != old_components[:split]
            or any(row.get("generation") != relink["generation"] for row in components[split:])):
        raise _binding_error("Evidence post-correction citation changed its original C/D history.")
    old_tail, tail = old_components[split:], components[split:]
    old_fixed = [row for row in old_tail if row.get("role") != "quality_math_partition_state"]
    fixed = [row for row in tail if row.get("role") != "quality_math_partition_state"]
    if fixed[:len(old_fixed)] != old_fixed:
        raise _binding_error("Evidence post-correction citation rewrote an earlier native finding.")
    for old in (row for row in old_tail if row.get("role") == "quality_math_partition_state"):
        matches = [row for row in tail if row.get("role") == "quality_math_partition_state"]
        if len(matches) != 1:
            raise _binding_error("Evidence post-correction citation removed its pending partition.")
        _validate_partition_advance(old["math_partition"], matches[0]["math_partition"])
    old_calls, calls = previous.get("calls", []), job.get("calls", [])
    if (not isinstance(calls, list) or not isinstance(old_calls, list)
            or calls[:len(old_calls)] != old_calls or any(not isinstance(row, dict)
            or row.get("stage") != "math_fidelity_reviewer" for row in calls[len(old_calls):])
            or relink["status"] == "reserved" and calls != old_calls
            or prior is not None and job["review_attempt_count"] < previous["review_attempt_count"]):
        raise _binding_error("Evidence post-correction citation reopened a provider role or budget.")


def _validate_post_correction_projection(job: dict, state: dict, parent: dict, audit: dict,
                                         components: dict) -> None:
    if "negative_projection" not in state:
        if (state.get("independent_correction", {}).get("version") == 7
                and any(row.get("parent_sha256") == parent["sha256"] and row.get("sha256") != parent["sha256"]
                        and row.get("origin") == "supported_subset" for row in job["bodies"])):
            raise _binding_error("Evidence post-correction projection child lost its review reservation.")
        return
    stage = state["negative_projection"]
    required = {"version", "status", "parent_body_sha256", "parent_audit_sha256", "parent_input_sha256",
                "semantic_component_sha256", "math_component_sha256", "negative_history_sha256",
                "removed_statements", "candidate", "generation"}
    if (not isinstance(stage, dict) or required - set(stage) or set(stage) - required - {"review", "failure"}
            or type(stage.get("version")) is not int or stage["version"] != 1
            or not isinstance(stage.get("status"), str)
            or stage["status"] not in {"reserved", "reviewing", "reviewed", "failed"}
            or state.get("version") != 3 or state.get("status") != "reviewed"
            or state.get("independent_correction", {}).get("version") != 7
            or job.get("source_review_contract") != 2 or not _source_literal_binding(job)[0]
            or not _independent_correction_binding(job)[0] or job.get("source_integrity_lost")):
        raise _binding_error("Evidence post-correction projection state is invalid.")
    if any(not isinstance(stage.get(key), str) or not _SHA256.fullmatch(stage[key])
           for key in required - {"version", "status", "removed_statements", "candidate", "generation"}):
        raise _binding_error("Evidence post-correction projection has invalid binding hashes.")
    history = [row for row in job["quality_components"] if isinstance(row, dict)
               and row.get("answer_sha256") == parent["sha256"]]
    if (parent.get("origin") != "revision" or parent.get("phase") != "local_revision"
            or stage["parent_body_sha256"] != state["assembly"]["sha256"]
            or stage["parent_body_sha256"] != parent["sha256"]
            or stage["parent_audit_sha256"] != _hash_json(audit["value"])
            or stage["parent_input_sha256"] != audit["input_sha256"]
            or stage["semantic_component_sha256"] != _hash_json(components["semantic_reviewer"])
            or stage["math_component_sha256"] != _hash_json(components["math_fidelity_reviewer"])
            or stage["negative_history_sha256"] != _hash_json(history)
            or type(stage.get("generation")) is not int
            or stage["generation"] != state["final_review_generation"] + 1):
        raise _binding_error("Evidence post-correction projection lost its immutable C review.")
    candidate, removed = stage["candidate"], stage["removed_statements"]
    if (not isinstance(candidate, dict) or set(candidate) != {"text", "sha256", "parent_sha256"}
            or not isinstance(candidate.get("text"), str) or not candidate["text"].strip()
            or len(candidate["text"].encode("utf-8")) > MAX_BODY_BYTES
            or candidate.get("sha256") != _hash_body(candidate["text"])
            or candidate.get("parent_sha256") != parent["sha256"] or candidate["sha256"] == parent["sha256"]
            or not isinstance(removed, list) or not 1 <= len(removed) <= 256):
        raise _binding_error("Evidence post-correction projection candidate is invalid.")
    # Preserve every byte outside the exact JS UTF16 cuts without interpreting claims.
    positions, units = {0: 0}, 0
    for index, character in enumerate(parent["text"]):
        units += 2 if ord(character) > 0xFFFF else 1
        positions[units] = index + 1
    statements = components["math_fidelity_reviewer"].get("statement_ids")
    if not isinstance(statements, list) or not 1 <= len(statements) <= 256:
        raise _binding_error("Evidence post-correction projection has no original literal identities.")
    ids, previous_end, text = set(), -1, parent["text"]
    for cut in removed:
        if (not isinstance(cut, dict) or set(cut) != {"id", "start", "end", "sha256"}
                or not isinstance(cut.get("id"), str) or cut["id"] not in statements or cut["id"] in ids
                or not re.fullmatch(r"(?:0|[1-9][0-9]*):(?:0|[1-9][0-9]*)", cut["id"])
                or type(cut.get("start")) is not int or type(cut.get("end")) is not int
                or cut["start"] not in positions or cut["end"] not in positions
                or not previous_end <= cut["start"] < cut["end"]
                or cut.get("sha256") != _hash_body(parent["text"][positions[cut["start"]]:positions[cut["end"]]])):
            raise _binding_error("Evidence post-correction projection changed its exact UTF16 deletions.")
        ids.add(cut["id"])
        previous_end = cut["end"]
    for cut in reversed(removed):
        text = text[:positions[cut["start"]]] + text[positions[cut["end"]]:]
    if text != candidate["text"]:
        raise _binding_error("Evidence post-correction projection is not the exact deletion candidate.")
    parents = [index for index, row in enumerate(job["bodies"]) if row["sha256"] == parent["sha256"]]
    children = job["bodies"][parents[-1] + 1:]
    if (len(children) > 1 or any(row.get("text") != candidate["text"]
            or row.get("sha256") != candidate["sha256"] or row.get("parent_sha256") != parent["sha256"]
            or row.get("phase") != "local_revision" or row.get("origin") != "supported_subset" for row in children)
            or stage["status"] != "reserved" and not children
            or any(row.get("parent_sha256") == parent["sha256"] and row is not parent
                   and row not in children and row.get("sha256") != parent["sha256"] for row in job["bodies"])):
        raise _binding_error("Evidence post-correction projection has changed its only latest child.")
    citation = _post_correction_citation(job, stage)
    records = [row for row in job["audits"] + job["quality_components"]
               if not citation or row.get("generation") != citation["generation"]]
    attempts = stage["generation"] if citation else job.get("review_attempt_count", audit["generation"])
    if (type(attempts) is not int or attempts not in {audit["generation"], stage["generation"]}
            or stage["status"] == "reserved" and attempts != audit["generation"]
            or stage["status"] == "reviewed" and attempts != stage["generation"]
            or stage["status"] == "reserved" and any(row.get("answer_sha256") == candidate["sha256"]
                for row in job["audits"] + job["quality_components"] if isinstance(row, dict))
            or sum(isinstance(row, dict) and row.get("answer_sha256") == candidate["sha256"]
                   for row in job["audits"] if not citation or row.get("generation") != citation["generation"]) > 1
            or any(not isinstance(row, dict) or type(row.get("generation")) is not int
                or row["generation"] > stage["generation"]
                or row["generation"] == stage["generation"] and row.get("answer_sha256") != candidate["sha256"]
                or row.get("answer_sha256") == candidate["sha256"] and row["generation"] != stage["generation"]
                for row in records)):
        raise _binding_error("Evidence post-correction projection exceeds its single review generation.")
    if ("failure" in stage and (stage["status"] != "failed" or not isinstance(stage["failure"], str)
            or not re.fullmatch(r"[a-z][a-z0-9_]{0,120}", stage["failure"]))
            or stage["status"] != "reviewed" and "review" in stage):
        raise _binding_error("Evidence post-correction projection review/failure cutpoint is invalid.")
    # Exact source/merge reconstitution remains at prepared/replay boundaries.
    if stage["status"] == "reviewed":
        review = stage.get("review")
        if (not isinstance(review, dict) or set(review) != {"generation", "answer_sha256", "input_sha256", "audit_sha256"}
                or type(review.get("generation")) is not int or review["generation"] != stage["generation"]
                or review.get("answer_sha256") != candidate["sha256"]
                or any(not isinstance(review.get(key), str) or not _SHA256.fullmatch(review[key])
                       for key in ("answer_sha256", "input_sha256", "audit_sha256"))):
            raise _binding_error("Evidence post-correction projection has no exact fresh D review.")
        matches = [row for row in job["audits"] if row.get("generation") == review["generation"]
                   and row.get("answer_sha256") == candidate["sha256"]
                   and row.get("input_sha256") == review["input_sha256"]
                   and _hash_json(row.get("value")) == review["audit_sha256"]]
        if len(matches) != 1 or matches[0].get("request_binding") != state["binding"]["request_binding"]:
            raise _binding_error("Evidence post-correction projection lost its D audit binding.")
        fresh = matches[0]
        sessions = fresh.get("component_sessions")
        if (not isinstance(fresh.get("value"), dict) or fresh.get("ledger_sha256") != job["frozen_sha256"]
                or not isinstance(sessions, list) or len(sessions) != 2
                or any(not isinstance(row, dict) for row in sessions)
                or {row.get("role") for row in sessions} != {"semantic_reviewer", "math_fidelity_reviewer"}):
            raise _binding_error("Evidence post-correction projection has no independent D pair.")
        contexts = []
        for session in sessions:
            role = session["role"]
            native = [row for row in job["quality_components"] if row.get("role") == role
                and row.get("rejected") is not True and row.get("answer_sha256") == candidate["sha256"]
                and row.get("input_sha256") == review["input_sha256"]
                and row.get("generation") == stage["generation"] and row.get("events") == session.get("events")]
            carrier = _native_review_carrier(native, role)
            if (type(session.get("generation")) is not int or session["generation"] != stage["generation"]
                    or not _completed_review(session.get("events"), role, stage["generation"])
                    or carrier.get("request_binding") != state["binding"]["request_binding"]
                    or role == "math_fidelity_reviewer" and carrier.get("value") != fresh.get("value", {}).get("independent_math")):
                raise _binding_error("Evidence post-correction projection reused another body's review.")
            contexts.append(carrier.get("review_context_sha256"))
        if (not isinstance(contexts[0], str) or not _SHA256.fullmatch(contexts[0]) or contexts[0] != contexts[1]
                or review["input_sha256"] == audit["input_sha256"]):
            raise _binding_error("Evidence post-correction projection did not freshly review the whole D body.")
    payload = job.get("prepared_payload")
    if isinstance(payload, dict) and stage["status"] != "reviewed":
        trace = payload.get("evidence_trace", {})
        authoritative = (trace.get("semantic_review", {}).get("performed") is True
                         or any(trace.get(key) is True for key in ("claim_evidence_verified", "request_fulfillment_verified", "scope_audit_verified"))
                         or bool(trace.get("citation_ids") or trace.get("external_citation_ids")))
        projection = job.get("terminal_projection")
        retention = job.get("reviewed_content_retention")
        projection = projection if isinstance(projection, dict) else {}
        retention = retention if isinstance(retention, dict) else {}
        child_index = len(job["bodies"]) - 1 if children else None
        if (isinstance(payload.get("message"), str) and payload["message"].strip() == candidate["text"].strip()
                or children and authoritative and job.get("delivery_body_index", child_index) == child_index
                or children and projection.get("parent_body_index") == child_index
                or children and retention.get("body_index") == child_index):
            raise _binding_error("Evidence post-correction projection cannot publish D before its fresh review.")


def _validate_post_correction_transition(previous: dict | None, job: dict) -> None:
    old_state = previous.get("fresh_recovery") if isinstance(previous, dict) else None
    state = job.get("fresh_recovery")
    old = old_state.get("negative_projection") if isinstance(old_state, dict) else None
    stage = state.get("negative_projection") if isinstance(state, dict) else None
    if old is None and stage is None:
        return
    if stage is None or old is None and stage["status"] != "reserved":
        raise _binding_error("Evidence post-correction projection reservation was removed or skipped.")
    if isinstance(old_state, dict) and {key: value for key, value in state.items() if key != "negative_projection"} != {
            key: value for key, value in old_state.items() if key != "negative_projection"}:
        raise _binding_error("Evidence post-correction projection mutated its original C state.")
    if not isinstance(previous, dict):
        return
    citation = _post_correction_citation(job, stage)
    if old is not None and old["status"] == "reviewed" and stage == old and citation is not None:
        _validate_post_correction_citation_transition(previous, job, stage, citation)
        return
    if old is None:
        if previous.get("review_attempt_count", stage["generation"] - 1) != stage["generation"] - 1:
            raise _binding_error("Evidence post-correction projection has no unspent review reservation.")
    else:
        mutable = {"status", "review", "failure"}
        allowed = {"reserved": {"reserved", "reviewing", "failed"}, "reviewing": {"reviewing", "reviewed", "failed"},
                   "reviewed": {"reviewed"}, "failed": {"failed"}}
        if ({key: value for key, value in old.items() if key not in mutable}
                != {key: value for key, value in stage.items() if key not in mutable}
                or stage["status"] not in allowed[old["status"]]
                or old["status"] in {"reviewed", "failed"} and stage != old):
            raise _binding_error("Evidence post-correction projection changed or retried its single reserved stage.")
    candidate_hash = stage["candidate"]["sha256"]
    for key in ("audits", "quality_components", "bodies"):
        field = "sha256" if key == "bodies" else "answer_sha256"
        if (old is not None and old["status"] in {"reviewed", "failed"} and previous.get(key) != job.get(key)
                or [row for row in previous.get(key, []) if row.get(field) != candidate_hash]
                != [row for row in job.get(key, []) if row.get(field) != candidate_hash]):
            raise _binding_error("Evidence post-correction projection changed its original review history.")
    for key in ("author_source_contexts", "author_terminals", "public_emissions", "corrections", "citation_relink"):
        if previous.get(key) != job.get(key):
            raise _binding_error("Evidence post-correction projection reopened authorship or correction.")
    prior_calls, calls = previous.get("calls", []), job.get("calls", [])
    if (not isinstance(calls, list) or not isinstance(prior_calls, list) or calls[:len(prior_calls)] != prior_calls
            or any(not isinstance(row, dict) or row.get("stage") not in {"semantic_reviewer", "math_fidelity_reviewer"}
                   for row in calls[len(prior_calls):])
            or old is not None and old["status"] in {"reviewed", "failed"} and calls != prior_calls
            or job.get("review_attempt_count", stage["generation"] - 1)
                < previous.get("review_attempt_count", stage["generation"] - 1)
            or old is not None and old["status"] in {"reviewed", "failed"}
                and job.get("review_attempt_count") != previous.get("review_attempt_count")):
        raise _binding_error("Evidence post-correction projection reopened its author or review budget.")


def _validate_blind_reconstruction(job: dict[str, object], spec: dict[str, object]) -> None:
    if "blind_reconstruction_required" in job and type(job["blind_reconstruction_required"]) is not bool:
        raise _binding_error("Evidence blind reconstruction requirement is invalid.")
    source_only = _independent_correction_binding(job)[0]
    state = job.get("fresh_recovery")
    if not isinstance(state, dict) or state.get("mode") != "blind":
        if (isinstance(state, dict) and ("negative_projection" in state or source_only and "independent_correction" in state
                or isinstance(state.get("binding"), dict) and "reconstruction_source_sha256" in state["binding"])):
            raise _binding_error("Evidence blind reconstruction cannot change recovery mode.")
        return  # Pre-blind checkpoints keep their existing admission rules.
    required = {"version", "mode", "status", "binding"}
    optional = {"proposal", "proposal_unavailable", "assembly", "patches", "merge_plan_sha256", "merge_status",
                "merge_dispatches", "final_review_generation", "final_review", "failure"}
    independent_cadence = state.get("version") == 3
    rendered_cadence = state.get("version") in (2, 3)
    scoped_independent = (source_only and isinstance(state.get("independent_correction"), dict)
                          and state["independent_correction"].get("version") in (5, 7))
    reviewed_target = scoped_independent and state["independent_correction"]["version"] == 7
    reviewed_withdrawal = (source_only and isinstance(state.get("independent_correction"), dict)
                          and state["independent_correction"].get("version") == 6)
    render_construction = (lambda text, receipt: _render_blind_construction(text, receipt, native_check=False)) \
        if reviewed_withdrawal else _render_blind_construction
    if rendered_cadence:
        optional.update({"rendered", "rendered_review_generation", "rendered_review", "edit_plan"})
    if independent_cadence:
        optional.difference_update({"patches", "merge_plan_sha256", "merge_status", "merge_dispatches", "edit_plan"})
        optional.add("independent_correction")
        optional.add("negative_projection")
        if scoped_independent:
            optional.update({"patches", "merge_plan_sha256", "edit_plan"})
    binding = state.get("binding")
    binding_fields = {"base_sha256", "source_sha256", "reconstruction_source_sha256", "input_receipt",
                      "ledger_sha256", "request_binding", "model", "composition_profile", "base_review_generation",
                      "audit_sha256", "review_input_sha256"}
    if (required - set(state) or set(state) - required - optional or type(state.get("version")) is not int
            or state["version"] not in (1, 2, 3) or not isinstance(state.get("status"), str)
            or state["status"] not in {"reserved", "dispatched", "proposal", "assembled", "reviewed", "failed"}
                | ({"rendered", "construction_reviewed"} if rendered_cadence else set())
            or not isinstance(binding, dict) or set(binding) != binding_fields):
        raise _binding_error("Evidence blind reconstruction checkpoint shape is invalid.")
    if "failure" in state and (not isinstance(state["failure"], str) or not _IDENTIFIER.fullmatch(state["failure"])):
        raise _binding_error("Evidence blind reconstruction failure receipt is invalid.")
    if (any(not isinstance(binding.get(key), str) or not _SHA256.fullmatch(binding[key]) for key in (
            "base_sha256", "source_sha256", "reconstruction_source_sha256", "ledger_sha256"))
            or binding["source_sha256"] != job.get("composition_source_sha256")
            or binding["ledger_sha256"] != job.get("frozen_sha256")
            or binding["ledger_sha256"] != _hash_json({"ledger": job.get("ledger", {}), "visuals": job.get("visuals", [])})
            or binding["input_receipt"] != job["input_receipt"] or binding["model"] != job["model"]
            or binding["composition_profile"] != spec["settings"]["modes"]["evidence"]["composition"]
            or binding["request_binding"] != _review_binding(job)
            or type(binding["base_review_generation"]) is not int or binding["base_review_generation"] < 0):
        raise _binding_error("Evidence blind reconstruction input/source binding changed.")
    bodies, audits, emissions = job.get("bodies"), job.get("audits"), job.get("public_emissions", [])
    contexts = job.get("author_source_contexts", [])
    rendered = state.get("rendered")

    def rendered_body_matches(row):
        if not rendered_cadence or not isinstance(rendered, dict):
            return False
        identical_base = next((base for base in bodies if isinstance(base, dict)
            and base.get("sha256") == binding["base_sha256"] and base.get("text") == rendered.get("text")
            and base.get("phase") != "fresh_recovery"), None)
        return (row.get("phase") == "fresh_recovery" and row.get("text") == rendered.get("text")
            and row.get("sha256") == rendered.get("sha256")
            and (row.get("origin") == "blind_construction"
                or identical_base is not None and row.get("origin") == identical_base.get("origin"))
            and (row.get("parent_sha256") == binding["base_sha256"]
                or "parent_sha256" not in row and any(isinstance(base, dict)
                    and base.get("sha256") == binding["base_sha256"] and base.get("text") == "" for base in bodies)))

    if (not isinstance(bodies, list) or not bodies or not isinstance(audits, list)
            or not isinstance(emissions, list) or not isinstance(contexts, list)
            or any(not isinstance(row, dict) or not isinstance(row.get("text"), str)
                   or row.get("sha256") != _hash_body(row["text"])
                   or row.get("phase") == "fresh_recovery" and not rendered_body_matches(row)
                   for row in bodies)
            or any(not isinstance(row, dict) or row.get("phase") == "fresh_recovery" for row in emissions)
            or any(not isinstance(row, dict) or not isinstance(row.get("phase"), str)
                   or row.get("phase") in {"initial", "fresh_recovery"}
                   and row.get("sha256") != binding["reconstruction_source_sha256" if row["phase"] == "fresh_recovery"
                                                    else "source_sha256"]
                   or independent_cadence and "independent_correction" in state
                   and row.get("phase") == "local_revision"
                   and (reviewed_withdrawal or row.get("sha256") != binding["reconstruction_source_sha256"])
                   for row in contexts)):
        raise _binding_error("Evidence blind proposal escaped its private source-bound state.")
    base_index = next((index for index in range(len(bodies) - 1, -1, -1)
                       if bodies[index]["sha256"] == binding["base_sha256"]), None)
    if base_index is None:
        raise _binding_error("Evidence blind reconstruction has no exact base body.")
    if (binding["audit_sha256"] is None) != (binding["review_input_sha256"] is None):
        raise _binding_error("Evidence blind reconstruction base review is incomplete.")
    if binding["audit_sha256"] is not None:
        base_audit = next((index for index in range(len(audits) - 1, -1, -1) if isinstance(audits[index], dict)
                          and audits[index].get("answer_sha256") == binding["base_sha256"]
                          and audits[index].get("input_sha256") == binding["review_input_sha256"]
                          and type(audits[index].get("generation")) is int
                          and audits[index]["generation"] <= binding["base_review_generation"]
                          and _hash_json(audits[index].get("value")) == binding["audit_sha256"]), None)
        if base_audit is None:
            raise _binding_error("Evidence blind reconstruction base audit changed.")
        _body, audit, _components = _reviewed_pair(job, base_index, base_audit, allow_negative=True)
        if (audit.get("request_binding") != binding["request_binding"]
                or any(row.get("request_binding") != binding["request_binding"] for row in _components.values())):
            raise _binding_error("Evidence blind reconstruction base review belongs to another request/generation.")
    proposal, unavailable, assembly = state.get("proposal"), state.get("proposal_unavailable"), state.get("assembly")
    for value, fields in ((proposal, {"text", "sha256"}), (assembly, {"text", "sha256", "parent_sha256"})):
        if value is not None and (not isinstance(value, dict) or set(value) != fields
                or not isinstance(value.get("text"), str) or not value["text"].strip()
                or len(value["text"].encode("utf-8")) > MAX_BODY_BYTES or value.get("sha256") != _hash_body(value["text"])):
            raise _binding_error("Evidence blind proposal/assembly bytes changed.")
    if rendered_cadence and rendered is not None:
        if (proposal is None or not isinstance(rendered, dict)
                or set(rendered) != {"text", "sha256", "parent_sha256", "proposal_sha256"}
                or rendered["parent_sha256"] != binding["base_sha256"]
                or rendered["proposal_sha256"] != proposal["sha256"]
                or rendered["text"] != render_construction(proposal["text"], binding["reconstruction_source_sha256"])
                or rendered["sha256"] != _hash_body(rendered["text"])
                or type(state.get("rendered_review_generation")) is not int
                or state["rendered_review_generation"] <= binding["base_review_generation"]):
            raise _binding_error("Evidence blind construction render metadata is invalid.")
    elif rendered_cadence and any(key in state for key in ("rendered", "rendered_review_generation", "rendered_review")):
        raise _binding_error("Evidence blind construction review has no exact rendered body.")
    rendered_review = state.get("rendered_review")
    if rendered_review is not None:
        if (not isinstance(rendered_review, dict)
                or set(rendered_review) != {"generation", "answer_sha256", "input_sha256", "audit_sha256"}
                or type(rendered_review["generation"]) is not int
                or rendered_review["generation"] != state["rendered_review_generation"]
                or rendered_review["answer_sha256"] != rendered["sha256"]):
            raise _binding_error("Evidence blind construction review receipt is invalid.")
        rendered_body = next((index for index, row in enumerate(bodies) if rendered_body_matches(row)), None)
        rendered_audit = next((index for index, row in enumerate(audits) if isinstance(row, dict)
            and row.get("generation") == rendered_review["generation"]
            and row.get("answer_sha256") == rendered_review["answer_sha256"]
            and row.get("input_sha256") == rendered_review["input_sha256"]
            and _hash_json(row.get("value")) == rendered_review["audit_sha256"]), None)
        if rendered_body is None or rendered_audit is None:
            raise _binding_error("Evidence blind construction review lost its exact native body/audit.")
        _body, construction_audit, components = _reviewed_pair(job, rendered_body, rendered_audit, allow_negative=True)
        if (construction_audit.get("request_binding") != binding["request_binding"]
                or construction_audit.get("ledger_sha256") != binding["ledger_sha256"]
                or any(row.get("request_binding") != binding["request_binding"] for row in components.values())):
            raise _binding_error("Evidence blind construction review changed its native source/request binding.")
    elif "rendered_review" in state:
        raise _binding_error("Evidence blind construction review receipt is missing.")
    if ("proposal" in state and proposal is None or "assembly" in state and assembly is None
            or "proposal_unavailable" in state and unavailable is not True or proposal is not None and unavailable is True
            or state["status"] in {"reserved", "dispatched"} and (proposal is not None or unavailable is True or assembly is not None)
            or state["status"] in {"proposal", "assembled", "reviewed", "failed"} and proposal is None and unavailable is not True
            or state["status"] == "proposal" and assembly is not None
            or state["status"] in {"rendered", "construction_reviewed"} and rendered is None
            or state["status"] == "construction_reviewed" and rendered_review is None
            or state["status"] in {"assembled", "reviewed"} and assembly is None):
        raise _binding_error("Evidence blind reconstruction cutpoint is invalid.")
    if "merge_plan_sha256" in state and (not isinstance(state["merge_plan_sha256"], str)
            or not _SHA256.fullmatch(state["merge_plan_sha256"]) or proposal is None and unavailable is not True):
        raise _binding_error("Evidence blind reconstruction merge plan digest is invalid.")
    if ("merge_dispatches" in state and (type(state["merge_dispatches"]) is not int
                or state["merge_dispatches"] < 0 or "merge_status" not in state)
            or "merge_status" in state and (not isinstance(state["merge_status"], str)
                or state["merge_status"] not in {"reserved", "dispatched", "assembled"}
                or "merge_plan_sha256" not in state
                or state["merge_status"] == "reserved" and (assembly is not None or state.get("merge_dispatches", 0) != 0)
                or state["merge_status"] == "dispatched" and (assembly is not None or state.get("merge_dispatches", 0) < 1)
                or state["merge_status"] == "assembled" and assembly is None)):
        raise _binding_error("Evidence blind reconstruction merge dispatch receipt is invalid.")
    independent = state.get("independent_correction")
    if "independent_correction" in state:
        independent_fields = ({"version", "source_sha256", "status", "proposal", "withdrawal"} if reviewed_withdrawal else
            {"version", "source_sha256", "status", "proposal", "author_input_sha256"} if source_only else
            {"version", "source_sha256", "status", "proposal", "challenge", "working", "prior_body_sha256", "working_mode"})
        literal_working = (source_only and _source_literal_binding(job)[0]
                           and isinstance(independent, dict) and independent.get("version") == 1)
        if literal_working:
            independent_fields.add("public_working")
        if (not independent_cadence or not isinstance(independent, dict)
                or set(independent) - independent_fields
                or {"version", "source_sha256", "status"} - set(independent)
                or type(independent.get("version")) is not int or independent["version"] not in (1, 2, 3, 4, 5, 6, 7)
                or independent["version"] in (5, 7) and not scoped_independent
                or independent["version"] == 7 and not _source_literal_binding(job)[0]
                or independent["version"] == 6 and not reviewed_withdrawal
                or independent.get("source_sha256") != binding["reconstruction_source_sha256"]
                or independent.get("status") not in (("reserved", "assembled") if reviewed_withdrawal
                                                     else ("reserved", "dispatched", "assembled"))
                or proposal is None and unavailable is not True
                or proposal is not None and rendered is None
                or job.get("correction_attempted") is not True):
            raise _binding_error("Evidence independent correction lost its source or construction reservation.")
        if source_only and not reviewed_withdrawal and (independent["version"] not in (1, 5, 7)
                or not isinstance(independent.get("author_input_sha256"), str)
                or not _SHA256.fullmatch(independent["author_input_sha256"])):
            raise _binding_error("Evidence source-only correction changed its version or complete author input receipt.")
        if reviewed_withdrawal:
            withdrawal = independent.get("withdrawal")
            fields = {"version", "body_sha256", "input_sha256", "generation", "audit_sha256",
                      "semantic_component_sha256", "math_component_sha256", "body_components_sha256", "candidate_sha256"}
            if (rendered_review is None or not isinstance(withdrawal, dict) or set(withdrawal) != fields
                    or type(withdrawal.get("version")) is not int or withdrawal["version"] != 1
                    or type(withdrawal.get("generation")) is not int
                    or any(not isinstance(withdrawal.get(key), str) or not _SHA256.fullmatch(withdrawal[key])
                           for key in fields - {"version", "generation"})
                    or withdrawal != {"version": 1, "body_sha256": rendered["sha256"],
                        "input_sha256": construction_audit["input_sha256"], "generation": construction_audit["generation"],
                        "audit_sha256": _hash_json(construction_audit["value"]),
                        "semantic_component_sha256": _hash_json(components["semantic_reviewer"]),
                        "math_component_sha256": _hash_json(components["math_fidelity_reviewer"]),
                        "body_components_sha256": _hash_json([row for row in job["quality_components"]
                            if row.get("answer_sha256") == rendered["sha256"]]),
                        "candidate_sha256": withdrawal["candidate_sha256"]}
                    or withdrawal["candidate_sha256"] == rendered["sha256"]
                    or _body.get("origin") != "blind_construction"
                    or any(type(row.get("generation")) is not int or row["generation"] != withdrawal["generation"]
                           for row in components.values())
                    or not isinstance(components["semantic_reviewer"].get("review_context_sha256"), str)
                    or not _SHA256.fullmatch(components["semantic_reviewer"]["review_context_sha256"])
                    or components["semantic_reviewer"]["review_context_sha256"]
                        != components["math_fidelity_reviewer"].get("review_context_sha256")):
                raise _binding_error("Evidence reviewed withdrawal lost its exact original native B review binding.")
        if scoped_independent and (rendered_review is None or "edit_plan" not in state or "merge_plan_sha256" not in state):
            raise _binding_error("Evidence scoped correction has no exact native B review/edit reservation.")
        if (independent["version"] in (3, 4) and ("prior_body_sha256" not in independent
                or independent["prior_body_sha256"] != (rendered["sha256"] if rendered is not None else None))
                or independent["version"] not in (3, 4) and "prior_body_sha256" in independent):
            raise _binding_error("Evidence independent correction changed its exact fallible prior draft binding.")
        challenge = _independent_correction_challenge(job, state) if independent["version"] in (2, 3, 4) else None
        if (independent["version"] == 1 and any(key in independent for key in ("challenge", "working"))
                or challenge is None and "challenge" in independent
                or challenge is not None and _encoded(independent.get("challenge"), canonical=False)
                    != _encoded(challenge, canonical=False)
                or challenge is None and "working" in independent):
            raise _binding_error("Evidence independent correction changed its authenticated mathematical worklist.")
        if independent["version"] == 4 and (rendered_review is None and challenge is None
                or challenge is not None and independent.get("working_mode") != "embedded"):
            raise _binding_error("Evidence partial correction requires exact negative work and embedded public workings.")
        if "working_mode" in independent and (independent["version"] not in (3, 4) or challenge is None
                or independent["working_mode"] != "embedded"):
            raise _binding_error("Evidence independent correction has an invalid public working mode.")
        if independent["status"] != "assembled":
            if ("proposal" in independent or "working" in independent or "public_working" in independent or assembly is not None
                    or scoped_independent and "patches" in state
                    or reviewed_withdrawal and (len(bodies) != rendered_body + 1
                        or not isinstance(job.get("corrections"), list)
                        or any(isinstance(row, dict) and row.get("kind") in {
                            "reviewed_withdrawal", "source_only_scoped_correction", "reviewed_target_correction", "independent_reconstruction"}
                            for row in job["corrections"]))
                    or state["status"] not in {"proposal", "rendered", "construction_reviewed", "failed"}
                    or "final_review_generation" in state or "final_review" in state):
                raise _binding_error("Evidence independent correction has no atomic committed proposal/assembly.")
        else:
            correction = independent.get("proposal")
            if (not isinstance(correction, dict) or set(correction) != {"text", "sha256"}
                    or not isinstance(correction.get("text"), str) or not correction["text"].strip()
                    or len(correction["text"].encode("utf-8")) > MAX_BODY_BYTES
                    or correction.get("sha256") != _hash_body(correction["text"])
                    or assembly is None or assembly["parent_sha256"] != (
                        rendered["sha256"] if rendered is not None else binding["base_sha256"])
                    or not reviewed_withdrawal and not any(row.get("phase") == "local_revision"
                               and row.get("sha256") == binding["reconstruction_source_sha256"] for row in contexts)
                    or state["status"] not in {"assembled", "reviewed", "failed"}):
                raise _binding_error("Evidence independent correction proposal/assembly bytes or parent changed.")
            value = _decode(correction["text"])
            if challenge is not None:
                working = independent.get("working")
                if (not isinstance(working, dict) or set(working) != {"answer", "parts"}
                        or not isinstance(working.get("answer"), str)
                        or not re.sub(rf"^{_ECMA_SPACE}+|{_ECMA_SPACE}+$", "", working["answer"])
                        or not isinstance(working.get("parts"), list) or len(working["parts"]) != len(challenge["items"])
                        or any(not isinstance(part, dict) or set(part) != {"id", "text"}
                               or part.get("id") != item["id"] or not isinstance(part.get("text"), str)
                               or not re.sub(rf"^{_ECMA_SPACE}+|{_ECMA_SPACE}+$", "", part["text"])
                               or len(part["text"].encode("utf-8")) > 4096
                               for part, item in zip(working["parts"], challenge["items"]))
                        or independent.get("working_mode") == "embedded"
                            and any(part["text"] not in working["answer"] for part in working["parts"])
                        or not isinstance(value, dict) or value.get("answer") != (working["answer"]
                            if independent.get("working_mode") == "embedded" else working["answer"]
                            + "\n\n" + "\n\n".join(part["text"] for part in working["parts"]))):
                    raise _binding_error("Evidence independent correction lost its exact public workings.")
            if scoped_independent:
                plan = state["edit_plan"]
                targets = plan.get("targets") if isinstance(plan, dict) else None
                if (not isinstance(targets, list) or not 1 <= len(targets) <= 96
                        or any(not isinstance(row, dict) or not isinstance(row.get("target_id"), str)
                               or not 1 <= len(row["target_id"]) <= 180 for row in targets)):
                    raise _binding_error("Evidence scoped correction has malformed original edit targets.")
                by_id = {f"target-{index}": row.get("target_id") for index, row in enumerate(targets)}
                if (not isinstance(value, dict) or set(value) != {"patches"} or not isinstance(value["patches"], dict)
                        or correction["text"] != _encoded(value, canonical=False).decode("utf-8")
                        or set(value["patches"]) != set(by_id)
                        or any(not isinstance(text, str) for text in value["patches"].values())
                        or state.get("patches") != {"patches": [{"target_id": target,
                            "replacement": value["patches"][opaque]} for opaque, target in by_id.items()]}):
                    raise _binding_error("Evidence scoped correction changed its raw opaque-target submission.")
            elif (not isinstance(value, dict) or set(value) != {"schema_version", "input_sha256", "answer"}
                    or type(value.get("schema_version")) is not int or value["schema_version"] != 2
                    or value.get("input_sha256") != binding["reconstruction_source_sha256"]
                    or correction["text"] != _encoded({"schema_version": 2,
                        "input_sha256": value["input_sha256"], "answer": value["answer"]}, canonical=False).decode("utf-8")
                    or assembly["text"] != render_construction(correction["text"], binding["reconstruction_source_sha256"])):
                raise _binding_error("Evidence independent correction changed its exact source-only public construction.")
            if literal_working:
                working = independent.get("public_working")
                if (not isinstance(working, dict) or set(working) != {
                        "version", "source_sha256", "proposal", "proposal_sha256", "body_sha256"}
                        or type(working.get("version")) is not int or working["version"] != 1
                        or working.get("source_sha256") != binding["reconstruction_source_sha256"]
                        or not isinstance(working.get("proposal"), str)
                        or not 0 < len(working["proposal"].encode("utf-8")) <= MAX_BODY_BYTES
                        or working.get("proposal_sha256") != _hash_body(working["proposal"])
                        or working.get("body_sha256") != assembly["sha256"]):
                    raise _binding_error("Evidence source-only correction lost its exact public working receipt.")
            if reviewed_withdrawal:
                receipt = {"kind": "reviewed_withdrawal", "source_sha256": binding["reconstruction_source_sha256"],
                           "answer_sha256": assembly["sha256"], "parent_sha256": rendered["sha256"],
                           "proposal_sha256": correction["sha256"]}
                if (assembly["sha256"] != withdrawal["candidate_sha256"]
                        or len(bodies) > rendered_body + 2
                        or any(row.get("phase") != "local_revision" or row.get("origin") != "supported_subset"
                            or row.get("text") != assembly["text"] or row.get("parent_sha256") != rendered["sha256"]
                            for row in bodies[rendered_body + 1:])
                        or not isinstance(job.get("corrections"), list)
                        or [row for row in job["corrections"] if isinstance(row, dict) and row.get("kind") in {
                            "reviewed_withdrawal", "source_only_scoped_correction", "reviewed_target_correction", "independent_reconstruction"}] != [receipt]):
                    raise _binding_error("Evidence reviewed withdrawal changed its host body or committed correction receipt.")
        if (job.get("prepared_payload") is not None
                and (source_only or independent["version"] == 4 and "reviewed_pair_fallback" not in job)):
            _validate_blind_edit_permissions(job)
    rendered_identity = (rendered_cadence and rendered is not None and assembly is not None
                         and "merge_plan_sha256" not in state and independent is None)
    edit_assembly = None
    if rendered_cadence and rendered is not None and "merge_plan_sha256" in state:
        if rendered_review is None:
            raise _binding_error("Evidence blind edit plan has no original native construction review.")
        edit_assembly = _validate_blind_edit_plan(job, state, construction_audit, components)
    elif "edit_plan" in state:
        raise _binding_error("Evidence blind edit plan has no reviewed construction or merge reservation.")
    if scoped_independent:
        if (assembly is not None and (edit_assembly is None or edit_assembly != assembly["text"])
                or assembly is None and edit_assembly is not None):
            raise _binding_error("Evidence scoped correction patches do not reproduce the exact mixed body.")
    elif independent is not None:
        pass  # Its source-only proposal and assembly were joined atomically above.
    elif rendered_identity:
        if (rendered_review is None or assembly != {key: rendered[key] for key in ("text", "sha256", "parent_sha256")}
                or any(key in state for key in ("patches", "merge_status", "merge_dispatches"))):
            raise _binding_error("Evidence blind construction identity assembly changed.")
    elif assembly is not None:
        parent_sha256 = rendered["sha256"] if rendered_cadence and rendered is not None else binding["base_sha256"]
        if (proposal is None and unavailable is not True or assembly["parent_sha256"] != parent_sha256
                or rendered_cadence and proposal is not None and rendered_review is None
                or "merge_plan_sha256" not in state or not isinstance(state.get("patches"), dict)
                or set(state["patches"]) != {"patches"} or not isinstance(state["patches"]["patches"], list)
                or not state["patches"]["patches"]):
            raise _binding_error("Evidence blind reconstruction assembly lineage is incomplete.")
        patches = state["patches"]["patches"]
        if any(not isinstance(row, dict) or set(row) not in ({"target_id", "replacement"}, {"segment_id", "replacement"})
               or not isinstance(row.get("replacement"), str) or not row["replacement"].strip()
               or "target_id" in row and not isinstance(row["target_id"], str)
               or "segment_id" in row and (type(row["segment_id"]) is not int or row["segment_id"] < 0)
               or len(row["replacement"].encode("utf-8")) > MAX_BODY_BYTES for row in patches):
            raise _binding_error("Evidence blind reconstruction assembly patches are invalid.")
        if edit_assembly is not None:
            if edit_assembly != assembly["text"]:
                raise _binding_error("Evidence blind edit plan patches do not reproduce the exact construction assembly.")
        elif proposal is not None:
            # Blind proposals authorize only whole-answer or whole-paragraph replacements.
            base = rendered["text"] if rendered_cadence and rendered is not None else bodies[base_index]["text"]
            parts = _projection_ranges(base) if base.strip() else []
            edits = []
            for row in patches:
                target = row.get("target_id")
                if target == "answer" and len(patches) == 1:
                    start, end = 0, len(base)
                elif isinstance(target, str) and re.fullmatch(r"segment-(?:0|[1-9][0-9]*)", target) and int(target[8:]) < len(parts):
                    start, end, _text = parts[int(target[8:])]
                else:
                    raise _binding_error("Evidence blind reconstruction patch target changed.")
                edits.append((start, end, row["replacement"]))
            if len({start for start, _end, _text in edits}) != len(edits):
                raise _binding_error("Evidence blind reconstruction patch targets are duplicated.")
            for start, end, replacement in sorted(edits, reverse=True):
                base = base[:start] + replacement + base[end:]
            if base != assembly["text"]:
                raise _binding_error("Evidence blind reconstruction patches do not reproduce the assembly.")
    elif "patches" in state:
        raise _binding_error("Evidence blind reconstruction patches have no assembly.")
    payload = job.get("prepared_payload")
    if (proposal is not None and isinstance(payload, dict) and payload.get("message") == proposal["text"]
            and proposal["sha256"] not in {binding["base_sha256"], assembly["sha256"] if assembly else None}):
        raise _binding_error("Evidence blind proposal cannot become an unintegrated public answer.")
    generation = state.get("final_review_generation")
    if "final_review_generation" in state and (assembly is None or type(generation) is not int
            or generation <= (rendered_review["generation"] if reviewed_withdrawal else binding["base_review_generation"])):
        raise _binding_error("Evidence blind reconstruction requires a fresh final review generation.")
    if "final_review_generation" in state and not rendered_identity:
        if independent is not None:
            receipt = {"kind": "reviewed_withdrawal" if reviewed_withdrawal else
                       "reviewed_target_correction" if reviewed_target else
                       "source_only_scoped_correction" if scoped_independent else "independent_reconstruction",
                       "source_sha256": binding["reconstruction_source_sha256"],
                       "answer_sha256": assembly["sha256"]}
            if scoped_independent or reviewed_withdrawal:
                receipt.update(parent_sha256=rendered["sha256"], proposal_sha256=independent["proposal"]["sha256"])
            if scoped_independent:
                receipt["edit_plan_sha256"] = state["edit_plan"]["sha256"]
            if (not isinstance(job.get("corrections"), list)
                    or [row for row in job["corrections"] if isinstance(row, dict)
                        and row.get("kind") in ({"reviewed_withdrawal", "source_only_scoped_correction", "reviewed_target_correction", "independent_reconstruction"}
                                                if reviewed_withdrawal else {"source_only_scoped_correction", "reviewed_target_correction", "independent_reconstruction"}
                                                if scoped_independent else {"independent_reconstruction"})] != [receipt]):
                raise _binding_error("Evidence independent correction lost its single committed correction receipt.")
        elif (not isinstance(job.get("corrections"), list)
                or not any(_hash_json(row) == _hash_json(state["patches"]) for row in job["corrections"])):
            raise _binding_error("Evidence blind reconstruction lost its committed correction receipt.")
    final = state.get("final_review")
    if state["status"] != "reviewed":
        if "negative_projection" in state:
            raise _binding_error("Evidence post-correction projection requires the immutable final C review.")
        if "final_review" in state:
            raise _binding_error("Evidence blind reconstruction final review has no committed cutpoint.")
        return
    if (not isinstance(final, dict) or set(final) != {"generation", "answer_sha256", "input_sha256", "audit_sha256"}
            or type(final.get("generation")) is not int or final["generation"] != generation
            or final["answer_sha256"] != assembly["sha256"]):
        raise _binding_error("Evidence blind reconstruction final review receipt is invalid.")
    if (independent is not None and final["generation"] <= state.get(
            "rendered_review_generation", binding["base_review_generation"])
            or independent is None and rendered_cadence and rendered is not None and (rendered_review is None
                or rendered_identity and final != rendered_review
                or not rendered_identity and final["generation"] <= rendered_review["generation"])):
        raise _binding_error("Evidence blind reconstruction did not freshly review the corrected construction.")
    body_index = next((index for index in range(len(bodies) - 1, -1, -1)
                       if bodies[index]["sha256"] == assembly["sha256"]
                       and (bodies[index].get("parent_sha256") == assembly["parent_sha256"]
                            or bodies[base_index]["text"] == "" and "parent_sha256" not in bodies[index])), None)
    audit_index = next((index for index in range(len(audits) - 1, -1, -1) if isinstance(audits[index], dict)
                       and audits[index].get("generation") == generation and audits[index].get("answer_sha256") == final["answer_sha256"]
                       and audits[index].get("input_sha256") == final["input_sha256"]
                       and _hash_json(audits[index].get("value")) == final["audit_sha256"]), None)
    if body_index is None or audit_index is None:
        raise _binding_error("Evidence blind reconstruction final review lost its exact assembly/audit.")
    _body, audit, components = _reviewed_pair(job, body_index, audit_index, allow_negative=True)
    if (audit.get("request_binding") != binding["request_binding"]
            or any(row.get("request_binding") != binding["request_binding"] for row in components.values())):
        raise _binding_error("Evidence blind reconstruction final review belongs to another request.")
    if independent is not None:
        contexts = [row.get("review_context_sha256") for row in components.values()]
        if (any(type(row.get("generation")) is not int or row["generation"] != generation
                for row in components.values()) or not isinstance(contexts[0], str)
                or not _SHA256.fullmatch(contexts[0]) or contexts[0] != contexts[1]):
            raise _binding_error("Evidence independent correction lost its fresh full native review context.")
    if (independent is None and "edit_plan" in state and job.get("prepared_payload") is not None
            and "reviewed_pair_fallback" not in job):
        _validate_blind_edit_permissions(job)
    _validate_post_correction_projection(job, state, _body, audit, components)


def _reviewed_pair_fallback_receipt(job: dict[str, object], body_index: int, audit_index: int) -> dict:
    bodies, audits = job.get("bodies"), job.get("audits")
    if (not isinstance(bodies, list) or not isinstance(audits, list) or not audits
            or type(body_index) is not int or not 0 <= body_index < len(bodies) - 1
            or type(audit_index) is not int or not 0 <= audit_index < len(audits)
            or not isinstance(job.get("fresh_recovery"), dict) or job["fresh_recovery"].get("mode") != "blind"
            or not isinstance(job.get("error"), str) or re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,120}", job["error"]) is None
            or "terminal_projection" in job):
        raise _binding_error("Evidence whole-body fallback has no failed later body.")
    body, audit, paired = _reviewed_pair(job, body_index, audit_index)
    later_body, later_audit = bodies[-1], audits[-1]
    reviewed = audit["value"]
    binding = _review_binding(job)
    semantic, mathematical = paired["semantic_reviewer"], paired["math_fidelity_reviewer"]
    if (body["sha256"] == later_body.get("sha256") or later_body.get("sha256") != _hash_body(later_body.get("text", ""))
            or body.get("origin") == "source_excerpt" or audit.get("request_binding") != binding
            or any(row.get("request_binding") != binding for row in paired.values())
            or job["frozen_sha256"] != _hash_json({"ledger": job.get("ledger", {}), "visuals": job.get("visuals", [])})
            or reviewed.get("quality") not in {"useful_complete", "useful_limited"} or reviewed.get("evidence_supported") is not True
            or not isinstance(reviewed.get("claims"), list) or len(reviewed["claims"]) != len(_projection_parts(body["text"]))
            or any(row.get("verdict") not in {"supported", "conditional"} for row in reviewed["claims"])
            or not isinstance(semantic.get("value"), dict) or not isinstance(semantic["value"].get("claims"), list)
            or len(semantic["value"]["claims"]) != len(reviewed["claims"])
            or any(row.get("verdict") not in {"supported", "conditional"} for row in semantic["value"]["claims"])
            or not isinstance(mathematical.get("value"), dict) or not isinstance(mathematical["value"].get("claims"), dict)
            or not isinstance(mathematical.get("statement_ids"), list) or not mathematical["statement_ids"]
            or len(set(mathematical["statement_ids"])) != len(mathematical["statement_ids"])
            or set(mathematical["statement_ids"]) != set(mathematical["value"]["claims"])
            or any(row.get("faithful") is not True for row in mathematical["value"]["claims"].values())
            or not semantic.get("review_context_sha256")
            or semantic["review_context_sha256"] != mathematical.get("review_context_sha256")):
        raise _binding_error("Evidence whole-body fallback lost its positive independent pair.")
    if body.get("phase") == "fresh_recovery":
        state = job["fresh_recovery"]
        try:
            proposal = state["proposal"]
            source_hash = state["binding"]["reconstruction_source_sha256"]
            public = (state.get("version") in (2, 3) and isinstance(proposal["text"], str)
                      and proposal["sha256"] == _hash_body(proposal["text"])
                      and json.loads(proposal["text"])["input_sha256"] == source_hash
                      and _render_blind_construction(proposal["text"], source_hash, native_check=False) == body["text"]
                      and state["rendered"]["sha256"] == body["sha256"])
        except (KeyError, TypeError, ValueError):
            public = False
        if not public:
            raise _binding_error("Evidence whole-body fallback is not a public construction.")
    return {"version": 1, "binding": binding, "body_index": body_index, "audit_index": audit_index,
        "body_sha256": body["sha256"], "audit_sha256": _hash_json(reviewed), "generation": audit["generation"],
        "input_sha256": audit["input_sha256"], "ledger_sha256": audit["ledger_sha256"],
        "semantic_component_sha256": _hash_json(semantic), "math_component_sha256": _hash_json(mathematical),
        "review_context_sha256": semantic["review_context_sha256"],
        "review_history_sha256": _hash_json({"audits": job["audits"], "components": job["quality_components"]}),
        "failure": {"error": job["error"], "body_index": len(bodies) - 1, "body_sha256": later_body["sha256"],
                    "audit_index": len(audits) - 1, "audit_sha256": _hash_json(later_audit)},
        "view": {"request_fulfilled": False, "requested_evidence_available": reviewed["requested_evidence_available"],
                 "evidence_supported": True, "scope_proportionate": reviewed["scope_proportionate"],
                 "explanation_complete": False, "revision_required": True}}


def _validate_blind_delivery(job: dict[str, object], body: dict, audit: dict) -> None:
    if "reviewed_pair_fallback" in job:
        receipt = job["reviewed_pair_fallback"]
        if (not isinstance(receipt, dict)
                or any(type(receipt.get(key)) is not int for key in ("version", "body_index", "audit_index", "generation"))
                or not isinstance(receipt.get("failure"), dict)
                or any(type(receipt["failure"].get(key)) is not int for key in ("body_index", "audit_index"))
                or receipt != _reviewed_pair_fallback_receipt(
                job, job.get("delivery_body_index"), job.get("delivery_audit_index"))
                or body["sha256"] != receipt["body_sha256"] or _hash_json(audit["value"]) != receipt["audit_sha256"]):
            raise _binding_error("Evidence whole-body fallback receipt changed.")
        return
    state = job.get("fresh_recovery")
    if not job.get("blind_reconstruction_required") and not (isinstance(state, dict) and state.get("mode") == "blind"):
        return
    if (not isinstance(state, dict) or state.get("mode") != "blind" or state.get("status") != "reviewed"
            or not isinstance(state.get("final_review"), dict)
            or audit.get("request_binding") != _review_binding(job)
            or audit["generation"] < state["final_review"]["generation"]):
        raise _binding_error("Evidence reviewed delivery requires the final blind reconstruction review.")
    seen = set()
    while body["sha256"] != state["assembly"]["sha256"] and body["sha256"] not in seen:
        seen.add(body["sha256"])
        body = next((row for row in reversed(job["bodies"]) if row["sha256"] == body.get("parent_sha256")), None)
        if body is None:
            break
    if body is None or body["sha256"] != state["assembly"]["sha256"]:
        raise _binding_error("Evidence reviewed delivery has no lineage to the integrated assembly.")


def _validate_certified_program(job: dict[str, object], spec: dict[str, object], binding: dict[str, object]) -> None:
    if "certified_request_program" not in job:
        return
    retained, capability = job["certified_request_program"], job.get("capability_certification")
    if (not isinstance(retained, dict) or set(retained) != {"binding", "receipt"}
            or retained.get("binding") != binding or job.get("plan") is not None
            or not job.get("planning_unavailable") or not isinstance(capability, dict)
            or capability.get("status") != "failed" or capability.get("granted") is not False):
        raise _binding_error("Evidence review-only program state or binding changed.")
    receipt = retained["receipt"]
    if (not isinstance(receipt, dict) or set(receipt) != {
            "version", "generation", "requests_sha256", "certificate_sha256", "certificate"}
            or type(receipt.get("version")) is not int or receipt["version"] != 1
            or type(receipt.get("generation")) is not int or not 1 <= receipt["generation"] <= 1_000_000
            or receipt.get("requests_sha256") != _hash_json(spec["requests"])
            or receipt.get("certificate_sha256") != _hash_json(receipt.get("certificate"))):
        raise _binding_error("Evidence review-only program receipt changed.")
    certificate = receipt["certificate"]
    if (not isinstance(certificate, dict) or set(certificate) != {"accepted", "corrected", "plan", "audit"}
            or certificate.get("accepted") is not True or type(certificate.get("corrected")) is not bool
            or not isinstance(certificate.get("plan"), dict) or not isinstance(certificate.get("audit"), dict)
            or not isinstance(certificate["plan"].get("units"), list) or not 1 <= len(certificate["plan"]["units"]) <= 12
            or any(not isinstance(unit, dict) for unit in certificate["plan"]["units"])
            or any(certificate["audit"].get(key) is not True for key in (
                "request_coverage", "scope_proportionate", "resolution_modes_valid",
                "external_requirements_valid", "visual_requirements_valid"))
            or certificate["audit"].get("issues") != []):
        raise _binding_error("Evidence review-only program has no original accepted certificate.")


def _projection_ranges(text: str) -> list[tuple[int, int, str]]:
    parts, start = [], 0
    for match in re.finditer(rf"\n{_ECMA_SPACE}*\n", text):
        if re.fullmatch(rf"{_ECMA_SPACE}*", text[start:match.start()]) is None:
            parts.append((start, match.start(), text[start:match.start()]))
        start = match.end()
    if re.fullmatch(rf"{_ECMA_SPACE}*", text[start:]) is None:
        parts.append((start, len(text), text[start:]))
    if not 1 <= len(parts) <= 96:
        raise _error("Evidence projection paragraph bound is invalid.")
    return parts


def _projection_parts(text: str) -> list[str]:
    return [part for _start, _end, part in _projection_ranges(text)]


def _projection_claims(value: object, count: int, ledger: dict) -> dict[int, dict]:
    claims = value.get("claims") if isinstance(value, dict) else None
    if (not isinstance(claims, list) or len(claims) != count
            or any(not isinstance(row, dict) or type(row.get("segment_id")) is not int for row in claims)
            or {row["segment_id"] for row in claims} != set(range(count))
            or value.get("quality") not in ("useful_complete", "useful_limited", "refusal", "unusable")
            or any(row.get("verdict") not in ("supported", "conditional", "contradicted", "unverified")
                   or row.get("support_type") not in ("content", "support_boundary", "non_substantive")
                   or not isinstance(row.get("evidence_ids"), list) or len(row["evidence_ids"]) > len(ledger)
                   or any(not isinstance(key, str) or key not in ledger for key in row["evidence_ids"])
                   or len(set(row["evidence_ids"])) != len(row["evidence_ids"]) for row in claims)
            or any(type(value.get(key)) is not bool for key in (
                "request_fulfilled", "requested_evidence_available", "evidence_supported", "scope_proportionate",
                "explanation_complete", "revision_required"))):
        raise _error("Evidence projection claims lost their original paragraph identities.")
    return {row["segment_id"]: row for row in claims}


def _projection_context(value: object, count: int) -> dict[str, object]:
    table = value.get("retention_context") if isinstance(value, dict) else None
    if not isinstance(table, dict) or len(table) > count:
        raise _error("Evidence projection has no independent context authority.")
    for key, needed in table.items():
        if (key not in {str(index) for index in range(count)} or needed is not None and (
                not isinstance(needed, list) or len(needed) >= count
                or any(type(index) is not int or not 0 <= index < count or str(index) == key for index in needed)
                or len(set(needed)) != len(needed))):
            raise _error("Evidence projection context references are invalid.")
    return table


def _projection_effective_context(job: dict[str, object], role: str, audit: dict, count: int) -> dict[str, object]:
    tables = []
    for component in job["quality_components"]:
        if (not isinstance(component, dict) or component.get("rejected") is True or component.get("role") != role
                or component.get("answer_sha256") != audit["answer_sha256"]
                or component.get("input_sha256") != audit["input_sha256"]
                or job.get("bounded_answer_contract") == 1
                and component.get("generation") != _review_component_generation(audit, role)):
            continue
        try:
            tables.append(_projection_context(component.get("value"), count))
        except PiExecutionError:
            return {str(index): None for index in range(count)}
    # Prior components can only restrict the real completed pair, never grant authority.
    return {str(index): sorted({dependency for table in tables for dependency in table[str(index)]})
            if tables and all(isinstance(table.get(str(index)), list) for table in tables) else None
            for index in range(count)}


def _citation_negative_settled(job: dict, record: dict, index: int,
                               verified: _VerifiedSourceReview | None) -> bool:
    if not isinstance(verified, _VerifiedSourceReview):
        return False
    contract = verified.native.get("citation_attribution")
    relink = job.get("citation_relink")
    if (not isinstance(contract, dict) or not isinstance(relink, dict)
            or relink.get("status") != "reviewed"
            or any(relink.get(key) != contract.get(key) for key in (
                "base_generation", "semantic_component_sha256", "math_component_sha256"))
            or relink.get("generation") != verified.native.get("generation")
            or record.get("generation") != contract["base_generation"]
            or record.get("answer_sha256") != relink.get("answer_sha256")
            or record.get("input_sha256") != verified.native.get("input_sha256")
            or not any(record is audit for audit in job.get("audits", []))):
        return False
    original = next((row for row in job["quality_components"] if _hash_json(row)
                     == contract["semantic_component_sha256"]), None)
    prior = next((row for row in job["quality_components"] if _hash_json(row)
                  == contract["math_component_sha256"]), None)
    current = next((row for row in job["audits"] if row.get("generation") == verified.native["generation"]
                    and row.get("answer_sha256") == record["answer_sha256"]
                    and row.get("input_sha256") == record["input_sha256"]
                    and row.get("value", {}).get("independent_math") == verified.value), None)
    if not original or not prior or not current or current["value"].get("citation_attribution") != contract:
        return False
    positive = lambda value: next((row.get("verdict") in ("supported", "conditional")
        for row in value.get("claims", []) if row.get("segment_id") == index), False)
    literals = [key for key in verified.value["claims"] if key.split(":", 1)[0] == str(index)]
    return (positive(original["value"]) and positive(current["value"]) and bool(literals)
            and all(prior["value"]["claims"].get(key, {}).get("faithful") is True
                    and verified.value["claims"][key].get("faithful") is True
                    and key not in current["value"].get("citation_rejected_statement_ids", []) for key in literals))


def _projection_negatives(job: dict[str, object], body_hash: str, count: int, statements: set[str],
                         *, verified_review: _VerifiedSourceReview | None = None) -> set[int]:
    blocked = set()
    if isinstance(verified_review, _VerifiedSourceReview) and verified_review.native.get("citation_attribution"):
        checked = _ReviewedComponents(math_fidelity_reviewer=verified_review.native)
        checked.source_review = verified_review
        _checked_source_review(job, checked)
    for record in job.get("audits", []) + job.get("quality_components", []):
        if not isinstance(record, dict) or record.get("answer_sha256") != body_hash:
            continue
        value, role = record.get("value"), record.get("role", "semantic_reviewer")
        if not isinstance(value, dict):
            continue
        local, scoped_negative = set(), False
        if value.get("quality") in ("refusal", "unusable"):
            raise _binding_error("Evidence projection has a whole-body semantic veto.")
        rows = value.get("claims")
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict) and row.get("verdict") in ("contradicted", "unverified"):
                    index = row.get("segment_id")
                    if type(index) is not int or not 0 <= index < count:
                        raise _binding_error("Evidence projection has an unscoped negative claim.")
                    scoped_negative = True
                    if row["verdict"] == "unverified" and _citation_negative_settled(job, record, index, verified_review):
                        continue
                    local.add(index)
        elif role == "semantic_reviewer" and rows is not None:
            raise _binding_error("Evidence projection has unscoped semantic findings.")
        if value.get("evidence_supported") is False and not scoped_negative:
            raise _binding_error("Evidence projection has unscoped negative factual support.")
        if role == "math_fidelity_reviewer":
            rows = value.get("claims", {})
            if not isinstance(rows, dict):
                raise _binding_error("Evidence projection has unscoped mathematical findings.")
            for key, row in rows.items():
                if isinstance(row, dict) and row.get("faithful") is False:
                    match = re.fullmatch(r"(0|[1-9][0-9]*):(0|[1-9][0-9]*)", key)
                    if match is None or key not in statements:
                        raise _binding_error("Evidence projection has an unscoped negative formula.")
                    if not _mathematical_negative_settled(job, record, key, verified_review):
                        local.add(int(match[1]))
        blocked.update(local)
    return blocked


def _projection_refs(value: object, allowed: object, *, nonempty: bool = False) -> bool:
    return (isinstance(allowed, (dict, list, set, tuple)) and isinstance(value, list) and (bool(value) or not nonempty)
            and all(isinstance(key, str) and key in allowed for key in value)
            and len(set(value)) == len(value))


def _projection_visual_shape(value: object, obligations: list[str]) -> bool:
    if not isinstance(value, dict):
        return False
    targets, supported, unresolved = (value.get(key) for key in (
        "target_obligation_ids", "supported_obligation_ids", "unresolved_obligation_ids"))
    if (not _projection_refs(targets, obligations, nonempty=True) or len(targets) > 8
            or not _projection_refs(supported, targets) or not _projection_refs(unresolved, targets)
            or set(supported) & set(unresolved) or set(supported + unresolved) != set(targets)):
        return False
    observations, missing = value.get("observations", []), value.get("missing_evidence", [])
    if (not isinstance(observations, list) or len(observations) > 12
            or not isinstance(missing, list) or len(missing) > 9):
        return False
    for rows, allowed, limit in ((observations, supported, 900), (missing, targets, 240)):
        if any(not isinstance(row, dict) or not isinstance(row.get("text"), str)
               or not row["text"].strip() or len(row["text"].strip()) > limit
               or not _projection_refs(row.get("obligation_ids"), allowed, nonempty=True) for row in rows):
            return False
    if (not set(supported).issubset({key for row in observations for key in row["obligation_ids"]})
            or not set(unresolved).issubset({key for row in missing for key in row["obligation_ids"]})
            or "pending_obligation_ids" in value
            and not _projection_refs(value["pending_obligation_ids"], unresolved)):
        return False
    rejections = value.get("source_audit_rejections", [])
    if not isinstance(rejections, list) or len(rejections) > 24:
        return False
    seen = set()
    for row in rejections:
        if (not isinstance(row, dict) or not isinstance(row.get("id"), str)
                or not re.fullmatch(r"source-gap-[a-f0-9]{16}", row["id"]) or row["id"] in seen
                or type(row.get("observation_index")) is not int or not 0 <= row["observation_index"] < 12
                or not isinstance(row.get("text"), str) or not 1 <= len(row["text"]) <= 900
                or not _projection_refs(row.get("obligation_ids"), targets, nonempty=True)
                or not isinstance(row.get("failed_parts"), list) or not 1 <= len(row["failed_parts"]) <= 64):
            return False
        seen.add(row["id"])
        end = 0
        for span in row["failed_parts"]:
            if (not isinstance(span, dict) or type(span.get("start")) is not int or type(span.get("end")) is not int
                    or not end <= span["start"] < span["end"] <= len(row["text"].encode("utf-16-le")) // 2):
                return False
            end = span["end"]
    return (value.get("status") == "resolved" and len(supported) == len(targets) and not unresolved and not missing
            or value.get("status") == "partial" and bool(supported) and bool(unresolved or missing)
            or value.get("status") == "unresolved" and not supported and len(unresolved) == len(targets))


def _projection_observed_visuals(job: dict, observed: set[str]) -> set[str]:
    identity = {"source_id": job["source_id"], "artifact_generation": job["generation"]}
    result = _observed_document_ids(job, identity, tool="docpin_visual_evidence")
    reads = job.get("source_visual_reads", [])
    if not isinstance(reads, list) or len(reads) > 3:
        return result
    for row in reads:
        if not isinstance(row, dict):
            continue
        key = row.get("evidence_id")
        if not isinstance(key, str):
            continue
        record, certificate = job["ledger"].get(key), row.get("certificate")
        current = next((item for item in job.get("visuals", []) if item.get("evidence_id") == key), None)
        if (not isinstance(record, dict) or not isinstance(certificate, dict) or not isinstance(current, dict)
                or row.get("origin") not in ("host_unread_equation", "host_unread_native") or row.get("status") != "complete"
                or any(row.get(name) != job[name] for name in ("request_id", "input_receipt", "source_id", "generation"))
                or key not in observed or record.get("kind") not in (
                    ("equation",) if row.get("origin") == "host_unread_equation" else ("equation", "table", "algorithm"))
                or record.get("visual_available") is not True
                or not isinstance(record.get("pages"), list) or row.get("page") not in record["pages"]
                or row.get("source_record_sha256") != _hash_json(record)
                or row.get("certificate_sha256") != _hash_json(certificate)
                or any(certificate.get(name) != row.get(name) for name in ("source_id", "generation", "evidence_id", "page"))
                or any(current.get(name) != certificate.get(name) for name in ("source_id", "generation", "page"))
                or not _projection_refs(row.get("obligation_ids"), certificate.get("target_obligation_ids", []), nonempty=True)
                or len(row["obligation_ids"]) > 8
                or set(row["obligation_ids"]) != set(certificate.get("target_obligation_ids", []))
                or not _projection_refs(current.get("target_obligation_ids"), row["obligation_ids"])
                or len(current["target_obligation_ids"]) != len(row["obligation_ids"])):
            continue
        result.add(key)
    return result


def _projection_local_sources(job: dict, observed: set[str]) -> tuple[dict | None, list[dict]]:
    closure, plan = job.get("closure"), job.get("plan")
    if (not isinstance(closure, dict) or not isinstance(closure.get("audit"), dict) or closure["audit"].get("accepted") is not True
            or not isinstance(plan, dict) or not isinstance(plan.get("units"), list)
            or not isinstance(closure.get("closure"), dict) or not isinstance(closure["closure"].get("units"), list)):
        return None, []
    units, scope = closure["closure"]["units"], plan["units"]
    if len(units) != len(scope) or not 1 <= len(scope) <= 12:
        raise _binding_error("Evidence local projection lost its original closure units.")
    obligations, derivations, pairs = [], [], []
    for index, (unit, planned) in enumerate(zip(units, scope)):
        if (not isinstance(unit, dict) or type(unit.get("request_unit")) is not int or unit["request_unit"] != index
                or unit.get("state") not in ("closed", "open", "contested") or not isinstance(planned, dict)
                or not isinstance(planned.get("obligations"), list)
                or any(not isinstance(row, dict) or not isinstance(row.get("id"), str) for row in planned["obligations"])):
            raise _binding_error("Evidence local projection has invalid original units.")
        ids = [row["id"] for row in planned["obligations"]]
        if (len(set(ids)) != len(ids) or not _projection_refs(unit.get("unresolved_obligation_ids"), ids)
                or not isinstance(unit.get("support_joins"), list) or not isinstance(planned.get("derivations", []), list)
                or any(not isinstance(row, dict) or not isinstance(row.get("id"), str)
                       or not _projection_refs(row.get("depends_on"), ids) for row in planned.get("derivations", []))
                or not isinstance(planned.get("visual_policy", {}), dict)
                or not _projection_refs(planned.get("visual_policy", {}).get("required_obligation_ids", []), ids)
                or not _projection_refs(planned.get("external_obligation_ids", []), ids)):
            raise _binding_error("Evidence local projection has invalid original obligations.")
        obligations.extend(ids)
        derivations.extend(row["id"] for row in planned.get("derivations", []))
        joined = set()
        for join in unit["support_joins"]:
            if (not isinstance(join, dict) or join.get("obligation_id") not in ids
                    or join["obligation_id"] in joined
                    or not _projection_refs(join.get("document_ids"), [key for key in job["ledger"] if not key.startswith("web-")])
                    or not _projection_refs(join.get("external_ids"), [key for key in job["ledger"] if key.startswith("web-")])):
                raise _binding_error("Evidence local projection has invalid original source joins.")
            joined.add(join["obligation_id"])
            pairs.extend((key, join["obligation_id"]) for key in join["document_ids"])
    if (len(set(obligations)) != len(obligations) or len(set(derivations)) != len(derivations)
            or len(set(pairs)) != len(pairs)):
        raise _binding_error("Evidence local projection has duplicate original bindings.")
    visuals = job.get("visuals", [])
    visual_ids = {row["evidence_id"] for row in visuals}
    checked = closure.get("visualCertificates", [])
    same_visuals = isinstance(checked, list) and _hash_json(checked) == _hash_json(visuals)
    observed_visuals = _projection_observed_visuals(job, observed)
    bindings = []
    for key, obligation in pairs:
        record = job["ledger"][key]
        if (key not in observed or not isinstance(record, dict) or record.get("id") != key
                or any(name in record and record[name] != value for name, value in (
                    ("source_id", job["source_id"]), ("generation", job["generation"]),
                    ("artifact_generation", job["generation"])))):
            continue
        visual = next((row for row in visuals if row["evidence_id"] == key), None)
        native = (key not in visual_ids and re.fullmatch(r"(?:txt|cap)-\d{4,8}-[a-f0-9]{8}", key, re.I)
                  and record.get("kind") in ("text", "caption") and record.get("text_available") is not False
                  and isinstance(record.get("text"), str) and record["text"].strip()
                  and isinstance(record.get("provenance"), list)
                  and any(isinstance(row, dict) and row.get("origin") == "docling_native" for row in record["provenance"]))
        pages = record.get("pages", [])
        page = next((value for value in pages if type(value) is int and value > 0),
                    record.get("page", 0) if record.get("kind") == "page" else 0) if isinstance(pages, list) else 0
        verified = (visual is not None and same_visuals and key in observed_visuals
                    and len(visual_ids) == len(visuals) and record.get("visual_available") is True
                    and visual.get("source_id") == job["source_id"] and visual.get("generation") == job["generation"]
                    and visual.get("kind") == record.get("kind") and type(visual.get("page")) is int and visual["page"] == page
                    and _hash_json(visual.get("bbox")) == _hash_json("full-page" if record.get("kind") == "page" else record.get("bbox"))
                    and _projection_visual_shape(visual, obligations) and obligation in visual["supported_obligation_ids"]
                    and any(obligation in row["obligation_ids"] for row in visual["observations"]))
        if not native and not verified:
            continue
        projected = dict(record)
        if verified and visual["status"] == "resolved" and projected.get("text_available") is False:
            del projected["text_available"]
        projected.pop("id", None)
        if (isinstance(projected.get("preview"), str) and isinstance(projected.get("text"), str)
                and projected["text"].startswith(projected["preview"])):
            del projected["preview"]
        bindings.append({"evidence_id": key, "obligation_id": obligation, "record_sha256": _hash_json(projected),
                         "kind": "visual" if verified else "native", **({"visual_sha256": _hash_json(visual)} if verified else {})})
    context = ({"version": 1, "source_id": job["source_id"], "generation": job["generation"],
                "input_receipt": job["input_receipt"], "bindings": bindings} if bindings else None)
    return context, scope


def _projection_local_plan(job: dict, audit: dict, semantic: dict, mathematical: dict,
                           context: dict, scope: list[dict], statements: list[str]) -> dict | None:
    checkpoints = [row for row in job["quality_components"] if isinstance(row, dict)
                   and row.get("role") == "quality_local_support_plan" and row.get("generation") == audit["generation"]
                   and row.get("answer_sha256") == audit["answer_sha256"] and row.get("input_sha256") == audit["input_sha256"]
                   and row.get("review_context_sha256") == semantic["review_context_sha256"]]
    math = mathematical["value"]
    # A budgeted-out local wire emits neither artifact and grants no direct authority.
    if not checkpoints and "fixed_local_bindings" not in math:
        return None
    if len(context["bindings"]) > 1536:
        raise _binding_error("Evidence local projection exceeds its original fixed binding bound.")
    obligations = [row["id"] for unit in scope for row in unit["obligations"]]
    derivations = [row["id"] for unit in scope for row in unit.get("derivations", [])]
    original_pairs = {(evidence, join["obligation_id"]) for unit in job["closure"]["closure"]["units"]
                      for join in unit["support_joins"] for evidence in join["document_ids"]}
    selections, targets = [], []
    for claim in semantic["value"]["claims"]:
        if claim["verdict"] not in ("supported", "conditional") or claim["support_type"] != "content":
            continue
        if "local_support_bindings" not in claim:
            continue
        if (not _projection_refs(claim.get("evidence_ids"), job["ledger"], nonempty=True)
                or not _projection_refs(claim.get("obligation_ids"), obligations, nonempty=True)
                or not _projection_refs(claim.get("derivation_ids"), derivations)):
            raise _binding_error("Evidence local projection changed the native selection.")
        selected = {key: claim[key] for key in ("segment_id", "evidence_ids", "obligation_ids", "derivation_ids")}
        pairs = claim.get("local_support_bindings")
        if (not isinstance(pairs, list) or len(pairs) > 1536
                or any(not isinstance(pair, dict) or set(pair) != {"evidence_id", "obligation_id"}
                       or pair["evidence_id"] not in claim["evidence_ids"] or pair["obligation_id"] not in claim["obligation_ids"]
                       or (pair["evidence_id"], pair["obligation_id"]) not in original_pairs
                       for pair in pairs)
                or len({_hash_json(pair) for pair in pairs}) != len(pairs)):
            raise _binding_error("Evidence local projection has no exact native binding selection.")
        selected["local_support_bindings"] = pairs
        current = [{"id": f"l{claim['segment_id']}.{index}", "segment_id": claim["segment_id"],
                    "statement_ids": [key for key in statements if int(key.split(":")[0]) == claim["segment_id"]],
                    "derivation_ids": claim["derivation_ids"], "source": binding}
                   for index, binding in enumerate(context["bindings"])
                   if any(pair["evidence_id"] == binding["evidence_id"] and pair["obligation_id"] == binding["obligation_id"]
                          for pair in pairs)]
        if current:
            selections.append(selected)
            targets.extend(current)
            if len(targets) > 1536:
                raise _binding_error("Evidence local projection exceeds its original fixed target bound.")
    plan = ({"version": 1, "input_sha256": audit["input_sha256"], "answer_sha256": audit["answer_sha256"],
             "source_id": job["source_id"], "generation": job["generation"], "input_receipt": job["input_receipt"],
             "claims": selections, "targets": targets} if selections else None)
    fields = {"role", "generation", "review_context_sha256", "answer_sha256", "input_sha256", "value",
              "source_context", "closure_sha256", "events", "duration_ms"}
    if (plan is not None and (not checkpoints or len(_encoded(plan, canonical=False)) > 512 * 1024)
            or any(set(row) != fields or type(row["generation"]) is not int
            or row["events"] != [] or row["duration_ms"] != 0 or type(row["duration_ms"]) is not int
            or row["closure_sha256"] != _hash_json(job["closure"])
            or _hash_json(row["source_context"]) != _hash_json(context) or _hash_json(row["value"]) != _hash_json(plan)
            for row in checkpoints)):
        raise _binding_error("Evidence local projection lost its exact host plan/context checkpoint.")
    if plan is None:
        if "fixed_local_bindings" in math:
            raise _binding_error("Evidence local projection has an unbound fixed plan.")
        return None
    fixed = math.get("fixed_local_bindings")
    if (not isinstance(fixed, dict) or set(fixed) != {"version", "plan_sha256", "judgments"}
            or type(fixed["version"]) is not int or fixed["version"] != 1 or fixed["plan_sha256"] != _hash_json(plan)
            or not isinstance(fixed["judgments"], dict) or set(fixed["judgments"]) != {row["id"] for row in targets}
            or set(math) - {"claims", "derivations", "external_requirements", "retention_context",
                            "fixed_local_bindings", "fixed_external_bindings"}
            or any(key in math for key in ("local_citation_bindings", "citation_bindings"))):
        raise _binding_error("Evidence local projection has invalid native fixed bindings.")
    for target in targets:
        _projection_local_judgment(fixed["judgments"][target["id"]], target)
    for selection in selections:
        local_ids = [key for key in selection["evidence_ids"] if not key.startswith("web-")]
        represented = (bool(local_ids) and all(any(target["segment_id"] == selection["segment_id"]
            and target["source"]["evidence_id"] == key for target in targets) for key in local_ids)
            and (any(key.startswith("web-") for key in selection["evidence_ids"])
                 or all(any(target["segment_id"] == selection["segment_id"] and target["source"]["obligation_id"] == key
                            for target in targets) for key in selection["obligation_ids"]))
            and all(any(target["segment_id"] == selection["segment_id"]
                        and target["source"]["evidence_id"] == pair["evidence_id"]
                        and target["source"]["obligation_id"] == pair["obligation_id"] for target in targets)
                    for pair in selection["local_support_bindings"]))
        if not represented:
            continue
        for statement in (key for key in statements if int(key.split(":")[0]) == selection["segment_id"]):
            projected = {target["source"]["evidence_id"] for target in targets
                         if fixed["judgments"][target["id"]]["supported"]
                         and statement in fixed["judgments"][target["id"]]["statement_ids"]}
            row = math["claims"][statement]
            if (set(key for key in row["evidence_ids"] if not key.startswith("web-")) != projected
                    or row.get("supplementary_bindings")):
                raise _binding_error("Evidence local projection changed host-projected statement sources.")
    for row in job["quality_components"]:
        if (not isinstance(row, dict) or row.get("role") != "quality_fixed_local_negative"
                or row.get("generation") != audit["generation"] or row.get("plan_sha256") != _hash_json(plan)
                or row.get("answer_sha256") != audit["answer_sha256"] or row.get("input_sha256") != audit["input_sha256"]
                or row.get("review_context_sha256") != semantic["review_context_sha256"]):
            continue
        receipt = {key: value for key, value in row.items() if key != "negative_sha256"}
        if (set(receipt) != {"role", "generation", "review_context_sha256", "answer_sha256", "input_sha256",
                            "plan_sha256", "submission_sha256", "judgments", "events", "duration_ms"}
                or row.get("negative_sha256") != _hash_json(receipt) or type(row.get("generation")) is not int
                or row.get("events") != [] or type(row.get("duration_ms")) is not int or row["duration_ms"] != 0
                or not isinstance(row.get("submission_sha256"), str) or not _SHA256.fullmatch(row["submission_sha256"])
                or not isinstance(row.get("judgments"), dict) or not set(row["judgments"]).issubset(fixed["judgments"])):
            raise _binding_error("Evidence local projection has an invalid native negative receipt.")
        for key, negative in row["judgments"].items():
            target = next(target for target in targets if target["id"] == key)
            _projection_local_judgment(negative, target)
            positive = fixed["judgments"][key]
            if positive["supported"] and (not negative["supported"] and (positive["statement_ids"] or positive["direct_statement_ids"])
                    or not set(positive["statement_ids"]).issubset(negative["statement_ids"])
                    or not set(positive["direct_statement_ids"]).issubset(negative["direct_statement_ids"])):
                raise _binding_error("Evidence local projection promotes a fixed local negative.")
    return plan


def _projection_local_judgment(row: object, target: dict) -> None:
    if (not isinstance(row, dict) or set(row) != {"supported", "statement_ids", "direct_statement_ids", "issue"}
            or type(row["supported"]) is not bool or not _projection_refs(row["statement_ids"], target["statement_ids"])
            or not _projection_refs(row["direct_statement_ids"], row["statement_ids"])
            or not isinstance(row["issue"], str) or len(row["issue"]) > 600
            or row["supported"] and not row["statement_ids"]
            or not row["supported"] and (row["direct_statement_ids"] or not row["issue"].strip())):
        raise _binding_error("Evidence local projection has an invalid literal binding judgment.")


def _projection_external_table(job: dict) -> list[dict]:
    authorities = job.get("accepted_external_authority")
    if authorities is None:
        authorities = [row.get("audit") for row in job.get("external_authority_records", []) if isinstance(row, dict)]
    if not isinstance(authorities, list) or len(authorities) > MAX_EXTERNAL_RECORDS:
        raise _binding_error("Evidence external projection has invalid accepted authority.")
    table, seen = [], set()
    for certificate in authorities:
        if not isinstance(certificate, dict) or not isinstance(certificate.get("source_id"), str):
            raise _binding_error("Evidence external projection has invalid source identity.")
        key = certificate["source_id"]
        if key not in job["ledger"]:
            continue
        record = job["ledger"][key]
        direct = (certificate.get("support_scope") == "direct" and certificate.get("authority") in ("primary", "official")
                  and (certificate.get("search_lane") == "canonical_identity" and certificate.get("source_role") == "canonical_artifact"
                       or certificate.get("search_lane") == "claim_relation" and (
                           certificate.get("source_role") in ("canonical_artifact", "direct_claim_artifact")
                           or certificate.get("source_role") == "institutional_reference" and certificate.get("authority") == "official")))
        orientation = (certificate.get("support_scope") == "orientation" and certificate.get("search_lane") == "claim_relation"
                       and certificate.get("source_role") == "orientation_reference"
                       and certificate.get("authority") in ("primary", "official", "secondary"))
        if (key in seen or not _EXTERNAL_ID.fullmatch(key) or not isinstance(record, dict)
                or set(certificate) - {"source_id", "search_lane", "authority", "claim_relation", "source_role", "acceptable",
                    "support_scope", "supported_obligation_ids", "support_spans", "support_bindings", "source_content_sha256",
                    "recovery_candidate_ids"}
                or certificate.get("acceptable") is not True or not (direct or orientation)
                or certificate.get("claim_relation") not in ("direct", "official")
                or not isinstance(certificate.get("source_content_sha256"), str) or not _SHA256.fullmatch(certificate["source_content_sha256"])
                or any(_hash_json(record.get(name)) != _hash_json(certificate.get(name)) for name in (
                    "source_id", "support_scope", "supported_obligation_ids", "support_spans", "support_bindings", "source_content_sha256"))):
            raise _binding_error("Evidence external projection lost its exact accepted source certificate.")
        seen.add(key)
        supported, spans, bindings = (certificate.get(name) for name in ("supported_obligation_ids", "support_spans", "support_bindings"))
        if (not isinstance(supported, list) or not 1 <= len(supported) <= 24
                or not _projection_refs(supported, supported)
                or any(len(value) > 80 or not re.fullmatch(r"unit-\d+-obligation-\d+", value) for value in supported)
                or not isinstance(spans, list) or not 1 <= len(spans) <= 12
                or any(not isinstance(span, str) or not span or span != re.sub(rf"^{_ECMA_SPACE}+|{_ECMA_SPACE}+$", "", span)
                       or len(span.encode("utf-16-le")) // 2 > 1600 for span in spans)
                or len(set(spans)) != len(spans) or sum(len(span.encode("utf-16-le")) // 2 for span in spans) > 12000
                or not isinstance(bindings, list) or len(bindings) != len(spans)):
            raise _binding_error("Evidence external projection has invalid original support spans.")
        indices, passages, reached = set(), set(), set()
        for binding in bindings:
            if (not isinstance(binding, dict) or set(binding) != {"span_index", "obligation_ids", "provenance"}
                    or type(binding["span_index"]) is not int or not 0 <= binding["span_index"] < len(spans)
                    or binding["span_index"] in indices
                    or not _projection_refs(binding["obligation_ids"], supported, nonempty=True)):
                raise _binding_error("Evidence external projection has invalid original span bindings.")
            provenance = binding["provenance"]
            if (not isinstance(provenance, dict) or set(provenance) != {
                    "passage_index", "excerpt_sha256", "start", "end", "offset_unit", "page_start", "page_end", "fragment_ids"}
                    or any(type(provenance[name]) is not int for name in ("passage_index", "start", "end", "page_start", "page_end"))
                    or not 0 <= provenance["passage_index"] < 24000 or not 0 <= provenance["start"] < provenance["end"] <= 24000
                    or provenance["end"] - provenance["start"] != len(spans[binding["span_index"]].encode("utf-16-le")) // 2
                    or provenance["offset_unit"] != "utf16" or not isinstance(provenance["excerpt_sha256"], str)
                    or not _SHA256.fullmatch(provenance["excerpt_sha256"])
                    or not 0 <= provenance["page_start"] <= provenance["page_end"] <= 1_000_000
                    or provenance["page_start"] == 0 and provenance["page_end"] != 0
                    or not _projection_refs(provenance["fragment_ids"], provenance["fragment_ids"])
                    or len(provenance["fragment_ids"]) > 12
                    or any(not re.fullmatch(r"fragment-[a-f0-9]{12}", value, re.I) for value in provenance["fragment_ids"])
                    or (provenance["excerpt_sha256"], provenance["passage_index"]) in passages):
                raise _binding_error("Evidence external projection has invalid original span provenance.")
            indices.add(binding["span_index"])
            passages.add((provenance["excerpt_sha256"], provenance["passage_index"]))
            reached.update(binding["obligation_ids"])
            table.extend({"evidence_id": key, "obligation_id": obligation, "span_index": binding["span_index"],
                          "support_scope": certificate["support_scope"], "source_content_sha256": certificate["source_content_sha256"]}
                         for obligation in binding["obligation_ids"])
        recovery = certificate.get("recovery_candidate_ids", [])
        if (reached != set(supported) or not _projection_refs(recovery, recovery) or len(recovery) > 2
                or any(not re.fullmatch(r"candidate-[a-f0-9]{12}", value, re.I) for value in recovery)):
            raise _binding_error("Evidence external projection changed its original authority targets.")
    if any(key.startswith("web-") and key not in seen for key in job["ledger"]):
        raise _binding_error("Evidence external projection has an unaccepted fetched web source.")
    return table


def _projection_external_witnesses(rows: object, table: list[dict], *, evidence: list[str] | None = None,
                                   obligations: list[str] | None = None) -> bool:
    if not isinstance(rows, list) or len(rows) > len(table):
        return False
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {"span_ref", "use"} or type(row["span_ref"]) is not int
                or not 0 <= row["span_ref"] < len(table) or row["span_ref"] in seen
                or row["use"] not in ("direct_fact", "derivation_premise", "orientation")):
            return False
        source = table[row["span_ref"]]
        if ((source["support_scope"] == "orientation") != (row["use"] == "orientation")
                or evidence is not None and source["evidence_id"] not in evidence
                or obligations is not None and source["obligation_id"] not in obligations):
            return False
        seen.add(row["span_ref"])
    return True


def _projection_reviewable_sources(job: dict, observed: set[str]) -> tuple[list[str], list[str]]:
    ledger, visuals = job["ledger"], {row["evidence_id"]: row for row in job.get("visuals", [])}
    closure = job.get("closure")
    without_policy = (job.get("source_review_contract") in (1, 2) and not (isinstance(closure, dict)
                      and isinstance(closure.get("audit"), dict) and closure["audit"].get("accepted") is True))
    units = [] if without_policy else job["closure"]["closure"]["units"]
    policy_ids = ({key for unit in units for join in unit["support_joins"]
                   for key in join["document_ids"] + join["external_ids"]} if not without_policy else set(ledger))

    def content(text):
        return isinstance(text, str) and re.fullmatch(rf"{_ECMA_SPACE}*", text) is None

    def visual_content(key, record):
        visual = visuals.get(key)
        if (not isinstance(visual, dict) or not STRUCTURE_ID_RE.fullmatch(key)
                or record.get("source_id") and record["source_id"] != visual.get("source_id")):
            return False
        supported, unresolved = visual.get("supported_obligation_ids", []), visual.get("unresolved_obligation_ids", [])
        if not isinstance(supported, list) or not supported or not isinstance(unresolved, list):
            return False
        targets = supported + unresolved
        if any(not isinstance(value, str) or not re.fullmatch(r"unit-\d+-obligation-\d+", value) for value in targets):
            return False
        # Readability uses the basic scout shape, not checked direct-support authority.
        basic = {**visual, "target_obligation_ids": targets}
        basic.pop("pending_obligation_ids", None)
        for name in ("observations", "missing_evidence"):
            if not isinstance(basic.get(name), list):
                basic[name] = []
        return _projection_visual_shape(basic, targets)

    def available(key, record):
        text = record.get("text_available") is not False and content(record.get("text"))
        rows = record.get("rows")
        table = (record.get("text_available") is not False and record.get("kind") == "table"
                 and re.fullmatch(r"tbl-\d{4,8}-[a-f0-9]{8}", key) and isinstance(rows, list) and bool(rows)
                 and all(isinstance(row, list) and all(isinstance(cell, str) for cell in row) for row in rows)
                 and any(content(cell) for row in rows for cell in row))
        return bool(key.startswith("web-") or text or table or visual_content(key, record))

    citable = [key for key, record in ledger.items() if key in policy_ids and available(key, record)
               and (key.startswith("web-") or key in observed)]
    supplementary, size = [], 0
    resolved_join = any(join["obligation_id"] not in unit["unresolved_obligation_ids"]
                        and (join["document_ids"] or join["external_ids"]) for unit in units for join in unit["support_joins"])
    if resolved_join and all(re.fullmatch(r"[A-Za-z0-9._-]{1,120}", job[key]) for key in ("source_id", "generation")):
        for key, record in ledger.items():
            if (key in policy_ids or key not in observed or key in visuals
                    or not re.fullmatch(r"txt-\d{4,8}-[a-f0-9]{8}", key, re.I) or record.get("id") != key
                    or record.get("kind") != "text" or record.get("text_available") is False or not content(record.get("text"))
                    or any(name in record and record[name] != value for name, value in (
                        ("source_id", job["source_id"]), ("generation", job["generation"]), ("artifact_generation", job["generation"])))):
                continue
            record_size = len(_encoded(record, canonical=False))
            if len(supplementary) >= 64 or size + record_size > 24 * 1024:
                continue
            size += record_size
            supplementary.append(key)
    return citable, supplementary


def _validate_effective_math_bridge(job: dict, body: dict, audit: dict, mathematical: dict,
                                  binding: dict, effective: object) -> None:
    fields = {"value", "withdrawn_native_negatives", "receipt_sha256", "native_component_sha256",
              "answer_sha256", "input_sha256", "request_binding_sha256"}
    if (not isinstance(effective, dict) or set(effective) != fields
            or effective["native_component_sha256"] != _hash_json(mathematical)
            or effective["answer_sha256"] != body["sha256"] or effective["input_sha256"] != audit["input_sha256"]
            or effective["request_binding_sha256"] != _hash_json(binding)
            or effective["value"] != audit.get("value", {}).get("independent_math")
            or not isinstance(effective["value"], dict) or not isinstance(effective["withdrawn_native_negatives"], list)
            or len(effective["withdrawn_native_negatives"]) > 4
            or effective["receipt_sha256"] is not None and (not isinstance(effective["receipt_sha256"], str)
                or not _SHA256.fullmatch(effective["receipt_sha256"]))):
        raise _binding_error("Evidence source bridge returned an invalid effective mathematical review.")
    original, value = mathematical["value"], effective["value"]
    withdrawals = effective["withdrawn_native_negatives"]
    if ((withdrawals or effective["receipt_sha256"] is not None) and not _counterexample_validation_binding(job)[0]
            or withdrawals and effective["receipt_sha256"] is None
            or set(original) != set(value) or not isinstance(original.get("claims"), dict)
            or not isinstance(value.get("claims"), dict) or set(original["claims"]) != set(value["claims"])
            or any(original[key] != value[key] for key in original if key != "claims")):
        raise _binding_error("Evidence source bridge changed mathematical authority outside its receipt.")
    settled = set()
    for descriptor in withdrawals:
        if (not isinstance(descriptor, dict) or set(descriptor) != {"statement_id", "native_submission_sha256",
                "native_row_sha256", "canonical_row_sha256"}
                or not isinstance(descriptor["statement_id"], str) or descriptor["statement_id"] in settled
                or any(not isinstance(descriptor[key], str) or not _SHA256.fullmatch(descriptor[key])
                       for key in descriptor if key != "statement_id")):
            raise _binding_error("Evidence source bridge returned an invalid exact negative descriptor.")
        key = descriptor["statement_id"]
        row = original["claims"].get(key)
        if (not isinstance(row, dict) or row.get("faithful") is not False or row.get("negative_basis") != "contradicted"
                or descriptor["canonical_row_sha256"] != _hash_json(row)
                or value["claims"][key] != {**row, "faithful": True, "negative_basis": "none", "issue": ""}
                or not any(part.get("native_submission_sha256") == descriptor["native_submission_sha256"]
                    and key in part.get("raw_value", {}).get("claims", {})
                    and _hash_json(part["raw_value"]["claims"][key]) == descriptor["native_row_sha256"]
                    for part in mathematical.get("math_partition", {}).get("accepted", []))):
            raise _binding_error("Evidence source bridge withdrew a different native/canonical negative.")
        settled.add(key)
    if any(original["claims"][key] != value["claims"][key] for key in original["claims"] if key not in settled):
        raise _binding_error("Evidence source bridge changed an unadjudicated mathematical judgment.")


def _validate_source_review_input(job: dict, body: dict, audit: dict, components: dict,
                                  *, retain_content: bool = False) -> set[str]:
    cached = _checked_source_review(job, components)
    if cached is not None:
        if (body.get("sha256") != cached.native.get("answer_sha256")
                or audit.get("input_sha256") != cached.native.get("input_sha256")
                or audit.get("value", {}).get("independent_math") != cached.value
                or retain_content and not cached.retain_content_eligible):
            raise _binding_error("Evidence cached source review differs from its exact body/audit.")
        return set(cached.citable_ids)
    version = job.get("source_review_contract")
    if type(version) is not int or version not in (1, 2):
        raise _binding_error("Evidence source review contract is invalid.")
    _private_check(job, None, request_question=job.get("question"))
    binding = _review_binding(job)
    semantic, mathematical = components["semantic_reviewer"], components["math_fidelity_reviewer"]
    if (audit.get("request_binding") != binding
            or audit.get("ledger_sha256") != _hash_json({"ledger": job["ledger"], "visuals": job.get("visuals", [])})
            or any(row.get("request_binding") != binding or type(row.get("generation")) is not int
                   or row["generation"] != _review_component_generation(audit, role) or not isinstance(row.get("value"), dict)
                   for role, row in components.items())
            or not isinstance(semantic.get("review_context_sha256"), str)
            or not _SHA256.fullmatch(semantic["review_context_sha256"])
            or mathematical.get("review_context_sha256") != semantic["review_context_sha256"]
            or any(session["events"][-1].get("event") != "tool_execution_end"
                   or session["events"][-1].get("status") != "complete" for session in audit["component_sessions"])):
        raise _binding_error("Evidence source review lost its exact native input/body pair.")
    claims = _projection_claims(audit["value"], len(_projection_parts(body["text"])), job["ledger"])
    _projection_claims(semantic["value"], len(claims), job["ledger"])
    observed = _observed_document_ids(job, {"source_id": job["source_id"], "artifact_generation": job["generation"]})
    citable, supplementary = _projection_reviewable_sources(job, observed)
    if version == 2:
        citable += [key for key in supplementary if isinstance(job["ledger"][key].get("provenance"), list)
                    and any(isinstance(row, dict) and row.get("origin") == "docling_native"
                            for row in job["ledger"][key]["provenance"])]
    marker = {"version": version, "source_id": job["source_id"], "generation": job["generation"],
              "input_receipt": job["input_receipt"], "original_closure_sha256": _hash_json(job.get("closure")),
              "allowed_evidence_ids": citable}
    if _source_literal_binding(job)[0]:
        marker["literal_sources"] = 1
    # A retained marker is an identity checksum, never native review authority.
    for row in (job, audit, *components.values(), *(component["value"] for component in components.values())):
        if "managed_source_review" in row:
            retained = row["managed_source_review"]
            if (not isinstance(retained, dict) or set(retained) != set(marker)
                    or type(retained.get("version")) is not int
                    or "literal_sources" in retained and type(retained["literal_sources"]) is not int
                    or any(retained.get(key) != value for key, value in marker.items() if key != "allowed_evidence_ids")
                    or not _projection_refs(retained.get("allowed_evidence_ids"), citable)
                    or version == 1 and retained != marker):
                raise _binding_error("Evidence source review marker differs from its rebuilt source allowlist.")
    _projection_external_table(job)
    visual_ids = _projection_observed_visuals(job, observed)
    cited = {key for claim in claims.values() for key in claim["evidence_ids"]}
    if version == 1:
        local_context, _scope = _projection_local_sources(job, observed)
        checked_visuals = {row["evidence_id"] for row in (local_context or {}).get("bindings", []) if row["kind"] == "visual"}
    else:
        # The v2 factory checks host-committed positives independently of semantic closure.
        checked_visuals = visual_ids
    if (not cited.issubset(citable) or any(row["evidence_id"] in cited and row["evidence_id"] not in checked_visuals
                                        for row in job.get("visuals", []))):
        raise _binding_error("Evidence source review cites an unaccepted or unchecked source.")
    # Rebuild the policy-free input with the real JS factory; do not replay a submitted positive marker.
    script = '''import fs from "node:fs";
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {qualityInputs, answerSourceContext, mergeQualityReviews, externalReviewReceiptValid, managedLanguageMismatches,
  sourceReviewedSupplementaryIds} from "./extensions/answer-quality.js";
import * as answerRuntime from "./scripts/pi_evidence_answer.mjs";
import {validateExternalReadingContext} from "./extensions/external-reading-context.js";
import {validRetentionContext} from "./extensions/review-retention.js";
import {literalSourceBindings} from "./extensions/answer-review-wire.js";
globalThis.fetch = () => {throw Error("source_review_network_forbidden");};
try {
  const packet = JSON.parse(fs.readFileSync(0, "utf8")), {job, body, audit, semantic, mathematical, binding} = packet;
  const {segments, certifiedProgramReviewContext, observedAcceptedExternalIds} = answerRuntime;
  const retainContentEligible = semantic.value.scope_proportionate === true
    && managedLanguageMismatches(semantic.value).length === 0;
  if (packet.retain_content) assert.ok(retainContentEligible);
  const hash = value => createHash("sha256").update(JSON.stringify(value)).digest("hex");
  const authority = job.accepted_external_authority
    ?? (job.external_authority_records || []).filter(row => row.audit?.acceptable === true).map(row => row.audit);
  let external = {};
  if (job.external_reading_context != null) {
    const identityBinding = answerRuntime.requestIdentityBinding(job);
    validateExternalReadingContext(job.external_reading_context, {ledger: job.ledger, authority, binding: identityBinding});
    assert.equal(job.external_reading_context_sha256, hash(job.external_reading_context));
    external = {externalReadingContext: job.external_reading_context, externalReadingContextBinding: identityBinding};
  } else assert.ok(!job.external_reading_context_sha256);
  let source = {question: job.question, body: body.text, parts: segments(body.text), ledger: job.ledger,
    sourcePublicIdentity: job.source_public_identity,
    visuals: job.visuals || [], authority, scopePlan: job.plan?.units || [], closure: job.closure,
    sourceIdentity: {source_id: job.source_id, generation: job.generation, input_receipt: job.input_receipt},
    observedEvidenceIds: packet.observed, observedVisualIds: packet.visuals,
    planningUnavailable: Boolean(job.planning_unavailable), requestContext: job.review_request_context || null,
    requestProgram: certifiedProgramReviewContext(job, undefined, binding), derivationReview: true, languageReview: true,
    proposedAdditionalContext: audit.proposed_additional_context || [], ...external,
    sourceReviewMode: job.source_review_contract, literalSourceReview: job.source_literal_contract === 1};
  if (Object.hasOwn(job, "counterexample_validation_contract")) {
    assert.equal(job.counterexample_validation_contract, 1);
    assert.equal(job.source_review_contract, 2);
    assert.equal(typeof answerRuntime.mathematicalReviewSource, "function");
    source = {...answerRuntime.mathematicalReviewSource(job, body.text, audit), languageReview: true};
    assert.equal(source.question, job.question);
    assert.equal(source.body, body.text);
    assert.deepEqual(source.ledger, job.ledger);
    assert.deepEqual(source.sourceIdentity,
      {source_id: job.source_id, generation: job.generation, input_receipt: job.input_receipt});
    assert.deepEqual([...source.observedEvidenceIds].sort(), [...packet.observed].sort());
    assert.deepEqual([...source.observedVisualIds].sort(), [...packet.visuals].sort());
  }
  source.literalSourceReview = job.source_literal_contract === 1;
  if (job.answer_presentation_version === 2)
    Object.assign(source, answerRuntime.evidenceBodyReviewContext(job, body.text, audit));
  source.mathNotationReview = job.math_notation_contract === 1;
  if (source.literalSourceReview) {
    assert.equal(typeof answerRuntime.publicWorkingDependencies, "function");
    source.declaredWorkingDependencies = answerRuntime.publicWorkingDependencies(job, body.text, audit.generation);
  }
  const input = qualityInputs(source), legacy = qualityInputs({...source, sourceReviewMode: false,
    groundedAuthoring: false, authorSourceUses: []});
  const marker = input.base.managed_source_review;
  if (job.source_review_contract === 1) {
    assert.deepEqual(marker, packet.marker);
    assert.deepEqual(input.citableIds, legacy.citableIds);
  } else {
    assert.ok(Array.isArray(input.sourceVisualBindings));
    const visualIds = new Set(source.visuals.map(row => row.evidence_id));
    const checked = new Set(input.sourceVisualBindings.map(row => row.evidence_id));
    assert.deepEqual(input.citableIds, [...legacy.citableIds,
      ...sourceReviewedSupplementaryIds(legacy.supplementaryCandidates, job.ledger)]
      .filter(id => !visualIds.has(id) || checked.has(id)));
    assert.ok(input.citableIds.every(id => packet.marker.allowed_evidence_ids.includes(id)));
    for (const claim of audit.value.claims) for (const id of claim.evidence_ids)
      assert.ok(input.citableIds.includes(id) && (!visualIds.has(id) || checked.has(id)));
  }
  for (const row of [job, audit, semantic, mathematical, semantic.value, mathematical.value])
    if (Object.hasOwn(row, "managed_source_review")) assert.deepEqual(row.managed_source_review, marker);
  assert.deepEqual(input.citableIds, marker.allowed_evidence_ids);
  assert.deepEqual(input.reviewableIds, input.citableIds);
  const expectedSources = qualityInputs({...source, sourceReviewMode: job.source_review_contract}).base;
  for (const key of ["exact_sources", "accepted_external_authority", "external_span_table"])
    assert.deepEqual(input.base[key], expectedSources[key]);
  for (const key of ["citation_policy", "fixed_local_support_context", "fixed_local_closure_sha256",
    "derived_review_candidates", "supplementary_local_candidates", "direct_external_context"])
    assert.ok(!Object.hasOwn(input.base, key));
  for (const key of ["citationPolicy", "localSupport", "derivationCandidates", "supplementaryCandidates"])
    assert.ok(!input[key]);
  assert.equal(input.input_sha256, audit.input_sha256);
  if (job.answer_presentation_version === 2)
    answerRuntime.verifyPreparedReviewPresentation(job, body, audit, input);
  assert.equal(input.answer_sha256, body.sha256);
  assert.deepEqual(mathematical.statement_ids, input.statements.map(row => row.id));
  assert.ok(validRetentionContext(semantic.value.retention_context, input.segmentIds));
  assert.ok(validRetentionContext(mathematical.value.retention_context, input.segmentIds));
  let effective = {value: mathematical.value, withdrawn_native_negatives: [], receipt_sha256: null};
  if (Object.hasOwn(job, "counterexample_validation_contract")) {
    const {effectiveMathematicalReview} = await import("./extensions/math-counterexample-validation.js");
    effective = effectiveMathematicalReview(mathematical, input, job.quality_components || []);
  }
  assert.deepEqual(Object.keys(effective).sort(), ["receipt_sha256", "value", "withdrawn_native_negatives"]);
  if (effective.receipt_sha256 !== null || effective.withdrawn_native_negatives.length > 0) {
    assert.equal(typeof answerRuntime.finalCounterexampleReviewAuthorized, "function");
    assert.equal(answerRuntime.finalCounterexampleReviewAuthorized(job, body.sha256, audit.generation), true);
  }
  assert.deepEqual(audit.value.independent_math, effective.value);
  if (source.literalSourceReview) for (const component of [semantic, mathematical])
    assert.ok(job.quality_components.some(row => hash(row) === hash(component)));
  const {supplementary_admission, derivation_admission, ...merged} = mergeQualityReviews(
    semantic.value, mathematical.value, input, job.quality_components || [],
    {inferenceContract: audit.derivation_admission?.version === 2 ? 2 : 1});
  assert.deepEqual(merged, audit.value);
  assert.deepEqual(supplementary_admission, audit.supplementary_admission);
  assert.deepEqual(derivation_admission, audit.derivation_admission);
  assert.ok(externalReviewReceiptValid(audit.value, input.base, audit.input_sha256, job.quality_components || []));
  const web = input.citableIds.filter(id => id.startsWith("web-"));
  const accepted = observedAcceptedExternalIds(job, job.ledger, authority);
  assert.ok(web.every(id => accepted.includes(id)));
  if (job.bounded_answer_contract === 1 && job.terminal_projection
    && job.terminal_projection.parent_body_index < job.bodies.length - 1)
    answerRuntime.validateTerminalProjection(job);
  // An older complete payload cannot bypass later vetoes by omitting the projection.
  if (job.bounded_answer_contract === 1 && job.prepared_payload && !job.terminal_projection
    && !job.reviewed_content_retention && job.delivery_body_index < job.bodies.length - 1)
    assert.equal(answerRuntime.fallbackExclusions(job, job.delivery_body_index)?.size, 0);
  const result = {verified: true, citable_ids: input.citableIds, retain_content_eligible: retainContentEligible,
    ...(source.literalSourceReview ? {declared_working_dependencies: input.base.declared_working_dependencies ?? null,
      literal_source_bindings: literalSourceBindings(input)} : {}),
    mathematical_review: {...effective, native_component_sha256: hash(mathematical),
      answer_sha256: input.answer_sha256, input_sha256: input.input_sha256, request_binding_sha256: hash(binding)}};
  const serialized = JSON.stringify(result);
  assert.ok(Buffer.byteLength(serialized, "utf8") <= 1024 * 1024);
  process.stdout.write(serialized);
} catch {process.exitCode = 1;}'''
    environment = {key: value for key, value in os.environ.items() if key not in {"NODE_OPTIONS", "NODE_PATH"}}
    environment["UV_THREADPOOL_SIZE"] = "1"
    packet = {"job": job, "body": body, "audit": audit, "semantic": semantic, "mathematical": mathematical,
              "binding": binding, "observed": [key for key in job["ledger"] if key in observed],
              "visuals": sorted(visual_ids), "marker": marker, "retain_content": retain_content}
    result = _run_readonly_verifier(script, _encoded(packet, canonical=False), environment)
    if result.returncode != 0 or len(result.stdout) > MAX_SOURCE_REVIEW_BRIDGE_BYTES:
        raise _binding_error("Evidence source review differs from its exact native sources, citations or audit.")
    try:
        verified = _decode(result.stdout)
    except PiExecutionError:
        raise _binding_error("Evidence source review returned an invalid source allowlist.") from None
    result_fields = {"verified", "citable_ids", "mathematical_review", "retain_content_eligible"}
    if _source_literal_binding(job)[0]:
        result_fields.update({"declared_working_dependencies", "literal_source_bindings"})
    if (not isinstance(verified, dict) or set(verified) != result_fields
            or verified["verified"] is not True or not _projection_refs(verified["citable_ids"], citable)
            or type(verified["retain_content_eligible"]) is not bool
            or retain_content and not verified["retain_content_eligible"]
            or not cited.issubset(verified["citable_ids"])
            or any(not key.startswith("web-") and key not in observed for key in verified["citable_ids"])
            or version == 1 and verified["citable_ids"] != citable):
        raise _binding_error("Evidence source review returned an invalid source allowlist.")
    literal_bindings = verified.get("literal_source_bindings")
    if _source_literal_binding(job)[0] and (not isinstance(literal_bindings, list)
            or not literal_bindings or len(literal_bindings) > 8192
            or any(not isinstance(value, str) or len(value) > 256 for value in literal_bindings)
            or len(set(literal_bindings)) != len(literal_bindings)):
        raise _binding_error("Evidence source review returned an invalid literal reference table.")
    effective = verified["mathematical_review"]
    _validate_effective_math_bridge(job, body, audit, mathematical, binding, effective)
    if isinstance(components, _ReviewedComponents):
        components.source_review = _VerifiedSourceReview(_SOURCE_REVIEW_AUTHORITY, job, mathematical,
            effective, verified["citable_ids"], verified["retain_content_eligible"], verified.get("declared_working_dependencies"),
            literal_bindings)
    return set(verified["citable_ids"])


def _projection_external_context_hash(job: dict, observed: set[str]) -> str:
    citable, supplementary = _projection_reviewable_sources(job, observed)
    ledger, visuals = job["ledger"], {row["evidence_id"]: row for row in job.get("visuals", [])}
    keys = {key: f"s{index}" for index, key in enumerate(citable + supplementary)}
    keys.update({key: f"u{index}" for index, key in enumerate(key for key in ledger if key not in keys)})
    web_sources = {}
    for key, record in ledger.items():
        if not key.startswith("web-"):
            continue
        projected = dict(record)
        if projected.get("id") == key:
            del projected["id"]
        if (isinstance(projected.get("preview"), str) and isinstance(projected.get("text"), str)
                and projected["text"].startswith(projected["preview"])):
            del projected["preview"]
        web_sources[key] = {"available_content": ["record.support_spans"], "record": projected,
                            **({"visual_certificate": visuals[key]} if key in visuals else {}), "source_key": keys[key]}
    authorities = job.get("accepted_external_authority")
    if authorities is None:
        authorities = [row.get("audit") for row in job.get("external_authority_records", []) if isinstance(row, dict)]
    return _hash_json({"web_sources": web_sources, "accepted_external_authority": authorities})


def _projection_external_plan(job: dict, audit: dict, semantic: dict, mathematical: dict,
                              table: list[dict], scope: list[dict], statements: list[str], observed: set[str]) -> dict:
    raw, math = semantic["value"], mathematical["value"]
    support = raw.get("external_statement_support")
    if (not isinstance(support, dict) or set(support) != {"version", "input_sha256", "answer_sha256", "statements"}
            or type(support["version"]) is not int or support["version"] != 1
            or support["input_sha256"] != audit["input_sha256"] or support["answer_sha256"] != audit["answer_sha256"]
            or not isinstance(support["statements"], dict) or set(support["statements"]) != set(statements)):
        raise _binding_error("Evidence external projection has no complete body-bound statement support.")
    obligations = [row["id"] for unit in scope for row in unit["obligations"]]
    coverage = raw.get("coverage")
    if not isinstance(coverage, dict):
        raise _binding_error("Evidence external projection has no original source coverage rows.")
    for key, row in coverage.items():
        if not key.startswith("web-"):
            continue
        segments = row.get("segment_ids") if isinstance(row, dict) else None
        if (not isinstance(row, dict) or row.get("status") not in ("covered", "missing", "not_needed")
                or not _projection_refs(row.get("obligation_ids"), obligations)
                or not isinstance(segments, list) or any(type(index) is not int
                    or index not in {int(statement.split(":")[0]) for statement in statements} for index in segments)
                or len(set(segments)) != len(segments) or not isinstance(row.get("issue"), str)
                or row["status"] == "covered" and (not segments or not row["obligation_ids"])
                or row["status"] == "missing" and (not row["issue"].strip() or segments and not row["obligation_ids"])
                or row["status"] == "not_needed" and segments
                or not _projection_external_witnesses(row.get("external_witnesses"), table,
                    evidence=[key], obligations=row["obligation_ids"] or None)
                or (row["status"] in ("covered", "missing") or isinstance(row.get("source_material"), str)
                    and row["source_material"].strip()) and not row["external_witnesses"]):
            raise _binding_error("Evidence external projection has an invalid original source coverage witness.")
    external_obligations = {key for unit in scope if unit.get("external_requirement") == "explicit_source_required"
                            for key in unit.get("external_obligation_ids", [])}
    external_obligations.update(row["obligation_id"] for row in table if row["obligation_id"] in obligations)
    requirements = math.get("external_requirements")
    if (not isinstance(requirements, dict) or set(requirements) != external_obligations
            or any(not isinstance(row, dict) or set(row) != {"available", "external_witnesses", "issue"}
                   or type(row["available"]) is not bool or not isinstance(row["issue"], str) or len(row["issue"]) > 600
                   or not row["available"] and not row["issue"].strip()
                   or not _projection_external_witnesses(row["external_witnesses"], table, obligations=[key])
                   or row["available"] and not row["external_witnesses"] for key, row in requirements.items())):
        raise _binding_error("Evidence external projection lost its same-audit source availability receipts.")
    for index, key in enumerate(statements):
        row = support["statements"][key]
        if (not isinstance(row, dict) or set(row) != {"external_witnesses", "earlier_statement_ids"}
                or not _projection_refs(row["earlier_statement_ids"], statements[:index])
                or not _projection_external_witnesses(row["external_witnesses"], table, obligations=obligations)):
            raise _binding_error("Evidence external projection changed its exact literal selections.")
    targets = []
    for claim in raw["claims"]:
        ids = [key for key in statements if int(key.split(":")[0]) == claim["segment_id"]]
        union, grouped = {}, {}
        for key in ids:
            for witness in support["statements"][key]["external_witnesses"]:
                prior = union.get(witness["span_ref"])
                if prior is not None and (prior["use"] == "orientation") != (witness["use"] == "orientation"):
                    raise _binding_error("Evidence external projection has incompatible paragraph witness uses.")
                union.setdefault(witness["span_ref"], witness)
                identity = (witness["span_ref"], witness["use"])
                if identity not in grouped:
                    grouped[identity] = {"segment_id": claim["segment_id"], "witness": witness, "statement_ids": [],
                                         "source": table[witness["span_ref"]]}
                grouped[identity]["statement_ids"].append(key)
        selected = claim.get("external_witnesses")
        if (not _projection_external_witnesses(selected, table, evidence=claim["evidence_ids"], obligations=claim.get("obligation_ids", []))
                or sorted(selected, key=lambda row: row["span_ref"]) != [union[key] for key in sorted(union)]):
            raise _binding_error("Evidence external projection changed its original paragraph witness union.")
        if claim["verdict"] in ("supported", "conditional"):
            if not all(any(table[row["span_ref"]]["evidence_id"] == key for row in selected)
                       for key in claim["evidence_ids"] if key.startswith("web-")):
                raise _binding_error("Evidence external projection lost an actual web citation witness.")
            targets.extend(grouped.values())
    uses = {}
    for target in targets:
        uses.setdefault((target["segment_id"], target["witness"]["span_ref"]), set()).add(target["witness"]["use"])
    targets = [{"id": f"b{row['segment_id']}.{row['witness']['span_ref']}" + (
        f".{row['witness']['use']}" if len(uses[(row["segment_id"], row["witness"]["span_ref"])]) > 1 else ""), **row} for row in targets]
    plan = {"version": 1, "input_sha256": audit["input_sha256"], "answer_sha256": audit["answer_sha256"], "targets": targets,
            "premise_links": {key: support["statements"][key]["earlier_statement_ids"] for key in statements},
            "source_context_sha256": _projection_external_context_hash(job, observed)}
    if ("fixed_external_plan" not in mathematical
            or _hash_json(mathematical["fixed_external_plan"]) != _hash_json(plan) or "fixed_external_plan" in math):
        raise _binding_error("Evidence external projection lost its full host-only fixed plan.")
    fixed = math.get("fixed_external_bindings")
    if (not isinstance(fixed, dict) or set(fixed) != {"version", "plan_sha256", "judgments"}
            or type(fixed["version"]) is not int or fixed["version"] != 1 or fixed["plan_sha256"] != _hash_json(plan)
            or not isinstance(fixed["judgments"], dict) or set(fixed["judgments"]) != {target["id"] for target in targets}
            or "citation_bindings" in math):
        raise _binding_error("Evidence external projection lost its exact native fixed judgments.")
    for target in targets:
        _projection_external_judgment(fixed["judgments"][target["id"]], target)
    for key in statements:
        projected = [target["witness"] for target in targets if fixed["judgments"][target["id"]]["supported"]
                     and key in fixed["judgments"][target["id"]]["statement_ids"]]
        current = math["claims"][key].get("external_witnesses")
        if (not _projection_external_witnesses(current, table)
                or sorted(current, key=lambda row: row["span_ref"]) != sorted(projected, key=lambda row: row["span_ref"])):
            raise _binding_error("Evidence external projection changed host-projected exact statement witnesses.")
    for row in job["quality_components"]:
        if (not isinstance(row, dict) or row.get("role") != "quality_fixed_binding_negative"
                or row.get("generation") != audit["generation"] or row.get("plan_sha256") != _hash_json(plan)
                or row.get("answer_sha256") != audit["answer_sha256"] or row.get("input_sha256") != audit["input_sha256"]
                or row.get("review_context_sha256") != semantic["review_context_sha256"]):
            continue
        receipt = {key: value for key, value in row.items() if key != "negative_sha256"}
        if (set(receipt) != {"role", "generation", "review_context_sha256", "answer_sha256", "input_sha256",
                            "plan_sha256", "submission_sha256", "judgments", "events", "duration_ms"}
                or row.get("negative_sha256") != _hash_json(receipt) or type(row.get("generation")) is not int
                or row.get("events") != [] or type(row.get("duration_ms")) is not int or row["duration_ms"] != 0
                or not isinstance(row.get("submission_sha256"), str) or not _SHA256.fullmatch(row["submission_sha256"])
                or not isinstance(row.get("judgments"), dict) or not row["judgments"]
                or not set(row["judgments"]).issubset(fixed["judgments"])):
            raise _binding_error("Evidence external projection has an invalid native exclusion receipt.")
        for key, negative in row["judgments"].items():
            target = next(target for target in targets if target["id"] == key)
            _projection_external_judgment(negative, target)
            current = fixed["judgments"][key]
            if current["supported"] and (not negative["supported"] or not set(current["statement_ids"]).issubset(negative["statement_ids"])):
                raise _binding_error("Evidence external projection promotes a fixed binding exclusion.")
    return plan


def _projection_external_judgment(row: object, target: dict) -> None:
    if (not isinstance(row, dict) or set(row) != {"supported", "statement_ids", "issue"}
            or type(row["supported"]) is not bool or not _projection_refs(row["statement_ids"], target["statement_ids"])
            or not isinstance(row["issue"], str) or len(row["issue"]) > 600
            or row["supported"] and not row["statement_ids"] or not row["supported"] and not row["issue"].strip()):
        raise _binding_error("Evidence external projection has an invalid fixed target judgment.")


def _projection_external_direct(claim: dict, raw: dict, math: dict, plan: dict | None,
                                 statements: list[str], table: list[dict], scope: list[dict], observed: set[str],
                                 sources: set[str]) -> bool:
    if (plan is None or claim.get("verdict") not in ("supported", "conditional")
            or claim["support_type"] != "content" or not claim.get("derivation_ids")
            or not claim.get("obligation_ids") or not claim["evidence_ids"]
            or any(not key.startswith("web-") for key in claim["evidence_ids"])
            or any(key in claim and (not isinstance(claim[key], list) or claim[key])
                   for key in ("supplementary_bindings", "local_support_bindings", "rejected_statement_ids"))):
        return False
    ids = [key for key in statements if int(key.split(":")[0]) == claim["segment_id"]]
    targets = [target for target in plan["targets"] if target["segment_id"] == claim["segment_id"]]
    selections = raw["external_statement_support"]["statements"]
    fixed = math["fixed_external_bindings"]["judgments"]
    for key in ids:
        row, selected = math["claims"][key], selections[key]
        witnesses = selected["external_witnesses"]
        if (row["faithful"] is not True or not witnesses or selected["earlier_statement_ids"] or plan["premise_links"][key]
                or set(row) - {"faithful", "evidence_ids", "external_witnesses", "supplementary_bindings", "issue"}
                or "supplementary_bindings" in row and (not isinstance(row["supplementary_bindings"], list) or row["supplementary_bindings"])
                or any(witness["use"] != "direct_fact" or not any(target["witness"] == witness
                       and target["source"]["support_scope"] == "direct" and key in target["statement_ids"]
                       and fixed[target["id"]]["supported"] and key in fixed[target["id"]]["statement_ids"] for target in targets)
                       for witness in witnesses)
                or row.get("supplementary_bindings")
                or not _projection_refs(row["evidence_ids"], [*observed,
                    *{table[witness["span_ref"]]["evidence_id"] for witness in witnesses}])
                or not {table[witness["span_ref"]]["evidence_id"] for witness in witnesses}.issubset(row["evidence_ids"])
                or sorted(row["external_witnesses"], key=lambda item: item["span_ref"]) != sorted(witnesses, key=lambda item: item["span_ref"])):
            return False
    if (not ids or not targets or any(target["witness"]["use"] != "direct_fact" or target["source"]["support_scope"] != "direct"
            for target in targets)
            or set(claim["evidence_ids"]) != {target["source"]["evidence_id"] for target in targets}
            or set(claim["obligation_ids"]) != {target["source"]["obligation_id"] for target in targets}
            or not _projection_refs(claim["derivation_ids"], [row["id"] for unit in scope for row in unit.get("derivations", [])])):
        return False
    for obligation in claim["obligation_ids"]:
        requirement = math.get("external_requirements", {}).get(obligation, {})
        if (requirement.get("available") is not True
                or not _projection_external_witnesses(requirement.get("external_witnesses"), table, obligations=[obligation])
                or not any(table[row["span_ref"]]["obligation_id"] == obligation and row["use"] != "orientation"
                           for row in requirement["external_witnesses"])):
            return False
    for target in targets:
        source = target["source"]
        obligation = raw.get("obligations", {}).get(source["obligation_id"], {})
        witnesses = obligation.get("external_witnesses")
        segment_ids = obligation.get("segment_ids")
        if (obligation.get("availability") not in ("available", "partial")
                or obligation.get("explanation") not in ("complete", "partial")
                or not isinstance(segment_ids, list) or len(segment_ids) > 96
                or any(type(index) is not int or index not in {int(key.split(":")[0]) for key in statements}
                       for index in segment_ids) or len(set(segment_ids)) != len(segment_ids)
                or claim["segment_id"] not in segment_ids
                or not _projection_refs(obligation.get("evidence_ids"), sources)
                or source["evidence_id"] not in obligation["evidence_ids"]
                or not _projection_external_witnesses(witnesses, table)
                or not any(witness["use"] == "direct_fact"
                    and table[witness["span_ref"]]["evidence_id"] == source["evidence_id"]
                    and table[witness["span_ref"]]["obligation_id"] == source["obligation_id"] for witness in witnesses)):
            return False
    return True


def _projection_derivation_candidates(job: dict, scope: list[dict], observed: set[str]) -> dict | None:
    checked = job["closure"].get("visualCertificates") or []
    authorities = job.get("accepted_external_authority")
    if authorities is None:
        authorities = [row.get("audit") for row in job.get("external_authority_records", []) if isinstance(row, dict)]
    if not isinstance(checked, list) or not isinstance(authorities, list) or any(not isinstance(row, dict) for row in authorities):
        raise _binding_error("Evidence local projection has invalid retained source authority.")
    tasks = []
    for index, planned in enumerate(scope):
        unit = job["closure"]["closure"]["units"][index]
        obligations = [row["id"] for row in planned["obligations"]]
        for task in planned.get("derivations", []):
            dependencies = task.get("depends_on", [])
            if (not _projection_refs(dependencies, obligations, nonempty=True)
                    or not any(key in unit["unresolved_obligation_ids"] for key in dependencies)
                    or any(key in planned.get("visual_policy", {}).get("required_obligation_ids", []) for key in dependencies)):
                continue
            bindings = []
            for obligation in dependencies:
                join = next((row for row in unit["support_joins"] if row["obligation_id"] == obligation), None)
                if join is None:
                    break
                for key in ([] if obligation in planned.get("external_obligation_ids", []) else join["document_ids"]):
                    record = job["ledger"][key]
                    if (key not in observed or not isinstance(record, dict) or record.get("id") != key
                            or any(name in record and record[name] != value for name, value in (
                                ("source_id", job["source_id"]), ("generation", job["generation"]),
                                ("artifact_generation", job["generation"])))
                            or not re.fullmatch(r"(?:txt|cap)-\d{4,8}-[a-f0-9]{8}", key, re.I)
                            or record.get("kind") not in ("text", "caption") or record.get("text_available") is False
                            or not isinstance(record.get("text"), str) or not record["text"].strip()
                            or not isinstance(record.get("provenance"), list)
                            or not any(isinstance(row, dict) and row.get("origin") == "docling_native" for row in record["provenance"])
                            or any(row.get("evidence_id") == key and (row.get("status") != "resolved"
                                   or row.get("source_audit_rejections")) for row in job.get("visuals", []) + checked)):
                        continue
                    bindings.append({"obligation_id": obligation, "evidence_id": key, "record_sha256": _hash_json(record)})
                for key in join["external_ids"]:
                    record = job["ledger"][key]
                    certificate = next((row for row in authorities
                                        if row.get("source_id") == key), {})
                    if (certificate.get("acceptable") is not True or certificate.get("support_scope") != "direct"
                            or certificate.get("authority") not in ("primary", "official")
                            or certificate.get("claim_relation") not in ("direct", "official")
                            or not isinstance(certificate.get("source_content_sha256"), str)
                            or not _SHA256.fullmatch(certificate["source_content_sha256"])
                            or any(_hash_json(record.get(name)) != _hash_json(certificate.get(name)) for name in (
                                "source_id", "support_scope", "source_content_sha256", "support_bindings",
                                "support_spans", "supported_obligation_ids"))
                            or not isinstance(record.get("support_bindings"), list)):
                        continue
                    spans = [row["span_index"] for row in record["support_bindings"] if isinstance(row, dict)
                             and type(row.get("span_index")) is int and obligation in row.get("obligation_ids", [])]
                    if spans:
                        bindings.append({"obligation_id": obligation, "evidence_id": key, "record_sha256": _hash_json(record),
                                         "span_indexes": spans, "authority_sha256": _hash_json(certificate)})
            if all(any(row["obligation_id"] == key for row in bindings)
                   and all(any(row["obligation_id"] == key and row["evidence_id"] == evidence for row in bindings)
                           for evidence in next(row for row in unit["support_joins"] if row["obligation_id"] == key)["external_ids"])
                   for key in dependencies):
                tasks.append({"derivation_id": task["id"], "request_unit": index,
                              "dependency_obligation_ids": dependencies, "premise_bindings": bindings})
    return ({"version": 1, "source_id": job["source_id"], "generation": job["generation"], "input_receipt": job["input_receipt"],
             "original_closure_sha256": _hash_json(job["closure"]), "derivations": tasks,
             "policy": _DERIVED_REVIEW_GUIDANCE} if tasks else None)


def _projection_direct_witnessed(claim: dict, mathematical: dict, plan: dict | None, context: dict,
                                  statements: list[str]) -> bool:
    if (plan is None or claim.get("support_type") != "content" or not claim.get("derivation_ids")
            or claim.get("supplementary_bindings") or claim.get("external_witnesses") or claim.get("rejected_statement_ids")
            or not claim.get("evidence_ids") or any(key.startswith("web-") for key in claim["evidence_ids"])):
        return False
    pairs = claim.get("local_support_bindings", [])
    if (not pairs or any(not any(binding["evidence_id"] == pair["evidence_id"]
            and binding["obligation_id"] == pair["obligation_id"] for binding in context["bindings"]) for pair in pairs)
            or any(not any(pair["evidence_id"] == key for pair in pairs) for key in claim["evidence_ids"])
            or any(not any(pair["obligation_id"] == key for pair in pairs) for key in claim["obligation_ids"])):
        return False
    targets = [row for row in plan["targets"] if row["segment_id"] == claim["segment_id"]]
    ids = [key for key in statements if int(key.split(":")[0]) == claim["segment_id"]]
    judgments = mathematical["fixed_local_bindings"]["judgments"]

    def direct(target, statement):
        row = judgments[target["id"]]
        return row["supported"] and statement in row["statement_ids"] and statement in row["direct_statement_ids"]

    return (bool(ids) and all(mathematical["claims"][key]["faithful"] is True
            and mathematical["claims"][key]["evidence_ids"]
            and all(any(target["source"]["evidence_id"] == evidence and direct(target, key) for target in targets)
                    for evidence in mathematical["claims"][key]["evidence_ids"]) for key in ids)
            and all(any(target["source"]["evidence_id"] == evidence and any(direct(target, key)
                        and evidence in mathematical["claims"][key]["evidence_ids"] for key in ids)
                        for target in targets) for evidence in claim["evidence_ids"])
            and all(any(target["source"]["evidence_id"] == pair["evidence_id"]
                        and target["source"]["obligation_id"] == pair["obligation_id"] and any(direct(target, key)
                        and pair["evidence_id"] in mathematical["claims"][key]["evidence_ids"] for key in ids)
                        for target in targets) for pair in pairs))


def _projection_derivation_admission(job: dict, audit: dict, semantic: dict, mathematical: dict, context: dict | None,
                                     scope: list[dict], observed: set[str], statements: list[str], count: int,
                                     external_table: list[dict]) -> set[int]:
    plan = _projection_local_plan(job, audit, semantic, mathematical, context, scope, statements) if context else None
    external_plan = (_projection_external_plan(job, audit, semantic, mathematical, external_table, scope, statements, observed)
                     if external_table else None)
    if context is None and "fixed_local_bindings" in mathematical["value"]:
        raise _binding_error("Evidence local projection has no bound local source context.")
    candidates = _projection_derivation_candidates(job, scope, observed)
    raw, math = semantic["value"], mathematical["value"]
    derivations = {row["id"] for unit in scope for row in unit.get("derivations", [])}
    if (not isinstance(math.get("derivations"), dict) or set(math["derivations"]) != derivations
            or any(not _projection_refs(row["evidence_ids"], job["ledger"])
                   or not isinstance(row.get("issue"), str) or len(row["issue"]) > 1000 for row in math["claims"].values())
            or any(not isinstance(row, dict) or type(row.get("complete")) is not bool
                   or type(row.get("premises_available")) is not bool or not isinstance(row.get("segment_ids"), list)
                   or any(type(index) is not int or not 0 <= index < count for index in row["segment_ids"])
                   or len(set(row["segment_ids"])) != len(row["segment_ids"])
                   for row in math["derivations"].values())):
        raise _binding_error("Evidence local projection changed its native statement/task identities.")
    if (any(audit["value"].get(key) != raw.get(key) for key in ("coverage", "obligations"))
            or any(raw.get(key) is False and audit["value"].get(key) is not False for key in (
                "request_fulfilled", "requested_evidence_available", "evidence_supported", "scope_proportionate", "explanation_complete"))
            or raw.get("revision_required") is True and audit["value"].get("revision_required") is not True):
        raise _binding_error("Evidence local projection changed original source/completion judgments.")
    continuity = semantic.get("finding_continuity")
    if isinstance(continuity, dict) and (continuity.get("value_sha256") != _hash_json(raw)
            or continuity.get("statement_ids") != statements or continuity.get("segment_count") != count):
        raise _binding_error("Evidence local projection changed its native semantic value receipt.")
    observations = mathematical.get("review_observations")
    if observations is not None and "math_partition" not in mathematical:
        if (not isinstance(observations, dict) or type(observations.get("schema_version")) is not int
                or observations["schema_version"] != 1
                or observations.get("submission_sha256") != mathematical.get("admitted_submission_sha256")
                or observations.get("observations_sha256") != _hash_json({key: value for key, value in observations.items()
                    if key not in ("schema_version", "submission_sha256", "observations_sha256")})):
            raise _binding_error("Evidence local projection changed its native mathematical observations.")
    blocked = _projection_negatives({"quality_components": job["quality_components"]}, audit["answer_sha256"], count, set(statements))
    missing, failed = set(), set()
    for row in job["quality_components"]:
        if not isinstance(row, dict) or row.get("answer_sha256") != audit["answer_sha256"] or not isinstance(row.get("value"), dict):
            continue
        value = row["value"]
        if row.get("role") in ("semantic_reviewer", "quality_binding_pending") and row.get("input_sha256") == audit["input_sha256"]:
            coverage = value.get("coverage", {})
            if not isinstance(coverage, dict):
                raise _binding_error("Evidence local projection has unscoped native source findings.")
            missing.update(key for key, item in coverage.items() if isinstance(item, dict) and item.get("status") == "missing")
        if row.get("role") == "math_fidelity_reviewer":
            proofs = value.get("derivations", {})
            if not isinstance(proofs, dict):
                raise _binding_error("Evidence local projection has unscoped native task findings.")
            failed.update(key for key, item in proofs.items() if isinstance(item, dict)
                          and (item.get("complete") is False or item.get("premises_available") is False))

    def witnessed(binding, claim):
        if (claim["segment_id"] in blocked or claim["verdict"] not in ("supported", "conditional")
                or claim["support_type"] != "content" or claim.get("supplementary_bindings")
                or binding["obligation_id"] not in claim["obligation_ids"] or binding["evidence_id"] not in claim["evidence_ids"]):
            return False
        coverage = raw.get("coverage", {}).get(binding["evidence_id"], {})
        obligation = raw.get("obligations", {}).get(binding["obligation_id"], {})
        ids = [key for key in statements if int(key.split(":")[0]) == claim["segment_id"]]
        return (binding["evidence_id"] not in missing and coverage.get("status") == "covered"
                and claim["segment_id"] in coverage.get("segment_ids", []) and binding["obligation_id"] in coverage.get("obligation_ids", [])
                and obligation.get("availability") in ("available", "partial") and obligation.get("explanation") in ("complete", "partial")
                and binding["evidence_id"] in obligation.get("evidence_ids", []) and claim["segment_id"] in obligation.get("segment_ids", [])
                and bool(ids) and all(math["claims"][key]["faithful"] is True for key in ids)
                and any(binding["evidence_id"] in math["claims"][key]["evidence_ids"] for key in ids))

    def inferred_entry(claim, contract):
        if (plan is None or context is None or claim.get("support_type") != "content"
                or not claim.get("derivation_ids") or claim.get("supplementary_bindings")
                or claim.get("rejected_statement_ids") or not claim.get("local_support_bindings")
                or not claim.get("evidence_ids") or any(key.startswith("web-") for key in claim["evidence_ids"])
                or semantic.get("request_binding") != mathematical.get("request_binding")
                or not isinstance(mathematical.get("request_binding"), dict)
                or any(mathematical["request_binding"].get(key) != context[key]
                       for key in ("source_id", "generation", "input_receipt"))):
            return None
        pairs = claim["local_support_bindings"]
        if (any(not any(binding["evidence_id"] == pair["evidence_id"]
                        and binding["obligation_id"] == pair["obligation_id"] for binding in context["bindings"])
                for pair in pairs)
                or any(not any(pair["evidence_id"] == key for pair in pairs) for key in claim["evidence_ids"])
                or any(not any(pair["obligation_id"] == key for pair in pairs) for key in claim["obligation_ids"])):
            return None
        ids = [key for key in statements if int(key.split(":")[0]) == claim["segment_id"]]
        judgments = math["fixed_local_bindings"]["judgments"]
        targets = [target for target in plan["targets"] if target["segment_id"] == claim["segment_id"]
                   and (contract == 1 or judgments[target["id"]]["supported"])]
        inferred = [key for key in ids if not math["claims"][key]["evidence_ids"]] if contract == 1 else [
            key for key in ids if not any(key in judgments[target["id"]]["direct_statement_ids"] for target in targets)]
        if (not inferred or any(not judgments[target["id"]]["supported"] for target in targets)
                or any(math["claims"][key]["faithful"] is not True
                       or math["claims"][key].get("supplementary_bindings") or math["claims"][key].get("external_witnesses")
                       or any(evidence not in claim["evidence_ids"] or not any(target["source"]["evidence_id"] == evidence
                              and key in judgments[target["id"]]["statement_ids"] for target in targets)
                              for evidence in math["claims"][key]["evidence_ids"]) for key in ids)):
            return None
        observations = _projection_math_observations(mathematical, statements)
        if observations is None or any(key not in observations["claims"] for key in inferred):
            return None
        units = [(planned, unit) for planned, unit in zip(scope, job["closure"]["closure"]["units"])
                 if all(any(task["id"] == key for task in planned.get("derivations", [])) for key in claim["derivation_ids"])]
        if len(units) != 1:
            return None
        planned, unit = units[0]
        if not _projection_refs(claim["obligation_ids"], [row["id"] for row in planned["obligations"]], nonempty=True):
            return None
        roots, shown, region, derived_requirements = [], set(), [], []

        def root(obligation, segments, evidence=None, segment=None, all_roots=False):
            matches = []
            for native_plan, fixed in ((plan, math.get("fixed_local_bindings")),
                                       (external_plan, math.get("fixed_external_bindings"))):
                for target in (native_plan or {}).get("targets", []):
                    binding = target["source"]
                    if (binding["obligation_id"] != obligation or evidence is not None and binding["evidence_id"] != evidence
                            or segment is not None and target["segment_id"] != segment or target["segment_id"] not in segments
                            or binding.get("support_scope") == "orientation"
                            or native_plan is external_plan and target["witness"]["use"] != "direct_fact"):
                        continue
                    judgment = fixed["judgments"][target["id"]]
                    premise = next((row for row in raw["claims"] if row["segment_id"] == target["segment_id"]), None)
                    if not judgment["supported"] or premise is None or not witnessed(binding, premise):
                        continue
                    for key in judgment["statement_ids"]:
                        literal = math["claims"][key]
                        if (literal["faithful"] is not True or binding["evidence_id"] not in literal["evidence_ids"]):
                            continue
                        direct = (key in judgment["direct_statement_ids"] if native_plan is plan else
                                  target["witness"] in raw.get("external_statement_support", {}).get("statements", {}).get(key, {}).get("external_witnesses", [])
                                  and target["witness"] in literal.get("external_witnesses", []))
                        if direct:
                            witness = {**binding, "segment_id": target["segment_id"], "statement_ids": [key], "fixed_target_id": target["id"]}
                            if not all_roots:
                                return witness
                            if not any(row["evidence_id"] == witness["evidence_id"]
                                       and row["obligation_id"] == witness["obligation_id"] for row in matches):
                                matches.append(witness)
                            break
            return matches if all_roots else None

        def derived_requirement(obligation, task, proof, steps, direct_roots):
            requirement = raw.get("obligations", {}).get(obligation, {})
            if (not direct_roots or obligation in planned.get("external_obligation_ids", [])
                    or requirement.get("availability") != "available" or requirement.get("explanation") == "absent"):
                return None
            step_ids = {key for step in steps if step["status"] == "shown" for key in step["statement_ids"]}
            for key in ids + [key for key in statements if int(key.split(":")[0]) != claim["segment_id"]]:
                segment = int(key.split(":")[0])
                if segment not in proof["segment_ids"] or key not in step_ids:
                    continue
                owner = next((row for row in raw["claims"] if row["segment_id"] == segment), None)
                reading = math["claims"][key]
                if (owner is None or segment in blocked or owner["verdict"] not in ("supported", "conditional")
                        or owner["support_type"] != "content" or obligation not in owner["obligation_ids"]
                        or segment not in requirement.get("segment_ids", []) or reading["faithful"] is not True
                        or not reading["evidence_ids"] or any(evidence.startswith("web-") for evidence in reading["evidence_ids"])):
                    continue
                bindings = []
                for evidence in reading["evidence_ids"]:
                    target = next((target for target in plan["targets"] if target["segment_id"] == segment
                        and target["source"]["evidence_id"] == evidence
                        and target["source"]["obligation_id"] in task["depends_on"]
                        and judgments[target["id"]]["supported"] and key in judgments[target["id"]]["statement_ids"]
                        and witnessed(target["source"], owner)
                        and any(all(premise.get(field) == target["source"].get(field)
                            for field in ("evidence_id", "record_sha256", "kind", "visual_sha256"))
                            for premise in direct_roots)), None)
                    if target is None:
                        break
                    bindings.append({**target["source"], "fixed_target_id": target["id"]})
                if len(bindings) == len(reading["evidence_ids"]):
                    return {"derivation_id": task["id"], "obligation_id": obligation, "segment_id": segment,
                            "statement_ids": [key], "source_bindings": bindings}
            return None

        for key in claim["derivation_ids"]:
            task = next(row for row in planned["derivations"] if row["id"] == key)
            proof = math["derivations"].get(key, {})
            steps = observations.get("derivations", {}).get(key)
            segments = proof.get("segment_ids", [])
            if (not task["depends_on"] or any(dep in unit["unresolved_obligation_ids"] for dep in task["depends_on"])
                    or key in failed or proof.get("complete") is not True or proof.get("premises_available") is not True
                    or claim["segment_id"] not in segments or any(index in blocked or not any(row["segment_id"] == index
                        and row["verdict"] in ("supported", "conditional") for row in raw["claims"]) for index in segments)
                    or not isinstance(steps, list) or not steps or any(not isinstance(step, dict) or step.get("status") != "shown"
                        or not step.get("statement_ids") or not _projection_refs(step["statement_ids"], statements)
                        or any(int(statement.split(":")[0]) not in segments for statement in step["statement_ids"]) for step in steps)):
                return None
            task_roots, pending = [], []
            for obligation in task["depends_on"]:
                witnesses = [root(obligation, segments)] if contract == 1 else root(obligation, segments, all_roots=True)
                witnesses = [witness for witness in witnesses if witness is not None]
                if not witnesses:
                    if contract == 1:
                        return None
                    pending.append(obligation)
                else:
                    task_roots.extend(witnesses)
            for obligation in pending:
                witness = derived_requirement(obligation, task, proof, steps, task_roots)
                if witness is None:
                    return None
                derived_requirements.append(witness)
            roots.extend(task_roots)
            shown.update(statement for step in steps for statement in step["statement_ids"])
            region.extend(index for index in segments if index not in region)
        if any(key not in shown for key in inferred):
            return None
        retained = []
        for binding in pairs:
            witness = (root(binding["obligation_id"], [claim["segment_id"]], binding["evidence_id"], claim["segment_id"])
                       if contract == 1 else root(binding["obligation_id"], region, binding["evidence_id"])
                       if any(target["source"]["evidence_id"] == binding["evidence_id"]
                              and target["source"]["obligation_id"] == binding["obligation_id"] for target in targets) else None)
            if witness is None:
                if contract == 1:
                    return None
                continue
            roots.append(witness)
            retained.append(binding)
        obligation_ids = claim["obligation_ids"] if contract == 1 else [key for key in claim["obligation_ids"]
            if any(pair["obligation_id"] == key for pair in retained)
            or any(binding["obligation_id"] == key and binding["segment_id"] == claim["segment_id"]
                and all(any(pair["evidence_id"] == source["evidence_id"] for pair in retained)
                        for source in binding["source_bindings"]) for binding in derived_requirements)]
        required = {dependency for task in planned["derivations"] if task["id"] in claim["derivation_ids"]
                    for dependency in task["depends_on"]}
        if contract != 1 and (not retained or not obligation_ids
                or any(key in required and key not in obligation_ids for key in claim["obligation_ids"])):
            return None
        evidence_ids = claim["evidence_ids"] if contract == 1 else [key for key in claim["evidence_ids"]
            if any(pair["evidence_id"] == key for pair in retained)]
        if contract != 1 and any(not _projection_refs(math["claims"][key]["evidence_ids"], evidence_ids) for key in ids):
            return None
        unique = []
        for witness in roots:
            if witness not in unique:
                unique.append(witness)
        return {"segment_id": claim["segment_id"], "derivation_ids": claim["derivation_ids"],
                "obligation_ids": obligation_ids,
                "evidence_ids": evidence_ids,
                **({"support_mode": "inferred", "original_selection_sha256": _hash_json({key: claim[key] for key in (
                        "segment_id", "evidence_ids", "obligation_ids", "derivation_ids", "local_support_bindings")}),
                    "local_support_bindings": retained, "retained_local_target_ids": [target["id"] for target in targets
                        if any(target["source"]["evidence_id"] == pair["evidence_id"]
                               and target["source"]["obligation_id"] == pair["obligation_id"] for pair in retained)],
                    **({"derived_requirement_bindings": derived_requirements} if derived_requirements else {})} if contract != 1 else {}),
                "statement_ids": ids, "inferred_statement_ids": inferred,
                "fixed_local_bindings_sha256": _hash_json(math["fixed_local_bindings"]), "premise_bindings": unique}

    external_joins = {(key, join["obligation_id"]) for unit in job["closure"]["closure"]["units"]
                      for join in unit["support_joins"] for key in join["external_ids"]}
    citable, supplementary = _projection_reviewable_sources(job, observed)
    observed_local = ({row["evidence_id"] for row in (context or {}).get("bindings", [])} | set(supplementary)) \
        & set(citable + supplementary) & observed
    entries, direct_ids, local_ids, external_ids = [], set(), set(), set()
    for claim in raw["claims"]:
        if claim["verdict"] not in ("supported", "conditional") or claim["segment_id"] in blocked:
            continue
        ids = [key for key in statements if int(key.split(":")[0]) == claim["segment_id"]]
        selected = {key: claim[key] for key in ("segment_id", "derivation_ids", "obligation_ids", "evidence_ids")}
        if (_projection_external_direct(claim, raw, math, external_plan, statements, external_table, scope, observed_local, set(job["ledger"]))
                and all((target["source"]["evidence_id"], target["source"]["obligation_id"]) in external_joins
                        for target in external_plan["targets"] if target["segment_id"] == claim["segment_id"])):
            targets = [target for target in external_plan["targets"] if target["segment_id"] == claim["segment_id"]]
            bindings = []
            for target in targets:
                if target["source"] not in bindings:
                    bindings.append(target["source"])
            entries.append({**selected, "support_mode": "direct", "authority_channel": "external", "statement_ids": ids,
                            "fixed_external_bindings_sha256": _hash_json(math["fixed_external_bindings"]),
                            "fixed_target_ids": [target["id"] for target in targets], "premise_bindings": bindings})
            direct_ids.add(claim["segment_id"])
            external_ids.add(claim["segment_id"])
            continue
        direct = _projection_direct_witnessed(claim, math, plan, context, statements)
        if direct and all(witnessed(pair, claim) for pair in claim["local_support_bindings"]):
            entries.append({**selected, "support_mode": "direct", "statement_ids": ids,
                            "fixed_local_bindings_sha256": _hash_json(math["fixed_local_bindings"]),
                            "local_target_ids": [row["id"] for row in plan["targets"] if row["segment_id"] == claim["segment_id"]],
                            "premise_bindings": [row for row in context["bindings"] if row["evidence_id"] in claim["evidence_ids"]
                                                 and row["obligation_id"] in claim["obligation_ids"]]})
            direct_ids.add(claim["segment_id"])
            local_ids.add(claim["segment_id"])
            continue
        inference = inferred_entry(claim, 1)
        if inference is None and isinstance(audit.get("derivation_admission"), dict) and audit["derivation_admission"].get("version") == 2:
            inference = inferred_entry(claim, 2)
        if inference is not None:
            entries.append(inference)
            local_ids.add(claim["segment_id"])
            continue
        if (not candidates or claim["support_type"] != "content" or not claim["derivation_ids"]
                or claim.get("supplementary_bindings") or not claim["obligation_ids"] or not claim["evidence_ids"]):
            continue
        tasks = [row for row in candidates["derivations"] if row["derivation_id"] in claim["derivation_ids"]]
        bindings = [row for task in tasks for row in task["premise_bindings"]]
        if (not _projection_refs(claim["derivation_ids"], [task["derivation_id"] for task in tasks])
                or len({task["request_unit"] for task in tasks}) != 1
                or not _projection_refs(claim["obligation_ids"], [row["obligation_id"] for row in bindings])
                or not _projection_refs(claim["evidence_ids"], [row["evidence_id"] for row in bindings
                    if row["obligation_id"] in claim["obligation_ids"]])
                or not all(any(row["obligation_id"] == key and row["evidence_id"] in claim["evidence_ids"] for row in bindings)
                           for key in claim["obligation_ids"])):
            continue
        valid = True
        for task in tasks:
            proof = math.get("derivations", {}).get(task["derivation_id"], {})
            segments = proof.get("segment_ids", [])
            if (task["derivation_id"] in failed or proof.get("complete") is not True or proof.get("premises_available") is not True
                    or not isinstance(segments, list) or any(type(index) is not int or not 0 <= index < count for index in segments)
                    or claim["segment_id"] not in segments or any(index in blocked or not any(row["segment_id"] == index
                        and row["verdict"] in ("supported", "conditional") for row in raw["claims"]) for index in segments)
                    or not all(any(binding["obligation_id"] == obligation and any(row["segment_id"] in segments
                        and witnessed(binding, row) for row in raw["claims"]) for binding in task["premise_bindings"])
                        for obligation in task["dependency_obligation_ids"])):
                valid = False
                break
        bindings = [row for row in bindings if row["obligation_id"] in claim["obligation_ids"] and row["evidence_id"] in claim["evidence_ids"]]
        if (not valid or not ids or any(math["claims"][key]["faithful"] is not True or not math["claims"][key]["evidence_ids"]
                or not _projection_refs(math["claims"][key]["evidence_ids"], claim["evidence_ids"])
                or math["claims"][key].get("supplementary_bindings") for key in ids)
                or any(not any(row["evidence_id"] == key and witnessed(row, claim) for row in bindings) for key in claim["evidence_ids"])
                or any(not any(row["obligation_id"] == key and witnessed(row, claim) for row in bindings) for key in claim["obligation_ids"])):
            continue
        unique = []
        for row in bindings:
            if not any((before["obligation_id"], before["evidence_id"]) == (row["obligation_id"], row["evidence_id"]) for before in unique):
                unique.append(row)
        entries.append({**selected, "statement_ids": ids, "premise_bindings": unique})
    expected = ({"version": 2 if any(row.get("support_mode") == "inferred" for row in entries) else 1,
                 "source_id": job["source_id"], "generation": job["generation"], "input_receipt": job["input_receipt"],
                 "original_closure_sha256": _hash_json(job["closure"]), "candidates_sha256": _hash_json(candidates),
                 "answer_sha256": audit["answer_sha256"], "input_sha256": audit["input_sha256"],
                 **({"local_context_sha256": _hash_json(context), "local_plan_sha256": _hash_json(plan)} if local_ids else {}),
                 **({"external_plan_sha256": _hash_json(external_plan)} if external_ids else {}),
                 "review_generation": audit["generation"], "review_context_sha256": semantic["review_context_sha256"],
                 "semantic_component_sha256": _hash_json(semantic), "mathematical_component_sha256": _hash_json(mathematical),
                 "entries": entries} if entries else None)
    if _hash_json(audit.get("derivation_admission")) != _hash_json(expected):
        raise _binding_error("Evidence local projection derivation admission differs from its exact native witnesses.")
    return direct_ids


def _projection_math_observations(mathematical: dict, statements: list[str]) -> dict | None:
    receipt = mathematical.get("review_observations")
    if not isinstance(receipt, dict):
        return None
    fields = {"schema_version", "aggregate_sha256", "manifest_sha256", "submission_sha256", "observations_sha256"}
    observations = {key: value for key, value in receipt.items() if key not in fields}
    if (receipt.get("observations_sha256") != _hash_json(observations)
            or not isinstance(observations.get("claims"), dict) or not isinstance(observations.get("derivations"), dict)):
        return None
    _private_check(observations, None)
    if "math_partition" in mathematical:
        _math_partition_component(mathematical, mathematical["request_binding"], committed=True)
        partition = mathematical["math_partition"]
        if (receipt.get("schema_version") != 2 or receipt.get("aggregate_sha256") != partition["raw_assembly_sha256"]
                or receipt.get("manifest_sha256") != partition["manifest_sha256"]):
            return None
        global_part = next((row for row in partition["accepted"] if row["phase"]["kind"] == "global"), None)
        if global_part is None:
            return None
        projected = {}
        for key, row in global_part["raw_value"].get("derivations", {}).items():
            if not isinstance(row.get("derivation_check"), list):
                continue
            steps = []
            for step in row["derivation_check"]:
                if isinstance(step, dict) and "statement_refs" in step:
                    refs = step["statement_refs"]
                    if not isinstance(refs, list) or any(type(ref) is not int or not 0 <= ref < len(statements) for ref in refs):
                        return None
                    steps.append({name: value for name, value in step.items() if name != "statement_refs"}
                                 | {"statement_ids": [statements[ref] for ref in refs]})
                else:
                    steps.append(step)
            projected[key] = steps
        if projected != observations["derivations"]:
            return None
    elif (receipt.get("schema_version") != 1 or not mathematical.get("admitted_submission_sha256")
          or receipt.get("submission_sha256") != mathematical["admitted_submission_sha256"]):
        return None
    return observations


def _projection_closed_literal_failures(job: dict, audit: dict, semantic: dict, mathematical: dict,
                                        context: dict | None, scope: list[dict], observed: set[str],
                                        statements: list[str], external_table: list[dict]) -> set[int]:
    literal = mathematical.get("closed_literal_review")
    marked = any("closed_literal_review" in claim for claim in audit["value"]["claims"])
    if literal is None:
        if marked:
            raise _binding_error("Evidence closed literal claims lost their native source contract.")
        return set()
    if (not isinstance(literal, dict)
            or set(literal) != {"version", "source_id", "generation", "input_receipt", "original_closure_sha256"}
            or type(literal.get("version")) is not int or literal["version"] != 1
            or any(literal.get(key) != job[key] for key in ("source_id", "generation", "input_receipt"))
            or literal["original_closure_sha256"] != _hash_json(job["closure"])
            or not scope or any(unit.get("state") != "closed" or unit.get("unresolved_obligation_ids")
                               or unit.get("unresolved_derivation_ids") for unit in job["closure"]["closure"]["units"])
            or any(claim.get("support_type") == "content" and (
                type(claim.get("closed_literal_review")) is not int or claim["closed_literal_review"] != 1)
                for claim in audit["value"]["claims"])):
        raise _binding_error("Evidence closed literal source contract is not bound to its original closure.")
    citable = set(_projection_reviewable_sources(job, observed)[0])
    tasks = {task["id"]: task for unit in scope for task in unit.get("derivations", [])}
    obligation_ids = {row["id"] for unit in scope for row in unit["obligations"]}
    joins = {(key, join["obligation_id"]) for unit in job["closure"]["closure"]["units"]
             for join in unit["support_joins"] for key in join["document_ids"] + join["external_ids"]}
    visual_ids = {row["evidence_id"] for row in job.get("visuals", [])}

    def eligible(key, obligation):
        if key not in citable:
            return False
        if key.startswith("web-"):
            return any(row["evidence_id"] == key and row["obligation_id"] == obligation for row in external_table)
        record = job["ledger"][key]
        if any(name in record and record[name] != value for name, value in (
                ("source_id", job["source_id"]), ("generation", job["generation"]), ("artifact_generation", job["generation"]))):
            return False
        if key in visual_ids:
            visual = next(row for row in job["visuals"] if row["evidence_id"] == key)
            native_only = (visual.get("supported_obligation_ids") == [] and visual.get("observations") == []
                           and record.get("text_available") is not False)
            return native_only or any(row["kind"] == "visual" and row["evidence_id"] == key and row["obligation_id"] == obligation
                       for row in (context or {}).get("bindings", []))
        return record.get("text_available") is not False

    raw, math = semantic["value"], mathematical["value"]
    retained = {claim["segment_id"]: claim for claim in audit["value"]["claims"]}
    selected_claims = []
    local_plan = None
    for original in raw["claims"]:
        current = retained[original["segment_id"]]
        selected = original
        if context and any(current.get(key) != original.get(key) for key in ("evidence_ids", "local_support_bindings")):
            if local_plan is None:
                local_plan = _projection_local_plan(job, audit, semantic, mathematical, context, scope, statements)
            narrowed = _projection_local_narrowed_selection(original, math, local_plan, scope,
                job["closure"], statements, audit.get("derivation_admission"))
            if narrowed and all(current.get(key) == narrowed[key] for key in ("evidence_ids", "local_support_bindings")):
                selected = {**original, "evidence_ids": current["evidence_ids"],
                            "local_support_bindings": current["local_support_bindings"]}
        if current["verdict"] not in ("supported", "conditional"):
            selected = {**selected, "verdict": current["verdict"]}
        selected_claims.append(selected)
    raw = {**raw, "claims": selected_claims}
    failed, witnesses, inferred_statements = set(), {}, {}
    observations = _projection_math_observations(mathematical, statements)
    for claim in raw["claims"]:
        if claim["support_type"] != "content" or claim["verdict"] not in ("supported", "conditional"):
            continue
        index = claim["segment_id"]
        exact = [key for key in statements if int(key.split(":")[0]) == index]
        if (not _projection_refs(claim.get("obligation_ids"), obligation_ids)
                or not _projection_refs(claim.get("derivation_ids"), tasks)):
            failed.add(index)
            continue
        bound = set(claim["obligation_ids"]) | {key for task in claim["derivation_ids"] for key in tasks[task]["depends_on"]}
        selected = claim.get("local_support_bindings")
        pairs = {(key, obligation) for key in claim["evidence_ids"] for obligation in obligation_ids
                 if eligible(key, obligation) and (any(pair.get("evidence_id") == key and pair.get("obligation_id") == obligation
                     for pair in selected) if context and isinstance(selected, list)
                     else obligation in bound and (key, obligation) in joins)
                 and any(math["claims"][statement]["faithful"] and key in math["claims"][statement]["evidence_ids"]
                         for statement in exact)}
        witnesses[index] = pairs
        inferred = {key for entry in (audit.get("derivation_admission") or {}).get("entries", [])
                    if entry.get("support_mode") == "inferred" and entry["segment_id"] == index
                    for key in entry.get("inferred_statement_ids", [])}
        inferred_statements[index] = [key for key in exact if key not in inferred and not math["claims"][key]["evidence_ids"]]
        if not exact or any(not math["claims"][key]["faithful"] or key not in inferred and math["claims"][key]["evidence_ids"] and not any(
                source in math["claims"][key]["evidence_ids"] for source, _obligation in pairs) for key in exact):
            failed.add(index)
    while True:
        previous = set(failed)
        for claim in raw["claims"]:
            if claim["segment_id"] in failed:
                continue
            def grounded_task(key):
                proof, task = math["derivations"].get(key), tasks.get(key)
                return (isinstance(proof, dict) and proof.get("complete") is True and proof.get("premises_available") is True
                        and isinstance(task, dict) and bool(task["depends_on"]) and claim["segment_id"] in proof["segment_ids"]
                        and all(any(segment not in failed and any(obligation == dependency for _source, obligation in witnesses.get(segment, set()))
                                    for segment in proof["segment_ids"]) for dependency in task["depends_on"]))

            def shown_task(key):
                proof = math["derivations"].get(key)
                steps = (observations or {}).get("derivations", {}).get(key)
                return (grounded_task(key)
                        and isinstance(steps, list) and bool(steps)
                        and all(isinstance(step, dict) and step.get("status") == "shown" and bool(step.get("statement_ids"))
                                and all(item in statements and int(item.split(":")[0]) in proof["segment_ids"]
                                        for item in step["statement_ids"]) for step in steps))

            shown_tasks = [key for key in claim.get("derivation_ids", []) if shown_task(key)]
            bound = set(claim.get("obligation_ids", [])) | {key for task in claim.get("derivation_ids", []) for key in tasks[task]["depends_on"]}
            selected = claim.get("local_support_bindings")
            proof_pairs = {(key, obligation) for key in claim["evidence_ids"] for obligation in obligation_ids
                           if eligible(key, obligation) and (any(pair.get("evidence_id") == key and pair.get("obligation_id") == obligation
                               for pair in selected) if context and isinstance(selected, list)
                               else obligation in bound and (key, obligation) in joins)
                           and any(any(segment not in failed and (key, obligation) in witnesses.get(segment, set())
                                       for segment in math["derivations"][task]["segment_ids"]) for task in shown_tasks)}
            supported_pairs = witnesses.get(claim["segment_id"], set()) | proof_pairs
            if (any(not any(source == key for source, _obligation in supported_pairs) for key in claim["evidence_ids"])
                    or any(not any(obligation == key for _source, obligation in supported_pairs) for key in claim.get("obligation_ids", []))
                    or any(statement not in (observations or {}).get("claims", {}) or not any(
                        any(statement in step["statement_ids"] for step in observations["derivations"][key]) for key in shown_tasks)
                        for statement in inferred_statements.get(claim["segment_id"], []))):
                failed.add(claim["segment_id"])
                continue
            for key in claim.get("derivation_ids", []):
                proof = math["derivations"].get(key)
                if not proof or not proof.get("complete"):
                    continue
                task = tasks.get(key)
                if not proof.get("premises_available") or not task or any(not any(
                        segment not in failed and any(obligation == dependency for _source, obligation in witnesses.get(segment, set()))
                        for segment in proof["segment_ids"]) for dependency in task["depends_on"]):
                    failed.add(claim["segment_id"])
                    break
        if failed == previous:
            return failed


def _projection_local_narrowed_selection(claim: dict, mathematical: dict, plan: dict | None,
                                         scope: list[dict], closure: dict,
                                         statements: list[str], receipt: dict | None) -> dict | None:
    if (plan is None or claim.get("support_type") != "content"
            or claim.get("verdict") not in ("supported", "conditional")
            or claim.get("supplementary_bindings")
            or any(key.startswith("web-") for key in claim.get("evidence_ids", []))):
        return None
    # Match mergeQualityReviews' rejection-only edge reduction, not a new review decision.
    targets = [row for row in plan["targets"] if row["segment_id"] == claim["segment_id"]]
    judgments = mathematical["fixed_local_bindings"]["judgments"]
    rejected = [target for target in targets if not judgments[target["id"]]["supported"]]
    if not rejected:
        return None
    tasks = claim.get("derivation_ids", [])
    premises = {(binding["evidence_id"], binding["obligation_id"])
                for entry in (receipt or {}).get("entries", []) for binding in entry["premise_bindings"]}
    if tasks and (any(mathematical.get("derivations", {}).get(key, {}).get("complete") is not True
                     or mathematical["derivations"][key].get("premises_available") is not True for key in tasks)
            or any((target["source"]["evidence_id"], target["source"]["obligation_id"]) in premises
                   for target in rejected)):
        return None
    resolved = {item["id"] for planned, unit in zip(scope, closure["closure"]["units"])
                for item in planned["obligations"] if item["id"] not in unit["unresolved_obligation_ids"]}
    if any(key not in resolved for key in claim.get("obligation_ids", [])):
        return None
    retained = [target for target in targets if judgments[target["id"]]["supported"]]
    exact = [key for key in statements if int(key.split(":")[0]) == claim["segment_id"]]

    def witnessed(target, statement):
        return (statement in judgments[target["id"]]["statement_ids"]
                and target["source"]["evidence_id"] in mathematical["claims"][statement]["evidence_ids"])

    if (not retained or not exact
            or any(mathematical["claims"][key]["faithful"] is not True
                   or not any(witnessed(target, key) for target in retained) for key in exact)
            or any(not any(target["source"]["obligation_id"] == obligation
                           and any(witnessed(target, key) for key in exact) for target in retained)
                   for obligation in claim["obligation_ids"])):
        return None
    pairs = [pair for pair in claim.get("local_support_bindings", [])
             if any(target["source"]["evidence_id"] == pair["evidence_id"]
                    and target["source"]["obligation_id"] == pair["obligation_id"] for target in retained)]
    return {"evidence_ids": [key for key in claim["evidence_ids"]
                             if any(pair["evidence_id"] == key for pair in pairs)],
            "local_support_bindings": pairs}


def _validate_terminal_projection(job: dict[str, object], payload: dict[str, object],
                                  spec: dict[str, object], binding: dict[str, object],
                                  *, retain_content: bool = False) -> None:
    projection = job["terminal_projection"]
    fields = {"version", "binding", "parent_body_index", "parent_audit_index", "parent_body_sha256",
              "parent_audit_sha256", "parent_input_sha256", "parent_ledger_sha256", "semantic_component_sha256",
              "math_component_sha256", "retained_segment_ids", "retained_text_sha256", "projected_body_sha256",
              "rendered_answer_sha256", "view"}
    if isinstance(projection, dict) and projection.get("version") == 2:
        fields.add("derivation_admission_sha256")
    if isinstance(projection, dict) and "retention_mode" in projection:
        fields.add("retention_mode")
    if isinstance(projection, dict) and "later_rejected_segment_ids" in projection:
        fields.add("later_rejected_segment_ids")
    if _source_literal_binding(job)[0] and isinstance(projection, dict) and "working_dependency_sha256" in projection:
        fields.add("working_dependency_sha256")
    if (not isinstance(projection, dict) or set(projection) != fields
            or "retention_mode" in projection and projection["retention_mode"] != "native_context"
            or type(projection.get("version")) is not int or projection["version"] not in (1, 2)
            or projection.get("binding") != binding
            or type(projection.get("parent_body_index")) is not int
            or type(projection.get("parent_audit_index")) is not int):
        raise _binding_error("Evidence terminal projection identity is invalid.")
    body_index, audit_index = projection["parent_body_index"], projection["parent_audit_index"]
    if any(key in job and job[key] != index for key, index in (
            ("delivery_body_index", body_index), ("delivery_audit_index", audit_index))):
        raise _binding_error("Evidence projection parent indexes differ from delivery selection.")
    body, audit, components = _reviewed_pair(job, body_index, audit_index, allow_negative=True)
    source_citable = ((_validate_source_review_input(job, body, audit, components, retain_content=True)
                       if retain_content else _validate_source_review_input(job, body, audit, components))
                      if job.get("source_review_contract") in (1, 2) else None)
    verified = _checked_source_review(job, components)
    working = verified.working_dependencies if verified is not None else None
    if (("working_dependency_sha256" in projection) != (working is not None)
            or working is not None and projection["working_dependency_sha256"] != _hash_json(working)):
        raise _binding_error("Evidence terminal projection changed its exact declared working dependencies.")
    _validate_blind_delivery(job, body, audit)
    parent, generation = audit["value"], audit["generation"]
    semantic, mathematical = components["semantic_reviewer"], components["math_fidelity_reviewer"]
    if (audit.get("request_binding") != binding
            or any(row.get("request_binding") != binding for row in components.values())
            or any(type(row.get("generation")) is not int
                   or row["generation"] != _review_component_generation(audit, role)
                   or "rejected" in row and type(row["rejected"]) is not bool
                   for role, row in components.items())
            or any(session["events"][-1].get("event") != "tool_execution_end"
                   or session["events"][-1].get("status") != "complete" for session in audit["component_sessions"])
            or not isinstance(semantic.get("review_context_sha256"), str)
            or not _SHA256.fullmatch(semantic["review_context_sha256"])
            or semantic["review_context_sha256"] != mathematical.get("review_context_sha256")
            or projection["parent_body_sha256"] != body["sha256"]
            or projection["parent_audit_sha256"] != _hash_json(parent)
            or projection["parent_input_sha256"] != audit["input_sha256"]
            or projection["parent_ledger_sha256"] != audit["ledger_sha256"]
            or projection["semantic_component_sha256"] != _hash_json(semantic)
            or projection["math_component_sha256"] != _hash_json(mathematical)
            or audit["ledger_sha256"] != _hash_json({"ledger": job.get("ledger", {}), "visuals": job.get("visuals", [])})):
        raise _binding_error("Evidence terminal projection lost its exact parent/component lineage.")
    legacy_excerpt = (not body.get("origin") and job.get("used_source_excerpt_fallback")
                      and not any(isinstance(row, dict) and row.get("phase") in ("initial", "fresh_recovery")
                                  and row.get("text") == body["text"] for row in job.get("public_emissions", [])))
    if body.get("origin") == "source_excerpt" or legacy_excerpt:
        raise _binding_error("Evidence source excerpt cannot authorize a terminal projection.")
    parts = _projection_parts(body["text"])
    ledger = job.get("ledger", {})
    claims, raw = _projection_claims(parent, len(parts), ledger), _projection_claims(semantic.get("value"), len(parts), ledger)
    raw_math = _mathematical_value(job, components)
    exact_native_dependencies = all(type(component.get("retention_metadata_contract")) is int
                                    and component["retention_metadata_contract"] == 2
                                    for component in (semantic, mathematical))
    contexts = [_projection_effective_context(job, role, audit, len(parts))
                for role in ("semantic_reviewer", "math_fidelity_reviewer")]
    statements = mathematical.get("statement_ids")
    math_claims = raw_math.get("claims") if isinstance(raw_math, dict) else None
    if (not isinstance(statements, list) or not 1 <= len(statements) <= 256
            or any(not isinstance(key, str) or len(key) > 8
                   or not re.fullmatch(r"(?:0|[1-9][0-9]*):(?:0|[1-9][0-9]*)", key) for key in statements)
            or len(set(statements)) != len(statements) or not isinstance(math_claims, dict)
            or set(statements) != set(math_claims)
            or any(not isinstance(row, dict) or type(row.get("faithful")) is not bool
                   or not isinstance(row.get("evidence_ids"), list)
                   or any(not isinstance(key, str) or key not in ledger for key in row["evidence_ids"])
                   for row in math_claims.values())
            or {int(key.split(":")[0]) for key in statements} != set(range(len(parts)))):
        raise _error("Evidence projection mathematical statement identities are incomplete.")
    blocked = _projection_negatives(job, body["sha256"], len(parts), set(statements),
                                    verified_review=getattr(components, "source_review", None))
    if "later_rejected_segment_ids" in projection:
        # The source bridge above replays the later verdicts against the exact
        # drafts. Apply these vetoes before computing the host's own closure.
        later = projection["later_rejected_segment_ids"]
        if (verified is None or job.get("source_review_contract") != 2
                or job.get("bounded_answer_contract") != 1 or job.get("grounded_authoring_contract") != 1
                or body_index >= len(job["bodies"]) - 1 or not isinstance(later, list) or not later
                or any(type(item) is not int or not 0 <= item < len(parts) for item in later)
                or later != sorted(set(later))):
            raise _binding_error("Evidence projection has invalid later negative scope.")
        blocked.update(later)
    source_whole_positive = (source_citable is not None and not blocked
        and all(claim.get("verdict") in ("supported", "conditional")
                and raw[index].get("verdict") in ("supported", "conditional")
                and not claim.get("rejected_statement_ids") and not raw[index].get("rejected_statement_ids")
                for index, claim in claims.items())
        and all(row.get("faithful") is True for row in math_claims.values()))
    observed = _observed_document_ids(job, spec["identity"])
    local_context, scope = _projection_local_sources(job, observed) if source_citable is None else (None, [])
    local_aware = source_citable is None and (local_context is not None or any(
        isinstance(row, dict) and row.get("answer_sha256") == body["sha256"]
        and (row.get("role") == "quality_local_support_plan"
             or isinstance(row.get("value"), dict) and "fixed_local_bindings" in row["value"])
        for row in job["quality_components"]) or "fixed_local_bindings" in raw_math)
    external_aware = source_citable is None and ("fixed_external_plan" in mathematical or any(
        isinstance(row, dict) and row.get("answer_sha256") == body["sha256"] and "fixed_external_plan" in row
        for row in job["quality_components"]))
    receipt = audit.get("derivation_admission")
    if receipt is not None and not isinstance(receipt, dict):
        raise _binding_error("Evidence terminal projection derivation admission shape is invalid.")
    # The source-mode bridge above rederives the complete external receipt from its exact native pair.
    source_external_admission = (source_citable is not None and job.get("source_review_contract") == 2
        and isinstance(receipt, dict) and type(receipt.get("version")) is int and receipt["version"] in (1, 2)
        and isinstance(receipt.get("entries"), list) and bool(receipt["entries"])
        and all(isinstance(row, dict) and row.get("authority_channel") == "external"
                and row.get("support_mode") in ("direct", "inferred") for row in receipt["entries"])
        and (receipt["version"] == 2) == any(row["support_mode"] == "inferred" for row in receipt["entries"]))
    if source_citable is not None and (receipt is not None and not source_external_admission or projection["version"] != 1
            or "retention_mode" in projection or mathematical.get("closed_literal_review") is not None):
        raise _binding_error("Evidence source review cannot inherit intermediate local admission authority.")
    if isinstance(receipt, dict):
        if (type(receipt.get("version")) is not int or receipt["version"] not in (1, 2)
                or not isinstance(receipt.get("entries"), list)
                or any(not isinstance(row, dict) or "support_mode" in row and row["support_mode"] not in (
                           ("direct", "inferred") if receipt["version"] == 2 else ("direct",))
                       or "authority_channel" in row and (row["authority_channel"] != "external"
                           or row.get("support_mode") != "direct" and not source_external_admission)
                       for row in receipt["entries"])):
            raise _binding_error("Evidence terminal projection has an unknown derivation admission version or mode.")
        local_aware = local_aware or (not source_external_admission
            and any(row.get("support_mode") == "direct" for row in receipt["entries"]))
    direct_ids = set()
    if projection["version"] == 2:
        external_table = _projection_external_table(job)
        if ((local_context is None and not external_table) or not scope
                or projection["derivation_admission_sha256"] != _hash_json(receipt)):
            raise _binding_error("Evidence local projection lost its original source context or admission hash.")
        direct_ids = _projection_derivation_admission(job, audit, semantic, mathematical, local_context,
                                                     scope, observed, statements, len(parts), external_table)
    elif local_aware or external_aware:
        raise _binding_error("Evidence local-aware or external-aware terminal projection requires version 2.")
    local_plan = (_projection_local_plan(job, audit, semantic, mathematical, local_context, scope, statements)
                  if local_context is not None else None)
    native_context = projection.get("retention_mode") == "native_context"
    if native_context and (projection["version"] != 2 or not isinstance(receipt, dict) or receipt["version"] != 2
            or not any(row.get("support_mode") == "inferred" for row in receipt["entries"])):
        raise _binding_error("Evidence terminal native context has no verified source-rooted inference.")
    admitted_ids = {row["segment_id"] for row in (receipt or {}).get("entries", [])} if projection["version"] == 2 else set()
    unresolved_tasks = {task["id"] for planned, unit in zip(scope, job["closure"]["closure"]["units"])
                        for task in planned.get("derivations", [])
                        if any(key in unit["unresolved_obligation_ids"] for key in task["depends_on"])} if projection["version"] == 2 else set()
    authorities = job.get("accepted_external_authority")
    if authorities is None:
        authorities = [row.get("audit") for row in job.get("external_authority_records", []) if isinstance(row, dict)]
    if not isinstance(authorities, list):
        raise _error("Evidence projection external authority records are invalid.")
    allowed = observed | {row.get("source_id") for row in authorities if isinstance(row, dict)
                          and isinstance(row.get("source_id"), str) and row.get("acceptable") is True}
    if source_citable is not None:
        allowed = source_citable
    closed_failures = _projection_closed_literal_failures(job, audit, semantic, mathematical, local_context,
        scope, observed, statements, _projection_external_table(job) if mathematical.get("closed_literal_review") else [])
    citation = re.compile(r"\[((?:doc|pg|sec|txt|eq|fig|tbl|cap|ref|unk)-\d{4,8}-[0-9a-f]{8}|web-[0-9a-f]{12})\]")
    kept, dependencies = set(), {}
    # Eligibility uses original reviewer labels/ids only, never inferred prose meaning.
    for index, claim in claims.items():
        original, ids = raw[index], claim.get("evidence_ids")
        normalization = next((row for row in (receipt or {}).get("entries", [])
                              if receipt.get("version") == 2 and row.get("support_mode") == "inferred"
                              and row.get("authority_channel") != "external"
                              and row["segment_id"] == index), None) if receipt else None
        normalized = (normalization is not None
                      and normalization.get("original_selection_sha256") == _hash_json({key: original.get(key) for key in (
                          "segment_id", "evidence_ids", "obligation_ids", "derivation_ids", "local_support_bindings")})
                      and ids == normalization["evidence_ids"]
                      and claim.get("obligation_ids") == normalization["obligation_ids"]
                      and claim.get("local_support_bindings") == normalization["local_support_bindings"])
        if normalization is not None and not normalized:
            raise _binding_error("Evidence terminal projection changed its exact normalized selection.")
        narrowed = (_projection_local_narrowed_selection(original, raw_math, local_plan, scope,
                    job["closure"], statements, receipt) if source_citable is None and normalization is None
                    and claim.get("verdict") in ("supported", "conditional") else None)
        local_normalized = (narrowed is not None and ids == narrowed["evidence_ids"]
                            and claim.get("local_support_bindings") == narrowed["local_support_bindings"])
        if narrowed is not None and not local_normalized:
            raise _binding_error("Evidence terminal projection changed its exact narrowed local selection.")
        if (index in blocked or index in closed_failures or claim.get("verdict") not in ("supported", "conditional")
                or original.get("verdict") not in ("supported", "conditional")
                or claim.get("support_type") not in ("content", "support_boundary", "non_substantive")
                or any(claim.get(key) != original.get(key) for key in (
                    "evidence_ids", "support_type", "obligation_ids", "derivation_ids", "request_unit",
                    "supplementary_bindings", "local_support_bindings")
                    # Source-mode canonical ids were rederived by the exact native merge above.
                    if not (source_citable is not None and key == "evidence_ids"
                            or normalized and key in ("evidence_ids", "obligation_ids", "local_support_bindings")
                            or local_normalized and key in ("evidence_ids", "local_support_bindings")))
                or not isinstance(ids, list) or len(ids) > len(ledger)
                or any(not isinstance(key, str) or key not in ledger or key not in allowed for key in ids)
                or len(set(ids)) != len(ids) or not set(citation.findall(parts[index])).issubset(ids)
                or not source_whole_positive and any(not isinstance(table.get(str(index)), list) for table in contexts)
                or claim.get("rejected_statement_ids") or original.get("rejected_statement_ids")):
            continue
        rows = [math_claims[key] for key in statements if int(key.split(":")[0]) == index]
        if any(not isinstance(row, dict) or row.get("faithful") is not True
               or not isinstance(row.get("evidence_ids"), list)
               or any(not isinstance(key, str) or key not in ledger or key not in allowed for key in row["evidence_ids"])
               for row in rows):
            continue
        needed = set() if source_whole_positive else set(contexts[0][str(index)]) | set(contexts[1][str(index)])
        if working is not None:
            needed.update(working["segments"][str(index)])
        context_admission = native_context and normalized
        if context_admission:
            witnesses = normalization["premise_bindings"] + normalization.get("derived_requirement_bindings", [])
            if any(type(row.get("segment_id")) is not int or not 0 <= row["segment_id"] < len(parts) for row in witnesses):
                raise _binding_error("Evidence terminal projection inference root is invalid.")
            needed.update(row["segment_id"] for row in witnesses if row["segment_id"] != index)
        derivations = claim.get("derivation_ids", [])
        if not isinstance(derivations, list) or len(derivations) > 96 or any(not isinstance(key, str) for key in derivations):
            continue
        valid = True
        for key in ([] if source_whole_positive or index in direct_ids else derivations):
            if key in unresolved_tasks and index not in admitted_ids:
                valid = False
                break
            proof = raw_math.get("derivations", {}).get(key) if isinstance(raw_math.get("derivations"), dict) else None
            proof_ids = proof.get("segment_ids") if isinstance(proof, dict) else None
            if (not isinstance(proof_ids, list) or not (0 if exact_native_dependencies else 1) <= len(proof_ids) <= len(parts)
                    or any(type(item) is not int or not 0 <= item < len(parts) for item in proof_ids)
                    or len(set(proof_ids)) != len(proof_ids)):
                valid = False
                break
            if not context_admission and not exact_native_dependencies:
                needed.update(proof_ids)
        if valid:
            kept.add(index)
            dependencies[index] = needed
    prune_orphan_headings = (not source_whole_positive
        and (job.get("bounded_answer_contract") == 1
             or (job.get("fresh_recovery", {}).get("independent_correction") or {}).get("version") == 7))
    heading_levels = {}
    if prune_orphan_headings:
        for index, text in enumerate(parts):
            match = re.fullmatch(rf"{_ECMA_SPACE}*(#{{1,6}}){_ECMA_SPACE}[^\n]+{_ECMA_SPACE}*", text)
            if match:
                heading_levels[index] = len(match[1])
    while True:
        closed = {index for index in kept if dependencies[index].issubset(kept)}
        if prune_orphan_headings:
            for index, level in heading_levels.items():
                if index not in closed or claims[index].get("support_type") != "non_substantive":
                    continue
                end = next((other for other, other_level in heading_levels.items()
                            if other > index and other_level <= level), len(parts))
                if not any(other in closed and other not in heading_levels
                           and claims[other].get("support_type") != "non_substantive"
                           for other in range(index + 1, end)):
                    closed.remove(index)
        if closed == kept:
            break
        kept = closed
    retained = sorted(kept)
    substantive = [index for index in retained if claims[index].get("support_type") == "content"
                   and not re.fullmatch(rf"{_ECMA_SPACE}*#{{1,6}}{_ECMA_SPACE}[^\n]+{_ECMA_SPACE}*", parts[index])]
    local_support = any(key in observed for index in substantive for key in claims[index]["evidence_ids"])
    external_support = {row["evidence_id"] for row in (
        _projection_external_table(job) if source_citable is not None else external_table if projection["version"] == 2 else []
    ) if row["support_scope"] == "direct"}
    if not local_support and not any(key in external_support for index in substantive for key in claims[index]["evidence_ids"]):
        raise _binding_error("Evidence terminal projection has no substantive observed document support.")
    if not local_support and source_citable is None:
        starts = set()
        inspected = False
        for event in job.get("native_tools", []):
            if not isinstance(event, dict) or event.get("tool") != "docpin_inventory":
                continue
            call = event.get("tool_call_id")
            if not isinstance(call, str) or not call:
                continue
            if event.get("event") == "tool_execution_start":
                starts.add(call)
            elif event.get("event") == "tool_execution_end" and call in starts:
                starts.remove(call)
                inspected |= (event.get("status") == "complete" and event.get("source_id") == job["source_id"]
                              and event.get("generation") == job["generation"])
        if (not any(key in external_support for index in substantive for key in claims[index]["evidence_ids"])
                or not inspected or payload["evidence_trace"].get("inventory_inspected") is not True
                or not _projection_refs(payload["evidence_trace"].get("selected_evidence_ids"), observed, nonempty=True)):
            raise _binding_error("Evidence terminal projection has no substantive observed document support.")
    supplied = projection["retained_segment_ids"]
    if (not isinstance(supplied, list) or any(type(index) is not int for index in supplied) or supplied != retained
            or projection["retained_text_sha256"] != [_hash_body(parts[index]) for index in retained]):
        raise _binding_error("Evidence terminal projection is not the exact maximal closed whole-paragraph subset.")
    projected = body["text"] if source_whole_positive else "\n\n".join(parts[index] for index in retained)
    rendering_claims = [{**claims[index], "segment_id": offset} for offset, index in enumerate(retained)]
    rendered = _render_bound_citations(projected, rendering_claims, ledger, _parts=_projection_ranges(projected),
                                       v2=job.get("answer_presentation_version") == 2)
    if (projection["projected_body_sha256"] != _hash_body(projected)
            or projection["rendered_answer_sha256"] != _hash_body(rendered) or payload["message"] != rendered
            or "rendered_answer" in job and job["rendered_answer"] != rendered
            or job.get("complete") is True or "additional_context" in payload):
        raise _binding_error("Evidence terminal projection public bytes or delivery state changed.")
    view = {"request_fulfilled": False, "requested_evidence_available": parent.get("requested_evidence_available"),
            "evidence_supported": True, "scope_proportionate": parent.get("scope_proportionate"),
            "explanation_complete": False, "revision_required": True}
    if (any(type(parent.get(key)) is not bool for key in (
            "request_fulfilled", "requested_evidence_available", "evidence_supported", "scope_proportionate", "explanation_complete"))
            or not isinstance(projection["view"], dict) or projection["view"] != view
            or any(type(value) is not bool for value in projection["view"].values())):
        raise _binding_error("Evidence terminal projection view changed its original negative completion findings.")
    trace = payload["evidence_trace"]
    expected_semantic = {"performed": True, **{key: value for key, value in view.items() if key != "revision_required"}}
    cited = list(dict.fromkeys(citation.findall(rendered)))
    if (payload["status"] != "processed" or trace.get("sufficiency") != "insufficient"
            or trace.get("semantic_review") != expected_semantic or trace.get("claim_evidence_verified") is not True
            or trace.get("request_fulfillment_verified") is not False
            or trace.get("scope_audit_verified") is not view["scope_proportionate"]
            or trace.get("finalization_observed") is not True
            or trace.get("citation_ids") != [key for key in cited if not key.startswith("web-")]
            or trace.get("external_citation_ids", []) != [key for key in cited if key.startswith("web-")]
            or not set(trace.get("selected_evidence_ids", [])).issubset(observed)):
        raise _binding_error("Evidence terminal projection trace differs from its retained citation union or limited view.")
    session = next(row for row in audit["component_sessions"] if row["role"] == "semantic_reviewer")
    semantic_generation = _review_component_generation(audit, "semantic_reviewer")
    public = trace.get("reviewer_sessions")
    if (not isinstance(public, list) or len(public) != 1 or not isinstance(public[0], dict)
            or public[0].get("role") != "semantic_reviewer" or type(public[0].get("generation")) is not int
            or public[0]["generation"] != semantic_generation or public[0].get("accepted") is not False
            or public[0].get("events") != _last_completed_review_pair(session["events"], "semantic_reviewer", semantic_generation)):
        raise _binding_error("Evidence terminal projection has no real original completed review session.")
    delivery = normalized_reviewed_delivery(trace)
    projection_hash = _hash_json(projection)
    if delivery is None or delivery["delivery_receipt"] != {
            "draft_id": f"draft-{_hash_body(projected)[:16]}", "review_id": f"review-{projection_hash[:16]}",
            "audit_receipt": projection_hash, "answer_receipt": _hash_body(rendered), "reviewer_generation": semantic_generation}:
        raise _binding_error("Evidence terminal projection public receipt changed.")


def _validate_reviewed_content_retention(job: dict[str, object], payload: dict[str, object],
                                        spec: dict[str, object], binding: dict[str, object],
                                        token: str | None) -> None:
    receipt = job["reviewed_content_retention"]
    if isinstance(receipt, dict) and type(receipt.get("version")) is int and receipt["version"] == 2:
        if (receipt.get("binding") != binding or job.get("complete") is not False
                or any(key in job for key in ("terminal_projection", "reviewed_pair_fallback", "additional_context"))
                or "additional_context" in payload):
            raise _binding_error("Evidence statement retention changed its identity or delivery state.")
        recovery = job.get("fresh_recovery")
        if (isinstance(recovery, dict) and recovery.get("mode") == "monotone"
                and (not isinstance(recovery.get("binding"), dict)
                     or recovery["binding"].get("composition_profile") != spec["settings"]["modes"]["evidence"]["composition"])):
            raise _binding_error("Evidence statement retention changed its frozen composition profile.")
        _validate_payload(payload, spec, token)
        _private_check(job, token, request_question=job.get("question"))
        _validate_blind_reconstruction(job, spec)
        # Rebuild exact literal links and rendered bytes through the same source factory.
        script = '''import fs from "node:fs";
import assert from "node:assert/strict";
import {reviewedStatementContentDelivery} from "./scripts/pi_evidence_answer.mjs";
globalThis.fetch = () => {throw Error("statement_retention_network_forbidden");};
try {
  const {job, payload} = JSON.parse(fs.readFileSync(0, "utf8"));
  const original = structuredClone(job.reviewed_content_retention);
  const expected = reviewedStatementContentDelivery(job, job.ledger);
  assert.ok(expected);
  assert.deepEqual(job.reviewed_content_retention, original);
  assert.deepEqual(expected, payload);
  process.stdout.write('{"verified":true}');
} catch {process.exitCode = 1;}'''
        environment = {key: value for key, value in os.environ.items() if key not in {"NODE_OPTIONS", "NODE_PATH"}}
        environment["UV_THREADPOOL_SIZE"] = "1"
        checked = _run_readonly_verifier(script, _encoded({"job": job, "payload": payload}, canonical=False), environment)
        if checked.returncode != 0 or checked.stdout != b'{"verified":true}':
            raise _binding_error("Evidence statement retention differs from its exact native sources or public bytes.")
        return
    fields = {"version", "binding", "source_payload", "source_projection", "unverified_segment_ids",
              "body_sha256", "rendered_answer_sha256"}
    if (job.get("answer_retention_contract") != 1 or not isinstance(receipt, dict) or set(receipt) != fields
            or type(receipt.get("version")) is not int or receipt["version"] != 1 or receipt.get("binding") != binding
            or any(key in job for key in ("terminal_projection", "reviewed_pair_fallback", "additional_context"))
            or "additional_context" in payload or job.get("complete") is not False
            or not isinstance(receipt.get("source_payload"), dict)
            or "additional_context" in receipt["source_payload"]):
        raise _binding_error("Evidence reviewed content retention identity or delivery state is invalid.")
    source_payload = _validate_payload(receipt["source_payload"], spec, token)
    original = {key: value for key, value in job.items() if key != "reviewed_content_retention"}
    original.update(prepared_payload=source_payload, terminal_projection=receipt["source_projection"],
                    rendered_answer=source_payload["message"], complete=False)
    # Revalidate the strict original projection without granting the full body its authority.
    _validate_terminal_projection(original, source_payload, spec, binding, retain_content=True)
    projection = receipt["source_projection"]
    if (projection["parent_body_index"] != len(job["bodies"]) - 1
            or projection["parent_audit_index"] != len(job["audits"]) - 1):
        raise _binding_error("Evidence reviewed content retention must use the latest original body and audit.")
    body, audit, components = _reviewed_pair(job, projection["parent_body_index"], projection["parent_audit_index"],
                                           allow_negative=True)
    if job.get("answer_presentation_version") == 2:
        _validate_source_review_input(job, body, audit, components)
    parts = _projection_ranges(body["text"])
    claims = _projection_claims(audit["value"], len(parts), job["ledger"])
    semantic = components["semantic_reviewer"]["value"]
    raw = _projection_claims(semantic, len(parts), job["ledger"])
    if (body.get("origin") == "source_excerpt" or receipt["body_sha256"] != body["sha256"]
            or _known_negative(job, body["sha256"], verified_math=components["math_fidelity_reviewer"],
                               verified_review=getattr(components, "source_review", None))
            or semantic.get("quality") not in ("useful_complete", "useful_limited")
            or semantic.get("evidence_supported") is not True
            or semantic.get("scope_proportionate") is not True
            or any(row.get("mismatched_statement_ids") for row in semantic.get("language_observations", {}).values())
            or any(row.get("verdict") not in ("supported", "conditional") or row.get("rejected_statement_ids")
                   for row in raw.values())
            or any(row.get("faithful") is not True and not _mathematical_finding_unverified(row)
                   for row in _mathematical_value(job, components)["claims"].values())):
        raise _binding_error("Evidence reviewed content retention has unresolved native factual findings.")
    fresh = job.get("fresh_recovery")
    if (job.get("blind_reconstruction_required") is False
            and not (isinstance(fresh, dict) and fresh.get("mode") == "blind")
            and (semantic.get("quality") != "useful_complete" or semantic.get("revision_required") is not False
                 or any(semantic.get(key) is not True for key in ("request_fulfilled", "requested_evidence_available",
                     "evidence_supported", "scope_proportionate", "explanation_complete")))):
        raise _binding_error("Evidence initial content retention without reconstruction requires complete native content review.")
    retained = projection["retained_segment_ids"]
    unverified = receipt["unverified_segment_ids"]
    if (not 0 < len(retained) < len(parts) or not isinstance(unverified, list)
            or any(type(index) is not int for index in unverified)
            or unverified != [index for index in range(len(parts)) if index not in retained]):
        raise _binding_error("Evidence reviewed content retention changed its exact unverified complement.")
    rendering_claims = [claims[index] if index in retained else
                        {"segment_id": index, "verdict": "supported", "evidence_ids": []}
                        for index in range(len(parts))]
    citation = re.compile(r"\[((?:doc|pg|sec|txt|eq|fig|tbl|cap|ref|unk)-\d{4,8}-[0-9a-f]{8}|web-[0-9a-f]{12})\]")
    if any(not set(citation.findall(part[2])).issubset(claim["evidence_ids"])
           for part, claim in zip(parts, rendering_claims)):
        raise _binding_error("Evidence retained body contains a citation outside its strict original paragraph approval.")
    rendered = _render_bound_citations(body["text"], rendering_claims, job["ledger"], _parts=parts,
                                       v2=job.get("answer_presentation_version") == 2)
    source_trace = source_payload["evidence_trace"]
    cited = list(dict.fromkeys(citation.findall(rendered)))
    if (receipt["rendered_answer_sha256"] != _hash_body(rendered)
            or "rendered_answer" in job and job["rendered_answer"] != rendered
            or source_trace.get("citation_ids") != [key for key in cited if not key.startswith("web-")]
            or source_trace.get("external_citation_ids", []) != [key for key in cited if key.startswith("web-")]):
        raise _binding_error("Evidence retained body changed its original citation union or rendered bytes.")
    trace = {key: value for key, value in source_trace.items()
             if key not in ("delivery_status", "quality_notes", "delivery_receipt")}
    explanation_incomplete = (job.get("bounded_answer_contract") == 1
        and (audit["value"].get("request_fulfilled") is not True
             or audit["value"].get("explanation_complete") is not True))
    trace.update(sufficiency="processing_failed", semantic_review={"performed": False,
        "request_fulfilled": False, "requested_evidence_available": False, "evidence_supported": False,
        "scope_proportionate": False, "explanation_complete": False}, claim_evidence_verified=False,
        request_fulfillment_verified=False, scope_audit_verified=False, claim_evidence_count=0,
        request_fulfillment_count=0, scope_audit_count=0, reviewer_sessions=[],
        warnings=["source_citation_alignment_incomplete"]
            + (["explanation_incomplete"] if explanation_incomplete else []) + (["semantic_reviewer_failed"]
            if explanation_incomplete or any(_mathematical_finding_unverified(row)
                   for row in _mathematical_value(job, components)["claims"].values()) else []),
        missing_evidence=[], request_failure_code="none")
    trace.pop("citation_details", None)
    trace.pop("citation_details_body_sha256", None)
    trace.pop("citation_detail_quotes", None)
    trace.update(rebind_projected_citation_details(source_trace, source_payload["message"], rendered,
        _projection_parts(source_payload["message"]), _projection_parts(rendered), retained))
    if job.get("answer_presentation_version") == 2:
        # The verifier above independently reconstructed both this layout and
        # exact citation occurrences for the full retained body. Never reuse
        # the narrower projection's envelope for a different message.
        trace.pop("citation_anchors", None)
        for key in PRESENTATION_FIELDS:
            trace.pop(key, None)
            if key in payload["evidence_trace"]:
                trace[key] = payload["evidence_trace"][key]
    expected = {**source_payload, "status": "processed", "message": rendered, "evidence_trace": trace}
    if _encoded(payload) != _encoded(expected):
        raise _binding_error("Evidence retained public payload differs from its exact unreviewed trace downgrade.")


def _validate_external_permission_receipt(job: dict, spec: dict) -> None:
    optional = any(isinstance(unit, dict) and unit.get("external_requirement") == "none"
                   and isinstance(unit.get("capabilities"), dict) and unit["capabilities"].get("external") is True
                   for unit in (job.get("plan") or {}).get("units", []))
    if not (job.get("external_permission_recheck") or job.get("external_capability_projection")
            or job.get("capability_document_identity") or optional) or job.get("prepared_payload") is None:
        return
    script = '''import fs from "node:fs";
import {validateExternalPermissionRecheck} from "./scripts/pi_evidence_answer.mjs";
try {
  const packet = JSON.parse(fs.readFileSync(0, "utf8"));
  validateExternalPermissionRecheck(packet.job, packet.requests);
  process.stdout.write("verified\\n");
} catch {process.exitCode = 1;}'''
    environment = {key: value for key, value in os.environ.items() if key not in {"NODE_OPTIONS", "NODE_PATH"}}
    environment["UV_THREADPOOL_SIZE"] = "1"
    result = _run_readonly_verifier(script, _encoded({"job": job, "requests": spec["requests"]}, canonical=False), environment)
    if result.returncode != 0 or result.stdout != b"verified\n":
        raise _binding_error("Evidence external permission changed its exact request or source boundary.")


def _bounded_transport_issue(job: dict, attempts: int) -> dict | None:
    used = job.get("review_transport_recovery_used", False)
    issues = job.get("review_issues", [])
    if (type(used) is not bool or not isinstance(issues, list)
            or any(not isinstance(row, dict) or "transport_recovery" in row
                and row["transport_recovery"] is not True for row in issues)):
        raise _binding_error("Evidence bounded protocol recovery has an invalid marker or issue history.")
    retries = [row for row in issues if row.get("transport_recovery") is True]
    if len(retries) != int(used):
        raise _binding_error("Evidence bounded protocol recovery must reserve its issue and budget atomically.")
    if not used:
        return None
    issue = retries[0]
    if (type(issue.get("generation")) is not int or not 1 <= issue["generation"] <= min(attempts, 2)
            or any(not isinstance(issue.get(key), str) or not _SHA256.fullmatch(issue[key])
                   for key in ("answer_sha256", "input_sha256"))
            or not any(row.get("sha256") == issue["answer_sha256"] and row["text"].strip()
                and ("phase" not in issue or row.get("phase", "initial") == issue["phase"])
                for row in job.get("bodies", []))
            or any(row["generation"] == issue["generation"] for row in job.get("audits", []))):
        raise _binding_error("Evidence bounded protocol recovery lost its exact failed body or generation.")
    for row in job.get("audits", []) + job.get("quality_components", []):
        if row["generation"] in {issue["generation"], issue["generation"] + 1} and any(
                row.get(key) != issue[key] for key in ("answer_sha256", "input_sha256")):
            raise _binding_error("Evidence bounded protocol retry changed its exact failed body or input.")
    if attempts == issue["generation"] and job["bodies"][-1]["sha256"] != issue["answer_sha256"]:
        raise _binding_error("Evidence bounded protocol recovery is pending for a different body.")
    return issue


def _bounded_terminal_deletion(job: dict, attempts: int) -> dict | None:
    if "bounded_terminal_deletion" not in job:
        return None
    stage = job["bounded_terminal_deletion"]
    fields = {"version", "status", "binding", "parent_body_index", "parent_audit_index", "generation",
              "parent_body_sha256", "parent_audit_sha256", "parent_input_sha256", "semantic_component_sha256",
              "math_component_sha256", "source_sha256", "review_history_sha256", "cuts", "candidate"}
    if (not isinstance(stage, dict) or set(stage) - (fields | {"review", "failure"}) or fields - set(stage)
            or type(stage.get("version")) is not int or stage["version"] != 1
            or not isinstance(stage.get("status"), str) or stage["status"] not in {"reserved", "reviewing", "reviewed", "failed"}
            or type(stage.get("generation")) is not int or stage["generation"] != 3
            or stage.get("binding") != _review_binding(job)
            or job.get("review_transport_recovery_used", False) is not False
            or not 2 <= attempts <= 3
            or any(type(stage.get(key)) is not int for key in ("parent_body_index", "parent_audit_index"))):
        raise _binding_error("Evidence bounded terminal deletion has an invalid shared reservation.")
    bodies, audits = job.get("bodies", []), job.get("audits", [])
    if (not isinstance(bodies, list) or not isinstance(audits, list)
            or any(not isinstance(row, dict) for row in bodies + audits)):
        raise _binding_error("Evidence bounded terminal deletion has invalid parent records.")
    bi, ai = stage["parent_body_index"], stage["parent_audit_index"]
    if not 0 <= bi < len(bodies) or not 0 <= ai < len(audits):
        raise _binding_error("Evidence bounded terminal deletion lost its parent body or audit.")
    body, audit = bodies[bi], audits[ai]
    slot = job.get("bounded_recovery", {})
    if (body.get("phase") != "fresh_recovery" or body.get("origin") not in {"author", "revision"}
            or audit.get("generation") != 2 or audit.get("answer_sha256") != body.get("sha256")
            or stage["parent_body_sha256"] != body.get("sha256")
            or stage["parent_audit_sha256"] != _hash_json(audit.get("value"))
            or stage["parent_input_sha256"] != audit.get("input_sha256")
            or stage["source_sha256"] != job.get("composition_source_sha256")
            or stage["review_history_sha256"] != _hash_json({"audits": [row for row in audits if row["generation"] <= 2],
                "components": [row for row in job.get("quality_components", []) if row["generation"] <= 2]})
            or slot.get("kind") != "content" or slot.get("status") not in {"complete", "failed"}
            or any(not any(row.get("role") == role and row.get("generation") == 2
                and row.get("answer_sha256") == body.get("sha256") and row.get("input_sha256") == audit.get("input_sha256")
                and not row.get("rejected") and _hash_json(row) == stage[key]
                for row in job.get("quality_components", []))
                for role, key in (("semantic_reviewer", "semantic_component_sha256"),
                                  ("math_fidelity_reviewer", "math_component_sha256")))):
        raise _binding_error("Evidence bounded terminal deletion changed its exact reviewed source parent.")
    cuts, candidate = stage["cuts"], stage["candidate"]
    if (not isinstance(cuts, list) or not 1 <= len(cuts) <= 256
            or not isinstance(candidate, dict) or set(candidate) != {"text", "sha256", "parent_sha256"}
            or not isinstance(candidate.get("text"), str) or not candidate["text"].strip()
            or candidate.get("parent_sha256") != body["sha256"]
            or candidate.get("sha256") != _hash_body(candidate["text"])):
        raise _binding_error("Evidence bounded terminal deletion changed its exact cut candidate.")
    raw, end, seen = body["text"].encode("utf-16-le"), 0, set()
    try:
        for cut in cuts:
            if (not isinstance(cut, dict) or set(cut) != {"id", "start", "end", "sha256"}
                    or not isinstance(cut.get("id"), str) or not re.fullmatch(r"(?:0|[1-9][0-9]*):(?:0|[1-9][0-9]*)", cut["id"])
                    or cut["id"] in seen or type(cut.get("start")) is not int or type(cut.get("end")) is not int
                    or not end <= cut["start"] < cut["end"] <= len(raw) // 2
                    or cut.get("sha256") != _hash_body(raw[2 * cut["start"]:2 * cut["end"]].decode("utf-16-le"))):
                raise _binding_error("Evidence bounded terminal deletion changed an exact UTF-16 span.")
            seen.add(cut["id"])
            end = cut["end"]
        for cut in reversed(cuts):
            raw = raw[:2 * cut["start"]] + raw[2 * cut["end"]:]
        if raw.decode("utf-16-le") != candidate["text"]:
            raise _binding_error("Evidence bounded terminal deletion changed bytes outside its exact cuts.")
    except UnicodeError:
        raise _binding_error("Evidence bounded terminal deletion split a Unicode code point.") from None
    children = bodies[bi + 1:]
    if (len(children) > 1
            or any(row.get("phase") != "local_revision" or row.get("origin") != "supported_subset"
                or any(row.get(key) != candidate[key] for key in ("text", "sha256", "parent_sha256")) for row in children)
            or stage["status"] != "reserved" and len(children) != 1
            or stage["status"] == "reserved" and attempts != 2
            or stage["status"] == "reviewed" and (attempts != 3 or not isinstance(stage.get("review"), dict))
            or "review" in stage and (stage["status"] != "reviewed" or set(stage["review"]) != {
                "generation", "answer_sha256", "input_sha256", "audit_sha256"}
                or type(stage["review"].get("generation")) is not int or stage["review"]["generation"] != 3
                or stage["review"]["answer_sha256"] != candidate["sha256"]
                or not any(row.get("generation") == 3 and row.get("answer_sha256") == candidate["sha256"]
                    and row.get("input_sha256") == stage["review"]["input_sha256"]
                    and _hash_json(row.get("value")) == stage["review"]["audit_sha256"] for row in audits))
            or "failure" in stage and (stage["status"] != "failed" or not isinstance(stage["failure"], str)
                or re.fullmatch(r"[a-z][a-z0-9_]{0,120}", stage["failure"]) is None)
            or any(row["generation"] == 3 and row.get("answer_sha256") != candidate["sha256"]
                for row in audits + job.get("quality_components", []))):
        raise _binding_error("Evidence bounded terminal deletion lost its single child or final native review.")
    return stage


def _validate_bounded_deletion_native(job: dict) -> None:
    script = '''import fs from "node:fs";
globalThis.fetch = () => {throw Error("bounded_deletion_network_forbidden");};
try {
  const runtime = await import("./scripts/pi_evidence_answer.mjs");
  const job = JSON.parse(fs.readFileSync(0, "utf8"));
  runtime.validateBoundedTerminalDeletion(job);
  process.stdout.write("verified\\n");
} catch {process.exitCode = 1;}'''
    environment = {key: value for key, value in os.environ.items() if key not in {"NODE_OPTIONS", "NODE_PATH"}}
    environment["UV_THREADPOOL_SIZE"] = "1"
    result = _run_readonly_verifier(script, _encoded(job, canonical=False), environment)
    if result.returncode != 0 or result.stdout != b"verified\n":
        raise _binding_error("Evidence bounded deletion differs from its exact native negative/source plan.")


def _validate_bounded_answer(job: dict, spec: dict) -> None:
    if not _bounded_answer_binding(job)[0]:
        if any(key in job for key in ("bounded_recovery", "author_emission_recovery", "bounded_terminal_deletion")):
            raise _binding_error("Evidence legacy jobs cannot acquire a bounded recovery slot.")
        return
    attempts = job.get("review_attempt_count", 0)
    if type(attempts) is not int or not 0 <= attempts <= 3:
        raise _binding_error("Evidence bounded answer exceeded its finite review generations.")
    for field in ("audits", "quality_components"):
        rows = job.get(field, [])
        if (not isinstance(rows, list) or any(not isinstance(row, dict)
                or type(row.get("generation")) is not int or not 1 <= row["generation"] <= attempts for row in rows)):
            raise _binding_error("Evidence bounded answer has an invalid review generation.")
        if field == "audits" and len({row["generation"] for row in rows}) != len(rows):
            raise _binding_error("Evidence bounded answer duplicated a completed review generation.")
    deletion = _bounded_terminal_deletion(job, attempts)
    if (any(field in job for field in ("independent_correction", "negative_projection", "reviewed_pair_fallback"))
            or job.get("blind_reconstruction_required", False) is not False
            or job.get("corrections", []) != []
            or not isinstance(job.get("bodies", []), list) or not isinstance(job.get("calls", []), list)
            or any(not isinstance(row, dict) or row.get("phase") == "local_revision" and deletion is None
                or row.get("origin") == "blind_construction" for row in job.get("bodies", []))
            or any(not isinstance(row, dict) or row.get("stage") in {"local_correction", "local_revision"}
                for row in job.get("calls", []))):
        raise _binding_error("Evidence bounded answers cannot enter legacy recovery chains.")
    all_bodies = job.get("bodies", [])
    bodies = [row for row in all_bodies if row.get("phase") != "local_revision"]
    if deletion is not None and len([row for row in bodies if row["text"].strip()]) != 2:
        raise _binding_error("Evidence bounded terminal deletion requires both spent authors.")
    if all_bodies != bodies + [row for row in all_bodies if row.get("phase") == "local_revision"]:
        raise _binding_error("Evidence bounded terminal deletion reordered its authored bodies.")
    if (len(bodies) > 3 or any(not isinstance(row.get("text"), str)
            or len(row["text"].encode("utf-8")) > MAX_BODY_BYTES or row.get("sha256") != _hash_body(row["text"])
            or row.get("phase", "initial") not in {"initial", "fresh_recovery"} for row in bodies)
            or len({row["sha256"] for row in bodies if row["text"].strip()}) > 2):
        raise _binding_error("Evidence bounded answer exceeded or changed its authored body budget.")
    initial = [row for row in bodies if row.get("phase", "initial") == "initial"]
    corrected = [row for row in bodies if row.get("phase") == "fresh_recovery"]
    if (len(initial) > 2 or len(corrected) > 1 or bodies != initial + corrected
            or corrected and not initial):
        raise _binding_error("Evidence bounded answer replayed or reordered an author emission.")
    emission = job.get("author_emission_recovery")
    if "author_emission_recovery" in job:
        fields = {"version", "status", "base_sha256", "input_receipt", "source_sha256"}
        if (not isinstance(emission, dict) or set(emission) - (fields | {"emitted_sha256"})
                or fields - set(emission) or type(emission.get("version")) is not int or emission["version"] != 1
                or not isinstance(emission.get("status"), str)
                or emission["status"] not in {"reserved", "dispatched", "complete", "failed"}
                or any(not isinstance(emission.get(key), str) or not _SHA256.fullmatch(emission[key])
                       for key in ("base_sha256", "input_receipt", "source_sha256"))
                or emission["base_sha256"] != _hash_body("")
                or emission["input_receipt"] != job["input_receipt"]
                or emission["source_sha256"] != job.get("composition_source_sha256")
                or not initial or initial[0]["text"] != ""
                or emission["status"] == "reserved" and len(initial) != 1
                or emission["status"] in {"reserved", "dispatched"}
                    and (attempts or corrected or "bounded_recovery" in job)
                or emission["status"] == "complete" and (len(initial) != 2 or not initial[1]["text"].strip()
                    or "emitted_sha256" not in emission)
                or "emitted_sha256" in emission and (emission["status"] not in {"complete", "failed"}
                    or len(initial) != 2 or emission["emitted_sha256"] != initial[1]["sha256"]
                    or emission["status"] == "failed" and initial[1]["text"].strip())):
            raise _binding_error("Evidence bounded emission recovery lost its exact empty-body reservation.")
    elif len(initial) > 1:
        raise _binding_error("Evidence bounded second initial body has no durable emission reservation.")
    transport = _bounded_transport_issue(job, attempts)
    if attempts > 2 and transport is None and deletion is None:
        raise _binding_error("Evidence bounded third review requires its once-used protocol recovery.")
    recovery_work = bool(corrected) \
        or any(row.get("stage") == "fresh_recovery" for row in job.get("calls", []))
    fresh, citation = job.get("fresh_recovery"), job.get("citation_relink")
    slot = job.get("bounded_recovery")
    if "bounded_recovery" not in job:
        if ("fresh_recovery" in job or "citation_relink" in job or recovery_work
                or attempts > (2 if transport and transport["generation"] == 1 else 1)):
            raise _binding_error("Evidence bounded recovery has no request-wide reservation.")
        return
    fields = {"version", "kind", "status", "base_sha256", "input_receipt", "source_sha256"}
    base_generation = slot.get("base_review_generation", 1) if isinstance(slot, dict) else None
    if (not isinstance(slot, dict) or set(slot) - (fields | {"base_review_generation"}) or fields - set(slot)
            or type(slot.get("version")) is not int or slot["version"] != 1
            or type(base_generation) is not int or not 0 <= base_generation <= min(attempts, 2)
            or base_generation > 1 and transport is None
            or not isinstance(slot.get("kind"), str) or slot["kind"] not in {"content", "review", "citation"}
            or not isinstance(slot.get("status"), str) or slot["status"] not in {"reserved", "dispatched", "complete", "failed"}
            or any(not isinstance(slot.get(key), str) or not _SHA256.fullmatch(slot[key])
                   for key in ("base_sha256", "input_receipt", "source_sha256"))
            or slot["input_receipt"] != job["input_receipt"]
            or slot["source_sha256"] != job.get("composition_source_sha256")
            or not initial or initial[-1]["sha256"] != slot["base_sha256"]
            or attempts > base_generation + 1 + int(deletion is not None
                or transport is not None and transport["generation"] == base_generation + 1)
            or slot["status"] == "reserved" and attempts != base_generation):
        raise _binding_error("Evidence bounded recovery reservation lost its exact body/input/source binding.")
    if (("fresh_recovery" in job and slot["kind"] != "content")
            or ("citation_relink" in job and slot["kind"] != "citation")
            or recovery_work and (slot["kind"] != "content" or slot["status"] == "reserved")
            or slot["kind"] != "content" and job["bodies"][-1].get("sha256") != slot["base_sha256"]
            or slot["kind"] == "review" and (base_generation != 1 or any(row.get("generation") == base_generation
                and row.get("answer_sha256") == slot["base_sha256"] for row in job.get("audits", [])))):
        raise _binding_error("Evidence bounded recovery changed or combined recovery kinds.")
    if slot["status"] == "complete" and (
            slot["kind"] == "content" and "fresh_recovery" not in job
            or slot["kind"] == "citation" and "citation_relink" not in job
            or slot["kind"] == "review" and not any(row.get("generation") in {base_generation + 1,
                transport["generation"] + 1 if transport else base_generation + 1}
                and row.get("answer_sha256") == slot["base_sha256"] for row in job.get("audits", []))):
        raise _binding_error("Evidence bounded recovery completed without its matching recovery record.")
    if "fresh_recovery" in job:
        allowed = {"mode", "status", "binding", "version", "proposal", "assembly", "error", "failure"}
        if (not isinstance(fresh, dict) or not isinstance(fresh.get("mode"), str)
                or fresh["mode"] not in {"full", "monotone"}
                or not isinstance(fresh.get("status"), str)
                or fresh["status"] not in {"reserved", "dispatched", "proposal", "assembled", "reviewed", "failed"}):
            raise _binding_error("Evidence bounded content recovery mode or state is invalid.")
        monotone = fresh["mode"] == "monotone"
        if monotone:
            allowed |= {"targets", "prior_review_findings", "proposal_sha256"}
            if _grounded_authoring_binding(job)[0]:
                allowed.add("author_source_uses")
        if (set(fresh) - allowed or {"mode", "status", "binding"} - set(fresh)
                or (monotone or "version" in fresh) and (type(fresh.get("version")) is not int or fresh["version"] != 1)
                or slot["status"] == "reserved" and fresh["status"] != "reserved"
                or slot["status"] == "complete" and fresh["status"] != "reviewed"
                or fresh["status"] == "failed" and slot["status"] == "complete"):
            raise _binding_error("Evidence bounded content recovery contains a nested or incompatible state.")
        expected = {"base_sha256": slot["base_sha256"], "source_sha256": slot["source_sha256"],
                    "input_receipt": job["input_receipt"], "model": job["model"],
                    "composition_profile": spec["settings"]["modes"]["evidence"]["composition"]}
        binding = fresh["binding"]
        extra = {"review_input_sha256", "audit_sha256", "components_sha256", "targets_sha256", "request_sha256", "source_id", "generation"} if monotone else set()
        if (not isinstance(binding, dict) or set(binding) != set(expected) | extra
                or any(binding.get(key) != value for key, value in expected.items())
                or monotone and (binding.get("source_id") != job["source_id"] or binding.get("generation") != job["generation"]
                    or any(not isinstance(binding.get(key), str) or not _SHA256.fullmatch(binding[key])
                           for key in extra - {"source_id", "generation"}))):
            raise _binding_error("Evidence bounded content recovery changed its frozen bindings.")
        if monotone:
            if (not isinstance(fresh.get("targets"), list) or not 1 <= len(fresh["targets"]) <= 96
                    or _hash_json(fresh["targets"]) != binding["targets_sha256"]
                    or not any(row.get("generation") == base_generation and row.get("answer_sha256") == slot["base_sha256"]
                        and row.get("input_sha256") == binding["review_input_sha256"]
                        and _hash_json(row.get("value")) == binding["audit_sha256"] for row in job.get("audits", []))):
                raise _binding_error("Evidence bounded monotone recovery changed its exact targets or base review.")
            components = [row for row in job.get("quality_components", [])
                if row["generation"] <= base_generation and row.get("answer_sha256") == slot["base_sha256"]
                and row.get("input_sha256") == binding["review_input_sha256"]]
            if (not any(row["generation"] == base_generation for row in components)
                    or _hash_json(components) != binding["components_sha256"]):
                raise _binding_error("Evidence bounded monotone recovery lost its original review components.")
            if "proposal" in fresh and _hash_json(fresh["proposal"]) != fresh.get("proposal_sha256"):
                raise _binding_error("Evidence bounded monotone proposal digest changed.")
        for field in (("assembly",) if monotone else ("proposal", "assembly")):
            fields = {"text", "sha256"}
            if (monotone and field == "assembly" and job.get("answer_presentation_version") == 2
                    and isinstance(fresh.get(field), dict) and "answer_presentation" in fresh[field]):
                fields.add("answer_presentation")
            if field in fresh and (not isinstance(fresh[field], dict) or set(fresh[field]) != fields
                    or not isinstance(fresh[field]["text"], str) or len(fresh[field]["text"].encode("utf-8")) > MAX_BODY_BYTES
                    or fresh[field]["sha256"] != _hash_body(fresh[field]["text"])):
                raise _binding_error("Evidence bounded content recovery changed its saved public bytes.")
        if (fresh["status"] == "proposal" and "proposal" not in fresh
                or fresh["status"] == "assembled" and "assembly" not in fresh
                or fresh["status"] == "reserved" and any(key in fresh for key in ("proposal", "assembly"))
                or monotone and ("proposal_sha256" in fresh and "proposal" not in fresh
                    or "assembly" in fresh and "proposal" not in fresh
                    or fresh["status"] == "reviewed" and not {"proposal", "assembly"}.issubset(fresh))):
            raise _binding_error("Evidence bounded content recovery lost its saved proposal or assembly.")
    if "citation_relink" in job:
        fields = {"status", "answer_sha256", "base_generation", "generation", "semantic_component_sha256", "math_component_sha256"}
        retry_generation = base_generation + 2 if transport and transport["generation"] == base_generation + 1 \
            and transport["answer_sha256"] == slot["base_sha256"] else None
        if (not isinstance(citation, dict) or set(citation) != fields
                or not isinstance(citation.get("status"), str) or citation["status"] not in {"reserved", "dispatched", "reviewed"}
                or type(citation.get("base_generation")) is not int or citation["base_generation"] != base_generation
                or base_generation < 1
                or type(citation.get("generation")) is not int or citation["generation"] not in {base_generation + 1, retry_generation}
                or citation["generation"] > 3
                or citation.get("answer_sha256") != slot["base_sha256"]
                or slot["status"] == "reserved" and citation["status"] != "reserved"
                or slot["status"] == "complete" and citation["status"] != "reviewed"
                or attempts != (base_generation if citation["status"] == "reserved" else citation["generation"])
                or citation["status"] == "reserved" and citation["generation"] != base_generation + 1):
            raise _binding_error("Evidence bounded citation recovery changed its exact reservation.")
        for role, key in (("semantic_reviewer", "semantic_component_sha256"), ("math_fidelity_reviewer", "math_component_sha256")):
            if not any(row.get("role") == role and row.get("generation") == base_generation
                    and row.get("answer_sha256") == slot["base_sha256"] and _hash_json(row) == citation.get(key)
                    for row in job.get("quality_components", [])):
                raise _binding_error("Evidence bounded citation recovery lost its original native review pair.")


def _validate_component_history(previous: dict, job: dict) -> None:
    # The JS journal moves a live partition to the tail as its receipts arrive.
    # Observations and admitted components, including provisional vetoes, only append.
    def split(snapshot):
        fixed, partitions = [], {}
        for row in snapshot.get("quality_components", []):
            if not isinstance(row, dict):
                raise _binding_error("Evidence review component checkpoint is invalid.")
            if row.get("role") != "quality_math_partition_state":
                fixed.append(row)
                continue
            state = row.get("math_partition")
            frame = state.get("frame_sha256") if isinstance(state, dict) else None
            if not isinstance(frame, str) or frame in partitions:
                raise _binding_error("Evidence review partition identity is missing or duplicated.")
            partitions[frame] = state
        return fixed, partitions

    old, pending = split(previous)
    new, current = split(job)
    if _encoded(new[:len(old)], canonical=False) != _encoded(old, canonical=False):
        raise _binding_error("Evidence bounded answer rewrote its native review history.")
    for frame, before in pending.items():
        if frame not in current:
            raise _binding_error("Evidence bounded answer removed a review partition.")
        _validate_partition_advance(before, current[frame])


def _validate_bounded_answer_transition(previous: dict | None, job: dict) -> None:
    if previous is None and job.get("grounded_authoring_contract") == 1 and job.get("answer_presentation_version") != 2:
        raise _binding_error("Evidence new grounded jobs require the current author presentation contract.")
    contract = _bounded_answer_binding(job)
    if previous is None:
        return
    before, after = previous.get("bounded_recovery"), job.get("bounded_recovery")
    if _bounded_answer_binding(previous) != contract:
        raise _binding_error("Evidence bounded answer changed its frozen contract.")
    if not contract[0]:
        return
    _validate_component_history(previous, job)
    if previous.get("answer_presentation_version") != job.get("answer_presentation_version"):
        raise _binding_error("Evidence answer presentation changed across a checkpoint.")
    for field in ("bodies", "audits", "calls", "review_issues"):
        old, new = previous.get(field, []), job.get(field, [])
        if not isinstance(old, list) or not isinstance(new, list) or new[:len(old)] != old:
            raise _binding_error("Evidence bounded answer rewrote its original body, review or dispatch history.")
    frozen = {"request_id", "claim_id", "source_id", "generation", "model", "package", "code_sha256",
              "input_receipt", "question", "composition_source_sha256", "frozen_sha256"}
    if "composition_source_sha256" in previous:
        frozen |= {"ledger", "visuals", "accepted_external_authority", "review_request_context"}
    if any(field in previous and (field not in job or job[field] != previous[field]) for field in frozen):
        raise _binding_error("Evidence bounded answer changed its frozen source, runtime or model bindings.")
    old_attempts, attempts = previous.get("review_attempt_count", 0), job.get("review_attempt_count", 0)
    if (type(old_attempts) is not int or type(attempts) is not int
            or not old_attempts <= attempts <= min(old_attempts + 1, 3)):
        raise _binding_error("Evidence bounded answer reset or reopened its review budget.")
    old_deletion = _bounded_terminal_deletion(previous, old_attempts)
    deletion = _bounded_terminal_deletion(job, attempts)
    if old_deletion is not None or deletion is not None:
        old_components = [row for row in previous.get("quality_components", []) if row.get("generation", 0) <= 2]
        new_components = [row for row in job.get("quality_components", []) if row.get("generation", 0) <= 2]
        added_calls = job.get("calls", [])[len(previous.get("calls", [])):]
        if (new_components != old_components
                or any(row.get("stage") in {"initial", "fresh_recovery"}
                    or row.get("role") == "fresh_author_repair" for row in added_calls)):
            raise _binding_error("Evidence bounded terminal deletion rewrote prior reviews or dispatched another author.")
    deletion_dispatch = old_deletion is not None and old_deletion["status"] == "reviewing" \
        and deletion is not None and deletion["status"] == "reviewing" and old_attempts == 2
    if old_deletion is None:
        if deletion is not None and (deletion["status"] != "reserved" or attempts != old_attempts
                or job.get("bodies") != previous.get("bodies")):
            raise _binding_error("Evidence bounded terminal deletion skipped its durable reservation.")
    elif (deletion is None
            or {key: value for key, value in old_deletion.items() if key not in {"status", "review", "failure"}}
                != {key: value for key, value in deletion.items() if key not in {"status", "review", "failure"}}
            or deletion["status"] not in {"reserved": {"reserved", "reviewing", "failed"},
                "reviewing": {"reviewing", "reviewed", "failed"}, "reviewed": {"reviewed"}, "failed": {"failed"}}[old_deletion["status"]]
            or old_deletion["status"] in {"reviewed", "failed"} and deletion != old_deletion
            or any(key in old_deletion and deletion.get(key) != old_deletion[key] for key in ("review", "failure"))):
        raise _binding_error("Evidence bounded terminal deletion changed or renewed its shared final slot.")
    prior_transport = _bounded_transport_issue(previous, old_attempts)
    transport = _bounded_transport_issue(job, attempts)
    if ("review_transport_recovery_used" in previous and "review_transport_recovery_used" not in job
            or prior_transport is not None and transport != prior_transport):
        raise _binding_error("Evidence bounded answer removed or renewed its protocol recovery.")
    if prior_transport is None and transport is not None and (
            attempts != old_attempts or transport["generation"] != old_attempts
            or len(job.get("review_issues", [])) != len(previous.get("review_issues", [])) + 1
            or job["review_issues"][-1] != transport or job.get("bodies") != previous.get("bodies")
            or not previous.get("bodies") or previous["bodies"][-1]["sha256"] != transport["answer_sha256"]):
        raise _binding_error("Evidence bounded protocol recovery skipped its exact durable failed-review reservation.")
    pending_transport = prior_transport is not None and prior_transport["generation"] == old_attempts
    if pending_transport and job.get("bodies") != previous.get("bodies"):
        raise _binding_error("Evidence bounded pending protocol retry changed its authored body.")
    if (attempts != old_attempts and attempts > 1 and not pending_transport and not deletion_dispatch
            and (not isinstance(after, dict) or after.get("status") != "dispatched"
                 or isinstance(before, dict) and before.get("status") in {"complete", "failed"})):
        raise _binding_error("Evidence bounded answer reopened a review without an independent recovery budget.")
    states = {"reserved": {"reserved", "dispatched", "failed"},
              "dispatched": {"dispatched", "complete", "failed"}, "complete": {"complete"}, "failed": {"failed"}}
    old_emission, emission = previous.get("author_emission_recovery"), job.get("author_emission_recovery")
    if old_emission is None:
        if emission is not None and (emission.get("status") != "reserved"
                or job.get("bodies") != previous.get("bodies") or attempts != old_attempts):
            raise _binding_error("Evidence bounded emission recovery skipped its durable reservation.")
    elif (not isinstance(emission, dict)
            or {key: value for key, value in old_emission.items() if key not in {"status", "emitted_sha256"}}
                != {key: value for key, value in emission.items() if key not in {"status", "emitted_sha256"}}
            or emission.get("status") not in states[old_emission["status"]]
            or "emitted_sha256" in old_emission and emission.get("emitted_sha256") != old_emission["emitted_sha256"]
            or old_emission["status"] in {"complete", "failed"} and emission != old_emission
            or old_emission["status"] == "reserved" and "emitted_sha256" in emission):
        raise _binding_error("Evidence bounded emission recovery removed, changed or reopened its spent marker.")
    added_bodies = job.get("bodies", [])[len(previous.get("bodies", [])):]
    for body in added_bodies:
        if body.get("phase", "initial") == "initial" and previous.get("bodies"):
            if not isinstance(old_emission, dict) or old_emission.get("status") != "dispatched":
                raise _binding_error("Evidence bounded second initial emission has no dispatched reservation.")
        elif body.get("phase") == "fresh_recovery" and (
                not isinstance(before, dict) or before.get("kind") != "content" or before.get("status") != "dispatched"
                or previous.get("fresh_recovery", {}).get("status") not in {"dispatched", "proposal", "assembled"}):
            raise _binding_error("Evidence bounded correction body has no dispatched content reservation.")
        elif body.get("phase") == "local_revision" and (old_deletion is None
                or old_deletion["status"] not in {"reserved", "reviewing"}
                or any(row.get("phase") == "local_revision" for row in previous.get("bodies", []))):
            raise _binding_error("Evidence bounded deletion child has no exact durable reservation.")
    if before is None:
        if after is not None and (after["status"] != "reserved" or attempts != old_attempts
                or after.get("base_review_generation", 1) != old_attempts):
            raise _binding_error("Evidence bounded recovery skipped its durable reservation.")
    elif (after is None or {key: value for key, value in before.items() if key != "status"}
            != {key: value for key, value in after.items() if key != "status"}
            or after["status"] not in states[before["status"]]
            or before["status"] in {"complete", "failed"} and attempts != old_attempts
                and not pending_transport and not deletion_dispatch):
        raise _binding_error("Evidence bounded recovery removed, changed or renewed its single slot.")
    for field in ("fresh_recovery", "citation_relink"):
        old, new = previous.get(field), job.get(field)
        if old is None:
            if new is not None and (before is None or before["status"] in {"complete", "failed"}
                    or new.get("status") != "reserved"):
                raise _binding_error("Evidence bounded recovery reopened or skipped a nested reservation.")
            continue
        retry_relink = field == "citation_relink" and pending_transport and attempts == old_attempts + 1 \
            and old.get("status") == "dispatched" and isinstance(new, dict) and new.get("status") == "dispatched" \
            and old.get("generation") == old_attempts and new.get("generation") == attempts
        mutable = {"status", "generation"} if retry_relink else {"status"}
        if (not isinstance(new, dict) or any(key not in new or new[key] != value for key, value in old.items() if key not in mutable)
                or new.get("status") not in {"reserved": {"reserved", "dispatched", "failed"},
                    "dispatched": {"dispatched", "proposal", "reviewed", "failed"},
                    "proposal": {"proposal", "assembled", "failed"}, "assembled": {"assembled", "reviewed", "failed"},
                    "reviewed": {"reviewed"}, "failed": {"failed"}}[old["status"]]
                or before is not None and before["status"] in {"complete", "failed"} and new != old and not retry_relink):
            raise _binding_error("Evidence bounded recovery rewrote or reopened its saved recovery state.")


def _validate_checkpoint_presentation(job: dict) -> None:
    version = job.get("answer_presentation_version")
    if "answer_presentation_version" in job and (type(version) is not int or version not in (1, 2)
            or job.get("grounded_authoring_contract") != 1):
        raise _binding_error("Evidence checkpoint has an unknown presentation contract.")
    bodies = job.get("bodies", [])
    fresh = job.get("fresh_recovery")
    assembly = fresh.get("assembly") if isinstance(fresh, dict) else None
    if not isinstance(bodies, list) or any(not isinstance(body, dict) for body in bodies):
        raise _binding_error("Evidence saved bodies must be records.")
    for record in [*bodies, assembly]:
        if isinstance(record, dict) and "answer_presentation" in record and (
                version != 2 or not isinstance(record.get("text"), str)
                or not valid_presentation(record["answer_presentation"], record["text"])):
            raise _binding_error("Evidence layout does not match its exact saved body.")
    if isinstance(assembly, dict) and isinstance(fresh, dict) and fresh.get("mode") == "monotone" and version == 2:
        for body in bodies:
            if isinstance(body, dict) and body.get("phase") == "fresh_recovery" and (
                    body.get("text") != assembly.get("text") or body.get("answer_presentation") != assembly.get("answer_presentation")):
                raise _binding_error("Evidence correction lost its assembled body or layout.")
    for audit in job.get("audits", []):
        if not isinstance(audit, dict):
            continue
        index = audit.get("presentation_body_index")
        if version == 2 and (type(index) is not int or not 0 <= index < len(bodies)
                or bodies[index].get("sha256") != audit.get("answer_sha256")):
            raise _binding_error("Evidence review lost its exact presentation record.")
        if version != 2 and "presentation_body_index" in audit:
            raise _binding_error("Evidence legacy review cannot acquire a presentation record.")
    payload = job.get("prepared_payload")
    retained = job.get("reviewed_content_retention")
    index = job.get("retained_presentation_body_index")
    if "retained_presentation_body_index" in job and (version != 2 or type(index) is not int
            or not 0 <= index < len(bodies) or not isinstance(job.get("retained_public_body"), dict)
            or bodies[index].get("sha256") != job["retained_public_body"].get("sha256")):
        raise _binding_error("Evidence retained public draft lost its exact presentation record.")
    for packet in (payload, retained.get("source_payload") if isinstance(retained, dict) else None):
        trace = packet.get("evidence_trace") if isinstance(packet, dict) else None
        if not isinstance(trace, dict):
            continue
        if (version == 2 and (type(trace.get("answer_presentation_version")) is not int
                or trace["answer_presentation_version"] != 2 or "answer_presentation" in trace
                and not valid_presentation(trace["answer_presentation"], packet.get("message")))
                or version != 2 and (PRESENTATION_FIELDS.intersection(trace) or "citation_anchors" in trace)
                or "citation_anchors" in trace and not (isinstance(trace.get("semantic_review"), dict)
                    and trace["semantic_review"].get("performed") is True)):
            raise _binding_error("Evidence delivery changed its presentation version or body seal.")
        if (version == 2 and retained is None and isinstance(trace.get("semantic_review"), dict)
                and trace["semantic_review"].get("performed") is False):
            expected = bodies[index] if index is not None else {}
            if ("citation_details" in trace or trace.get("answer_presentation") != expected.get("answer_presentation")
                    or expected and expected.get("text") != packet.get("message")):
                raise _binding_error("Evidence unreviewed draft acquired unbound presentation or citation rights.")


def _validate_job(job: object, spec: dict[str, object], token: str | None) -> dict[str, object]:
    identity = spec["identity"]
    bound = {"request_id": identity["request_id"], "claim_id": identity["claim_id"],
             "source_id": identity["source_id"], "generation": identity["artifact_generation"],
             "model": spec["settings"]["model"], "package": spec["runtime"]["package"],
             "code_sha256": spec["runtime"]["code_revision"], "input_receipt": spec["input_receipt"]}
    if (not isinstance(job, dict) or any(job.get(key) != value for key, value in bound.items())
            or any(job.get(key) is True for key in ("source_integrity_lost", "claim_lost", "binding_lost"))
            or "question" in job and job["question"] != spec["question"]):
        raise _binding_error("Evidence checkpoint binding is invalid or revoked.")
    if (("source_public_identity" in job) != ("source_public_identity" in spec)
            or job.get("source_public_identity") != spec.get("source_public_identity")):
        raise _binding_error("Evidence checkpoint changed its frozen public source identity.")
    runtime = spec["runtime"]
    if _bounded_answer_binding(job) != _bounded_answer_binding(runtime):
        raise _binding_error("Evidence bounded answer contract differs from its signed runtime snapshot.")
    if _grounded_authoring_binding(job) != _grounded_authoring_binding(runtime):
        raise _binding_error("Evidence grounded authoring differs from its signed runtime snapshot.")
    _validate_checkpoint_presentation(job)
    _validate_bounded_answer(job, spec)
    if _source_literal_binding(job) != _source_literal_binding(runtime):
        raise _binding_error("Evidence literal source contract differs from its signed runtime snapshot.")
    if _source_literal_binding(runtime)[0]:
        bound.update(source_review_contract=runtime["source_review_contract"], source_literal_contract=1)
    if _citation_format_binding(job) != _citation_format_binding(runtime):
        raise _binding_error("Evidence citation decision format differs from its frozen runtime snapshot.")
    if _answer_retention_binding(job) != _answer_retention_binding(runtime):
        raise _binding_error("Evidence answer retention contract differs from its signed runtime snapshot.")
    if ("source_review_contract" in runtime and (
            type(runtime["source_review_contract"]) is not int or runtime["source_review_contract"] not in (1, 2))
            or ("source_review_contract" in job) != ("source_review_contract" in runtime)
            or "source_review_contract" in job and (type(job["source_review_contract"]) is not int
                or job["source_review_contract"] != runtime["source_review_contract"])):
        raise _binding_error("Evidence source review contract differs from its signed runtime snapshot.")
    if (("source_reading_contract" in runtime and type(runtime["source_reading_contract"]) is not int)
            or ("source_reading_contract" in job) != ("source_reading_contract" in runtime)
            or "source_reading_contract" in job and (type(job["source_reading_contract"]) is not int
                or job["source_reading_contract"] != 1 or job["source_reading_contract"] != runtime["source_reading_contract"])):
        raise _binding_error("Evidence source reading contract differs from its signed runtime snapshot.")
    counterexample = _counterexample_validation_binding(runtime)
    if _counterexample_validation_binding(job) != counterexample:
        raise _binding_error("Evidence counterexample validation differs from its signed runtime snapshot.")
    if counterexample[0]:
        bound.update(source_review_contract=runtime["source_review_contract"], counterexample_validation_contract=1)
    independent_correction = _independent_correction_binding(runtime)
    if _independent_correction_binding(job) != independent_correction:
        raise _binding_error("Evidence independent correction differs from its signed runtime snapshot.")
    if independent_correction[0]:
        bound.update(source_review_contract=runtime["source_review_contract"], independent_correction_contract=1)
    math_notation = _math_notation_binding(runtime)
    if _math_notation_binding(job) != math_notation:
        raise _binding_error("Evidence math notation differs from its signed runtime snapshot.")
    if math_notation[0]:
        bound.update(source_review_contract=runtime["source_review_contract"], math_notation_contract=1)
    review_binding = _review_binding(bound)
    _validate_certified_program(job, spec, review_binding)
    _validate_external_permission_receipt(job, spec)
    if job.get("prepared_payload") is not None:
        if "bounded_terminal_deletion" in job:
            _validate_bounded_deletion_native(job)
        if ("terminal_projection" in job and isinstance(job["prepared_payload"], dict)
                and "additional_context" in job["prepared_payload"]):
            raise _error("Evidence terminal projection cannot carry Additional context.")
        if ("reviewed_content_retention" in job and isinstance(job["prepared_payload"], dict)
                and "additional_context" in job["prepared_payload"]):
            raise _error("Evidence reviewed content retention cannot carry Additional context.")
        # Optional context may be discarded without changing the audited main body.
        job = {**job, "prepared_payload": _validate_payload(job["prepared_payload"], spec, token)}
    _private_check(job, token, request_question=spec["question"])
    quality_components = job.get("quality_components", [])
    if not isinstance(quality_components, list):
        raise _binding_error("Evidence review component checkpoint is invalid.")
    for component in quality_components:
        if not isinstance(component, dict) or "math_partition" not in component:
            continue
        role = component.get("role")
        if role not in {"quality_math_partition_state", "math_fidelity_reviewer"}:
            raise _binding_error("Evidence partitioned review has an unknown component role.")
        _math_partition_component(component, review_binding, committed=role == "math_fidelity_reviewer")
        if counterexample[0]:
            provider, separator, model_id = spec["settings"]["model"].partition("/")
            model_context = {"provider": provider if separator else "openai-codex",
                "model": model_id if separator else provider,
                "thinkingLevel": spec["settings"]["modes"]["evidence"]["review"]}
            if component["math_partition"]["frame"].get("model_context_sha256") != _hash_json(model_context):
                raise _binding_error("Evidence counterexample review changed its frozen model/reasoning profile.")
    ledger, visuals = job.get("ledger", {}), job.get("visuals", [])
    if (not isinstance(ledger, dict) or len(ledger) > MAX_DOCUMENT_RECORDS + MAX_EXTERNAL_RECORDS
            or not isinstance(visuals, list) or len(visuals) > 12):
        raise _error("Evidence checkpoint ledger is invalid.")
    external_count = 0
    for evidence_id, record in ledger.items():
        if not isinstance(record, dict) or not isinstance(evidence_id, str):
            raise _error("Evidence checkpoint ledger record is invalid.")
        external = _EXTERNAL_ID.fullmatch(evidence_id) is not None
        external_count += int(external)
        if (external and record.get("source_id", record.get("id")) != evidence_id
                or not external and (not STRUCTURE_ID_RE.fullmatch(evidence_id) or record.get("id") != evidence_id)):
            raise _binding_error("Evidence checkpoint ledger id does not match its record.")
        if not external and any(key in record and record[key] != value for key, value in (
                ("source_id", identity["source_id"]), ("generation", identity["artifact_generation"]),
                ("artifact_generation", identity["artifact_generation"]))):
            raise _binding_error("Evidence checkpoint ledger belongs to another source or generation.")
    if external_count > MAX_EXTERNAL_RECORDS or len(ledger) - external_count > MAX_DOCUMENT_RECORDS:
        raise _error("Evidence checkpoint ledger exceeds its original document or external fetch budget.")
    for certificate in visuals:
        if (not isinstance(certificate, dict) or certificate.get("source_id") != identity["source_id"]
                or certificate.get("generation") != identity["artifact_generation"]
                or certificate.get("evidence_id") not in ledger):
            raise _binding_error("Evidence checkpoint visual certificate has lost its source binding.")
    _validate_blind_reconstruction(job, spec)
    if job.get("prepared_payload") is not None:
        if "reviewed_pair_fallback" in job and ("terminal_projection" in job or "additional_context" in job["prepared_payload"]):
            raise _binding_error("Evidence whole-body fallback cannot project or carry Additional context.")
        payload = job["prepared_payload"]
        trace = payload["evidence_trace"]
        if "reviewed_pair_fallback" in job and (trace.get("sufficiency") != "insufficient"
                or trace.get("delivery_status") != "reviewed_limited" or payload.get("status") != "processed"
                or trace.get("semantic_review", {}).get("performed") is not True
                or job.get("complete") is not False):
            raise _binding_error("Evidence whole-body fallback cannot become a complete or unreviewed result.")
        blind = job.get("blind_reconstruction_required") or isinstance(job.get("fresh_recovery"), dict) and job["fresh_recovery"].get("mode") == "blind"
        if not set(trace.get("selected_evidence_ids", []) + trace.get("external_citation_ids", [])).issubset(ledger):
            raise _binding_error("Evidence prepared payload cites records outside its fetched ledger.")
        if (trace["sufficiency"] == "processing_failed" and not trace.get("citation_ids")
                and not set(trace.get("selected_evidence_ids", [])).issubset(_observed_document_ids(job, identity))):
            raise _binding_error("Evidence unreviewed reading has no completed source-bound native fetch.")
        if "reviewed_content_retention" in job:
            _validate_reviewed_content_retention(job, payload, spec, review_binding, token)
        elif "terminal_projection" in job:
            _validate_terminal_projection(job, payload, spec, review_binding)
        elif (payload["status"] == "processed" and trace["sufficiency"] in {"sufficient", "insufficient"}
                or blind and (trace["sufficiency"] in {"sufficient", "insufficient"}
                    or any(trace.get(key) is True for key in ("claim_evidence_verified", "request_fulfillment_verified", "scope_audit_verified"))
                    or isinstance(trace.get("semantic_review"), dict) and trace["semantic_review"].get("performed") is True)):
            _validate_reviewed_job(job, payload)
        else:
            body_hash = _hash_body(payload["message"])
            if _known_negative(job, body_hash) or _later_draft_veto(job, body_hash):
                raise _binding_error("Evidence retained body has a known negative independent review.")
    elif "reviewed_content_retention" in job:
        raise _error("Evidence reviewed content retention has no prepared public payload.")
    elif "terminal_projection" in job:
        raise _error("Evidence terminal projection has no prepared public payload.")
    elif "reviewed_pair_fallback" in job:
        raise _error("Evidence whole-body fallback has no prepared public payload.")
    return job


def _checkpoint_record(job: dict[str, object], spec: dict[str, object], *, recovery_attempts: int = 0,
                       replay_veto: str | None = None) -> dict[str, object]:
    record = {"version": 1, "identity": spec["identity"], "input_receipt": spec["input_receipt"],
              "runtime": spec["runtime"], "model": spec["settings"]["model"], "value": job,
              "checkpoint_sha256": hashlib.sha256(_encoded(job, canonical=False)).hexdigest(),
              "transport_recovery_attempts": recovery_attempts}
    if replay_veto is not None:
        record["replay_veto"] = replay_veto
    return record


def _save_checkpoint(path: Path, record: dict[str, object]) -> None:
    # Preserve JS object insertion order: resumed ledger/audit hashes use JSON.stringify.
    raw = _encoded(record, canonical=False)
    if len(raw) > MAX_CHECKPOINT_BYTES:
        raise _error("Evidence checkpoint exceeds its safe limit.")
    temporary: str | None = None
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.is_symlink():
            raise _error("Evidence checkpoint must not be a link.")
        descriptor, temporary = tempfile.mkstemp(prefix=".evidence-", suffix=".tmp", dir=path.parent)
        with os.fdopen(descriptor, "wb") as stream:
            if hasattr(os, "fchmod"):
                os.fchmod(stream.fileno(), 0o600)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        temporary = None
        if os.name != "nt":
            directory = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    except OSError as error:
        raise PiExecutionError("Evidence checkpoint could not be made durable.", code="pi_evidence_checkpoint_failed") from error
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass


def _load_checkpoint(path: Path, spec: dict[str, object], token: str | None,
                     *, _revocation_only: bool = False) -> tuple[dict[str, object], int] | None:
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise _error("Evidence checkpoint must be a regular file, not a link.")
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                             | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    except FileNotFoundError:
        return None
    except OSError as error:
        raise _error("Evidence checkpoint cannot be read safely.") from error
    try:
        with os.fdopen(descriptor, "rb") as stream:
            metadata = os.fstat(stream.fileno())
            if (not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1
                    or os.name != "nt" and stat.S_IMODE(metadata.st_mode) != 0o600
                    or hasattr(os, "getuid") and metadata.st_uid != os.getuid()):
                raise _error("Evidence checkpoint is not private regular storage.")
            raw = stream.read(MAX_CHECKPOINT_BYTES + 1)
    except OSError as error:
        raise _error("Evidence checkpoint cannot be read safely.") from error
    if len(raw) > MAX_CHECKPOINT_BYTES:
        raise _error("Evidence checkpoint exceeds its safe limit.")
    record = _decode(raw)
    required = {"version", "identity", "input_receipt", "runtime", "model", "value", "checkpoint_sha256"}
    if (not isinstance(record, dict) or required - set(record)
            or set(record) - required - {"transport_recovery_attempts", "replay_veto"}
            or type(record["version"]) is not int or record["version"] != 1
            or type(record.get("transport_recovery_attempts", 0)) is not int
            or record.get("transport_recovery_attempts", 0) not in {0, 1}
            or "replay_veto" in record and (not isinstance(record["replay_veto"], str)
                                             or record["replay_veto"] not in _REPLAY_VETOES)):
        raise _error("Evidence saved checkpoint shape is invalid.")
    _private_check(record, token, request_question=spec["question"])
    if not isinstance(record["runtime"], dict) or not isinstance(record["value"], dict):
        raise _binding_error("Evidence saved citation format snapshot is invalid.")
    saved_format = _citation_format_binding(record["runtime"])
    if saved_format != _citation_format_binding(record["value"]):
        raise _binding_error("Evidence saved job citation format differs from its runtime snapshot.")
    if record["identity"] == spec["identity"] and saved_format != _citation_format_binding(spec["runtime"]):
        raise _binding_error("Evidence saved citation format cannot change within an existing claim.")
    saved_retention = _answer_retention_binding(record["runtime"])
    if saved_retention != _answer_retention_binding(record["value"]):
        raise _binding_error("Evidence saved job answer retention differs from its runtime snapshot.")
    if record["identity"] == spec["identity"] and saved_retention != _answer_retention_binding(spec["runtime"]):
        raise _binding_error("Evidence saved answer retention cannot change within the same claim.")
    saved_counterexample = _counterexample_validation_binding(record["runtime"])
    if saved_counterexample != _counterexample_validation_binding(record["value"]):
        raise _binding_error("Evidence saved counterexample contract differs from its runtime snapshot.")
    if (record["identity"] == spec["identity"]
            and saved_counterexample != _counterexample_validation_binding(spec["runtime"])):
        raise _binding_error("Evidence saved counterexample contract cannot change within the same claim.")
    saved_independent = _independent_correction_binding(record["runtime"])
    if saved_independent != _independent_correction_binding(record["value"]):
        raise _binding_error("Evidence saved independent correction differs from its runtime snapshot.")
    if (record["identity"] == spec["identity"]
            and saved_independent != _independent_correction_binding(spec["runtime"])):
        raise _binding_error("Evidence saved independent correction cannot change within the same claim.")
    saved_literal = _source_literal_binding(record["runtime"])
    if saved_literal != _source_literal_binding(record["value"]):
        raise _binding_error("Evidence saved literal source contract differs from its runtime snapshot.")
    if record["identity"] == spec["identity"] and saved_literal != _source_literal_binding(spec["runtime"]):
        raise _binding_error("Evidence saved literal source contract cannot change within the same claim.")
    saved_notation = _math_notation_binding(record["runtime"])
    if saved_notation != _math_notation_binding(record["value"]):
        raise _binding_error("Evidence saved math notation differs from its runtime snapshot.")
    if record["identity"] == spec["identity"] and saved_notation != _math_notation_binding(spec["runtime"]):
        raise _binding_error("Evidence saved math notation cannot change within the same claim.")
    saved_bounded = _bounded_answer_binding(record["runtime"])
    if saved_bounded != _bounded_answer_binding(record["value"]):
        raise _binding_error("Evidence saved bounded answer contract differs from its runtime snapshot.")
    if record["identity"] == spec["identity"] and saved_bounded != _bounded_answer_binding(spec["runtime"]):
        raise _binding_error("Evidence saved bounded answer contract cannot change within the same claim.")
    saved_grounded = _grounded_authoring_binding(record["runtime"])
    if saved_grounded != _grounded_authoring_binding(record["value"]):
        raise _binding_error("Evidence saved grounded authoring differs from its runtime snapshot.")
    if record["identity"] == spec["identity"] and saved_grounded != _grounded_authoring_binding(spec["runtime"]):
        raise _binding_error("Evidence saved grounded authoring cannot change within the same claim.")
    if (isinstance(record["runtime"], dict) and "source_review_contract" in record["runtime"]
            and (type(record["runtime"]["source_review_contract"]) is not int or record["runtime"]["source_review_contract"] not in (1, 2))):
        raise _binding_error("Evidence saved runtime has an invalid source review contract.")
    if (isinstance(record["runtime"], dict) and "source_reading_contract" in record["runtime"]
            and (type(record["runtime"]["source_reading_contract"]) is not int
                 or record["runtime"]["source_reading_contract"] != 1)):
        raise _binding_error("Evidence saved runtime has an invalid source reading contract.")
    for field in ("source_review_contract", "source_reading_contract"):
        if ((field in record["runtime"]) != (field in record["value"])
                or field in record["value"] and (type(record["value"][field]) is not int
                    or record["value"][field] != record["runtime"][field])):
            raise _binding_error("Evidence saved source contract differs from its runtime snapshot.")
    if (record["identity"] == spec["identity"] and isinstance(record["runtime"], dict)
            and (("source_reading_contract" in record["runtime"]) != ("source_reading_contract" in spec["runtime"])
                 or record["runtime"].get("source_reading_contract") != spec["runtime"].get("source_reading_contract"))):
        raise _binding_error("Evidence saved source reading contract cannot change within the same claim.")
    if (record["identity"] != spec["identity"] or record["input_receipt"] != spec["input_receipt"]
            or record["runtime"] != spec["runtime"] or record["model"] != spec["settings"]["model"]):
        return None  # A replaced claim or frozen setting never reuses an older job.
    if record["checkpoint_sha256"] != hashlib.sha256(_encoded(record["value"], canonical=False)).hexdigest():
        raise _binding_error("Evidence saved checkpoint content digest does not match.")
    if "replay_veto" in record:
        raise PiExecutionError("Evidence checkpoint recovery was revoked.", code=record["replay_veto"])
    job = record["value"] if _revocation_only else _validate_job(record["value"], spec, token)
    if (not _revocation_only and saved_independent[0] and job.get("prepared_payload") is None
            and isinstance(job.get("fresh_recovery"), dict) and "independent_correction" in job["fresh_recovery"]):
        _validate_blind_edit_permissions(job)
    return job, record.get("transport_recovery_attempts", 0)


def _public_progress(value: object, token: str | None) -> EvidenceProgress:
    if not isinstance(value, dict) or set(value) != {"kind", "status", "text"}:
        raise _error("Evidence progress shape is invalid.")
    kind, status, text = value["kind"], value["status"], value["text"]
    if (not isinstance(kind, str) or kind not in _PROGRESS_KINDS
            or not isinstance(status, str) or status not in {"active", "complete", "warning"}
            or not isinstance(text, str) or len(text) > (800 if kind == "research_live" else 320)):
        raise _error("Evidence progress metadata is invalid.")
    _private_check(value, token)
    if kind == "research_finished":
        if status != "complete" or text:
            raise _error("Evidence research phase receipt is invalid.")
    elif kind == "research_live":
        if not (status == "complete" and text == ""):
            text = research_progress_text(_decode(text), bound=True)
            if status != "active" or text is None:
                raise _error("Evidence live progress is invalid.")
    elif kind == "public_progress":
        if status == "complete" and text == "":
            return {"kind": kind, "status": status, "text": ""}
        copy = _decode(text)
        if not isinstance(copy, dict) or set(copy) != {"headline", "detail"} or status == "warning":
            raise _error("Evidence public progress is invalid.")
        for key, limit in (("headline", 80), ("detail", 200)):
            part = copy[key]
            if (not isinstance(part, str) or not 1 <= len(part) <= limit
                    or any(not " " <= char <= "~" for char in part) or PRIVATE_PROGRESS.search(part)):
                raise _error("Evidence public progress is not public metadata.")
        text = _encoded(copy).decode("utf-8")
    elif status == "active":
        text = ""
    elif kind in _ID_PROGRESS and status == "complete" and text:
        ids = [item.strip() for item in text.split(",")]
        pattern = _EXTERNAL_ID if kind.startswith("external_") else STRUCTURE_ID_RE
        if (len(ids) > _ID_PROGRESS[kind] or len(set(ids)) != len(ids)
                or any(not pattern.fullmatch(item) for item in ids)):
            raise _error("Evidence progress ids are invalid.")
        text = ", ".join(ids)
    elif kind == "evidence_expanded" and status == "complete":
        text = text if re.fullmatch(r"[1-4] bounded passes", text) else ""
    elif kind == "sufficiency_checked":
        if text not in {"sufficient", "insufficient", "processing_failed", "not_ready", "tool_unavailable"}:
            raise _error("Evidence progress classification is invalid.")
    elif status == "warning" and ((kind == "evidence_closed" and text == "coverage_open")
            or (kind == "semantic_reviewed" and text in {"revision_needed", "limited_scope"})):
        pass
    else:
        text = ""
    return {"kind": kind, "status": status, "text": text}


def run_evidence_answer(
    spec: dict[str, object], *, base_url: str, token: str | None, package: str,
    cancel_event: threading.Event | None, on_progress: ProgressCallback | None,
    checkpoint_path: str | Path, timeout_seconds: float,
    authorize_recovery: Callable[[], None] | None = None,
    _command: list[str] | None = None,
) -> dict[str, object]:
    """Return validated terminal payload; raise PiExecutionError on transport failure.

    Missing input_receipt is filled by the host; an existing receipt must match.
    _command is explicit test-only injection, never read from environment/config.
    Callers retain claim/generation ownership and alone decide HTTP delivery.
    authorize_recovery revalidates that ownership before replay or one partial
    resume. Recovery never extends the original deadline or reauthors a prepared
    result; its partial-resume budget is durable and separate from the JS job.
    """
    if (isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds) or timeout_seconds <= 0):
        raise _error("Evidence deadline is invalid.")
    deadline = time.monotonic() + timeout_seconds
    if token is not None and (not isinstance(token, str) or len(token) > 4096 or any(ord(char) < 32 for char in token)):
        raise _error("Evidence connection credentials are invalid.")
    try:
        base = urlsplit(base_url)
        valid_base = base.scheme in {"http", "https"} and base.hostname and base.port != 0
    except (TypeError, ValueError) as error:
        raise _error("Evidence base URL is invalid.") from error
    if (not valid_base or base.username or base.password or base.query or base.fragment
            or base.path not in {"", "/"} or any(ord(char) <= 32 for char in base_url)):
        raise _error("Evidence base URL must be a credential-free origin.")
    packet = _frozen_spec(spec, package, token)
    path = Path(checkpoint_path)

    def check_cancel_deadline() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise PiExecutionError("Pi request was cancelled", code="pi_request_cancelled")
        if time.monotonic() >= deadline:
            raise PiExecutionError("Pi Evidence answer timed out", code="pi_evidence_timeout")

    command = ["npm", "exec", "--ignore-scripts", "--yes", "--package", package,
               "--", "node", "scripts/pi_evidence_answer.mjs"] if _command is None else list(_command)
    if not command or any(not isinstance(arg, str) or not arg or "\0" in arg for arg in command):
        raise _error("Evidence test command is invalid.")
    environment = {key: value for key, value in os.environ.items() if key.upper() in _ENV_KEYS}
    environment.setdefault("DOCPIN_PYTHON", sys.executable)
    environment["DOCPIN_BASE_URL"] = base_url.rstrip("/")
    environment["DOCPIN_REASONING_POLICY"] = _encoded(packet["settings"]["modes"]["evidence"]).decode("utf-8")
    if token:
        environment["DOCPIN_APP_TOKEN"] = token

    def authorize() -> None:
        check_cancel_deadline()
        if authorize_recovery is not None:
            authorize_recovery()
        check_cancel_deadline()

    previous_verifier_check = getattr(_verifier_control, "check", None)
    _verifier_control.check = check_cancel_deadline
    try:
        loaded = _load_checkpoint(path, packet, token)
        saved, recovery_attempts = loaded if loaded is not None else (None, 0)
        for _attempt in range(2):
            check_cancel_deadline()
            if saved is not None:
                if saved.get("prepared_payload") is None and recovery_attempts >= 1:
                    raise PiExecutionError("Evidence checkpoint resume budget is exhausted.",
                                           code="pi_evidence_recovery_exhausted")
                authorize()
                if saved.get("prepared_payload") is not None:
                    _save_checkpoint(path, _checkpoint_record(saved, packet, recovery_attempts=recovery_attempts))
                    check_cancel_deadline()
                    return _with_research_followup(saved, saved["prepared_payload"])
                recovery_attempts += 1
                _save_checkpoint(path, _checkpoint_record(saved, packet, recovery_attempts=recovery_attempts))
            raw_input = _encoded({**packet, "resume_checkpoint": saved}, canonical=False) + b"\n"
            if len(raw_input) > MAX_CHECKPOINT_BYTES + MAX_INPUT_BYTES:
                raise _error("Evidence resume input exceeds its safe limit.")
            check_cancel_deadline()
            try:
                payload = _run_evidence_process(
                    packet, token=token, path=path, recovery_attempts=recovery_attempts,
                    raw_input=raw_input, command=command, environment=environment,
                    check_cancel_deadline=check_cancel_deadline, on_progress=on_progress,
                )
            except PiExecutionError as error:
                if error.code in {"pi_evidence_entry_failed", "pi_evidence_reader_failed"} and cancel_event is not None and cancel_event.is_set():
                    check_cancel_deadline()
                if error.code not in _TRANSPORT_FAILURES:
                    raise
                check_cancel_deadline()
                loaded = _load_checkpoint(path, packet, token)
                if loaded is None:
                    raise
                saved, recovery_attempts = loaded
                if saved.get("prepared_payload") is not None:
                    authorize()
                    return _with_research_followup(saved, saved["prepared_payload"])
                if recovery_attempts >= 1:
                    raise PiExecutionError("Evidence checkpoint resume budget is exhausted.",
                                           code="pi_evidence_recovery_exhausted") from error
            else:
                check_cancel_deadline()
                return payload
        raise PiExecutionError("Evidence checkpoint resume budget is exhausted.", code="pi_evidence_recovery_exhausted")
    except PiExecutionError as error:
        if error.code in _REPLAY_VETOES:
            # A later security/cancellation failure also revokes earlier durable work.
            try:
                # Identity/digest checks suffice only for a durable veto, never for admission.
                loaded = _load_checkpoint(path, packet, token, _revocation_only=True)
            except PiExecutionError:
                loaded = None  # Invalid or already revoked storage cannot be replayed.
            if loaded is not None:
                job, recovery_attempts = loaded
                if error.code == "pi_evidence_binding_lost":
                    job = {**job, "binding_lost": True}
                try:
                    _save_checkpoint(path, _checkpoint_record(
                        job, packet, recovery_attempts=recovery_attempts, replay_veto=error.code,
                    ))
                except PiExecutionError as storage_error:
                    failure = "Pi Evidence process cleanup failed" if error.code == "pi_evidence_cleanup_failed" else "Evidence recovery was revoked"
                    raise PiExecutionError(
                        f"{failure}; checkpoint revocation could not be made durable.",
                        code=error.code,
                    ) from storage_error
        raise
    finally:
        _verifier_control.check = previous_verifier_check


def _run_evidence_process(
    packet: dict[str, object], *, token: str | None, path: Path,
    recovery_attempts: int,
    raw_input: bytes, command: list[str], environment: dict[str, str],
    check_cancel_deadline: Callable[[], None], on_progress: ProgressCallback | None,
) -> dict[str, object]:
    check_cancel_deadline()
    try:
        process = start_tracked_pi_process(command, cwd=str(ROOT), env=environment, stdin=subprocess.PIPE,
                                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0,
                                           start_new_session=True)
    except OSError as error:
        raise PiExecutionError("Pi Evidence process could not start") from error

    errors: queue.Queue[PiExecutionError] = queue.Queue()
    result: list[dict[str, object]] = []
    prepared: list[dict[str, object]] = []
    prepared_job: dict[str, object] = {}
    threads: list[threading.Thread] = []
    collecting_stopped = threading.Event()
    stdout_done = threading.Event()

    def failed(error: PiExecutionError) -> None:
        errors.put_nowait(error)

    def collect_stdout() -> None:
        pending = bytearray()
        total = events = 0
        checkpoint_value, checkpoint_sequence, checkpoint_format = {}, 0, None
        previous_job = None
        previous_verifier_check = getattr(_verifier_control, "check", None)

        def check_verifier() -> None:
            check_cancel_deadline()
            if collecting_stopped.is_set():
                raise PiExecutionError("Evidence verifier collection stopped.", code="pi_evidence_verifier_unavailable")

        _verifier_control.check = check_verifier

        def observe(raw: bytes) -> None:
            nonlocal events, checkpoint_value, checkpoint_sequence, checkpoint_format, previous_job
            events += 1
            if len(raw) > MAX_CHECKPOINT_BYTES or events > MAX_OUTPUT_EVENTS:
                raise _error("Evidence output exceeds its safe limit.")
            frame = _decode(raw)
            if not isinstance(frame, dict) or result:
                raise _error("Evidence output is malformed or follows its final result.")
            kind = frame.get("type")
            if kind == "progress" and set(frame) == {"type", "event"}:
                event = _public_progress(frame["event"], token)
                if on_progress is not None and not collecting_stopped.is_set():
                    on_progress(event)
                return
            expected_keys = {"type", "identity", "input_receipt"} | (
                {"sequence", "base_sequence", "set", "remove", "order"} if kind == "checkpoint_delta"
                else {"value" if kind == "checkpoint" else "payload"})
            if kind not in {"checkpoint", "checkpoint_delta", "result"} or set(frame) != expected_keys:
                raise _error("Evidence output frame shape is invalid.")
            if frame["identity"] != packet["identity"] or frame["input_receipt"] != packet["input_receipt"]:
                raise _binding_error("Evidence output identity or receipt does not match.")
            if kind in {"checkpoint", "checkpoint_delta"}:
                if checkpoint_format is not None and checkpoint_format != kind:
                    raise _error("Evidence checkpoint transport changed within one process.")
                checkpoint_format = kind
                if kind == "checkpoint_delta":
                    checkpoint_value, checkpoint_sequence = _checkpoint_delta(frame, checkpoint_value, checkpoint_sequence)
                    value = checkpoint_value
                else:
                    value = frame["value"]
                job = _validate_job(value, packet, token)
                _validate_bounded_answer_transition(previous_job, job)
                _validate_post_correction_transition(previous_job, job)
                previous_job = job
                candidate = job.get("prepared_payload")
                if prepared and (candidate is None or _encoded(candidate) != _encoded(prepared[0])):
                    raise _error("Evidence prepared payload changed after its checkpoint.")
                # Cleanup still validates the tail, but cannot publish or persist it.
                if not collecting_stopped.is_set():
                    _save_checkpoint(path, _checkpoint_record(job, packet, recovery_attempts=recovery_attempts))
                if candidate is not None and not prepared:
                    prepared.append(candidate)
                    prepared_job.update(job)
            else:
                payload = _validate_payload(frame["payload"], packet, token)
                if not prepared or _encoded(payload) != _encoded(prepared[0]):
                    raise _binding_error("Evidence result has no matching durable prepared checkpoint.")
                result.append(payload)

        try:
            previous_job = _decode(raw_input).get("resume_checkpoint")
            while True:
                chunk = process.stdout.read(64 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_STDOUT_BYTES:
                    raise _error("Evidence stdout exceeds its safe limit.")
                pending.extend(chunk)
                while True:
                    newline = pending.find(b"\n")
                    if newline < 0:
                        break
                    observe(bytes(pending[:newline]))
                    del pending[:newline + 1]
                if len(pending) > MAX_CHECKPOINT_BYTES:
                    raise _error("Evidence output line exceeds its safe limit.")
            if pending:
                raise _error("Evidence JSONL ended in a truncated record.")
            if not result:
                raise PiExecutionError("Evidence output ended without a final result.", code="pi_evidence_missing_result")
        except PiExecutionError as error:
            failed(error)
            try:
                location = None
                traceback = error.__traceback__
                while traceback is not None:
                    if traceback.tb_frame.f_code.co_filename == __file__:
                        location = traceback.tb_lineno
                    traceback = traceback.tb_next
                # Private diagnostics contain only code locations and bounded counters, never a rejected frame.
                print(json.dumps({"event": "evidence_output_boundary", "line": location,
                                  "events": events, "stdout_bytes": total,
                                  "checkpoint_sequence": checkpoint_sequence}), file=sys.stderr, flush=True)
            except BaseException:
                pass
        except OSError:
            failed(PiExecutionError("Evidence stdout reader was interrupted.", code="pi_evidence_reader_failed"))
        except Exception:
            failed(_error("Evidence stdout reader or progress callback failed."))
        except BaseException:
            failed(PiExecutionError("Evidence stdout reader ended abnormally.", code="pi_evidence_reader_failed"))
        finally:
            _verifier_control.check = previous_verifier_check
            stdout_done.set()

    def collect_stderr() -> None:
        total = 0
        pending = bytearray()
        discarding = False
        entry_failed = False
        try:
            while True:
                chunk = process.stderr.read(64 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_STDERR_BYTES:
                    raise _error("Evidence stderr exceeds its safe limit.")
                # Only the existing static entry failure is actionable; other stderr stays private.
                for index, part in enumerate(chunk.split(b"\n")):
                    if index:
                        if not entry_failed and not discarding and _entry_failure_line(bytes(pending)):
                            entry_failed = True
                            try:
                                # Preserve only the validated static cause before cleanup can cut queued stdout.
                                print(json.dumps(_decode(bytes(pending)), ensure_ascii=True, separators=(",", ":")),
                                      file=sys.stderr, flush=True)
                            except Exception:
                                pass  # Logging cannot replace the fatal entry failure.
                            failed(PiExecutionError("Pi Evidence entry reported a terminal failure",
                                                    code="pi_evidence_entry_failed"))
                        pending.clear()
                        discarding = False
                    if not discarding:
                        if len(pending) + len(part) > MAX_ENTRY_FAILURE_BYTES:
                            pending.clear()
                            discarding = True
                        else:
                            pending.extend(part)
        except PiExecutionError as error:
            failed(error)
        except OSError:
            failed(PiExecutionError("Evidence stderr reader was interrupted.", code="pi_evidence_reader_failed"))
        except Exception:
            failed(_error("Evidence stderr reader failed."))
        except BaseException:
            failed(PiExecutionError("Evidence stderr reader ended abnormally.", code="pi_evidence_reader_failed"))

    def write_input() -> None:
        try:
            remaining = memoryview(raw_input)
            while remaining:
                written = process.stdin.write(remaining)
                if not written:
                    raise OSError("closed input pipe")
                remaining = remaining[written:]
            process.stdin.flush()
            process.stdin.close()
        except OSError:
            failed(PiExecutionError("Evidence input pipe was interrupted.", code="pi_evidence_pipe_interrupted"))
        except Exception:
            failed(_error("Evidence stdin could not be written."))

    cleanup_ok = False
    run_error: PiExecutionError | None = None
    try:
        if process.stdin is None or process.stdout is None or process.stderr is None:
            raise PiExecutionError("Pi Evidence process pipes are unavailable")
        for name, target in (("stdout", collect_stdout), ("stderr", collect_stderr), ("stdin", write_input)):
            thread = threading.Thread(target=target, name=f"docpin-evidence-{name}", daemon=True)
            threads.append(thread)
            thread.start()
        while True:
            if stdout_done.is_set() and not result and errors.empty():
                failed(PiExecutionError("Evidence stdout reader ended abnormally.", code="pi_evidence_reader_failed"))
            if not errors.empty():
                raise errors.get_nowait()
            check_cancel_deadline()
            return_code = process.poll()
            if return_code is not None:
                if pi_process_group_exists(process.pid) and not stop_pi_process(process):
                    raise PiExecutionError("Pi Evidence process cleanup failed", code="pi_evidence_cleanup_failed")
                if all(not thread.is_alive() for thread in threads):
                    break
            time.sleep(0.02)
        if not errors.empty():
            raise errors.get_nowait()
        if return_code != 0:
            raise PiExecutionError("Pi Evidence process exited unsuccessfully", code="pi_evidence_process_exited")
        if len(result) != 1:
            raise _error("Evidence process did not produce exactly one result.")
        check_cancel_deadline()
        return _with_research_followup(prepared_job, result[0])
    except PiExecutionError as error:
        run_error = error
        raise
    finally:
        collecting_stopped.set()
        cleanup_ok = not (process.poll() is None or pi_process_group_exists(process.pid)) or stop_pi_process(process)
        for thread in threads:
            thread.join(timeout=3)
        if any(thread.is_alive() for thread in threads):
            cleanup_ok = False
        if cleanup_ok:
            try:
                for stream in (process.stdin, process.stdout, process.stderr):
                    if stream is not None:
                        stream.close()
            except OSError as error:
                raise PiExecutionError("Pi Evidence process cleanup failed", code="pi_evidence_cleanup_failed") from error
            release_tracked_pi_process(process)
        else:
            raise PiExecutionError("Pi Evidence process cleanup failed", code="pi_evidence_cleanup_failed")
        # A real late veto also outranks a timeout, never an existing ownership veto.
        while not errors.empty():
            reader_error = errors.get_nowait()
            if reader_error.code not in _TRANSPORT_FAILURES and (
                    run_error is None or run_error.code in _TRANSPORT_FAILURES
                    or reader_error.code in _REPLAY_VETOES and run_error.code not in _REPLAY_VETOES
                    or run_error.code in {"pi_evidence_entry_failed", "pi_evidence_reader_failed"}
                    and reader_error.code in _REPLAY_VETOES):
                raise reader_error
