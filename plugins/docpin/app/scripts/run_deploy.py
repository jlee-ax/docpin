#!/usr/bin/env python3
from __future__ import annotations

# noqa: SIZE_OK - one foreground owner keeps Compose and the user-account Pi worker failure-atomic.

import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path
from types import FrameType
from typing import TextIO
from urllib.parse import urlsplit

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from run_local import (  # noqa: E402
    PROCESS_REAP_TIMEOUT_SECONDS,
    acquire_instance_lock,
    compose_project_name,
    evidence_worker_environment,
    request_process_stop,
    signal_process_group,
    stop_process,
    windows_process,
)


ROOT = SCRIPT_DIR.parent
COMPOSE = [
    "docker",
    "compose",
    "-f",
    str(ROOT / "compose.yaml"),
    "-f",
    str(ROOT / "compose.local.yaml"),
    "--profile",
    "deploy",
]
COMPOSE_START_TIMEOUT_SECONDS = 600.0
COMPOSE_STOP_TIMEOUT_SECONDS = 30.0
PINNED_IMAGE_RE = re.compile(r"^[^\s@]+@sha256:[0-9a-fA-F]{64}$")
IMAGE_OVERRIDE_NAMES = ("DOCLING_SERVE_IMAGE", "SEARXNG_IMAGE")


def public_deploy_config(environment: dict[str, str]) -> tuple[str, str] | None:
    token = environment.get("APP_TOKEN", "").strip()
    public_base_url = environment.get("PUBLIC_BASE_URL", "").strip()
    if not token or not public_base_url:
        return None
    try:
        parsed = urlsplit(public_base_url)
        parsed_port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or (parsed_port is not None and not 1 <= parsed_port <= 65535)
    ):
        return None
    for name in IMAGE_OVERRIDE_NAMES:
        image = environment.get(name, "").strip()
        if image and PINNED_IMAGE_RE.fullmatch(image) is None:
            return None
    return token, public_base_url.rstrip("/")


def stop_stack(environment: dict[str, str]) -> bool:
    process: subprocess.Popen[bytes] | None = None
    try:
        process = windows_process.start_process(
            [*COMPOSE, "stop", "app", "docling", "search"],
            cwd=ROOT,
            env=environment,
            start_new_session=True,
        )
        return process.wait(timeout=COMPOSE_STOP_TIMEOUT_SECONDS) == 0
    except subprocess.TimeoutExpired:
        if process is not None:
            if os.name == "nt":
                windows_process.stop_process(process, 0, PROCESS_REAP_TIMEOUT_SECONDS)
                return False
            signal_process_group(process.pid, signal.SIGKILL)
            try:
                process.wait(timeout=PROCESS_REAP_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                return False
        return False
    except OSError:
        return False


def main() -> int:
    if len(sys.argv) != 1:
        print("Usage: APP_TOKEN=... PUBLIC_BASE_URL=https://... python3 scripts/run_deploy.py", file=sys.stderr)
        return 2
    configuration = public_deploy_config(os.environ)
    if configuration is None:
        print(
            "Public deploy requires APP_TOKEN, an HTTPS origin-only PUBLIC_BASE_URL, "
            "and digest-pinned image overrides.",
            file=sys.stderr,
        )
        return 2
    token, public_base_url = configuration
    try:
        instance_lock: TextIO | None = acquire_instance_lock()
    except OSError as error:
        print(f"Could not create the deploy launcher lock: {error}", file=sys.stderr)
        return 1
    if instance_lock is None:
        print("A DocPin launcher is already running for this project.", file=sys.stderr)
        return 2

    compose_process: subprocess.Popen[bytes] | None = None
    pi_worker: subprocess.Popen[bytes] | None = None
    interrupted_by: int | None = None
    stack_start_attempted = False

    def stop(signum: int, _frame: FrameType | None) -> None:
        nonlocal interrupted_by
        interrupted_by = interrupted_by or signum
        request_process_stop(compose_process)
        request_process_stop(pi_worker)

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    if os.name == "nt":
        signal.signal(signal.SIGBREAK, stop)

    environment = os.environ.copy()
    environment["APP_TOKEN"] = token
    environment["DOCPIN_APP_TOKEN"] = token
    environment["PUBLIC_BASE_URL"] = public_base_url
    environment["COMPOSE_PROJECT_NAME"] = compose_project_name()
    environment["DOCPIN_BASE_URL"] = "http://127.0.0.1:8765"
    environment["DOCPIN_SEARCH_BASE_URL"] = "http://127.0.0.1:8888"
    environment["PAPER_AGENT_DOCLING_BASE_URL"] = "http://127.0.0.1:5001"
    environment = evidence_worker_environment(environment)

    try:
        stack_start_attempted = True
        compose_process = windows_process.start_process(
            [*COMPOSE, "up", "-d", "--build", "--wait", "app", "docling", "search"],
            cwd=ROOT,
            env=environment,
            start_new_session=True,
        )
        deadline = time.monotonic() + COMPOSE_START_TIMEOUT_SECONDS
        while True:
            if interrupted_by is not None:
                stop_process(compose_process)
                compose_process = None
                return 128 + interrupted_by
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                print("Timed out waiting for the public DocPin infrastructure.", file=sys.stderr)
                return 1
            try:
                compose_returncode = compose_process.wait(timeout=min(0.2, remaining))
                break
            except subprocess.TimeoutExpired:
                continue
        compose_process = None
        if compose_returncode != 0:
            print("Could not start the public DocPin infrastructure.", file=sys.stderr)
            return 1
        if interrupted_by is not None:
            return 128 + interrupted_by

        pi_worker = windows_process.start_process(
            [
                sys.executable,
                str(ROOT / "scripts" / "pi_research_companion.py"),
                "--watch",
                "--managed",
                "--base-url",
                "http://127.0.0.1:8765",
            ],
            cwd=ROOT,
            env=environment,
            start_new_session=True,
        )
        print(
            "DocPin infrastructure is ready. Open Model settings in DocPin to sign in to Pi or select a model.",
            flush=True,
        )
        while True:
            if interrupted_by is not None:
                return 128 + interrupted_by
            worker_returncode = pi_worker.poll()
            if worker_returncode is not None:
                print("Pi Paper Research Companion stopped unexpectedly.", file=sys.stderr)
                return worker_returncode or 1
            time.sleep(0.2)
    except OSError as error:
        print(f"Could not start the public DocPin stack: {error}", file=sys.stderr)
        return 1
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        if os.name == "nt":
            signal.signal(signal.SIGBREAK, signal.SIG_IGN)
        if compose_process is not None and not stop_process(compose_process):
            print("Could not stop the Compose startup process cleanly.", file=sys.stderr)
        if pi_worker is not None and not stop_process(pi_worker):
            print("Could not stop the Pi worker cleanly.", file=sys.stderr)
        if stack_start_attempted and not stop_stack(environment):
            print("Could not stop the public DocPin infrastructure cleanly.", file=sys.stderr)
        instance_lock.close()


if __name__ == "__main__":
    raise SystemExit(main())
