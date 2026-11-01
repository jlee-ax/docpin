#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from types import FrameType
from typing import Final, TextIO


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.file_lock import lock_exclusive, open_lock_file
from scripts import windows_process

COMPOSE = [
    "docker",
    "compose",
    "-f",
    str(ROOT / "compose.yaml"),
    "-f",
    str(ROOT / "compose.local.yaml"),
    "--profile",
    "parser",
    "--profile",
    "search",
]
PROCESS_STOP_GRACE_SECONDS = 5.0
PROCESS_REAP_TIMEOUT_SECONDS = 2.0
DOCLING_START_TIMEOUT_SECONDS = 300.0
DOCLING_START_ATTEMPTS = 2
DOCLING_START_RETRY_SECONDS = 1.0
DOCLING_STOP_TIMEOUT_SECONDS = 5.0
APP_START_TIMEOUT_SECONDS = 60.0
EVIDENCE_WORKER_PROFILE: Final = (
    ("PI_DOCPIN_BACKGROUND_PLAN", "0"),
    ("PI_DOCPIN_PROGRAM_EXECUTOR", "0"),
    ("PI_DOCPIN_SAME_SESSION_RESOLVER", "0"),
    ("PI_DOCPIN_SINGLE_WRITER_CLOSURE", "0"),
    ("PI_DOCPIN_UNIT_CLOSURE", "0"),
    ("PI_DOCPIN_CLOSURE_CONTROLLER", "0"),
    ("PI_DOCPIN_CLOSURE_PARALLEL_AUDIT", "0"),
    ("PI_DOCPIN_STRUCTURE_SCOUT", "0"),
    ("PI_DOCPIN_SEARCH_CANDIDATE_SCOUT", "1"),
    ("PI_DOCPIN_EVIDENCE_DAG_V2", "1"),
    ("PI_DOCPIN_LATE_PROGRAM_COMMIT", "0"),
    ("PI_DOCPIN_BACKGROUND_PROGRAM_CERTIFICATION", "0"),
    ("PI_DOCPIN_SINGLE_PLAN_CERTIFIER", "1"),
    ("PI_DOCPIN_VISUAL_FIDELITY_WITNESS", "0"),
    ("PI_DOCPIN_CLOSURE_THINKING", "medium"),
    ("PI_DOCPIN_VISUAL_THINKING", "high"),
    ("PI_DOCPIN_REVIEW_THINKING", "high"),
)


def evidence_worker_environment(environment: dict[str, str]) -> dict[str, str]:
    configured = environment.copy()
    configured.update(EVIDENCE_WORKER_PROFILE)
    return configured


def compose_project_name() -> str:
    install_id = os.environ.get("DOCPIN_INSTALL_ID", "")
    if install_id:
        if re.fullmatch(r"[0-9a-f]{32}", install_id) is None:
            raise ValueError("Invalid DocPin installation identity")
        return f"docpin-{install_id}"
    candidate = re.sub(r"[^a-z0-9_-]+", "", ROOT.name.lower()).lstrip("_-") or "docpin"
    digest = hashlib.sha256(str(ROOT.resolve()).encode("utf-8")).hexdigest()[:12]
    return f"{candidate[:40]}-{digest}"


def instance_lock_path() -> Path:
    if os.environ.get("DOCPIN_INSTALL_ID"):
        compose_project_name()
        home = Path(os.environ["DOCPIN_HOME"]).expanduser().resolve()
        return home / "run" / "launcher.lock"
    # ponytail: fixed local ports require one launcher lock per workspace.
    digest = hashlib.sha256(str(ROOT.resolve()).encode("utf-8")).hexdigest()[:16]
    if os.name == "nt":
        return Path.home() / ".docpin" / "locks" / f"{digest}.lock"
    return Path("/tmp") / f"docpin-{os.getuid()}-{digest}.lock"


def start_local_process(command, **kwargs):
    if os.environ.get("DOCPIN_INSTALL_ID"):
        import owned_process
        return owned_process.start_process(command, grace_seconds=4, **kwargs)
    return windows_process.start_process(command, **kwargs)


