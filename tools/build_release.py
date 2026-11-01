"""Reproduce the tagged plugin ZIP without executing app code or dependencies."""
import argparse
import json
from pathlib import Path
import stat
import zipfile

from verify_release import ROOT, PLUGIN, VERSION, sha, tree, validate, verify_archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        raise SystemExit("Output already exists; nothing was replaced")
    files = tree(PLUGIN)
    inventory = json.loads((ROOT / "release-inventory.json").read_bytes())
    validate(files, inventory)
    output.mkdir(parents=True)
    path = output / f"docpin-{VERSION}.zip"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, raw in sorted(files.items()):
            entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(entry, raw)
    verify_archive(path, files)
    digest = sha(path.read_bytes())
    (output / (path.name + ".sha256")).write_bytes(f"{digest}  {path.name}\n".encode())
    (output / f"docpin-{VERSION}.inventory.json").write_bytes((ROOT / "release-inventory.json").read_bytes())
    print(json.dumps({"version": VERSION, "archive": path.name, "sha256": digest}))


if __name__ == "__main__":
    main()
