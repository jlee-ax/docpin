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

from release_docs import LOCALES
from verify_release import ROOT, VERSION, sha, tree, verify_distribution, PLUGIN

WORKFLOW = ".github/workflows/release-check.yml"
RUNNERS = {"ubuntu-latest": ("Linux", "X64"), "macos-latest": ("macOS", "ARM64"),
           "windows-latest": ("Windows", "X64")}
TESTS = {"Verify sources", "Release tests", "Answer delivery", "Installer tests", "Suggestion submission",
         "Suggestion handoff", "Build distribution", "Review tests", "Verify archive",
         "History archive tests", "Policy tests", "Stable update recovery", "Record verified package",
         "Automatic updates", "In-flight submissions"}


# Only reader-facing files outside the package. In particular, skills, CI and
# native release evidence under docs/evaluation are not documentation changes.
GUIDES = {
    f"{name}{locale}.md".encode()
    for name in ("README", "CHANGELOG", "PRIVACY", "SECURITY", "THIRD_PARTY_NOTICES",
                 "docs/INSTALL", "docs/MANAGEMENT", "docs/SCREENSHOTS", "docs/TROUBLESHOOTING",
                 "docs/VALIDATION", "docs/license", "docs/evaluation/citation-audit",
                 "docs/evaluation/installation", "docs/evaluation/research-cases",
                 "docs/evaluation/writing-time")
    for locale in LOCALES
}
MEDIA = re.compile(rb"docs/(?:images/(?:badges/)?|evaluation/images/|media/(?:research-examples/)?)"
                   rb"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\.(?:png|jpg|jpeg|webp|svg|gif|avif)")


def documentation_diff(raw):
    # --raw -z --no-renames reports both sides of a move, without path quoting.
    fields = raw.split(b"\0")
    if len(fields) < 3 or len(fields) % 2 != 1 or fields[-1]:
        return False
    for meta, path in zip(fields[::2], fields[1::2]):
        if not re.fullmatch(rb":(?:100644 100644|000000 100644|100644 000000) [0-9a-f]+ [0-9a-f]+ [AMD]", meta):
            return False
        if path not in GUIDES and not MEDIA.fullmatch(path):
            return False
    return True


def documentation_only(env):
    """Compare the exact CI tree against the event base, or require all OSes."""
    def git(*args):
        # A partial checkout must not fetch missing objects during classification.
        return subprocess.check_output(["git", *args], cwd=ROOT, timeout=30,
                                       env=dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL=""))

    try:
        commit, ref, event = env["GITHUB_SHA"], env["GITHUB_REF"], env["GITHUB_EVENT_NAME"]
        with open(env["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
            payload = json.load(f)
        if not re.fullmatch("[0-9a-f]{40}", commit) or git("rev-parse", "HEAD").strip() != commit.encode():
            return False
        if event == "pull_request" and re.fullmatch(r"refs/pull/[0-9]+/merge", ref):
            pr = payload["pull_request"]
            base = pr["base"]["sha"]
            if (pr["base"]["ref"] != "main" or
                    git("show", "-s", "--format=%P", "HEAD").decode().split() != [base, pr["head"]["sha"]]):
                return False
        elif event == "push" and ref == "refs/heads/main":
            base = payload["before"]
            if (payload["after"] != commit or payload["forced"] is not False or
                    not re.fullmatch("[0-9a-f]{40}", base) or base == "0" * 40):
                return False
            git("merge-base", "--is-ancestor", base, commit)
        else:
            return False
        return documentation_diff(git("diff-tree", "-r", "--raw", "-z", "--no-commit-id",
                                      "--no-renames", "--ignore-submodules=none", base, commit, "--"))
    except (OSError, KeyError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        print("Cannot establish documentation scope:", type(exc).__name__)
        return False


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
    args.add_argument("action", choices=("scope", "record", "resolve", "gate"))
    args.add_argument("--label", choices=RUNNERS)
    opts = args.parse_args()
    env = os.environ
    repo, commit = env["GITHUB_REPOSITORY"], env["GITHUB_SHA"]
    tag = env["GITHUB_REF"] == f"refs/tags/v{VERSION}" and env["GITHUB_EVENT_NAME"] == "push"
    if opts.action == "scope":
        docs = documentation_only(env)
        output("docs_sha", commit if docs else "")
        print("Documentation only" if docs else "Full distribution checks required", commit)
        return
    if opts.action == "gate":
        source = env.get("REUSE_RUN", "")
        if (env["VERIFY_RESULT"] == "skipped" and env["PROOF_RESULT"] == "skipped" and not source
                and env.get("SCOPE_RESULT") == "success" and env.get("DOCS_SHA") == commit
                and documentation_only(env)):
            subprocess.run([sys.executable, "-B", "tools/verify_release.py"], cwd=ROOT, check=True)
            print("Documentation verified; no OS receipts issued", commit)
            return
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
