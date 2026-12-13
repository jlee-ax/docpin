"""Publisher-only stable promotion. Read-only unless --publish-sha256 is given."""
from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import re
import subprocess

import distribution_policy as ci
from stable_gate import RECORD, verify_record, verified_zip
from stable_research import require, read
from stable_upgrade_qa import LAST, TAGS
from verify_release import ROOT, PLUGIN, VERSION

REPO = "jlee-ax/docpin"
TAG = "v" + VERSION
RULES = {"creation", "update", "deletion", "non_fast_forward"}
CATALOG = ".agents/plugins/marketplace.json"


def invoke(*args):
    return subprocess.check_output(args, cwd=ROOT, timeout=90, env={**os.environ, "GH_HOST": "github.com"})


def get(path):
    return json.loads(invoke("gh", "api", "--hostname", "github.com", f"repos/{REPO}/{path}"))


def refs(prefix):
    found = get("git/matching-refs/" + prefix)
    current = [r["object"]["sha"] for r in found if r["ref"] == "refs/" + prefix]
    require(len(current) <= 1, "Ambiguous stable reference")
    return current[0] if current else None


def remote_json(commit, name):
    response = get(f"contents/{name}?ref={commit}")
    require(response["type"] == "file" and response["encoding"] == "base64", "Unknown GitHub source format")
    return json.loads(base64.b64decode(response["content"]))


def version(s):
    require(re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", s), "Invalid version")
    return tuple(int(n) for n in s.split("."))


def check_advance(previous, commit):
    if previous == commit:
        return
    base = previous or TAGS[LAST][0]
    require(get(f"compare/{base}...{commit}")["status"] == "ahead", "Only fast-forward promotion is allowed")
    old = remote_json(base, "plugins/docpin/plugin.json")
    current = read(PLUGIN / "plugin.json")
    require(version(old["version"]) < version(VERSION) and {**old, "version": VERSION} == current,
            "Version regression, reused version, license or plugin permission change requires a new review")
    require(remote_json(base, CATALOG) == read(ROOT / CATALOG), "The catalog or installation policy changed")


def check_channel(previous):
    rules = {r["type"] for r in get("rules/branches/stable")}
    require(RULES <= rules, "Missing active stable restrictions: " + ", ".join(sorted(RULES - rules)))
    require(refs("tags/stable") is None and refs("heads/stable") == previous, "Ambiguous or concurrent promotion")
    require(get("releases/latest")["tag_name"] == TAG, "Only the latest full release may be promoted")


def check_release(archive, digest, commit):
    info = get("releases/tags/" + TAG)
    require(info["tag_name"] == TAG and info["immutable"] is True and info["draft"] is False
            and info["prerelease"] is False and info["published_at"], "Release is not public, immutable and final")
    assets = [a for a in info["assets"] if a["name"] == archive.name]
    require(len(assets) == 1 and assets[0]["state"] == "uploaded" and assets[0]["digest"] == "sha256:" + digest
            and assets[0]["size"] == archive.stat().st_size, "Wrong ZIP bytes")
    tag = get("git/ref/tags/" + TAG)["object"]
    if tag["type"] == "tag":
        tag = get("git/tags/" + tag["sha"])["object"]
    require(tag["type"] == "commit" and tag["sha"] == commit, "Tag and verified checkout differ")
    invoke("gh", "release", "verify", TAG, "--repo", REPO)
    invoke("gh", "release", "verify-asset", TAG, str(archive), "--repo", REPO)


def advance(previous, commit, digest, publish):
    if publish is None:
        return "dry_run"
    require(publish == digest, "Publisher approval must match the exact archive")
    if previous == commit:
        return "already_current"
    check_channel(previous)
    # The server also rejects a competing create or non-fast-forward move.
    if previous:
        args = ["--method", "PATCH", f"repos/{REPO}/git/refs/heads/stable", "-F", "force=false"]
    else:
        args = ["--method", "POST", f"repos/{REPO}/git/refs", "-f", "ref=refs/heads/stable"]
    invoke("gh", "api", "--hostname", "github.com", *args, "-f", f"sha={commit}")
    require(refs("heads/stable") == commit, "The published ref does not match the qualified commit")
    return "promoted"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--publish-sha256", help="Only after release and separate publisher approval")
    args = parser.parse_args()
    archive = args.archive.resolve()
    require(not invoke("git", "status", "--porcelain", "--untracked-files=normal").strip(),
            "Publish only from a clean tagged checkout")
    commit = invoke("git", "rev-parse", "HEAD").decode().strip()
    require(re.fullmatch(r"[a-f0-9]{40}", commit), "Unexpected commit")
    digest = verified_zip(archive)
    verify_record(read(RECORD), digest)
    previous = refs("heads/stable")
    check_channel(previous)
    check_release(archive, digest, commit)
    check_advance(previous, commit)
    run = ci.trusted_main(REPO, commit, digest)
    require(run, "Fresh exact-commit and exact-ZIP distribution receipts are required")
    state = advance(previous, commit, digest, args.publish_sha256)
    print(json.dumps({"state": state, "commit": commit, "zip_sha256": digest, "main_run": run}))


if __name__ == "__main__":
    main()
