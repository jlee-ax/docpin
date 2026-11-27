from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

from pi_errors import DocPinTransportError, RequestClaimError
from pi_event_trace import EvidenceProgress
from codex_loop import CLAIM_SUBPROCESS_TIMEOUT_SECONDS

ROOT = Path(__file__).resolve().parents[1]
CODEX_LOOP = ROOT / "scripts" / "codex_loop.py"
MAX_RESULT_MESSAGE_BYTES = 64 * 1024


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: urllib.request.Request, fp: object, code: int, msg: str, headers: object, newurl: str) -> None:
        return None


NO_REDIRECT_OPENER = urllib.request.build_opener(NoRedirectHandler)


def post_json(
    base_url: str,
    path: str,
    body: dict[str, object],
    token: str | None,
    timeout: float = 15,
) -> dict[str, object]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}{path}",
        data=json.dumps(body).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with NO_REDIRECT_OPENER.open(request, timeout=timeout) as response:
            value = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        try:
            message = error.read().decode("utf-8", "replace")
        except OSError:
            message = ""
        raise DocPinTransportError(f"HTTP {error.code} {message}", status_code=error.code) from None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError, OSError) as error:
        raise DocPinTransportError(str(error)) from error
    if not isinstance(value, dict):
        raise DocPinTransportError("DocPin response was not a JSON object")
    return value


def get_json(base_url: str, path: str, token: str | None) -> dict[str, object]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(f"{base_url.rstrip('/')}{path}", headers=headers, method="GET")
    try:
        with NO_REDIRECT_OPENER.open(request, timeout=15) as response:
            value = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        try:
            message = error.read().decode("utf-8", "replace")
        except OSError:
            message = ""
        raise DocPinTransportError(f"HTTP {error.code} {message}", status_code=error.code) from None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError, OSError) as error:
        raise DocPinTransportError(str(error)) from error
    if not isinstance(value, dict):
        raise DocPinTransportError("DocPin response was not a JSON object")
    return value


def claim_once(base_url: str, token: str | None, chat_mode: str | None = None) -> dict[str, object] | None:
    command = [sys.executable, str(CODEX_LOOP), "--base-url", base_url.rstrip("/"), "--once"]
    if chat_mode is not None:
        command.extend(["--chat-mode", chat_mode])
    env = os.environ.copy()
    if token:
        env["APP_TOKEN"] = token
    try:
        result = subprocess.run(command, cwd=str(ROOT), env=env, capture_output=True, text=True, check=False, timeout=CLAIM_SUBPROCESS_TIMEOUT_SECONDS)
    except (subprocess.TimeoutExpired, OSError) as error:
        raise RequestClaimError(str(error)) from error
    if result.returncode != 0:
        raise RequestClaimError(result.stderr.strip() or result.stdout.strip() or "request claim failed")
    output = result.stdout.strip()
    if output == "no queued request":
        return None
    try:
        value = json.loads(output)
    except json.JSONDecodeError as error:
        raise RequestClaimError(f"claim response was not JSON: {output}") from error
    if not isinstance(value, dict):
        raise RequestClaimError("claim response was not a JSON object")
    return value


def claim_spine_once(base_url: str, worker: str, token: str | None) -> dict[str, object] | None:
    value = post_json(base_url, "/api/paper-agent/spine-claim", {"worker": worker}, token)
    claim = value.get("claim")
    if claim is None:
        return None
    if not isinstance(claim, dict):
        raise DocPinTransportError("Semantic Spine claim was not a JSON object")
    return claim


def post_spine_heartbeat(
    base_url: str,
    source_id: str,
    artifact_generation: str,
    claim_id: str,
    token: str | None,
) -> dict[str, object]:
    return post_json(
        base_url,
        "/api/paper-agent/spine-heartbeat",
        {
            "source_id": source_id,
            "artifact_generation": artifact_generation,
            "claim_id": claim_id,
            "cooperative": True,
        },
        token,
        timeout=5,
    )


def post_spine_failure(
    base_url: str,
    source_id: str,
    artifact_generation: str,
    claim_id: str,
    token: str | None,
    *,
    error_code: str = "semantic_spine_worker_failed",
) -> dict[str, object]:
    return post_json(
        base_url,
        "/api/paper-agent/spine-result",
        {
            "source_id": source_id,
            "artifact_generation": artifact_generation,
            "claim_id": claim_id,
            "status": "failed",
            "error_code": error_code,
        },
        token,
    )


def post_request_result(
    base_url: str,
    request_id: str,
    claim_id: str,
    status: str,
    message: str,
    evidence_trace: dict[str, object] | None,
    token: str | None,
    *,
    knowledge_patch: dict[str, object] | None = None,
    viewer_intent: dict[str, object] | None = None,
    additional_context: dict[str, object] | None = None,
    research_followup: dict[str, object] | None = None,
    research_continuation: dict[str, object] | None = None,
) -> dict[str, object]:
    body: dict[str, object] = {"request_id": request_id, "claim_id": claim_id, "status": status, "message": message}
    if evidence_trace is not None:
        body["evidence_trace"] = evidence_trace
    if knowledge_patch is not None:
        body["knowledge_patch"] = knowledge_patch
    if viewer_intent is not None:
        body["viewer_intent"] = viewer_intent
    if additional_context is not None:
        body["additional_context"] = additional_context
    if research_followup is not None:
        body["research_followup"] = research_followup
    if research_continuation is not None:
        body["research_continuation"] = research_continuation
    return post_json(base_url, "/api/request-result", body, token)


def post_request_progress(
    base_url: str,
    request_id: str,
    claim_id: str,
    sequence: int,
    event: EvidenceProgress,
    token: str | None,
) -> dict[str, object]:
    return post_json(
        base_url,
        "/api/request-progress",
        {
            "request_id": request_id,
            "claim_id": claim_id,
            "sequence": sequence,
            "event": event,
        },
        token,
    )


def post_request_heartbeat(
    base_url: str,
    request_id: str,
    claim_id: str,
    token: str | None,
) -> dict[str, object]:
    return post_json(
        base_url,
        "/api/request-heartbeat",
        {"request_id": request_id, "claim_id": claim_id},
        token,
        timeout=5,
    )
