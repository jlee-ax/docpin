"""Stage a displaced Foundation draft from two owner-selected local journal snapshots.

The operator must verify that the snapshots are successive records from the
same uninterrupted installation and research. File hashes verify the selected
bytes; they cannot distinguish histories that forked from the same backup.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

POLICY = "source-reviewed-foundations-v2"
JOURNAL_LIMIT = 16 << 20
STAGED_LIMIT = 1 << 20
HASH = re.compile(r"[0-9a-f]{64}")
NODE = re.compile(r"kg-[0-9a-f]{16}")
UUID = re.compile(r"[0-9a-f]{32}")
OLD_JOB_FIELDS = {"lease_id", "scope_id", "boot", "status", "expires", "config", "packets",
                  "inputs", "spent", "dispatched", "input_hash", "started"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def matches(pattern, text):
    return isinstance(text, str) and pattern.fullmatch(text) is not None


def digest(value):
    raw = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def counter(value, maximum=None):
    require(type(value) is int and value >= 0 and (maximum is None or value <= maximum),
            "Invalid dispatch counter.")
    return value


def windows_owner(handle):
    """Check an open Windows file handle against the current token user or default owner."""
    import ctypes as c
    advapi = c.windll.advapi32
    owner, descriptor = c.c_void_p(), c.c_void_p()
    if advapi.GetSecurityInfo(c.c_void_p(handle), 1, 1, c.byref(owner), None, None, None, c.byref(descriptor)):
        return False
    try:
        token = c.c_void_p(-4)  # Current process token (Windows 8+).
        for info_class in (1, 4):  # TokenUser, TokenOwner; both start with a SID pointer.
            length = c.c_ulong()
            advapi.GetTokenInformation(token, info_class, None, 0, c.byref(length))
            if 0 < length.value <= 65536:
                buf = c.create_string_buffer(length.value)
                if (advapi.GetTokenInformation(token, info_class, buf, length, c.byref(length))
                        and advapi.EqualSid(owner, c.c_void_p.from_buffer(buf))):
                    return True
        return False
    finally:
        c.windll.kernel32.LocalFree(descriptor)


def directory(path, *, private=False):
    metadata = path.lstat()
    require(stat.S_ISDIR(metadata.st_mode) and not getattr(metadata, "st_reparse_tag", 0),
            "Expected an ordinary research directory.")
    if os.name == "nt":
        import ctypes as c
        kernel = c.windll.kernel32
        open_dir = kernel.CreateFileW
        open_dir.restype = c.c_void_p
        # READ_CONTROL, share all, OPEN_EXISTING, no reparse traversal + directory semantics.
        handle = open_dir(c.c_wchar_p(str(path)), 0x20000, 7, None, 3, 0x02200000, None)
        require(handle not in (None, c.c_void_p(-1).value), "Cannot check the research directory owner.")
        try:
            require(windows_owner(handle), "Directory owner does not match this account.")
        finally:
            kernel.CloseHandle(c.c_void_p(handle))
    else:
        require(metadata.st_uid == os.getuid() and not metadata.st_mode & 0o022,
                "Research directory is not under this account's control.")
        if private:
            require(stat.S_IMODE(metadata.st_mode) == 0o700, "Staging directory must be private.")


def read_json(path, *, limit=JOURNAL_LIMIT, sha=None, private=False):
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode) and not getattr(before, "st_reparse_tag", 0),
            "Expected an ordinary file.")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as f:
        metadata = os.fstat(f.fileno())
        require(os.path.samestat(before, metadata) and stat.S_ISREG(metadata.st_mode)
                and metadata.st_nlink == 1 and metadata.st_size <= limit, "Unsafe file identity or size.")
        if os.name == "nt":
            import msvcrt
            require(windows_owner(msvcrt.get_osfhandle(f.fileno())), "File owner does not match this account.")
        else:
            require(metadata.st_uid == os.getuid() and not metadata.st_mode & 0o022,
                    "File is not under this account's control.")
            if private:
                require(stat.S_IMODE(metadata.st_mode) == 0o600, "Staged file must be private.")
        raw = f.read(limit + 1)
    require(len(raw) <= limit, "File exceeds the size limit.")
    if sha is not None:
        require(matches(HASH, sha) and hashlib.sha256(raw).hexdigest() == sha, "Journal SHA-256 mismatch.")
    obj = json.loads(raw)
    require(isinstance(obj, dict), "Expected a JSON object.")
    return obj


def checked_journal(journal, scope):
    require(journal.get("policy") == POLICY and journal.get("scope") == scope, "Research scope or policy changed.")
    counter(journal.get("calls"))
    counter(journal.get("version"))


def checked_entries(journal, inputs):
    entries = journal.get("entries", {})
    known = journal.get("known", {})
    expected = {i: {"input": fingerprint, "status": "failed"} for i, fingerprint in inputs.items()}
    require(isinstance(entries, dict) and isinstance(known, dict)
            and all(entries.get(i) == entry and known.get(i) == inputs[i] for i, entry in expected.items()),
            "An original input or failed assessment has changed.")
    return expected


def checked_job(job, scope, input_hash, candidate_id):
    require(matches(UUID, scope) and matches(HASH, input_hash) and matches(NODE, candidate_id),
            "Invalid recovery identity.")
    require(isinstance(job, dict) and set(job) == OLD_JOB_FIELDS and job["status"] == "failed"
            and job["scope_id"] == scope and job["input_hash"] == input_hash
            and matches(UUID, job["boot"]) and matches(UUID, job["lease_id"])
            and job["dispatched"] == "author" and job["spent"] == {"author": 1}
            and type(job["spent"]["author"]) is int
            and isinstance(job["started"], dict) and set(job["started"]) == {"author"},
            "Expected a retained legacy failure before review, with exactly one author dispatch.")
    for time_value in (job["started"]["author"], job["expires"]):
        require(type(time_value) in (int, float) and math.isfinite(time_value) and time_value > 0,
                "Invalid legacy job timestamp.")
    inputs, packets, config = job["inputs"], job["packets"], job["config"]
    require(isinstance(inputs, dict) and candidate_id in inputs and 1 <= len(inputs) <= 3
            and all(matches(NODE, i) and matches(HASH, v) for i, v in inputs.items()),
            "Invalid original candidate bindings.")
    require(isinstance(config, dict) and set(config) == {"model", "author", "review"}
            and all(isinstance(v, str) and 0 < len(v) <= 100 for v in config.values()),
            "Invalid original model profile.")
    require(isinstance(packets, list) and len(packets) == len(inputs)
            and all(isinstance(p, dict) and isinstance(p.get("id"), str)
                    and isinstance(p.get("evidence"), list) and p["evidence"] for p in packets)
            and {p["id"] for p in packets} == set(inputs)
            and digest([POLICY, scope, config, packets, inputs]) == input_hash,
            "The original passages, profile, or candidate bindings do not match their recorded hash.")
    return inputs


def counter_witness(journal):
    """Keep counters and job identity, never other candidates' passages or proposals."""
    job = journal["job"]
    discovery = journal["discovery"]
    return {"scope": journal["scope"], "cohort": journal["cohort"], "calls": journal["calls"],
            "version": journal["version"], "discovery": {k: discovery.get(k) for k in ("cohort", "status", "spent", "receipt")},
            "job": {"input_hash": job["input_hash"], "inputs_digest": digest(job["inputs"]),
                    "kind": job.get("kind"), "spent": job["spent"]}}


