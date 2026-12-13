"""Exercise the sealed updater against real release tags without publishing a branch.

Never point this at an existing installation. Git ref changes are confined to a
new local bare repository. GitHub release/asset checks are online, not fixtures.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import ipaddress
from io import BytesIO
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import time
import zipfile

from stable_research import Research, read, require, sha
from verify_release import VERSION, safe_name, tree, write_archive

ROOT = Path(__file__).resolve().parent
GITHUB = "https://github.com/jlee-ax/docpin"
TAGS = {
    "0.1.44": ("35d088281a054d9bb3f4eb5dde6c9022c5986daf", "d508794ef444b9c40214ac1c91fb1b5ed3a51ebe789321c98fed4d4c44273521"),
    "0.1.45": ("68ad7ad2f02dd78d4bf92289f3350a555ab48978", "e5bf769468c7dbbcaed980b47089ff264b4e8ba2b9d38a7fb320494a3f28aad6"),
    "0.1.47": ("d5b565058df5610ee2c9c2fa9f126fb3a896c7a4", "0a223fa35f9d2de2ea200c34e5a6016367f1804445ed4fc9d3380e4e2f4bb575"),
}
FIRST, NEXT, LAST = TAGS


def now():
    return datetime.now(timezone.utc).isoformat()


def test_sources():
    return {name: sha((ROOT / name).read_bytes()) for name in
            ("stable_upgrade_qa.py", "stable_research.py", "stable_break.py", "verify_release.py")}


def env_for(root: Path, compose_dir: Path | None) -> dict:
    env = {key: os.environ[key] for key in (
        "PATH", "SYSTEMROOT", "WINDIR", "PATHEXT", "COMSPEC", "PROGRAMFILES", "PROGRAMFILES(X86)",
        "PROGRAMDATA", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "DOCKER_HOST") if key in os.environ}
    if env.get("DOCKER_HOST"):
        require(env["DOCKER_HOST"].startswith(("unix:///", "npipe:////./pipe/")), "Only a local Docker engine is permitted")
    for folder in ("p", "p/c", "p/.docker", "p/local", "p/roaming", "pi", "tmp"):
        (root / folder).mkdir()
    if compose_dir:
        (root / "p/.docker/config.json").write_text(json.dumps({"cliPluginsExtraDirs": [str(compose_dir.resolve())]}))
    env.update(HOME=str(root / "p"), USERPROFILE=str(root / "p"), CFFIXED_USER_HOME=str(root / "p"),
               LOCALAPPDATA=str(root / "p/local"), APPDATA=str(root / "p/roaming"),
               CODEX_HOME=str(root / "p/c"), PI_CODING_AGENT_DIR=str(root / "pi"), GIT_TERMINAL_PROMPT="0",
               GIT_CONFIG_GLOBAL=str(root / "gitconfig"), GIT_CONFIG_NOSYSTEM="1", NO_COLOR="1",
               LC_ALL="en_US.UTF-8", **{key: str(root / "tmp") for key in ("TMPDIR", "TMP", "TEMP")})
    return env


def unpack(archive: Path, expected: str, destination: Path):
    data = archive.read_bytes()
    require(sha(data) == expected and archive.name == f"docpin-{VERSION}.zip", "Wrong QA ZIP")
    with zipfile.ZipFile(BytesIO(data)) as payload:
        for info in payload.infolist():
            safe_name(info.filename)
            dest = destination / info.filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as target:
                target.write(payload.read(info))
    require(read(destination / "plugin.json")["version"] == VERSION, "Wrong candidate plugin version")


class Scenario:
    def __init__(self, args):
        self.system = platform.system()
        self.arch = platform.machine().lower()
        require((self.system, self.arch) in {("Darwin", "arm64"), ("Windows", "amd64")}, "Requires a supported native OS")
        self.root = args.output.resolve()
        self.root.mkdir(mode=0o700)  # Never reuse a profile or app.
        self.home = self.root / "h"
        self.candidate = self.root / "pkg"
        unpack(args.archive, args.sha256, self.candidate)
        self.env = env_for(self.root, args.compose_dir)
        self.repo = self.root / "g.git"
        self.profile = Path(self.env["CODEX_HOME"])
        self.port = args.port
        self.subnet = args.qa_subnet
        require(18000 < self.port < 65533, "Use three unused high ports")
        self.owner = self.followup = self.reference = None
        self.record = {"schema": 1, "version": VERSION, "zip_sha256": args.sha256, "script_sha256": test_sources(),
                       "os": self.system, "arch": self.arch, "os_release": platform.release(), "started": now(),
                       "release_ref": "local mirror", "data": "synthetic Quick over HTTP", "model_calls": False,
                       "observations": []}

    def log(self, phase, **fields):
        item = {"phase": phase, "at": now(), **fields}
        self.record["observations"].append(item)
        with (self.root / "observations.jsonl").open("a", encoding="utf-8") as f:
            print(json.dumps(item), file=f)
        print(item["at"], phase, fields.get("running_version") or "", flush=True)

    def execute(self, *args, expected=0, timeout=450, profile=None):
        env = self.env if not profile else {**self.env, "CODEX_HOME": str(profile)}
        result = subprocess.run([str(arg) for arg in args], env=env, cwd=self.root, stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=timeout)
        body = result.stdout.decode("utf-8", "replace").strip()
        if result.returncode != expected:
            details = (body + "\n" + result.stderr.decode("utf-8", "replace"))[-1200:]
            details = re.sub(r'("approval":\s*")[^"]+', r"\1[redacted]", details)
            raise RuntimeError(f"{Path(args[0]).name} returned {result.returncode}: {details}")
        return body

    def cli(self, *args, profile=None):
        response = json.loads(self.execute(self.codex, "plugin", *args, "--json", profile=profile))
        require(not response.get("errors"), "Codex CLI reported a marketplace error")
        return response

    def mirror(self):
        self.execute("git", "init", "--bare", "--initial-branch=stable", self.repo)
        self.execute("git", "--git-dir", self.repo, "fetch", "--depth=1", GITHUB + ".git",
                     *(f"refs/tags/v{v}:refs/tags/v{v}" for v in TAGS))
        for version, (sha1, _) in TAGS.items():
            got = self.execute("git", "--git-dir", self.repo, "rev-parse", f"refs/tags/v{version}^{{commit}}")
            require(got == sha1, "Release tag moved")
        self.execute("git", "config", "--global", f"url.{self.repo.as_uri()}.insteadOf", GITHUB + ".git")
        self.execute("git", "config", "--global", "protocol.file.allow", "always")
        self.advance(None, FIRST)

    def advance(self, old, version):
        self.execute("git", "--git-dir", self.repo, "update-ref", "refs/heads/stable", TAGS[version][0],
                     TAGS[old][0] if old else "0" * 40)
        self.log("mirror_" + version, commit=TAGS[version][0])

    def plugin(self, expected):
        rows = [row for row in self.cli("list")["installed"] if row["pluginId"] == "docpin@docpin"]
        require(len(rows) == 1 and rows[0]["version"] == expected and rows[0]["enabled"], "Unexpected Codex cache")
        path = self.profile / "plugins/cache/docpin/docpin" / expected
        with BytesIO() as check:
            write_archive(check, tree(path))
            require(sha(check.getvalue()) == TAGS[expected][1], "Codex cache differs from the public ZIP")
        return path

    def native(self, action, *args, package=None, expect=0, profile=None):
        package = package or self.candidate
        if self.system == "Darwin":
            command = ["/bin/sh", package / "docpin.sh", "--home", self.home, action, *args]
        else:
            switches = {"--port": "-Port", "--docling-port": "-DoclingPort", "--search-port": "-SearchPort",
                        "--approve": "-Approve"}
            command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", package / "docpin.ps1",
                       "-DocPinHome", self.home, "-Action", action, *(switches.get(arg, arg) for arg in args)]
        text = self.execute(*command, expected=expect, timeout=3800, profile=profile)
        result = json.loads(text.splitlines()[-1])
        require(result.get("ok") is (expect == 0), f"Unexpected result for {action}")
        return result

    def control(self, action):
        marker = read(self.home / "installation.json")
        require(marker["installation_id"] == self.owner, "Changed installation identity")
        command = [marker["controller_python"], "-E", "-s", "-B", self.home / "control/docpin_manage.py",
                   "--home", self.home, action]
        return json.loads(self.execute(*command, timeout=1850).splitlines()[-1])

    def prepare(self):
        self.codex = shutil.which("codex", path=self.env["PATH"])
        require(self.codex, "A native Codex CLI is required")
        require(self.execute("docker", "info", "--format", "{{.OSType}}") == "linux", "Local Linux engine required")
        self.record["docker"] = self.execute("docker", "compose", "version", "--short")
        self.record["codex"] = self.execute(self.codex, "--version")
        self.record["git"] = self.execute("git", "--version")
        self.mirror()
        self.cli("marketplace", "add", GITHUB, "--ref", "v" + FIRST)
        self.cli("add", "docpin@docpin")
        old = self.plugin(FIRST)
        self.native("install", "--port", self.port, "--docling-port", self.port + 1, "--search-port", self.port + 2,
                    package=old)
        initial = read(self.home / "installation.json")
        self.owner = initial["installation_id"]
        self.ports = initial["ports"]
        self.project = "docpin-" + self.owner
        self.log("tag_install", installed=initial["current"]["version"], plugin_version=FIRST,
                 zip_sha256=TAGS[FIRST][1])
        if self.subnet:
            net = ipaddress.ip_network(self.subnet)
            require(net.version == 4 and net.is_private and net.prefixlen == 28, "Use an unused private /28")
            self.execute("docker", "network", "create", "--driver", "bridge", "--subnet", str(net),
                         "--label", "com.docker.compose.project=" + self.project, "--label",
                         "com.docker.compose.network=research", self.project + "_research")
        source = old / "app"
        profile = self.execute(initial["controller_python"], "-I", "-B", "-c",
                               "import sys,json;sys.path.insert(0,sys.argv[1]);from agent_settings import default_settings;"
                               "print(json.dumps(default_settings()))", source)
        settings = json.loads(profile)
        settings["modes"]["quick"]["parent"] = "low"
        with (self.home / "data/.pi-agent-settings.json").open("x", encoding="utf-8") as f:
            json.dump(dict(revision=7, settings=settings), f)
        self.control("start")
        self.research = Research(self.home, self.owner)
        before = self.research.live()
        registration = self.native("channel")
        require(registration["state"] == "connected" and registration["commit"] == TAGS[FIRST][0]
                and registration["running_version"] == FIRST and self.research.live() == before, "Enrollment switched apps")
        self.log("enrolled", running_version=FIRST, plugin_version=registration["plugin_version"],
                 instance=before["instance_id"])

    def check(self, target, running):
        result = self.native("check-update")
        self.plugin(target)
        require(result["state"] == "approval_required" and result["commit"] == TAGS[target][0]
                and result["plugin_version"] == target and result["running_version"] == running
                and result["zip_sha256"] == TAGS[target][1], "Invalid or premature activation")
        self.log("offer", plugin_version=target, running_version=running,
                 installed=result["installed_version"], zip_sha256=result["zip_sha256"])
        return result["approval"]

    def observe(self, phase, plugin, app, *, fresh=None):
        self.plugin(plugin)
        status = self.control("status")
        state = read(self.home / "installation.json")
        require(status["state"] == "running" and state["ports"] == self.ports
                and not state.get("activation_pending") and state["current"]["version"] == app, "Wrong pointer or ports")
        live = self.research.live()
        require(live["version"] == app and (not fresh or fresh != live["instance_id"]), "Wrong live version or restart")
        snapshot = self.research.snapshot(self.reference["request_id"], followup_id=self.followup)
        require(self.reference == snapshot, "Research, archive or settings changed")
        self.log(phase, plugin_version=plugin, running_version=app, installed=state["current"]["version"],
                 instance=live["instance_id"], data=snapshot, followup=self.followup)

    def interrupt(self):
        token = self.check(LAST, NEXT)
        python = read(self.home / "installation.json")["controller_python"]
        require(len(token) == 32, "No offer for interruption case")
        self.execute(python, "-I", "-B", ROOT / "stable_break.py", self.home, self.owner, LAST, expected=73, timeout=1900)
        pending = self.control("status")
        journal = read(self.home / "run/activation.json")
        require(pending["activation_pending"] and pending["version"] == LAST and pending["state"] == "stopped"
                and not pending["running_version"] and journal["phase"] == "prepared", "Missed crash boundary")
        require(not (self.home / "run/update-offer.json").exists(), "Consumed approval survived")
        self.log("interrupted", update_exit=73, pending=True, installed=LAST, running_version=None, journal="prepared")

    def scenarios(self):
        self.prepare()
        self.advance(FIRST, NEXT)
        token = self.check(NEXT, FIRST)
        denied = self.native("update", expect=1)
        require("approval" in denied["error"].lower(), "Unexpected refusal")
        wrong = ("0" if token[0] != "0" else "1") + token[1:]
        rejected = self.native("update", "--approve", wrong, expect=1)
        require("approval" in rejected["error"].lower(), "Wrong approval accepted")
        self.log("without_approval", running_version=self.research.live()["version"], wrong_token_rejected=True)
        claim = self.research.submit()

        def busy():
            result = self.native("update", "--approve", token, expect=1)
            require("active work" in result["error"], "Busy guard did not run")

        self.reference = self.research.protect(claim, busy)
        self.observe("busy_guard", NEXT, FIRST)
        token = self.check(NEXT, FIRST)
        first_instance = self.research.live()["instance_id"]
        require(self.native("update", "--approve", token)["state"] == "confirmed", "First update failed")
        self.observe("normal", NEXT, NEXT, fresh=first_instance)
        self.advance(NEXT, LAST)
        self.interrupt()
        self.native("setup")
        self.observe("reopened", LAST, LAST)
        self.control("rollback")  # Reset the isolated fixture for an independent failed-start trial.
        self.control("start")
        self.observe("reset", LAST, NEXT)
        self.interrupt()
        key = read(self.home / "installation.json")["current"]["key"]
        target = self.home / "releases" / key / "app/index.html"
        quarantine = self.root / "disabled-candidate.html"
        target.rename(quarantine)
        try:
            restored = self.native("setup")
            require(restored.get("recovered") and restored.get("failed_version") == LAST, "No automatic recovery")
            self.observe("restored", LAST, NEXT)
        finally:
            quarantine.rename(target)
        self.control("stop")
        receipt = self.check(LAST, None)
        # This is an offline guard only. Never run a worker on a fabricated delivery.
        pending = self.home / "data/requests/terminal_result_outbox.json"
        capsule = b'{"synthetic_undelivered":"offline guard"}'
        pointer = self.home / "installation.json"
        original = pointer.read_bytes()
        with pending.open("xb") as out:
            out.write(capsule)
        try:
            blocked = self.native("update", "--approve", receipt, expect=1)
            require("pending delivery" in blocked["error"] and pending.read_bytes() == capsule
                    and pointer.read_bytes() == original and self.control("status")["state"] == "stopped",
                    "Stopped app with a pending delivery switched versions or modified the result")
            self.log("offline_guard", installed=read(pointer)["current"]["version"], running_version=None,
                     outbox_unchanged=True, pointer_unchanged=True)
        finally:
            if pending.is_file() and pending.read_bytes() == capsule:
                pending.unlink()
        receipt = self.check(LAST, None)
        prepared = self.native("update", "--approve", receipt)
        require(prepared["state"] == "awaiting_start" and not prepared["running_version"]
                and prepared["activation_pending"], "Update started a stopped app")
        self.log("awaiting_start", installed=prepared["installed_version"], running_version=None)
        self.native("start")
        self.observe("confirmed", LAST, LAST)
        followup = self.research.submit(followup=True)
        self.research.call("/api/request-result", {**followup, "message": "Study A: 40%.", "status": "processed"})
        self.followup = followup["request_id"]
        live = self.research.live()
        self.control("stop")
        self.native("start")
        self.observe("restart", LAST, LAST, fresh=live["instance_id"])
        self.control("stop")
        # A user of a manually installed app can opt in without an old marketplace.
        empty = self.root / "zip-profile"
        empty.mkdir()
        result = self.native("channel", profile=empty)
        require(result["state"] == "connected" and not result["running_version"]
                and result["installed_version"] == result["plugin_version"] == LAST, "ZIP-only enrollment failed")
        self.log("zip_enrolled", installed=LAST, plugin_version=LAST, running_version=None)

    def cleanup(self):
        if not self.owner:
            return
        status = self.control("status")
        if status["state"] == "running":
            self.control("stop")
        require(self.control("status")["state"] == "stopped", "QA process is not stopped")
        project = self.project
        require(re.fullmatch("docpin-[a-f0-9]{32}", project), "Unknown QA project")
        selector = "label=com.docker.compose.project=" + project
        stopped = self.execute("docker", "ps", "-a", "--filter", selector, "--format", "{{.Names}}").splitlines()
        require(set(stopped) <= {project + "-docling-1", project + "-search-1"}, "Unexpected QA containers")
        if stopped:
            self.execute("docker", "rm", *stopped)
        networks = self.execute("docker", "network", "ls", "--filter", selector, "--format", "{{.Name}}").splitlines()
        require(set(networks) <= {project + "_" + n for n in ("research", "parser", "local")}, "Unexpected networks")
        if networks:
            self.execute("docker", "network", "rm", *networks)
        self.log("cleanup", stopped=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--port", type=int, default=19448)
    parser.add_argument("--qa-subnet", help="Optional dedicated /28 when Docker's automatic pool is exhausted")
    parser.add_argument("--compose-dir", type=Path, help="Location of a system Compose plugin")
    scenario = Scenario(parser.parse_args())
    try:
        scenario.scenarios()
    finally:
        scenario.cleanup()
    scenario.record["finished"] = now()
    path = scenario.root / "result.json"
    with path.open("x", encoding="utf-8") as stream:
        json.dump(scenario.record, stream, sort_keys=True, indent=2)
    print(path, sha(path.read_bytes()), flush=True)


if __name__ == "__main__":
    main()
