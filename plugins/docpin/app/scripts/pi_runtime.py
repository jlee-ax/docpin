from __future__ import annotations

import os
import json
import hashlib
import re
import subprocess
from pathlib import Path

from pi_docpin_harness import pi_process_group_exists, release_tracked_pi_process, start_tracked_pi_process, stop_pi_process

PI_PACKAGE = "@earendil-works/pi-coding-agent@0.87.1"
PI_VERSION_FILE = Path(os.environ.get("DOCPIN_PI_RUNTIME_FILE") or (
    Path(__file__).resolve().parents[1] / ".pi-agent-runtime.json"
)).expanduser().resolve()
PI_VERSION_RE = re.compile(r"0\.87\.[0-9]{1,4}")
NO_MODELS = "No models available"
MODEL_SEARCHES = ("codex", "chatgpt")
PROVIDER_MODEL_LINE_RE = re.compile(r"^(?:openai(?:-codex)?|codex|chatgpt)(?:/|\s+)\S+", re.IGNORECASE)
ROOT = Path(__file__).resolve().parents[1]
LOGIN_RUNNER = ROOT / "scripts" / "pi_oauth_login.mjs"
DEFAULT_MODEL_DISCOVERY_TIMEOUT_SECONDS = 60.0


def pi_extension_revision(cwd: Path = ROOT) -> str:
    paths = [cwd / "package.json", cwd / ".pi/settings.json", cwd / "AGENTS.md", cwd / "vendor/katex/katex.min.js",
             cwd / "assets/chat-math.js"]
    paths.extend((cwd / "extensions").rglob("*.js"))
    paths.extend((cwd / "skills").rglob("*.md"))
    paths.extend(cwd / "scripts" / name for name in (
        "pi_evidence_answer.mjs", "pi_evidence_activity.mjs", "pi_evidence_input.py", "pi_evidence_runner.py", "pi_worker.py", "pi_history_foundations.py",
    ))
    digest = hashlib.sha256()
    for path in sorted(set(paths)):
        if path.is_file():
            content = path.read_bytes()
            digest.update(path.relative_to(cwd).as_posix().encode() + b"\0")
            digest.update(len(content).to_bytes(8, "big"))
            digest.update(content)
    return digest.hexdigest()


class PiModelDiscoveryTimeout(RuntimeError):
    pass


class PiModelDiscoveryError(RuntimeError):
    pass


def pi_package() -> str:
    if not PI_VERSION_FILE.exists():
        return PI_PACKAGE
    saved = json.loads(PI_VERSION_FILE.read_text(encoding="utf-8"))
    version = saved.get("version") if isinstance(saved, dict) else None
    if not isinstance(version, str) or PI_VERSION_RE.fullmatch(version) is None:
        raise PiModelDiscoveryError("Invalid saved Pi runtime version.")
    return f"@earendil-works/pi-coding-agent@{version}"


def pi_cmd(*args: str) -> list[str]:
    return ["npm", "exec", "--ignore-scripts", "--yes", "--package", pi_package(), "--", "pi", *args]


def model_discovery_timeout_seconds() -> float:
    try:
        configured = float(os.environ.get("PI_MODEL_DISCOVERY_TIMEOUT_SECONDS") or DEFAULT_MODEL_DISCOVERY_TIMEOUT_SECONDS)
    except ValueError:
        return DEFAULT_MODEL_DISCOVERY_TIMEOUT_SECONDS
    return min(300.0, max(0.1, configured))


def list_models() -> str:
    output: list[str] = []
    timed_out = False
    failed = False
    cleanup_failed = False
    for search in MODEL_SEARCHES:
        process: subprocess.Popen[str] | None = None
        try:
            process = start_tracked_pi_process(
                pi_cmd("--list-models", search, "--approve"),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
            stdout, _stderr = process.communicate(timeout=model_discovery_timeout_seconds())
        except subprocess.TimeoutExpired:
            timed_out = True
            if process is None or not stop_pi_process(process):
                cleanup_failed = True
            continue
        except OSError as error:
            raise PiModelDiscoveryError(f"Pi model discovery failed: {error}") from error
        finally:
            if process is not None:
                if pi_process_group_exists(process.pid) and not stop_pi_process(process):
                    cleanup_failed = True
                release_tracked_pi_process(process)
        if process is not None:
            if process.returncode == 0:
                output.append(stdout)
            else:
                failed = True
    joined = "\n".join(output)
    if cleanup_failed:
        raise PiModelDiscoveryError("Pi model discovery cleanup failed.")
    if timed_out and not has_provider_model(joined):
        raise PiModelDiscoveryTimeout("Pi model discovery timed out.")
    if failed and not has_provider_model(joined):
        raise PiModelDiscoveryError("Pi model discovery failed.")
    return joined


def has_provider_model(model_output: str) -> bool:
    return any(PROVIDER_MODEL_LINE_RE.match(line.strip()) is not None for line in model_output.splitlines())


def print_login_request() -> None:
    print(
        "\nPi login is required before Paper Research Companion can answer.\n"
        "Starting the Pi subscription login flow for ChatGPT Plus/Pro (Codex).\n\n"
        "This project does not require an OpenAI API key or project-paid AI billing.\n"
        "Complete the browser login when prompted. This launcher will then check that Pi can see a model.\n",
        flush=True,
    )


def run_login() -> int:
    process = start_tracked_pi_process(
        ["npm", "exec", "--ignore-scripts", "--yes", "--package", pi_package(), "--", "node", str(LOGIN_RUNNER)],
        text=True,
        start_new_session=True,
    )
    try:
        return_code = process.wait()
        if pi_process_group_exists(process.pid) and not stop_pi_process(process):
            raise PiModelDiscoveryError("Pi login cleanup failed.")
        return return_code
    finally:
        release_tracked_pi_process(process)