def prove_interval(before, after, job, *, first):
    previous, other = before["job"], after.get("job")
    old_discovery = before["discovery"]
    new_discovery = counter_witness(after)["discovery"]
    require(isinstance(other, dict) and matches(HASH, other.get("input_hash"))
            and other["input_hash"] != job["input_hash"] and other.get("scope_id") == before["scope"]
            and other.get("config") == job["config"] and isinstance(other.get("spent"), dict)
            and isinstance(other.get("inputs"), dict) and other.get("status") in {"active", "deferred", "complete", "failed"},
            "Expected a different retained job under the same research and model profile.")
    for journal, discovery in ((before, old_discovery), (after, new_discovery)):
        require(isinstance(discovery, dict) and matches(HASH, journal.get("cohort"))
                and discovery.get("cohort") == journal["cohort"], "Discovery cohort is missing or inconsistent.")
        counter(discovery.get("spent"), 2)
    if first:
        require(old_discovery.get("status") == "complete" and old_discovery["spent"] >= 1
                and before["calls"] >= old_discovery["spent"] + 1,
                "Original assessment lacks its completed discovery and dispatch.")
    newer_cohort = before["cohort"] != after["cohort"]
    same_job = previous["input_hash"] == other["input_hash"]
    if same_job:
        require(not newer_cohort and previous["inputs_digest"] == digest(other["inputs"])
                and previous.get("kind") == other.get("kind"), "Retained job identity is ambiguous.")
    else:
        require(not other.get("legacy_author_retry"), "Restored job carries earlier dispatch reservations.")
    if not newer_cohort and old_discovery.get("status") == "complete":
        require(old_discovery == new_discovery, "Completed discovery changed within the same cohort.")
    new_scouts = new_discovery["spent"] - (0 if newer_cohort else old_discovery["spent"])
    require(new_scouts >= 0, "Discovery dispatch count decreased.")
    spent = other["spent"]
    if other.get("kind") == "discovery":
        require((newer_cohort or same_job) and other.get("cohort") == after["cohort"] and set(spent) == {"scout"}
                and counter(spent["scout"], 2) == new_discovery["spent"], "Unbound discovery dispatch count.")
        attributable = new_scouts
    else:
        require("kind" not in other and 1 <= len(other["inputs"]) <= 3
                and all(matches(NODE, i) and matches(HASH, v) for i, v in other["inputs"].items())
                and not job["inputs"].keys() & other["inputs"].keys(), "Candidate overlaps the displaced assessment.")
        require(new_discovery.get("status") == "complete" and new_discovery["spent"] >= 1
                and not (set(spent) - {"author", "review"}), "Unrecognized assessment dispatches.")
        authors, reviews = counter(spent.get("author", 0), 2), counter(spent.get("review", 0), 2)
        require(not reviews or authors > 0, "Review has no author dispatch.")
        if same_job:
            # Only new phase reservations count. Reservations from before this
            # interval cannot explain a hidden dispatch for the target.
            authors -= counter(previous["spent"].get("author", 0), 2)
            reviews -= counter(previous["spent"].get("review", 0), 2)
            require(authors >= 0 and reviews >= 0, "Retained phase dispatch count decreased.")
        attributable = new_scouts + authors + reviews
    delta = after["calls"] - before["calls"]
    version_delta = after["version"] - before["version"]
    require((not first or version_delta > 0) and version_delta >= delta and delta == attributable,
            "The dispatch counter does not establish an unused author attempt.")


