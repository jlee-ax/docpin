"""Run the History regressions on independently extracted release bytes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

from verify_release import PLUGIN, ROOT, tree, verify_archive


def run_tests(root):
    tools = root / "tools"
    results = {}
    suites = (
        "test_foundation_backoff.py",
        "test_foundation_protocol_upgrade.py",
        "test_foundation_queue_turns.py",
        "test_foundation_recovery.py",
        "test_foundation_recovery_import.py",
        "test_foundation_scheduling.py",
        "test_foundation_scope.py",
        "test_foundation_scope_history.py",
        "test_foundation_scope_import.py",
        "test_foundation_source_quotes.py",
        "test_foundation_workflow.py",
        "test_history_restart_reconciliation.py",
    )

    def run_suite(name):
        path = tools / name
        args = [sys.executable, "-B", "-X", "utf8", str(path), "-v"]
        output = checked_run(args, root)
        cases = re.findall(r"^(test_\w+) \([^\n)]+\) \.{3}(?: |$)", output, re.M)
        count = re.search(r"^Ran (\d+) tests? in ", output, re.M)
        if not cases or not count or len(cases) != int(count[1]) or not output.rstrip().endswith("OK"):
            raise ValueError(f"Unverified test count or skipped cases in {path.name}\n{output[-2000:]}")
        return name, {"passed": cases}

    # Each suite owns its temp data, runs in a distinct interpreter, and reads the same extracted ZIP.
    with ThreadPoolExecutor(max_workers=2) as pool:
        results.update(pool.map(run_suite, suites))
    path = tools / "test_foundation_relation_boundaries.mjs"
    output = checked_run(["node", "--test", "--test-reporter=tap", str(path)], root)
    passed, skipped = [], []
    for line in output.splitlines():
        match = re.match(r"^\s*ok \d+ - (.*?)(?: # SKIP(?: .*)?)?$", line)
        if match:
            (skipped if " # SKIP" in line else passed).append(match[1])
    allowed = [] if os.environ.get("DOCPIN_PI_PACKAGE_DIR") else [
        "installed Pi SDK uses the admission hook before the initial and correction provider streams"]
    if not passed or skipped != allowed or f"# pass {len(passed)}" not in output.splitlines():
        raise ValueError(f"Unverified Node test count or skipped cases in {path.name}\n{output[-2000:]}")
    results[path.name] = {"passed": passed, "skipped": skipped}
    return results


def checked_run(args, root):
    result = subprocess.run(args, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", timeout=180)
    if result.returncode:
        raise RuntimeError(f"{args} exited {result.returncode}\n{result.stdout[-6000:]}")
    return result.stdout


def check(archive):
    verify_archive(archive, tree(PLUGIN))
    with tempfile.TemporaryDirectory(prefix="docpin-foundation-") as tmp:
        root = Path(tmp)
        plugin = root / "plugins" / "docpin"
        plugin.mkdir(parents=True)
        with zipfile.ZipFile(archive) as packed:
            packed.extractall(plugin)
        shutil.copytree(ROOT / "tools", root / "tools", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copyfile(ROOT / "release-inventory.json", root / "release-inventory.json")
        return run_tests(root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    print(json.dumps(check(parser.parse_args().archive), sort_keys=True, indent=2))
