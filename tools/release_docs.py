"""Offline checks for the current install surfaces, not historical measurements.

Build with tools/build_release.py to get the new ZIP digest. Update the guides,
then run tools/verify_release.py --archive dist/docpin-<version>.zip. The same
checks run before recording OS results or looking up a reusable tag proof.
"""
import json
from pathlib import Path
import re

LOCALES = ("", ".ko", ".ja", ".zh-CN")
# The already published ZIP links to v0.1.43. No other bytes inherit this exception.
PUBLISHED_047 = "0a223fa35f9d2de2ea200c34e5a6016367f1804445ed4fc9d3380e4e2f4bb575"


def check_release_docs(root: Path, files: dict[str, bytes], version: str, digest: str) -> None:
    repo = json.loads(files["plugin.json"])["repository"]
    license_text = files["LICENSE"].decode("utf-8")
    title = license_text.splitlines()[0]
    tag, archive = f"v{version}", f"docpin-{version}.zip"
    blob = f"{repo}/blob/{tag}"
    download = f"{repo}/releases/download/{tag}/{archive}"
    release = f"[{tag}]({repo}/releases/tag/{tag})"
    commands = [f"codex plugin marketplace add {repo} --ref {tag}", "codex plugin add docpin@docpin"]
    errors = []

    def read(name):
        path = root / name
        if not path.is_file():
            errors.append(f"{name}: missing document")
            return ""
        return path.read_text(encoding="utf-8")

    def expect(name, valid, field):
        if not valid:
            errors.append(f"{name}: expected {field}")

    def license_title(name, text):
        found = re.findall(r"DocPin Source-Available License \d+(?:\.\d+)+", " ".join(text.split()))
        expect(name, set(found) == {title}, title)

    license_title("plugins/docpin/NOTICE.md", files["NOTICE.md"].decode("utf-8"))
    license_title(".github/pull_request_template.md", read(".github/pull_request_template.md"))

    locales = set(LOCALES) | {path.stem[len("README"):] for path in root.glob("README.*.md")}
    for locale in sorted(locales):
        suffix = locale + ".md"
        readme, install, manage = "README" + suffix, "docs/INSTALL" + suffix, "docs/MANAGEMENT" + suffix
        license_doc, changes = "docs/license" + suffix, "CHANGELOG" + suffix
        privacy = "PRIVACY" + suffix
        documents = {name: read(name) for name in (readme, install, manage, license_doc, changes, privacy)}
        for name in (readme, install, manage):
            text = documents[name]
            lines = [line.strip() for line in text.splitlines() if line.strip().startswith("codex plugin ")]
            if name == manage and version != "0.1.47":
                expect(name, not lines and "--ref " not in text, "no manual tag switch for updates")
                for term in ("`stable`", "docpin.sh\" channel", "docpin.sh\" check-update",
                             "update --approve <approval>", "-Action channel", "-Action check-update",
                             "-Action update -Approve <approval>", "`activation_pending`"):
                    expect(name, term in text, term)
            else:
                expect(name, lines == commands, f"registration commands for {tag}")
            # Scope checks to DocPin pins. Runtimes and historical measurements have their own versions.
            pins = re.findall(r"(?:\bv|docpin-)(\d+\.\d+\.\d+)", text)
            expected_pins = set() if name == manage and version != "0.1.47" else {version}
            expect(name, set(pins) == expected_pins, f"{tag} install pins only on first installation")
        if version != "0.1.47":
            expect(readme, f"]({manage})" in documents[readme], "link to stable enrollment")
            expect(install, f"](MANAGEMENT{suffix})" in documents[install], "link to stable enrollment")
        for name in (readme, install):
            text = documents[name]
            expect(name, text.count(release) == 1, release)
            expect(name, text.count(f"]({blob}/LICENSE)") == 1, f"{tag} LICENSE link")
            license_title(name, text)
        license_title(license_doc, documents[license_doc])
        expect(license_doc, "](../LICENSE)" in documents[license_doc], "link to the original LICENSE")
        if not locale:
            # Ignore the README/language menu and Markdown headings, not the actual terms.
            body = re.sub(r"^#+ |^<p .*|^\[Original license file\].*", "", documents[license_doc], flags=re.M)
            expect(license_doc, body.split() == license_text.split(), "the complete English LICENSE text")
        expect(readme, f"[**{title}**]({license_doc})" in documents[readme], license_doc)
        terms = next((p for p in documents[readme].split("\n\n") if f"]({license_doc})" in p), "")
        numbers = re.findall(r"(?<![\d.])\d+\.\d+(?!\d|\.\d)", terms)
        expect(readme, set(numbers) == {title.split()[-1]}, "one consistent license version")
        expect(readme, f"]({install})" in documents[readme], install)
        expect(manage, f"](INSTALL{suffix})" in documents[manage], install)
        expect(privacy, "](plugins/docpin/PRIVACY.md)" in documents[privacy], "the bundled privacy notice")

        text = documents[install]
        for ref in (f"[{archive}]({download})", f"]({download}.sha256)",
                    f"]({blob}/release-inventory.json)", f"[{title}]({blob}/LICENSE)"):
            expect(install, text.count(ref) == 1, ref)
        hashes = re.findall(r"[0-9a-fA-F]{64}", text)
        expect(install, hashes == [digest] and f"`{digest}`" in text, f"ZIP SHA-256 {digest}")
        for command in (f"shasum -a 256 {archive}", f"Get-FileHash .\\{archive} -Algorithm SHA256"):
            expect(install, text.splitlines().count(command) == 1, command)

        # Only the current entry is bound to this release. Previous license terms can differ.
        entries = re.split(r"^## ", documents[changes], flags=re.MULTILINE)
        entry = entries[1] if len(entries) > 1 else ""
        expect(changes, entry.startswith(version + " "), f"first release entry for {version}")
        if "DocPin Source-Available License" in entry:
            license_title(changes, entry)

    if version == "0.1.47":
        expect("docpin-0.1.47.zip", digest == PUBLISHED_047, "the immutable published package")
    else:
        for name in ("README.md", "NOTICE.md", "PRIVACY.md"):
            links = re.findall(r"\]\(" + re.escape(repo) + r"/blob/([^/]+)/", files[name].decode("utf-8"))
            expect("plugins/docpin/" + name, all(ref == tag for ref in links), f"{tag} documentation links")

    if errors:
        raise ValueError("Release documentation mismatch:\n" + "\n".join(errors))
