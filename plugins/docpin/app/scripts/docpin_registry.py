"""Opt in to the public stable Git ref through the supported Codex CLI only."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import tomllib

import docpin_manage as manager
from docpin_first_setup import verified_package
from docpin_manage import ManageError
from docpin_release import REPOSITORY, verify_distribution

GIT = REPOSITORY + ".git"
PLUGIN = "docpin@docpin"
STABLE = "stable"


def codex_root() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser().resolve()


def cli(root: Path, *args: str) -> dict:
    binary = shutil.which("codex")
    if not binary:
        raise ManageError("Codex CLI is required to manage the stable channel")
    result = subprocess.run(
        [binary, "plugin", *args, "--json"], cwd=root,
        env={**os.environ, "CODEX_HOME": str(root), "GIT_TERMINAL_PROMPT": "0"},
        stdin=subprocess.DEVNULL, capture_output=True, timeout=150)
    if result.returncode:
        raise ManageError("Codex could not complete plugin " + " ".join(args[:2]))
    data = json.loads(result.stdout)
    if not isinstance(data, dict) or data.get("errors"):
        raise ManageError("Codex reported a marketplace error")
    return data


def configuration(root: Path) -> dict:
    # The CLI does not expose the configured ref. Inspect only the user entry;
    # never rewrite configuration or infer an unknown/admin-managed source.
    path = root / "config.toml"
    try:
        with path.open("rb") as stream:
            config = tomllib.load(stream)
    except FileNotFoundError:
        config = {}
    except tomllib.TOMLDecodeError:
        raise ManageError("Cannot read Codex marketplace configuration") from None
    if config.get("plugins", {}).get(PLUGIN, {}).get("enabled") is False:
        raise ManageError("The DocPin plugin is disabled")
    return config


def registered_ref(root: Path) -> str | None:
    config = configuration(root)
    sources = [item for item in cli(root, "marketplace", "list")["marketplaces"] if item["name"] == "docpin"]
    entry = config.get("marketplaces", {}).get("docpin")
    if entry is None and not sources:
        return None
    if (not isinstance(entry, dict) or set(entry) != {"source_type", "source", "ref"}
            or entry["source_type"] != "git" or entry["source"] not in (GIT, REPOSITORY)
            or len(sources) != 1 or sources[0].get("marketplaceSource") != {"sourceType": "git", "source": GIT}):
        raise ManageError("The existing marketplace is not a user-owned DocPin Git registration")
    ref = entry["ref"]
    if ref != STABLE:
        if not isinstance(ref, str) or not ref.startswith("v"):
            raise ManageError("Keep custom marketplace references unchanged")
        manager.version_tuple(ref[1:])
    return ref


def installed(root: Path) -> tuple[Path, str, str, str]:
    records = [item for item in cli(root, "list")["installed"] if item.get("pluginId") == PLUGIN]
    if len(records) != 1 or not records[0].get("enabled"):
        raise ManageError("Expected one enabled DocPin plugin in Codex")
    item = records[0]
    version = item["version"]
    manager.version_tuple(version)
    if (item.get("marketplaceSource") != {"sourceType": "git", "source": GIT}
            or item.get("source", {}).get("source") != "local"):
        raise ManageError("Unexpected plugin source")
    source = manager.safe_path(Path(item["source"]["path"]))
    if not source.is_relative_to(root) or source.parts[-2:] != ("plugins", "docpin"):
        raise ManageError("Unrecognized marketplace checkout")
    revision = subprocess.run(["git", "-C", str(source.parent.parent), "rev-parse", "--verify", "HEAD"],
                              capture_output=True, timeout=15, text=True)
    commit = revision.stdout.strip()
    if revision.returncode or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ManageError("Cannot determine the installed marketplace revision")
    bundle = manager.safe_path(root / "plugins/cache/docpin/docpin" / version)
    return bundle, version, commit, manager.read_json(source / "plugin.json")["version"]


def remote_head(root: Path) -> str:
    ref = subprocess.run(["git", "ls-remote", "--refs", GIT, "refs/heads/stable", "refs/tags/stable"],
                         env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, cwd=root,
                         stdin=subprocess.DEVNULL, capture_output=True, timeout=35, text=True)
    match = re.fullmatch(r"([a-f0-9]{40})\trefs/heads/stable\n?", ref.stdout)
    if ref.returncode or not match:
        raise ManageError("No unambiguous public stable branch is available; keep the current installation")
    return match[1]


def preflight(current: dict, *, authorize=None) -> dict:
    # No runs, skills or hooks are invoked. The CLI can fail or reject policy
    # here without removing a working tag registration.
    with tempfile.TemporaryDirectory(prefix="dp-ref-") as tmp:
        probe = Path(tmp).resolve()
        _register(probe, STABLE)
        return inspect(probe, current, authorize=authorize)[1]


def recheck(root: Path, verified: dict) -> Path:
    """Confirm the same immutable release again after local or remote I/O."""
    if registered_ref(root) != STABLE:
        raise ManageError("The registered DocPin channel changed")
    bundle, version, commit, offered = installed(root)
    if (version != offered or version != verified["version"] or commit != verified["commit"] or remote_head(root) != commit
            or verified_package(bundle)["package_sha256"] != verified["package_sha256"]):
        raise ManageError("Stable or the installed plugin changed; check again")
    return bundle


def inspect(root: Path, current: dict, refresh: bool = False, *, authorize=None) -> tuple[Path, dict]:
    if registered_ref(root) != STABLE:
        raise ManageError("Connect to the stable channel first")
    bundle, version, commit, offered = installed(root)
    head = remote_head(root)
    if refresh and (head != commit or offered != version):
        expected = preflight(current, authorize=authorize)
        if (head != expected["commit"] or remote_head(root) != head or registered_ref(root) != STABLE
                or manager.version_tuple(expected["version"]) < manager.version_tuple(version)):
            raise ManageError("Stable changed or would downgrade the installed plugin")
        if authorize:
            authorize(expected)
        result = cli(root, "marketplace", "upgrade", "docpin")
        if result["selectedMarketplaces"] != ["docpin"]:
            raise ManageError("Unexpected marketplace selection")
        return recheck(root, expected), expected
    if head != commit or offered != version:
        raise ManageError("Stable changed; check for updates again")
    release = verify_distribution(bundle, current, commit)
    if release["version"] != version:
        raise ManageError("Installed plugin version changed during verification")
    if authorize:
        authorize({**release, "commit": commit})
    return bundle, {**release, "commit": commit}


def _register(root: Path, ref: str) -> None:
    if cli(root, "marketplace", "add", REPOSITORY, "--ref", ref).get("marketplaceName") != "docpin":
        raise ManageError("Unexpected marketplace name")
    if cli(root, "add", PLUGIN).get("pluginId") != PLUGIN or registered_ref(root) != ref:
        raise ManageError("Codex did not complete DocPin registration")


def check_pinned(root: Path, ref: str) -> None:
    _, cached, revision, offered = installed(root)
    if cached != ref[1:] or offered != cached:
        raise ManageError("Existing version and pinned tag disagree")
    tag = "refs/tags/" + ref
    remote = subprocess.run(["git", "ls-remote", GIT, tag, tag + "^{}"], cwd=root,
                            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
                            stdin=subprocess.DEVNULL, text=True, capture_output=True, timeout=35)
    found = {name: sha for sha, name in (line.split("\t") for line in remote.stdout.splitlines())}
    if remote.returncode or tag not in found or found.get(tag + "^{}", found[tag]) != revision:
        raise ManageError("Cannot restore the current checkout from its published tag; it was not removed")


def _restore(root: Path, old: str | None) -> None:
    active = registered_ref(root)
    if active not in (None, old, STABLE):
        raise ManageError("The marketplace was changed by another operation")
    if active == STABLE:
        if old is None and any(i.get("pluginId") == PLUGIN for i in cli(root, "list")["installed"]):
            cli(root, "remove", PLUGIN)
        cli(root, "marketplace", "remove", "docpin")
        active = None
    if old is not None:
        if active is None:
            _register(root, old)
        elif not any(i.get("pluginId") == PLUGIN and i.get("version") == old[1:]
                     for i in cli(root, "list")["installed"]):
            cli(root, "add", PLUGIN)
        if installed(root)[1] != old[1:]:
            raise ManageError("The former plugin could not be restored")


def connect(home: Path, state: dict) -> dict:
    root = codex_root()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    journal = home / "run/channel-transition.json"
    if journal.exists():
        pending = manager.read_json(journal)
        if pending["installation_id"] != state["installation_id"] or pending["root"] != str(root):
            raise ManageError("Unfinished registration belongs to another installation or profile")
        old = pending["previous"]
        if old is not None:
            if not isinstance(old, str) or not old.startswith("v"):
                raise ManageError("Invalid previous registration")
            manager.version_tuple(old[1:])
        _restore(root, old)
        journal.unlink()
    old = registered_ref(root)
    if old == STABLE:
        return inspect(root, state["current"], refresh=True)[1]
    if old:
        check_pinned(root, old)
    if old is None and any(i.get("pluginId") == PLUGIN for i in cli(root, "list")["installed"]):
        raise ManageError("Do not replace a plugin without a matching Git registration")
    # Exercise this CLI and verify the new files before touching the real source.
    expected = preflight(state["current"])
    if old and manager.version_tuple(expected["version"]) < manager.version_tuple(old[1:]):
        raise ManageError("Stable would downgrade the registered plugin")
    if registered_ref(root) != old or remote_head(root) != expected["commit"]:
        raise ManageError("Registration changed during preflight")
    manager.write_json(journal, {"installation_id": state["installation_id"], "root": str(root), "previous": old})
    try:
        if old:
            cli(root, "marketplace", "remove", "docpin")
        _register(root, STABLE)
        recheck(root, expected)
    except Exception:
        _restore(root, old)
        journal.unlink()
        raise
    journal.unlink()
    return expected
