"""One bounded, preemptible optional task, outside the answer worker lifecycle."""
from __future__ import annotations

import json
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import uuid

from pi_agent_control import request_arguments
from pi_docpin_client import post_json
from pi_docpin_harness import run_pi_print
from pi_errors import DocPinTransportError, PiExecutionError
from pi_runtime import ROOT, pi_cmd
from research_suggestions import SUGGESTION_SECONDS, normalize_suggestions, suggestion_prompt
from research_continuation import context_digest, wire_items
from suggestion_journal import commit_bytes, sync_directory


def run_suggestion_job(args, job: dict, token: str | None, stop: threading.Event) -> dict | None:
    if stop.is_set():
        return
    identity = {key: job[key] for key in ("request_id", "ticket", "lease_id")}
    cancelled, finished = threading.Event(), threading.Event()
    cancellation = None

    def monitor():
        nonlocal cancellation
        connection_failures = 0
        while not finished.wait(1):
            if stop.is_set():
                cancellation = "interrupted"
                cancelled.set()
                return
            try:
                response = post_json(args.base_url, "/api/research-suggestions", {"action": "observe", **identity}, token, timeout=3)
                if response.get("continue") is not True:
                    cancellation = "interrupted"
                    cancelled.set()
                    return
                connection_failures = 0
            except Exception:
                connection_failures += 1
                if connection_failures >= 3:
                    cancellation = "connection_lost"
                    cancelled.set()
                    return

    watcher = threading.Thread(target=monitor, name="docpin-suggestions-cancel", daemon=True)
    watcher.start()
    items, failure, generated = [], None, False
    try:
        settings = request_arguments(args, {"chat_mode": "evidence", **job["settings"]})
        thinking = dict(getattr(settings, "reasoning_policy", ())).get("composition", settings.thinking)
        if not stop.is_set():
            raw = run_pi_print(pi_cmd(), suggestion_prompt(job["context"]), settings.model, thinking,
                               60, args.base_url, token, False, ROOT, cancel_event=cancelled)
            value = json.loads(raw)
            generated = True
            if not isinstance(value, dict) or set(value) != {"items"} or not isinstance(value["items"], list):
                failure = "invalid_output"
            else:
                items = [item for item in normalize_suggestions(value["items"], job["context"]) if "reason" in item]
                if value["items"] and not items:
                    failure = "invalid_output"
    except (ValueError, TypeError):
        failure = "invalid_output"
    except PiExecutionError as error:
        failure = "generation_timeout" if isinstance(error.__cause__, subprocess.TimeoutExpired) else "generation_failed"
    except Exception:
        failure = "generation_failed"
    finally:
        finished.set()
        watcher.join(timeout=4)
    if not generated and (stop.is_set() or cancellation == "interrupted"):
        return
    failure = failure if generated else (cancellation or failure)
    return {"failure_code": failure} if failure else {"items": wire_items(items, job["context"])}


def journal_root():
    explicit = os.environ.get("DOCPIN_TERMINAL_OUTBOX", "").strip()
    if explicit:
        return Path(explicit).expanduser().parent
    return Path(os.environ.get("DATA_DIR") or ROOT).expanduser() / "requests"


def deliver(args, token, root, owner, identity):
    if not isinstance(owner, str) or not re.fullmatch(r"[0-9a-f]{64}", owner):
        return
    path = root / (".suggestion-" + owner) / "prepared.json"
    if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        return
    with path.open("rb") as file:
        raw = file.read(32769)
    if len(raw) > 32768:
        raise ValueError("Invalid suggestion result size")
    payload = json.loads(raw)
    if (not isinstance(payload, dict) or set(payload) != {"action","request_id","ticket","lease_id","outcome"}
        or payload["action"] != "settle" or any(payload.get(k) != v for k, v in identity.items())
        or not isinstance(payload["lease_id"], str) or hashlib.sha256(payload["lease_id"].encode()).hexdigest() != owner):
        raise ValueError("Invalid suggestion result identity")
    response = post_json(args.base_url, "/api/research-suggestions", payload, token, timeout=15)
    if response.get("receipt") == context_digest(payload):
        path.unlink(missing_ok=True)
        try:
            path.parent.rmdir()
        except FileNotFoundError:
            pass  # Another worker received the same receipt.


def poll_suggestion(args, token, stop, control=None):
    path = "/api/research-suggestions"
    offer = post_json(args.base_url, path, {"action": "offer"}, token, timeout=15)
    if offer.get("outbox"):
        deliver(args, token, journal_root(), offer["outbox"], {k: offer[k] for k in ("request_id", "ticket")})
        return
    job = offer.get("job")
    if not job:
        return
    ready = control.snapshot("evidence") if control else args
    if ready is None:
        return
    identity = {k: job[k] for k in ("request_id", "ticket")}
    nonce = uuid.uuid4().hex
    owner = hashlib.sha256(nonce.encode()).hexdigest()
    begin = {"action": "begin", **identity, "lease_id": nonce}
    # This stack alone owns the unused dispatch nonce. A restarted worker can
    # deliver prepared bytes, never resume a possibly dispatched model call.
    deadline = time.monotonic() + SUGGESTION_SECONDS
    while not stop.is_set() and time.monotonic() < deadline:
        try:
            grant = post_json(args.base_url, path, begin, token, timeout=15)
            break
        except DocPinTransportError as error:
            if error.status_code is not None and error.status_code < 500:
                return
            stop.wait(5)
    else:
        return
    if grant.get("authorized") is not True or grant.get("owner_sha256") != owner or stop.is_set() or time.monotonic() >= deadline:
        return
    root = journal_root()
    root.mkdir(parents=True, exist_ok=True)
    folder = root / (".suggestion-" + owner)
    folder.mkdir(mode=0o700)  # Exclusive even if two consumers see the same grant.
    sync_directory(root)
    outcome = run_suggestion_job(ready, {**job, "lease_id": nonce}, token, stop)
    if outcome is None:
        folder.rmdir()
        return
    payload = {"action": "settle", **identity, "lease_id": nonce, "outcome": outcome}
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    if len(raw) > 32768:
        raise ValueError("Oversized suggestion outbox")
    commit_bytes(folder / "prepared.json", raw)
    deliver(args, token, root, owner, identity)


def run_research_suggestions_watch(args, stop: threading.Event, control=None) -> None:
    token = args.token or os.environ.get("DOCPIN_APP_TOKEN") or os.environ.get("APP_TOKEN")
    last_problem = None
    while not stop.is_set():
        try:
            poll_suggestion(args, token, stop, control)
            last_problem = None
        except Exception as error:
            # Log only the category on a state change, never payloads, URLs or capabilities.
            category = type(error).__name__
            if category != last_problem:
                print("Suggestion handoff unavailable: " + category, file=sys.stderr, flush=True)
            last_problem = category
        stop.wait(max(5, args.interval))
