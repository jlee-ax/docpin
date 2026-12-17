"""Authenticate a local plugin against the immutable public DocPin distribution."""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import zipfile

import docpin_first_setup as setup
import docpin_manage as manager
from docpin_manage import ManageError

REPOSITORY = "https://github.com/jlee-ax/docpin"
API = "https://api.github.com/repos/jlee-ax/docpin"
MAX_BYTES = 128 * 1024 * 1024


def metadata(path: str) -> dict:
    # Use the OS certificate store, not Git configuration, user curl options,
    # CLI credentials or a URL supplied by the candidate.
    curl = Path(os.environ["SYSTEMROOT"]) / "System32/curl.exe" if os.name == "nt" else Path("/usr/bin/curl")
    result = subprocess.run(
        [str(curl), "-q", "--fail", "--silent", "--proto", "=https", "--max-time", "20",
         "--max-filesize", "1048576", "-H", "Accept: application/vnd.github+json",
         "-H", "User-Agent: DocPin-release-check", API + path],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=25)
    if result.returncode or len(result.stdout) > 1048576:
        raise ManageError("GitHub release verification unavailable; the installed app is unchanged")
    data = json.loads(result.stdout)
    if not isinstance(data, dict):
        raise ManageError("Invalid GitHub release metadata")
    return data


def asset_for(release: dict, version: str) -> dict:
    manager.version_tuple(version)
    tag = "v" + version
    if (release.get("tag_name") != tag or release.get("html_url") != f"{REPOSITORY}/releases/tag/{tag}"
            or release.get("immutable") is not True or release.get("draft") is not False
            or release.get("prerelease") is not False or not release.get("published_at")):
        raise ManageError("Only a published, immutable DocPin release can be applied")
    name = f"docpin-{version}.zip"
    matches = [item for item in release["assets"] if item["name"] == name]
    if len(matches) != 1:
        raise ManageError("Missing or ambiguous release ZIP")
    asset = matches[0]
    if (asset.get("state") != "uploaded" or type(asset.get("size")) is not int
            or not 0 < asset["size"] <= MAX_BYTES
            or asset.get("browser_download_url") != f"{REPOSITORY}/releases/download/{tag}/{name}"
            or not re.fullmatch(r"sha256:[a-f0-9]{64}", asset.get("digest") or "")):
        raise ManageError("Unverified DocPin release asset")
    return asset


def package_digest(bundle: Path, release: dict) -> tuple[str, int]:
    # Same deterministic ZIP as tools/verify_release.py. Hash the actual cache
    # contents, including the bootstrap and skills, not only docpin-release.json.
    files = setup.plugin_files(bundle, release)
    if manager.payload_digest(files) != release["package_sha256"]:
        raise ManageError("The package changed after inspection")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as archive:
        for name in sorted(files):
            path = manager.safe_path(bundle / name)
            if path.stat().st_size + output.tell() > MAX_BYTES:
                raise ManageError("Oversize DocPin distribution")
            entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != files[name]:
                raise ManageError("The candidate changed while verifying the release")
            archive.writestr(entry, data)
    return hashlib.sha256(output.getbuffer()).hexdigest(), output.tell()


def check_permissions(plugin: dict, files: dict) -> None:
    overlay = plugin.get("extensions", {}).get("com.openai", {})
    if (set(plugin) - {"$schema", "author", "description", "extensions", "homepage", "keywords",
                       "license", "name", "repository", "version"}
            or set(plugin["extensions"]) != {"com.openai"}
            or set(overlay) != {"interface", "onboardingSkill", "requires_local_executor"}
            or overlay["requires_local_executor"] is not True or overlay["onboardingSkill"] != "./skills/setup/SKILL.md"
            or {k for k in files if k.startswith("skills/")} != {"skills/manage/SKILL.md", "skills/setup/SKILL.md"}
            or any(p.split("/")[0] not in {"app", "skills", "assets", "licenses", "docpin-release.json",
                                          "LICENSE", "NOTICE.md", "PRIVACY.md", "README.md", "plugin.json",
                                          "DocPin Setup with Settings.cmd", "DocPin Setup.cmd", "docpin.ps1", "docpin.sh"}
                   for p in files)):
        raise ManageError("Plugin capabilities changed; this channel cannot grant new access")


def release_asset(version: str, commit: str) -> dict:
    """Check the exact stable commit, not GitHub's independently moving 'latest'."""
    manager.version_tuple(version)
    asset = asset_for(metadata("/releases/tags/v" + version), version)
    tag = metadata("/git/ref/tags/v" + version)
    obj = tag["object"]
    if obj["type"] == "tag" and re.fullmatch(r"[a-f0-9]{40}", obj["sha"]):
        obj = metadata("/git/tags/" + obj["sha"])["object"]
    if (not re.fullmatch(r"[a-f0-9]{40}", commit) or tag["ref"] != "refs/tags/v" + version
            or obj["type"] != "commit" or obj["sha"] != commit):
        raise ManageError("Stable does not point to this release commit")
    return asset


def verify_distribution(bundle: Path, current: dict, commit: str) -> dict:
    release = setup.verified_package(bundle)
    version = release["version"]
    plugin = manager.read_json(bundle / "plugin.json")
    if (plugin.get("name") != "docpin" or plugin.get("repository") != REPOSITORY
            or plugin.get("version") != version or manager.read_json(bundle / "app/package.json").get("version") != version):
        raise ManageError("Plugin and application identity mismatch")
    check_permissions(plugin, setup.plugin_files(bundle, release))
    title = (bundle / "LICENSE").read_text(encoding="utf-8").split("\n", 1)[0]
    if (not re.fullmatch(r"DocPin Source-Available License \d+\.\d+", title)
            or plugin.get("license") != "LicenseRef-DocPin-Source-Available-" + title.split()[-1]):
        raise ManageError("Distribution license and plugin manifest disagree")
    target = manager.release_identity(release)
    if (current["data_schema"] != target["data_schema"]
            or manager.version_tuple(version) < manager.version_tuple(current["version"])
            or version == current["version"] and current != target):
        raise ManageError("An older, incompatible or repackaged version cannot be activated")
    asset = release_asset(version, commit)
    digest, length = package_digest(bundle, release)
    if "sha256:" + digest != asset["digest"] or length != asset["size"]:
        raise ManageError("Plugin bytes differ from the immutable GitHub release")
    return {**release, "zip_sha256": digest, "license_title": title,
            "license_sha256": hashlib.sha256((bundle / "LICENSE").read_bytes()).hexdigest(),
            "release_url": f"{REPOSITORY}/releases/tag/v{version}"}
