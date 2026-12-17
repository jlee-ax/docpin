"""Local verification policy for Distribution checks; only main may supply a tag proof."""
import argparse
from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
import os
import re
import subprocess
import sys
import zipfile

from verify_release import ROOT, VERSION, sha, tree, verify_distribution, PLUGIN

WORKFLOW = ".github/workflows/release-check.yml"
RUNNERS = {"ubuntu-latest": ("Linux", "X64"), "macos-latest": ("macOS", "ARM64"),
           "windows-latest": ("Windows", "X64")}
TESTS = {"Verify sources", "Release tests", "Answer delivery", "Installer tests", "Suggestion submission",
         "Suggestion handoff", "Build distribution", "Review tests", "Verify archive",
         "History archive tests", "Policy tests", "Stable update recovery", "Record verified package",
         "Automatic updates", "In-flight submissions"}


def receipt_name(label, attempt, digest):
    return f"checked-{label}-py312-node24-{attempt}-{digest}"


def matrix_passed(jobs, commit, *, main=False):
    """A successful/skipped aggregate alone is not proof of all three platforms."""
    for label in RUNNERS:
        matches = [job for job in jobs if job["name"] == f"verify ({label})"]
        if len(matches) != 1:
            return False
        job = matches[0]
        if (job["conclusion"] != "success" or job["head_sha"] != commit
                or label not in job["labels"] or not job["runner_id"]):
            return False
        required = set(TESTS)
        if label == "ubuntu-latest":
            required.update({"Workspace browser tests", "Update and submission browser tests"})
        if main:
            required.add("Upload main receipt")
        passed = {step["name"] for step in job["steps"] if step["conclusion"] == "success"}
        if not required <= passed:
            return False
    return True


def checked_artifact(item, repo, commit, digest, read):
    if not 0 < item["size_in_bytes"] <= 65536 or not isinstance(item["id"], int):
        return False
    raw = read(repo, item["id"])
    if len(raw) != item["size_in_bytes"] or "sha256:" + sha(raw) != item["digest"]:
        return False
    with zipfile.ZipFile(BytesIO(raw)) as archive:
        if archive.namelist() != ["verification.json"] or archive.infolist()[0].file_size > 4096:
            return False
        record = json.loads(archive.read("verification.json"))
    label = record["label"]
    return (label in RUNNERS and item["name"] == receipt_name(label, 1, digest)
            and record["sha256"] == digest and record["commit"] == commit
            and record["image"] and record["os"] and record["python"].startswith("3.12.")
            and record["node"].startswith("v24.") and record["platform"] == list(RUNNERS[label]))


def reusable(run, jobs, artifacts, repo, commit, digest, now, read):
    if (run["event"] != "push" or run["head_branch"] != "main" or run["head_sha"] != commit
            or run["path"] != WORKFLOW or run["conclusion"] != "success" or run["status"] != "completed"
            or run["head_repository"]["full_name"] != repo or run["repository"]["full_name"] != repo
            or run["run_attempt"] != 1):
        return False
    age = now - datetime.fromisoformat(run["created_at"].replace('Z', '+00:00'))
    if not timedelta() <= age <= timedelta(hours=24) or not matrix_passed(jobs, commit, main=True):
        return False
    expected = {receipt_name(label, 1, digest) for label in RUNNERS}
    valid = len(artifacts) == len(expected) and expected == {
        item["name"] for item in artifacts
        if item["expired"] is False and item["size_in_bytes"] > 0
        and re.fullmatch(r"sha256:[a-f0-9]{64}", item.get("digest") or "")
        and item["workflow_run"]["id"] == run["id"] and item["workflow_run"]["head_sha"] == commit
    }
    return valid and all(checked_artifact(item, repo, commit, digest, read) for item in artifacts)


def download(repo, artifact):
    return subprocess.run(["gh", "api", f"repos/{repo}/actions/artifacts/{artifact}/zip"],
                          check=True, capture_output=True, timeout=20).stdout