def stop_process(process: subprocess.Popen[bytes]) -> bool:
    if os.name == "nt":
        return windows_process.stop_process(process, PROCESS_STOP_GRACE_SECONDS, PROCESS_REAP_TIMEOUT_SECONDS)
    process_group = process.pid
    signal_process_group(process_group, signal.SIGTERM)
    deadline = time.monotonic() + PROCESS_STOP_GRACE_SECONDS
    while process_group_exists(process_group) and time.monotonic() < deadline:
        if process.poll() is None:
            try:
                process.wait(timeout=0.05)
            except subprocess.TimeoutExpired:
                pass
        else:
            time.sleep(0.05)
    if process_group_exists(process_group):
        signal_process_group(process_group, signal.SIGKILL)
    if process.poll() is None:
        try:
            process.wait(timeout=PROCESS_REAP_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            return False
    reap_deadline = time.monotonic() + PROCESS_REAP_TIMEOUT_SECONDS
    while process_group_exists(process_group) and time.monotonic() < reap_deadline:
        time.sleep(0.05)
    return not process_group_exists(process_group)


def process_group_exists(process_group: int) -> bool:
    if os.name == "nt":
        return windows_process.process_exists(process_group)
    try:
        os.killpg(process_group, 0)
    except (PermissionError, ProcessLookupError):
        return False
    return True


def signal_process_group(process_group: int, signum: int) -> None:
    if os.name == "nt":
        windows_process.request_stop(process_group)
        return
    try:
        os.killpg(process_group, signum)
    except (PermissionError, ProcessLookupError):
        pass


def request_process_stop(process: subprocess.Popen[bytes] | None) -> None:
    if process is not None:
        signal_process_group(process.pid, signal.SIGTERM)


def app_server_ready(base_url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{base_url}/healthz", timeout=0.2) as response:
            if response.status != 200:
                return False
            instance = os.environ.get("DOCPIN_INSTANCE_ID")
            if not instance:
                return True
            value = json.loads(response.read(4096))
            return value.get("runtime") == {
                "installation_id": os.environ["DOCPIN_INSTALL_ID"],
                "instance_id": instance,
                "version": os.environ["DOCPIN_RELEASE_VERSION"],
            }
    except (OSError, ValueError):
        return False


def acquire_instance_lock() -> TextIO | None:
    lock_path = instance_lock_path()
    lock_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = open_lock_file(lock_path)
    try:
        if os.name != "nt":
            os.fchmod(descriptor, 0o600)
    except OSError:
        os.close(descriptor)
        raise
    handle = os.fdopen(descriptor, "r+", encoding="utf-8")
    try:
        lock_exclusive(handle.fileno(), blocking=False)
    except BlockingIOError:
        handle.close()
        return None
    except OSError:
        handle.close()
        raise
    handle.seek(0)
    handle.truncate()
    handle.write(f"{os.getpid()}\n")
    handle.flush()
    return handle


def stop_docling(env: dict[str, str]) -> bool:
    try:
        process = windows_process.start_process(
            [*COMPOSE, "stop", "--timeout", "3", "docling", "search"],
            cwd=ROOT,
            env=env,
            start_new_session=True,
        )
        return process.wait(timeout=DOCLING_STOP_TIMEOUT_SECONDS) == 0
    except subprocess.TimeoutExpired:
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
        print("Usage: python3 scripts/run_local.py", file=sys.stderr)
        return 2
    try:
        instance_lock = acquire_instance_lock()
    except OSError as error:
        print(f"Could not create the local launcher lock: {error}", file=sys.stderr)
        return 1
    if instance_lock is None:
        print("The local DocPin stack is already running for this project.", file=sys.stderr)
        return 2
    compose_process: subprocess.Popen[bytes] | None = None
    server: subprocess.Popen[bytes] | None = None
    pi_worker: subprocess.Popen[bytes] | None = None
    interrupted_by: int | None = None
    docling_start_attempted = False

    def stop(signum: int, _frame: FrameType | None) -> None:
        nonlocal interrupted_by
        interrupted_by = interrupted_by or signum
        request_process_stop(compose_process)
        request_process_stop(server)
        request_process_stop(pi_worker)

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    if os.name == "nt":
        signal.signal(signal.SIGBREAK, stop)

    env = os.environ.copy()
    for name in ("APP_TOKEN", "DOCPIN_APP_TOKEN", "PUBLIC_BASE_URL"):
        env.pop(name, None)
    env["COMPOSE_PROJECT_NAME"] = compose_project_name()
    env["HOST"] = "127.0.0.1"
    env.setdefault("PORT", "8765")
    try:
        docling_port = str(int(env.get("DOCPIN_DOCLING_PORT", "5001")))
        search_port = str(int(env.get("DOCPIN_SEARCH_PORT", "8888")))
        valid_ports = all(1024 <= int(port) <= 65535 for port in (env["PORT"], docling_port, search_port))
    except ValueError:
        valid_ports = False
    if not valid_ports:
        instance_lock.close()
        print("Local ports must be between 1024 and 65535.", file=sys.stderr)
        return 2
    env["PAPER_AGENT_DOCLING_BASE_URL"] = f"http://127.0.0.1:{docling_port}"
    env["DOCPIN_SEARCH_BASE_URL"] = f"http://127.0.0.1:{search_port}"
    env.setdefault("PAPER_AGENT_DOCLING_TIMEOUT_SECONDS", "1200")
    env.setdefault("PAPER_AGENT_DOCLING_FORMULA_ENRICHMENT", "0")
    env.setdefault("PAPER_AGENT_DOCLING_VISUAL_ENRICHMENT", "0")
    env.setdefault("PAPER_AGENT_DOCLING_REQUIRE_ENRICHMENTS", "0")
    env.setdefault("PAPER_AGENT_DOCLING_CHART_EXTRACTION", "0")
    env.setdefault("PAPER_AGENT_DOCLING_VISUAL_EVIDENCE", "1")
    env.setdefault("PAPER_AGENT_DOCLING_VISUAL_SCALE", "2.0")
    env = evidence_worker_environment(env)

    try:
        docling_start_attempted = True
        for attempt in range(DOCLING_START_ATTEMPTS):
            compose_process = start_local_process(
                [*COMPOSE, "up", "-d", "--wait", "docling", "search"],
                cwd=ROOT,
                env=env,
                start_new_session=True,
            )
            compose_deadline = time.monotonic() + DOCLING_START_TIMEOUT_SECONDS
            while True:
                if interrupted_by is not None:
                    stop_process(compose_process)
                    compose_process = None
                    return 128 + interrupted_by
                remaining = compose_deadline - time.monotonic()
                if remaining <= 0:
                    print("Timed out waiting for the local Docling sidecar to become healthy.", file=sys.stderr)
                    return 1
                try:
                    compose_returncode = compose_process.wait(timeout=min(0.2, remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
            if interrupted_by is not None:
                compose_process = None
                return 128 + interrupted_by
            compose_process = None
            if compose_returncode == 0:
                break
            if attempt + 1 == DOCLING_START_ATTEMPTS:
                print("Could not start the local Docling sidecar.", file=sys.stderr)
                return 1
            time.sleep(DOCLING_START_RETRY_SECONDS)

        server = start_local_process(
            [sys.executable, str(ROOT / "server.py")],
            cwd=ROOT,
            env=env,
            start_new_session=True,
        )
        base_url = f"http://127.0.0.1:{env['PORT']}"
        app_deadline = time.monotonic() + APP_START_TIMEOUT_SECONDS
        while not app_server_ready(base_url):
            if interrupted_by is not None:
                return 128 + interrupted_by
            server_returncode = server.poll()
            if server_returncode is not None:
                return server_returncode or 1
            if time.monotonic() >= app_deadline:
                print("Timed out waiting for the local app server to become ready.", file=sys.stderr)
                return 1
            time.sleep(0.05)
        pi_worker = start_local_process(
            [
                sys.executable,
                str(ROOT / "scripts" / "pi_research_companion.py"),
                "--watch",
                "--managed",
                "--base-url",
                base_url,
            ],
            cwd=ROOT,
            env=env,
            start_new_session=True,
        )
        while True:
            if interrupted_by is not None:
                return 128 + interrupted_by
            server_returncode = server.poll()
            if server_returncode is not None:
                return server_returncode
            pi_returncode = pi_worker.poll()
            if pi_returncode is not None:
                print("Pi Paper Research Companion stopped unexpectedly.", file=sys.stderr)
                return pi_returncode or 1
            time.sleep(0.2)
    except OSError as error:
        print(f"Could not start the local DocPin stack: {error}", file=sys.stderr)
        return 1
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        if os.name == "nt":
            signal.signal(signal.SIGBREAK, signal.SIG_IGN)
        if compose_process is not None and not stop_process(compose_process):
            print("Could not stop the local Compose startup process cleanly.", file=sys.stderr)
        if server is not None and not stop_process(server):
            print("Could not stop the local app server cleanly.", file=sys.stderr)
        if pi_worker is not None and not stop_process(pi_worker):
            print("Could not stop the local Pi worker cleanly.", file=sys.stderr)
        if docling_start_attempted and not stop_docling(env):
            print("Could not stop the local Docling sidecar cleanly.", file=sys.stderr)
        instance_lock.close()


if __name__ == "__main__":
    raise SystemExit(main())
