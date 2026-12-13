"""Bind two independently reviewed native recovery reports to one distribution.

No native result is synthesized by CI. A maintainer must check the original
runner identities and digests before recording the reviewed reports in Git.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import re

from stable_upgrade_qa import FIRST, NEXT, LAST, TAGS, test_sources
from stable_research import Research, require, sha, paper
from verify_release import ROOT, VERSION, PLUGIN, tree, validate, verify_distribution

SYSTEMS = {"Darwin": "arm64", "Windows": "amd64"}
EVENTS = (
    "mirror_" + FIRST, "tag_install", "enrolled", "mirror_" + NEXT, "offer", "without_approval", "busy_guard",
    "offer", "normal", "mirror_" + LAST, "offer", "interrupted", "reopened", "reset", "offer", "interrupted",
    "restored", "offer", "offline_guard", "offer", "awaiting_start", "confirmed", "restart", "zip_enrolled", "cleanup",
)
RECORD = ROOT / "docs/evaluation" / f"stable-{VERSION}.json"


def hex_value(text, size=64):
    return isinstance(text, str) and re.fullmatch("[a-f0-9]{" + str(size) + "}", text) is not None


def check_report(report: dict, os_name: str, digest: str):
    require(report["os"] == os_name and report["arch"] == SYSTEMS[os_name] and report["schema"] == 1,
            "Wrong test platform")
    require(report["version"] == VERSION and report["zip_sha256"] == digest and hex_value(digest)
            and report["script_sha256"] == test_sources(), "Test package or QA scripts changed")
    require(report["release_ref"] == "local mirror" and report["data"] == "synthetic Quick over HTTP"
            and report["model_calls"] is False and all(report[k] for k in ("os_release", "codex", "git", "docker")),
            "Missing native test context")
    events = report["observations"]
    require(tuple(v["phase"] for v in events) == EVENTS, "Expected both interruption and recovery paths")
    times = [datetime.fromisoformat(v) for v in [report["started"], *[e["at"] for e in events], report["finished"]]]
    require(all(t.tzinfo for t in times) and times == sorted(times) and times[0] < times[-1], "Bad observation times")
    for version in TAGS:
        mirror = next(e for e in events if e["phase"] == "mirror_" + version)
        require(mirror["commit"] == TAGS[version][0], "Wrong release commit")
    rows = {e["phase"]: e for e in events}
    initial = rows["tag_install"]
    require(initial["plugin_version"] == initial["installed"] == FIRST and initial["zip_sha256"] == TAGS[FIRST][1]
            and rows["enrolled"]["plugin_version"] == rows["enrolled"]["running_version"] == FIRST
            and rows["without_approval"]["running_version"] == FIRST, "Unexpected enrollment or early app switch")
    guard = rows["offline_guard"]
    require(rows["without_approval"]["wrong_token_rejected"] is True and guard["installed"] == NEXT
            and guard["running_version"] is None and guard["outbox_unchanged"] is True
            and guard["pointer_unchanged"] is True, "Approval or pending result guard missing")
    expected = [(NEXT, FIRST, FIRST)] * 2 + [(LAST, NEXT, NEXT)] * 2 + [(LAST, NEXT, None)] * 2
    for offer, (plugin, app, running) in zip([e for e in events if e["phase"] == "offer"], expected, strict=True):
        require(offer["plugin_version"] == plugin and offer["installed"] == app and offer["running_version"] == running
                and offer["zip_sha256"] == TAGS[plugin][1], "Update changed app before approval")
    for event in events:
        if event["phase"] == "interrupted":
            require(event["update_exit"] == 73 and event["journal"] == "prepared" and event["pending"] is True
                    and event["installed"] == LAST and event["running_version"] is None, "Wrong crash point")
    ref = rows["busy_guard"]["data"]
    require(ref["answer_sha256"] == sha(Research.ANSWER.encode()) and ref["pdf_sha256"] == sha(paper())
            and ref["reclaimable"] is False and ref["shared_pdf"] is True
            and all(hex_value(ref[k]) for k in ("settings_sha256", "archive_sha256", "pi_pin_sha256"))
            and ref["request_id"] and ref["source"] and ref["research_scope"], "Invalid synthetic readback")
    for phase, plugin, running in (("busy_guard", NEXT, FIRST), ("normal", NEXT, NEXT), ("reopened", LAST, LAST),
                                   ("reset", LAST, NEXT), ("restored", LAST, NEXT), ("confirmed", LAST, LAST),
                                   ("restart", LAST, LAST)):
        item = rows[phase]
        require(item["plugin_version"] == plugin and item["running_version"] == item["installed"] == running
                and item["data"] == ref and hex_value(item["instance"], 32), "Mismatched app or data at " + phase)
    require(rows["enrolled"]["instance"] == rows["busy_guard"]["instance"] and
            len({item["instance"] for item in events if "instance" in item}) == 7, "Expected distinct live restarts")
    require(rows["restart"]["followup"] and rows["restart"]["followup"] != ref["request_id"]
            and rows["awaiting_start"]["running_version"] is None and rows["awaiting_start"]["installed"] == LAST
            and rows["zip_enrolled"]["plugin_version"] == rows["zip_enrolled"]["installed"] == LAST
            and rows["zip_enrolled"]["running_version"] is None and rows["cleanup"]["stopped"] is True,
            "Missing stopped-app, follow-up or cleanup check")


def native_report_bytes(report: dict, system: str) -> bytes:
    # The native runner writes json.dump through a text stream. Hash the
    # original bytes on any verifier, including Linux tag CI.
    text = json.dumps(report, sort_keys=True, indent=2)
    return (text.replace("\n", "\r\n") if system == "Windows" else text).encode("utf-8")


def verify_record(data: dict, digest: str):
    require(set(data) == set(SYSTEMS), "Both native OS reports are required")
    for system, item in data.items():
        report = item["report"]
        require(sha(native_report_bytes(report, system)) == item["sha256"],
                "Reviewed native report bytes changed")
        check_report(report, system, digest)


def verified_zip(archive: Path):
    files = tree(PLUGIN)
    validate(files, json.loads((ROOT / "release-inventory.json").read_bytes()))
    return verify_distribution(files, archive)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["verify", "record"])
    parser.add_argument("--archive", required=True, type=Path)
    for os_name in ("macos", "windows"):
        parser.add_argument("--" + os_name, nargs=2, metavar=("REPORT", "REVIEWED_SHA256"))
    args = parser.parse_args()
    digest = verified_zip(args.archive)
    if args.action == "record":
        if not args.macos or not args.windows:
            parser.error("Both --macos and --windows require a path and independently reviewed SHA-256")
        data = {}
        for system, (path, expected) in zip(SYSTEMS, (args.macos, args.windows), strict=True):
            contents = Path(path).read_bytes()
            require(sha(contents) == expected, "Not the reviewed native report")
            data[system] = {"sha256": expected, "report": json.loads(contents)}
        verify_record(data, digest)
        with RECORD.open("x", encoding="utf-8", newline="\n") as output:
            json.dump(data, output, sort_keys=True, indent=2)
            output.write("\n")
    if not RECORD.is_file():
        parser.error(f"Missing {RECORD.name}: two native runs must be reviewed before tagging")
    verify_record(json.loads(RECORD.read_bytes()), digest)
    print("Native recovery evidence verified:", VERSION, digest)


if __name__ == "__main__":
    main()
