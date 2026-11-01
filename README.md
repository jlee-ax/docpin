<h1><img src="plugins/docpin/assets/docpin-brand.png" width="40" height="40" alt=""> DocPin</h1>

**PDF reading and source-linked research for Codex.**

[Install](#installation) · [v0.1.21](https://github.com/jlee-ax/docpin/releases/tag/v0.1.21) · [Validation](docs/VALIDATION.md) · [한국어](README.ko.md)

DocPin keeps a PDF and its research conversation side by side. Open a PDF URL or
upload a file, ask about a passage, and follow citations back to the source.
The Codex plugin installs and manages the local app; model inference uses your
OpenAI account through Pi.

## Research modes

- **Quick** answers reading questions, finds passages and highlights text. It works
  while the parser prepares Evidence, without Evidence's independent review pipeline.
- **Evidence** investigates claims, assumptions and mathematical reasoning through
  source retrieval and independent review. Authorized external research can supply
  further sources.
- **History** connects concepts, methods and findings across papers. It becomes
  available after reviewed knowledge is added. The graph guides exploration;
  answers retrieve the original document evidence rather than cite the graph itself.

Hover over a citation to read its source passage, page reference and mathematics;
click to open the document. Where available, claim-level details distinguish direct
support from derivation premises. Activity shows retrieval, drafting and review
steps actually performed for the request.

<details>
<summary>View a citation card example</summary>

<picture>
  <source media="(max-width: 640px)" srcset="docs/images/citation-preview-mobile.png">
  <img src="docs/images/citation-preview.png" alt="Example citation card with its source passage, page reference and rendered mathematics">
</picture>

The released UI with authored example data, not a recorded model answer.

</details>

Research Vault saves, switches and exports research collections. Follow-up
suggestions offer further questions when additional investigation is useful.

## Installation

Supported on **Apple Silicon macOS** and **Windows x64**. You need a plugin-capable
Codex desktop app and a local Linux Docker engine. On Windows, use Docker Desktop
with WSL2/Linux containers.

Recommended: 16 GiB RAM, about 8 GiB available to Docker, and 10 GiB free disk after
Docker setup, plus storage for research. Initial setup requires internet access.

### 1. Register the plugin

Run these commands with the **Codex CLI** installed:

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.21
codex plugin add docpin@docpin
```

### 2. Set up the app

In Codex, run the installed plugin's **setup** skill. It verifies the package,
prepares dedicated Python, Node and Pi runtimes, checks Docker and opens the local
app. It does not replace system Python or Node. Docker installation, OS permissions
and license acceptance require user confirmation.

### 3. Connect your account

Complete DocPin's Pi/OpenAI authorization when prompted. This is separate from
Codex sign-in. The default setup does not require a provider API key. Provider
access conditions and usage limits apply; model credits are not included.

[Installation guide](docs/INSTALL.md) · [Troubleshooting](docs/TROUBLESHOOTING.md)

Plugin registration alone does not start the app. GitHub is the current installation
source; the official plugin-directory listing is not yet available. Release ZIPs
are plugin packages, not signed OS installers. Intel Mac, Windows ARM, remote
Docker and multi-user hosting are outside this release's supported scope.

## Runtime and data

The local app stores PDFs, conversations and research history. Docker runs the
parser and search services; the host Pi runtime connects to the selected OpenAI
model. Questions, document passages and inspected images may leave the computer
for inference and review, including background work. External research also
contacts search providers and source sites. [Data flows and retention](PRIVACY.md)

Plugin updates and app updates are separate. App management preserves the selected
location, ports, research, settings and account state. Removing the plugin does
not stop a running app; removing app code does not erase research.
[Update, remove and reinstall](docs/MANAGEMENT.md)

## Validation and support

[![Distribution checks](https://github.com/jlee-ax/docpin/actions/workflows/release-check.yml/badge.svg)](https://github.com/jlee-ax/docpin/actions/workflows/release-check.yml)

These distribution checks verify package integrity and documentation
on macOS, Windows and Linux. They are not live-app or model-quality tests. Prior
native lifecycle and Codex integration checks, along with remaining limitations,
are documented in the [validation scope](docs/VALIDATION.md). Independent review
does not guarantee that every interpretation or citation is correct.

For [bug reports](https://github.com/jlee-ax/docpin/issues), include your OS, version
and redacted reproduction steps. Do not attach private PDFs, account files, tokens,
research exports or complete logs. Report vulnerabilities through
[private security reporting](https://github.com/jlee-ax/docpin/security/advisories/new).

## License

DocPin is **source-available, not open source**. Personal, research and internal
organizational use, including private modifications, are allowed. External
redistribution, resale and third-party hosting require permission, subject to the
GitHub-platform exceptions in the [license](LICENSE). Third-party components retain
their own [licenses and notices](THIRD_PARTY_NOTICES.md).

[Releases](https://github.com/jlee-ax/docpin/releases) · [Changelog](CHANGELOG.md) · [Security policy](SECURITY.md)
