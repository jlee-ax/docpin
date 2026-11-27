"""One bounded, preemptible optional task, outside the answer worker lifecycle."""
from __future__ import annotations

import json
import os
import subprocess
import threading

from pi_agent_control import request_arguments
from pi_docpin_client import post_json
from pi_docpin_harness import run_pi_print
from pi_errors import PiExecutionError
from pi_runtime import ROOT, pi_cmd
from research_suggestions import normalize_suggestions, suggestion_prompt
from research_continuation import wire_items


def run_suggestion_job(args, job: dict, token: str | None, stop: threading.Event) -> None:
    if stop.is_set():
        return
    identity = {key: job[key] for key in ("request_id", "lease_id")}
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
                response = post_json(args.base_url, "/api/research-suggestions", {"action": "check", **identity}, token, timeout=3)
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
    items, failure = [], None
    try:
        settings = request_arguments(args, {"chat_mode": "evidence", **job["settings"]})
        thinking = dict(getattr(settings, "reasoning_policy", ())).get("composition", settings.thinking)
        if not stop.is_set():
            raw = run_pi_print(pi_cmd(), suggestion_prompt(job["context"]), settings.model, thinking,
                               60, args.base_url, token, False, ROOT, cancel_event=cancelled)
            value = json.loads(raw)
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
    if stop.is_set() or cancellation == "interrupted":
        return
    failure = cancellation or failure
    result = {"action": "fail", **identity, "failure_code": failure} if failure else {
        "action": "complete", **identity, "items": wire_items(items, job["context"])
        if job["context"].get("policy_version") == 2 else items}
    # Re-send the same result after a transport failure, never regenerate here.
    for attempt in range(3):
        try:
            post_json(args.base_url, "/api/research-suggestions", result, token, timeout=3)
            return
        except Exception:
            if attempt == 2 or stop.wait(1):
                return


def run_research_suggestions_watch(args, stop: threading.Event, control=None) -> None:
    token = args.token or os.environ.get("DOCPIN_APP_TOKEN") or os.environ.get("APP_TOKEN")
    while not stop.is_set():
        try:
            ready = control.snapshot("evidence") if control else args
            if ready is not None:
                response = post_json(args.base_url, "/api/research-suggestions", {"action": "claim"}, token, timeout=3)
                if response.get("job"):
                    run_suggestion_job(ready, response["job"], token, stop)
        except Exception:
            pass
        stop.wait(max(5, args.interval))
