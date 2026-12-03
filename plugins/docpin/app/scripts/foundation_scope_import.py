"""Recover a historical Foundation's source pointers for a new scope review."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from paper_agent.history_foundations import archived_accepted_entry
from scripts.foundation_recovery_import import (
    HASH, NODE, POLICY, STAGED_LIMIT, UUID, checked_journal, digest, directory,
    matches, read_json, require,
)


def _path(sources_dir, scope, candidate_id, input_hash):
    require(matches(UUID, scope) and matches(NODE, candidate_id) and matches(HASH, input_hash),
            "Invalid research scope, candidate or assessment hash.")
    return Path(sources_dir) / ".foundation-scope-imports" / (digest([scope, candidate_id, input_hash]) + ".json")


def read_staged_scope_continuity(sources_dir, scope, candidate_id, input_hash):
    """Only local, owner-staged hints with this exact request identity can be read."""
    try:
        target = _path(sources_dir, scope, candidate_id, input_hash)
        directory(target.parent, private=True)
        saved = read_json(target, limit=STAGED_LIMIT, private=True)
        record = saved["record"]
        if (saved["sha256"] != digest(record) or record["schema"] != 1
                or record["assessment"] != input_hash or record["candidate"] != candidate_id
                or not matches(HASH, record["journal_sha256"])):
            return None
        return archived_accepted_entry(record["prior"], scope=scope, candidate_id=candidate_id)
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
        return None


def stage(data_dir, prior, prior_sha256, candidate_id, input_hash):
    data_dir = Path(data_dir)
    sources = data_dir / "sources"
    directory(data_dir)
    directory(sources)
    scope = read_json(data_dir / "state.json").get("research_scope_id")
    target = _path(sources, scope, candidate_id, input_hash)
    live = read_json(sources / "history.foundations.json")
    checked_journal(live, scope)
    require(candidate_id in live.get("entries", {}), "This research has no assessment for the candidate.")
    require(matches(HASH, prior_sha256), "An exact historical journal SHA-256 is required.")
    historical = read_json(Path(prior), sha=prior_sha256)
    checked_journal(historical, scope)
    entry = archived_accepted_entry(historical, scope=scope, candidate_id=candidate_id)
    require(entry is not None, "The selected journal does not contain a valid historical approval.")
    # Validate the native journal first. Keep just this entry for navigation;
    # unrelated papers, pending jobs and their evidence never enter the new input.
    reduced = {"scope": scope, "policy": POLICY, "version": historical["version"],
               "calls": historical["calls"], "entries": {candidate_id: entry}}
    record = {"schema": 1, "candidate": candidate_id, "assessment": input_hash,
              "journal_sha256": prior_sha256, "prior": reduced}
    encoded = json.dumps({"record": record, "sha256": digest(record)},
                         ensure_ascii=True, separators=(",", ":")).encode()
    require(len(encoded) <= STAGED_LIMIT, "The candidate exceeds the import size limit.")
    target.parent.mkdir(mode=0o700, exist_ok=True)
    directory(target.parent, private=True)
    fd, temp = tempfile.mkstemp(dir=target.parent, prefix=".scope-import-")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(encoded)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, target)
    finally:
        Path(temp).unlink(missing_ok=True)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--prior", required=True, type=Path)
    parser.add_argument("--prior-sha256", required=True)
    parser.add_argument("--candidate-id", required=True)
    parser.add_argument("--input-hash", required=True)
    args = parser.parse_args()
    try:
        stage(**vars(args))
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError) as error:
        parser.exit(1, f"Could not import the source pointers: {error}\n")
    print("Historical source pointers are available for the requested assessment.")


if __name__ == "__main__":
    main()
