#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from pi_docpin_client import claim_once, get_json, post_json, post_request_result
from pi_docpin_harness import install_pi_shutdown_handlers, run_pi_print
from pi_evidence_trace import (
    EVIDENCE_INSUFFICIENT_MESSAGE,
    EVIDENCE_PROCESSING_FAILED_MESSAGE,
    attach_readiness_probe,
    claim_requires_evidence_trace,
    evidence_trace_messages,
    normalized_worker_evidence_trace,
    parse_answer_envelope,
    result_from_raw_answer,
    should_probe_after_evidence_result,
    should_retry_after_readiness_probe,
    trace_mentions_structure_missing,
    unverifiable_evidence_trace,
)
from pi_readiness_probe import evidence_readiness_probe, first_inventory_id
from pi_runtime import PiModelDiscoveryError, PiModelDiscoveryTimeout, ROOT, has_provider_model, list_models, pi_cmd, print_login_request, run_login
from pi_worker import prompt_from_claim, run_once, run_watch, thinking_for_claim

DEFAULT_REQUEST_TIMEOUT_SECONDS = 240
DEFAULT_EVIDENCE_TIMEOUT_SECONDS = 3600


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Start Pi Paper Research Companion with a direct login preflight.")
    parser.add_argument("--check-only", action="store_true", help="check Pi model availability and exit")
    parser.add_argument("--once", action="store_true", help="claim one DocPin request, answer it with Pi, and post the result")
    parser.add_argument("--watch", action="store_true", help="keep claiming queued DocPin requests and answering them with Pi")
    parser.add_argument("--managed", action="store_true", help="manage Pi sign-in and reasoning profiles from the DocPin UI (watch only)")
    parser.add_argument("--claim-mode", choices=("both", "quick", "evidence", "history"), default="both")
    parser.add_argument("--base-url", default=os.environ.get("DOCPIN_BASE_URL") or os.environ.get("PUBLIC_BASE_URL") or "http://127.0.0.1:8765")
    parser.add_argument("--token", default=None, help="DocPin APP_TOKEN. Defaults to DOCPIN_APP_TOKEN or APP_TOKEN.")
    parser.add_argument("--model", default=os.environ.get("PI_DOCPIN_MODEL") or "openai-codex/gpt-6-luna")
    parser.add_argument("--thinking", default=os.environ.get("PI_DOCPIN_THINKING") or "medium")
    parser.add_argument(
        "--timeout",
        type=int,
        default=int(os.environ.get("PI_DOCPIN_TIMEOUT_SECONDS") or str(DEFAULT_REQUEST_TIMEOUT_SECONDS)),
        help="Quick/direct Pi response timeout in seconds.",
    )
    parser.add_argument(
        "--evidence-timeout",
        type=int,
        default=int(os.environ.get("PI_DOCPIN_EVIDENCE_TIMEOUT_SECONDS") or str(DEFAULT_EVIDENCE_TIMEOUT_SECONDS)),
        help="Evidence research, composition, and review timeout in seconds.",
    )
    parser.add_argument("--interval", type=float, default=float(os.environ.get("PI_DOCPIN_POLL_SECONDS") or "2"))
    parser.add_argument("prompt", nargs="*", help="optional initial Pi prompt after login is available")
    return parser.parse_args()


def main() -> int:
    install_pi_shutdown_handlers()
    args = parse_args()
    if args.managed:
        if not args.watch or args.once or args.check_only:
            raise SystemExit("--managed requires --watch")
        return run_watch(args)
    try:
        model_output = list_models()
    except (PiModelDiscoveryError, PiModelDiscoveryTimeout) as error:
        print(str(error), file=sys.stderr)
        return 2
    if not has_provider_model(model_output):
        print_login_request()
        if args.check_only:
            return 2
        if run_login() != 0:
            return 2
        try:
            model_output = list_models()
        except (PiModelDiscoveryError, PiModelDiscoveryTimeout) as error:
            print(str(error), file=sys.stderr)
            return 2
        if not has_provider_model(model_output):
            print("Pi still has no available model after login.", file=sys.stderr)
            return 2

    if args.check_only:
        print("Pi provider model is configured.")
        return 0

    if args.once:
        return run_once(args, claim_mode=None if args.claim_mode == "both" else args.claim_mode)
    if args.watch:
        return run_watch(args)

    prompt = " ".join(args.prompt).strip()
    if prompt:
        print(run_pi_print(pi_cmd(), prompt, args.model, args.thinking, args.timeout, args.base_url, args.token, False, ROOT))
        return 0
    command = pi_cmd("--approve")
    os.execvp(command[0], command)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