def api(repo, endpoint):
    result = subprocess.run(["gh", "api", f"repos/{repo}/actions/{endpoint}"], check=True,
                            capture_output=True, timeout=20)
    return json.loads(result.stdout)


def records(repo, run_id, key):
    body = api(repo, f"runs/{run_id}/{key}?per_page=100")
    if len(body[key]) != body["total_count"]:
        raise ValueError("incomplete API response")
    return body[key]


def trusted_main(repo, commit, digest):
    runs = api(repo, f"workflows/release-check.yml/runs?branch=main&event=push&head_sha={commit}&per_page=1")
    run = runs["workflow_runs"][0]
    if reusable(run, records(repo, run["id"], "jobs"), records(repo, run["id"], "artifacts"),
                repo, commit, digest, datetime.now(timezone.utc), download):
        return str(run["id"])
    return ""


def output(key, value):
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
        print(f"{key}={value}", file=f)


def main():
    args = argparse.ArgumentParser()
    args.add_argument("action", choices=("record", "resolve", "gate"))
    args.add_argument("--label", choices=RUNNERS)
    opts = args.parse_args()
    env = os.environ
    repo, commit = env["GITHUB_REPOSITORY"], env["GITHUB_SHA"]
    tag = env["GITHUB_REF"] == f"refs/tags/v{VERSION}" and env["GITHUB_EVENT_NAME"] == "push"
    if opts.action == "gate":
        source = env.get("REUSE_RUN", "")
        if tag and source.isdecimal() and env["VERIFY_RESULT"] == "skipped" and env["PROOF_RESULT"] == "success":
            print("Verified tag via main run", source, commit)
            return
        if (tag and env["PROOF_RESULT"] != "success") or env["PROOF_RESULT"] == "failure":
            raise SystemExit("Tag verification failed")
        if env["VERIFY_RESULT"] != "success" or not matrix_passed(
                records(repo, env["GITHUB_RUN_ID"], "jobs"), env.get("PR_HEAD") or commit,
                main=env["GITHUB_REF"] == "refs/heads/main" and env["GITHUB_EVENT_NAME"] == "push"):
            raise SystemExit("All three OS checks must actually pass")
        print("Full distribution matrix verified", commit)
        return

    archive = ROOT / "dist" / f"docpin-{VERSION}.zip"
    # A tag may reuse OS receipts only after its own documentation and ZIP agree.
    digest = verify_distribution(tree(PLUGIN), archive)
    if opts.action == "record":
        if (tuple(sys.version_info[:2]) != (3, 12)
                or subprocess.check_output(["node", "--version"], text=True).split(".")[0] != "v24"
                or (env["RUNNER_OS"], env["RUNNER_ARCH"]) != RUNNERS[opts.label]
                or env["CHECK_HOST"] != "github-hosted"):
            raise SystemExit("Unexpected verification environment")
        name = receipt_name(opts.label, env["GITHUB_RUN_ATTEMPT"], digest)
        report = {"sha256": digest, "commit": commit, "label": opts.label,
                  "platform": RUNNERS[opts.label],
                  "image": env.get("ImageVersion"), "os": env.get("ImageOS"),
                  "python": sys.version, "node": subprocess.check_output(["node","--version"], text=True).strip()}
        (ROOT / "dist" / "verification.json").write_text(json.dumps(report), encoding="utf-8")
        output("name", name)
        print(name)
        return
    if not tag:
        raise SystemExit("Unexpected release tag")
    try:
        source = trusted_main(repo, commit, digest)
    except (OSError, ValueError, IndexError, TypeError, AttributeError, KeyError,
            zipfile.BadZipFile, RuntimeError, subprocess.SubprocessError) as exc:
        print("No eligible main receipt:", type(exc).__name__)
        source = ""
    print("Main receipt: " + (source or "full matrix required"))
    output("source", source)


if __name__ == "__main__":
    main()