def stage_path(sources_dir, input_hash):
    require(matches(HASH, input_hash), "Invalid job hash.")
    sources = Path(sources_dir)
    require(sources.name == "sources", "Expected the installation's sources directory.")
    # This directory stays with the local installation when a research capsule is switched or exported.
    return sources.parent / ".foundation-recovery" / (input_hash + ".json")


def check_live(live, witness, scope, job):
    checked_journal(live, scope)
    require(witness["scope"] == scope, "Counter witness belongs to a different research scope.")
    checked_entries(live, job["inputs"])
    prove_interval(witness, live, job, first=False)
    spent = live.get("legacy_author_spent", {})
    require(isinstance(spent, dict) and all(digest([i, f]) not in spent for i, f in job["inputs"].items()),
            "The retained attempt has already been spent.")


def read_staged_recovery(sources_dir, scope_id, input_hash, candidate_id, *, current_state=None):
    try:
        directory(Path(sources_dir))
        target = stage_path(sources_dir, input_hash)
        directory(Path(sources_dir).parent)
        directory(target.parent, private=True)
        snapshot = read_json(target, limit=STAGED_LIMIT, private=True)
        require(set(snapshot) == {"scope", "job", "entries", "witness", "witness_sha256"}
                and snapshot["scope"] == scope_id,
                "Staged research scope does not match.")
        inputs = checked_job(snapshot["job"], scope_id, input_hash, candidate_id)
        require(snapshot["entries"] == {i: {"input": value, "status": "failed"} for i, value in inputs.items()},
                "Staged entries do not match.")
        witness = snapshot.pop("witness")
        require(snapshot.pop("witness_sha256") == digest([scope_id, input_hash, witness]),
                "Staged counter witness is damaged.")
        live = read_json(Path(sources_dir) / "history.foundations.json") if current_state is None else current_state
        check_live(live, witness, scope_id, snapshot["job"])
        return snapshot
    except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError):
        return None


def stage(data_dir, prior, prior_sha256, displaced, displaced_sha256, candidate_id, input_hash):
    data_dir = Path(data_dir)
    sources = data_dir / "sources"
    directory(data_dir)
    directory(sources)
    current_scope = read_json(data_dir / "state.json").get("research_scope_id")
    old = read_json(Path(prior), sha=prior_sha256)
    later = read_json(Path(displaced), sha=displaced_sha256)
    live = read_json(sources / "history.foundations.json")
    for journal in (old, later, live):
        checked_journal(journal, current_scope)
    job = old.get("job")
    inputs = checked_job(job, current_scope, input_hash, candidate_id)
    entries = checked_entries(old, inputs)
    checked_entries(later, inputs)
    prove_interval(counter_witness(old), later, job, first=True)
    witness = counter_witness(later)
    check_live(live, witness, current_scope, job)
    snapshot = {"scope": current_scope, "job": job, "entries": entries}
    raw = json.dumps({**snapshot, "witness": witness, "witness_sha256": digest([current_scope, input_hash, witness])},
                     ensure_ascii=True, separators=(",", ":")).encode()
    require(len(raw) <= STAGED_LIMIT, "Staged snapshot exceeds its size limit.")
    target = stage_path(sources, input_hash)
    target.parent.mkdir(mode=0o700, exist_ok=True)
    directory(target.parent, private=True)
    fd, name = tempfile.mkstemp(dir=target.parent, prefix=".foundation-import-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(name, target)
        except FileExistsError:
            if read_staged_recovery(sources, current_scope, input_hash, candidate_id) != snapshot:
                raise ValueError("A different or unreadable record already occupies that staging slot.") from None
    finally:
        os.unlink(name)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--prior", required=True, type=Path)
    parser.add_argument("--prior-sha256", required=True)
    parser.add_argument("--displaced", required=True, type=Path)
    parser.add_argument("--displaced-sha256", required=True)
    parser.add_argument("--candidate-id", required=True)
    parser.add_argument("--input-hash", required=True)
    args = parser.parse_args()
    try:
        path = stage(**vars(args))
    except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError) as error:
        parser.exit(1, f"Could not stage the Foundation recovery: {error}\n")
    print(f"Staged {path.name}. The original job still requires an authorized retry request.")


if __name__ == "__main__":
    main()
