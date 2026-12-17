"""Offline distribution checks. Never starts DocPin, Docker or a model."""
from __future__ import annotations

import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import re
import stat
from urllib.parse import unquote, urlsplit
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/docpin"
VERSION = "0.1.50"
SECRET = re.compile(
    rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{24,}|"
    rb'''(?i:(?:access_token|refresh_token|api_key|client_secret|app_token)["']?\s*[:=]\s*["'][^"'\s]{20,}["'])''')


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def safe_name(name: str) -> None:
    if not name or not name.isascii() or "\\" in name or ":" in name or any(ord(c) < 32 for c in name):
        raise ValueError("Invalid package path")
    if PurePosixPath(name).is_absolute() or any(p in {"", ".", ".."} for p in name.split("/")):
        raise ValueError("Unsafe package path")


def tree(root: Path) -> dict[str, bytes]:
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("Symlink in package")
        if path.is_file():
            name = path.relative_to(root).as_posix()
            safe_name(name)
            result[name] = path.read_bytes()
    if len({name.lower() for name in result}) != len(result):
        raise ValueError("Case-colliding package paths")
    return result


def validate(files: dict[str, bytes], inventory: dict) -> None:
    if inventory.get("version") != VERSION or inventory.get("schema") != 1:
        raise ValueError("Unexpected inventory version")
    for name, raw in files.items():
        safe_name(name)
        if len(raw) > 32 * 1024 * 1024:
            raise ValueError("Oversize file")
        if SECRET.search(raw):
            raise ValueError("Possible embedded credential")
    if sum(map(len, files.values())) > 128 * 1024 * 1024:
        raise ValueError("Oversize package")
    if {name: sha(raw) for name, raw in files.items()} != inventory["files"]:
        raise ValueError("Plugin files differ from release inventory")
    manifest = json.loads(files["plugin.json"])
    release = json.loads(files["docpin-release.json"])
    package = json.loads(files["app/package.json"])
    if {manifest["version"], release["version"], package["version"]} != {VERSION}:
        raise ValueError("Version disagreement")
    if manifest["name"] != "docpin" or manifest["repository"] != "https://github.com/jlee-ax/docpin":
        raise ValueError("Unexpected identity")
    overlay = manifest["extensions"]["com.openai"]
    if set(overlay) != {"interface", "onboardingSkill", "requires_local_executor"} or overlay["requires_local_executor"] is not True:
        raise ValueError("Unexpected capabilities")
    if overlay["onboardingSkill"] != "./skills/setup/SKILL.md":
        raise ValueError("Unexpected setup skill")
    if any(name == "mcp.json" or name.startswith("hooks/") or name.startswith(".codex-plugin/") for name in files):
        raise ValueError("Unexpected runtime capabilities")
    for field in ("logo", "composerIcon"):
        if overlay["interface"][field] != "./assets/docpin-brand.png":
            raise ValueError("Unexpected icon path")
    payload = {name[4:]: sha(raw) for name, raw in files.items() if name.startswith("app/")}
    if payload != release["files"] or sha(canonical(payload)) != release["payload_sha256"]:
        raise ValueError("App payload integrity failed")
    if inventory["payload_sha256"] != release["payload_sha256"]:
        raise ValueError("Inventory payload mismatch")
    if files["assets/docpin-brand.png"] != files["app/assets/docpin-brand.png"]:
        raise ValueError("Branding differs from app")
    if files["LICENSE"] != (ROOT / "LICENSE").read_bytes():
        raise ValueError("Package and repository licenses differ")
    title = files["LICENSE"].decode("utf-8").splitlines()[0]
    if (not re.fullmatch(r"DocPin Source-Available License \d+\.\d+", title)
            or manifest.get("license") != "LicenseRef-DocPin-Source-Available-" + title.split()[-1]):
        raise ValueError("plugin.json license differs from LICENSE")


def check_links() -> int:
    documents = list(ROOT.glob("*.md")) + list((ROOT / "docs").rglob("*.md"))
    documents += list(PLUGIN.glob("*.md"))
    count = 0
    for path in documents:
        source = path.read_text(encoding="utf-8")
        targets = re.findall(r"\]\(([^)\s]+)(?:\s+[^)]*)?\)", source)
        targets += re.findall(r'<img\s+[^>]*src="([^"]+)"', source)
        for target in targets:
            parsed = urlsplit(target)
            if parsed.scheme or parsed.netloc or not parsed.path:
                continue
            destination = (path.parent / unquote(parsed.path)).resolve()
            if not destination.is_relative_to(ROOT) or not destination.exists():
                raise ValueError(f"Broken local documentation link: {path.relative_to(ROOT)} -> {target}")
            count += 1
    return count


def write_archive(target: Path | BytesIO, files: dict[str, bytes]) -> None:
    """Use the same reproducible bytes for source-only checks and release builds."""
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, raw in sorted(files.items()):
            entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(entry, raw)


def verify_archive(path: Path, expected: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if names != sorted(expected) or len(names) != len(set(names)) or archive.testzip():
            raise ValueError("Archive inventory disagreement")
        for item in archive.infolist():
            if item.date_time != (1980, 1, 1, 0, 0, 0) or item.create_system != 3:
                raise ValueError("Non-reproducible archive metadata")
            if item.external_attr >> 16 != stat.S_IFREG | 0o644 or item.flag_bits & 1 or item.extra or item.comment:
                raise ValueError("Unexpected archive attributes")
            if archive.read(item) != expected[item.filename]:
                raise ValueError("Archive differs from repository")


def verify_distribution(files: dict[str, bytes], archive: Path | None = None) -> str:
    # The standalone package builder does not ship the repository documentation.
    from release_docs import check_release_docs

    with BytesIO() as buffer:
        write_archive(buffer, files)
        digest = sha(buffer.getvalue())
    if archive is not None:
        verify_archive(archive, files)
        if archive.name != f"docpin-{VERSION}.zip" or sha(archive.read_bytes()) != digest:
            raise ValueError(f"{archive.name}: expected docpin-{VERSION}.zip with SHA-256 {digest}")
        checksum = archive.with_suffix(".zip.sha256")
        if not checksum.is_file() or checksum.read_bytes() != f"{digest}  {archive.name}\n".encode():
            raise ValueError(f"{checksum.name}: missing or inconsistent with the release ZIP")
    check_release_docs(ROOT, files, VERSION, digest)
    return digest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    inventory = json.loads((ROOT / "release-inventory.json").read_bytes())
    files = tree(PLUGIN)
    validate(files, inventory)
    links = check_links()
    catalog = json.loads((ROOT / ".agents/plugins/marketplace.json").read_bytes())
    expected = {"name": "docpin", "interface": {"displayName": "DocPin"}, "plugins": [{"name": "docpin",
        "source": {"source": "local", "path": "./plugins/docpin"},
        "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"}, "category": "Productivity"}]}
    if catalog != expected:
        raise ValueError("Unexpected marketplace")
    digest = verify_distribution(files, args.archive)
    print(json.dumps({"passed": True, "version": VERSION, "plugin_files": len(files), "local_links": links,
                      "sha256": digest, "release_docs": True,
                      "services_started": False, "models_called": False}))


if __name__ == "__main__":
    main()
