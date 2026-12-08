"""Prepare the installer-only 0.1.44 candidate from reviewed bytes and the v0.1.43 inventory."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from verify_release import PLUGIN, ROOT, VERSION, canonical, safe_name, sha, tree, validate, verify_archive


PARENT_COMMIT = "3188046667e0c900a3f49d4b83b6eab532518efd"
PARENT_INVENTORY = "a94945d831e26101d8d0903ca72d6a6d546ea94d4d287980a842db74bf141ae1"
PARENT_RUNTIME = "c161db2d80faba9699f958a4819d875150c45dada4591e6e1f3f38458fb7fabf"
PARENT_MARKER = "a89134a874ff8a5af1183161278f6bc5f0a37a62eaf9054f775b9b2e151cec25"
MARKER = "app/paper_agent/history_release.json"
MANIFEST = "docpin-release.json"


def pretty(value):
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def read_parent(inventory_path):
    if inventory_path is None:
        raw = subprocess.check_output(["git", "show", PARENT_COMMIT + ":release-inventory.json"], cwd=ROOT)
    else:
        raw = inventory_path.read_bytes()
    if sha(raw) != PARENT_INVENTORY:
        raise ValueError("Expected the exact v0.1.43 distribution inventory")
    return json.loads(raw)


def history_paths(authority):
    source = ast.parse(authority)
    names, = [ast.literal_eval(item.value) for item in source.body
              if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)
              and item.target.id == "CUTOVER_RUNTIME_FILES"]
    if not isinstance(names, tuple) or len(names) != len(set(names)):
        raise ValueError("Invalid qualified History file list")
    for name in names:
        safe_name(name)
    return names


def check_history(files):
    if sha(files[MARKER]) != PARENT_MARKER:
        raise ValueError("The qualified v0.1.43 History marker changed")
    digest = hashlib.sha256()
    for name in history_paths(files["app/paper_agent/history_authority.py"]):
        digest.update(name.encode("ascii") + b"\0" + hashlib.sha256(files["app/" + name]).digest())
    if digest.hexdigest() != PARENT_RUNTIME:
        raise ValueError("History runtime changed; this installer-only release cannot qualify it")


def prepare(files, parent):
    if VERSION != "0.1.44" or parent["version"] != "0.1.43":
        raise ValueError("This preparation is for the v0.1.43 to v0.1.44 installer release")
    if removed := sorted(parent["files"].keys() - files.keys()):
        raise ValueError(f"Installer update unexpectedly removes package files: {removed}")
    if any("__pycache__" in name.split("/") or name.endswith((".pyc", ".DS_Store")) for name in files):
        raise ValueError("Generated local files in the package checkout")
    check_history(files)
    for name in ("plugin.json", "app/package.json"):
        old = {**json.loads(files[name]), "version": parent["version"]}
        if sha(pretty(old)) != parent["files"][name]:
            raise ValueError(f"Only the version may change in {name} for this setup release")
    # Generate both records from the same captured bytes. A prior generated manifest
    # is not an input to its own replacement.
    sources = {name: data for name, data in files.items() if name != MANIFEST}
    hashes = {name: sha(data) for name, data in sources.items()}
    payload = {name[4:]: digest for name, digest in hashes.items() if name.startswith("app/")}
    parent_payload = {name[4:]: digest for name, digest in parent["files"].items()
                      if name.startswith("app/")}
    parent_release = {**json.loads(files[MANIFEST]), "version": parent["version"],
                      "files": parent_payload, "payload_sha256": parent["payload_sha256"]}
    if sha(pretty(parent_release)) != parent["files"][MANIFEST]:
        raise ValueError("The release metadata contract differs from v0.1.43")
    release = {**parent_release, "version": VERSION, "files": payload, "payload_sha256": sha(canonical(payload))}
    packed = {**sources, MANIFEST: pretty(release)}
    inventory = {**parent, "version": VERSION, "payload_sha256": release["payload_sha256"],
                 "files": {**hashes, MANIFEST: sha(packed[MANIFEST])}}
    validate(packed, inventory)
    before = parent["files"]
    changes = {name: {"before": before.get(name), "after": hashes.get(name)}
               for name in sorted(before.keys() | hashes.keys())
               if name != MANIFEST and before.get(name) != hashes.get(name)}
    tools = ("build_release.py", "verify_release.py", "prepare_setup_release.py")
    checks = {ROOT / ".github/workflows/release-check.yml", ROOT / "tools/check_foundation_archive.py",
              ROOT / "tools/test_history_restart_reconciliation.py", ROOT / "tools/test_suggestion_submit.py",
              ROOT / "tools/test_suggestion_handoff.py", ROOT / "tools/test_release.py"}
    checks.update((ROOT / "tools").glob("test_first_setup*.py"))
    checks.update((ROOT / "tools").glob("test_foundation_*.py"))
    checks.add(ROOT / "tools/test_foundation_relation_boundaries.mjs")
    plan = {"version": VERSION, "parent_inventory_sha256": PARENT_INVENTORY,
            "source_sha256": sha(canonical(hashes)), "changes": changes,
            "tool_sha256": {name: sha((ROOT / "tools" / name).read_bytes()) for name in tools},
            "check_sha256": {path.relative_to(ROOT).as_posix(): sha(path.read_bytes()) for path in sorted(checks)}}
    return plan, packed, pretty(inventory)


def write_new(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(raw)


def seal(plan_path, expected_sha256, destination, plan, files, inventory):
    reviewed = plan_path.read_bytes()
    if sha(reviewed) != expected_sha256:
        raise ValueError("The reviewed plan checksum changed")
    if json.loads(reviewed) != plan:
        raise ValueError("The current candidate differs from the reviewed plan")
    if destination.exists():
        raise FileExistsError("Output already exists")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".docpin-setup-release-", dir=destination.parent) as tmp:
        stage = Path(tmp)
        for name, raw in files.items():
            path = stage / "plugins/docpin" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        (stage / "release-inventory.json").write_bytes(inventory)
        shutil.copyfile(ROOT / "LICENSE", stage / "LICENSE")
        (stage / "tools").mkdir()
        for name in ("build_release.py", "verify_release.py"):
            code = (ROOT / "tools" / name).read_bytes()
            if sha(code) != plan["tool_sha256"][name]:
                raise ValueError(f"Packaging tool changed after review: {name}")
            (stage / "tools" / name).write_bytes(code)
        # Reuse the published builder and independently check its ZIP and sidecars.
        subprocess.run([sys.executable, "-B", str(stage / "tools/build_release.py")],
                       cwd=stage, stdout=subprocess.DEVNULL, check=True)
        dist = stage / "dist"
        archive = dist / f"docpin-{VERSION}.zip"
        verify_archive(archive, files)
        if (dist / f"docpin-{VERSION}.inventory.json").read_bytes() != inventory:
            raise ValueError("Distributed inventory disagreement")
        archive_sha256 = sha(archive.read_bytes())
        checksum = f"{archive_sha256}  {archive.name}\n".encode()
        if archive.with_suffix(".zip.sha256").read_bytes() != checksum:
            raise ValueError("Distributed archive checksum disagreement")
        (dist / MANIFEST).write_bytes(files[MANIFEST])
        (dist / "reviewed-plan.json").write_bytes(reviewed)
        if destination.exists():
            raise FileExistsError("Output already exists")
        dist.rename(destination)
    return {"archive": str(destination / archive.name), "sha256": archive_sha256,
            "payload_sha256": json.loads(inventory)["payload_sha256"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parent-inventory", type=Path,
                        help="Exact distributed v0.1.43 inventory, for checkouts without the parent commit")
    commands = parser.add_subparsers(dest="action", required=True)
    freeze = commands.add_parser("plan", help="Write a new product change list for review")
    freeze.add_argument("destination", type=Path)
    candidate = commands.add_parser("seal", help="Use the reviewed plan to build in a fresh directory")
    candidate.add_argument("plan", type=Path)
    candidate.add_argument("destination", type=Path)
    candidate.add_argument("--plan-sha256", required=True, help="Checksum of the independently reviewed plan")
    args = parser.parse_args()
    destination = args.destination.resolve()
    if destination.is_relative_to(PLUGIN.resolve()):
        parser.error("Keep review and distribution output outside the plugin")
    plan, files, inventory = prepare(tree(PLUGIN), read_parent(args.parent_inventory))
    if args.action == "plan":
        raw = pretty(plan)
        write_new(destination, raw)
        print(json.dumps({"plan_sha256": sha(raw), "changes": sorted(plan["changes"])}))
    else:
        print(json.dumps(seal(args.plan, args.plan_sha256, destination, plan, files, inventory)))


if __name__ == "__main__":
    main()
