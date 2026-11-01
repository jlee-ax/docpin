<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark) and (max-width: 640px)" srcset="docs/images/docpin-header-dark-mobile.png">
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/docpin-header-dark.png">
    <source media="(max-width: 640px)" srcset="docs/images/docpin-header-light-mobile.png">
    <img src="docs/images/docpin-header-light.png" width="960" alt="DocPin: PDF research for Codex">
  </picture>
</h1>

<p align="center">
  <a href="https://github.com/jlee-ax/docpin/releases/latest"><img src="https://img.shields.io/github/v/release/jlee-ax/docpin?color=0a66c2&amp;label=release" alt="Latest release"></a>
  <a href="https://github.com/jlee-ax/docpin/actions/workflows/release-check.yml"><img src="https://github.com/jlee-ax/docpin/actions/workflows/release-check.yml/badge.svg" alt="Distribution checks"></a>
</p>
<p align="center"><strong><a href="#installation">Installation</a></strong> · <a href="#research-workflow">Features</a> · <a href="docs/VALIDATION.md">Validation</a> · <a href="README.ko.md">한국어</a></p>

DocPin brings PDF reading, source-linked answers and cross-paper research into a
local workspace. It is installed and managed through a **Codex desktop plugin**.
The document stays beside the conversation; citations lead back to the passages
used in an answer.

## Research workflow

<table>
  <thead><tr><th width="140">Mode</th><th>Purpose and source handling</th></tr></thead>
  <tbody>
    <tr><td><img src="docs/images/mode-quick.png" width="108" height="32" alt="Quick"></td><td>Passage search, highlights and questions while reading. A lightweight path without Evidence's independent review pipeline.</td></tr>
    <tr><td><img src="docs/images/mode-evidence.png" width="108" height="32" alt="Evidence"></td><td>Source-backed explanations with independent review, mathematical reasoning and authorized external research.</td></tr>
    <tr><td><img src="docs/images/mode-history.png" width="108" height="32" alt="History"></td><td>Cross-paper research through reviewed knowledge. Each answer retrieves the original document evidence again.</td></tr>
  </tbody>
</table>

History becomes available after reviewed knowledge has been added. The graph is
navigation context, not a substitute for a source.

## Sources and continuity

- **Citation cards.** Preview a passage on hover, then click to open its document
  location. Cards retain page references and render mathematics. Where available,
  claim-level details distinguish direct support from a derivation premise.
- **Visible progress.** Activity separates retrieval, drafting, revision and review.
  Unresolved checks remain distinguishable from accepted results.
- **Research history.** Explore concepts, methods and findings across papers.
  A comparison retrieves the source evidence on each side it depends on.
- **Research Vault.** Save, switch and export research collections. Contextual
  follow-up questions can extend a line of inquiry when further work is useful.

<details>
<summary>Citation card example</summary>

<picture>
  <source media="(max-width: 640px)" srcset="docs/images/citation-preview-mobile.png">
  <img src="docs/images/citation-preview.png" alt="Citation card showing a source passage, page reference and rendered mathematics">
</picture>

The released UI with authored example data, not a recorded model answer.

</details>

Independent review and source tracking do not guarantee that every interpretation
or citation is correct. [Validation scope and known limits](docs/VALIDATION.md)

## Installation

Supported on **Apple Silicon macOS** and **Windows x64**, with a plugin-capable
Codex desktop app and a local Linux Docker engine. Windows uses Docker Desktop
with WSL2/Linux containers. Intel Mac, Windows ARM, remote Docker and multi-user
hosting are outside this release's supported scope.

With the **Codex CLI** available, register the versioned plugin source:

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.21
codex plugin add docpin@docpin
```

Run the installed plugin's **setup** skill in Codex. It verifies the package,
prepares dedicated Python, Node and Pi runtimes, checks Docker, and starts the local
app. System Python and Node are not replaced. Docker installation, OS permissions,
license prompts and OpenAI authorization require user confirmation.

Recommended: **16 GiB RAM**, about **8 GiB available to Docker**, and **10 GiB free
disk after Docker setup**, plus research storage. The first setup requires internet
access. Installing the plugin alone does not start the app.

[Installation guide](docs/INSTALL.md) · [Update, remove and reinstall](docs/MANAGEMENT.md) · [Troubleshooting](docs/TROUBLESHOOTING.md)

GitHub is the current installation source. The official plugin-directory listing
is not yet available. Release ZIPs are plugin packages, not signed OS installers.

## Data and accounts

Research files and saved state are stored locally. **Model inference is remote:**
questions, document passages and inspected images may be sent through Pi to your
selected OpenAI model, including during background processing. External research
also contacts search providers and source sites. [Data flows and retention](PRIVACY.md)

DocPin's Pi/OpenAI authorization is separate from Codex sign-in. An eligible account
is required; provider access conditions and usage limits apply. Model credits are
not included. The default setup does not require a provider API key.

Plugin and app updates are separate. App management preserves the selected
location, ports, research, settings and account state. Removing the plugin does not
stop a running app; uninstalling app code does not erase research.

## Project information

[Releases](https://github.com/jlee-ax/docpin/releases) · [Changelog](CHANGELOG.md) · [Issues](https://github.com/jlee-ax/docpin/issues) · [Security](SECURITY.md)

For bug reports, include your OS, version and redacted reproduction steps. Do not
attach private PDFs, account files, tokens, research exports or complete logs.
Report vulnerabilities [privately](https://github.com/jlee-ax/docpin/security/advisories/new).

**Source-available, not open source.** Personal, research and internal organizational
use, including private modifications, are allowed. External redistribution, resale
and third-party hosting require permission, subject to the GitHub-platform
exceptions in the [license](LICENSE). Third-party components retain their own
[licenses and notices](THIRD_PARTY_NOTICES.md).
