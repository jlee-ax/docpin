<h1 align="center"><img src="plugins/docpin/assets/docpin-brand.png" width="44" height="44" alt=""> DocPin</h1>

<p align="center"><strong>Source-linked PDF research in Codex.</strong></p>
<p align="center">
  <a href="#installation">Install</a> ·
  <a href="docs/INSTALL.md">Documentation</a> ·
  <a href="https://github.com/jlee-ax/docpin/releases/tag/v0.1.21">v0.1.21</a> ·
  <a href="README.ko.md">한국어</a>
</p>

<p align="center">
<picture>
  <source media="(prefers-reduced-motion: reduce) and (prefers-color-scheme: dark)" srcset="docs/images/research-workspace-dark.png">
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/research-workspace.png">
  <source type="image/avif" srcset="docs/media/docpin-overview-1600-loop-e8d74ab2f68c.avif">
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/research-workspace-dark.png">
  <img src="docs/images/research-workspace.png" width="800" alt="DocPin product overview showing a PDF document and source-linked research answers">
</picture>
</p>

<sub>Animated overview is an edited reconstruction, not a screen recording or response-time benchmark. Static interface examples use authored data in the released UI, not recorded model answers. [About these visuals](docs/SCREENSHOTS.md)</sub>

## Read and investigate in the same workspace

Open a PDF URL or upload a file, select a passage and ask a question without
leaving the document. The reader and conversation stay side by side.

- **Quick** handles reading questions, passage search and highlights, even while
  the parser prepares the document. It does not use Evidence's independent review.
- **Evidence** investigates claims, assumptions and mathematical reasoning through
  source retrieval and independent review. Authorized external research can
  supply further sources.
- **History** explores concepts, methods and findings across papers, once reviewed
  knowledge has been added.

Activity shows the retrieval, drafting and review steps actually performed.
Contextual follow-up suggestions offer further questions when useful.

## Inspect what supports an answer

Hover over a citation to read its source passage, page reference and mathematics.
Click to navigate to the document. Where claim-level details are available,
the card distinguishes direct support from premises used in a derivation.

<a href="docs/images/citation-preview.png">
<picture>
  <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="docs/images/citation-preview-mobile-dark.png">
  <source media="(max-width: 640px)" srcset="docs/images/citation-preview-mobile.png">
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/citation-preview-dark.png">
  <img src="docs/images/citation-preview.png" alt="An open citation card showing the source excerpt, page number and locally rendered mathematics">
</picture>
</a>

## Carry knowledge across papers

History connects reviewed knowledge in an interactive graph. Select a node to
inspect its relationships and document references. The graph guides exploration;
answers retrieve original source evidence rather than treat the graph as proof.

<a href="docs/images/research-history.png">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/research-history-dark.png">
  <img src="docs/images/research-history.png" alt="History graph with topic communities, a selected gradient-descent node, its relationships and exact source references; authored example data">
</picture>
</a>

Research Vault saves, switches and exports research collections. Library manages
their source documents.

## Installation

**Apple Silicon macOS · Windows x64**

DocPin is a Codex plugin that installs and manages a local app. You need a
plugin-capable Codex desktop app and a local Linux Docker engine.

<details>
<summary>System requirements and supported scope</summary>

Recommended: 16 GiB RAM, about 8 GiB available to Docker, and 10 GiB free disk after
Docker setup, plus research storage. Initial setup requires internet access.
On Windows, use Docker Desktop with WSL2/Linux containers.

Intel Mac, Windows ARM, remote Docker and multi-user hosting are outside this
release's supported scope. Release ZIPs are plugin packages, not signed OS installers.

</details>

### 1. Register the plugin

With the **Codex CLI** installed:

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.21
codex plugin add docpin@docpin
```

### 2. Set up the local app

Run the installed plugin's **setup** skill in Codex. It verifies the package,
prepares dedicated Python, Node and Pi runtimes, checks Docker and opens DocPin.
System Python and Node are not replaced. Docker installation, OS permissions
and license acceptance require user confirmation.

### 3. Connect your account

Complete DocPin's Pi/OpenAI authorization when prompted, separately from Codex
sign-in. No provider API key is required by the default setup. Provider access
conditions and usage limits apply; model credits are not included.

[Installation guide](docs/INSTALL.md) · [Troubleshooting](docs/TROUBLESHOOTING.md)

Plugin registration alone does not start the app. GitHub is the current
installation source; the official plugin-directory listing is not yet available.

## Runtime and data

**Research is stored locally; model inference is remote.** The app stores PDFs,
conversations and research history. Docker runs parsing and search; host Pi
connects to the selected OpenAI model. Questions, document passages and inspected
images may leave the computer for inference and review, including background work.
External research contacts search providers and source sites.
[Data flows and retention](PRIVACY.md)

Plugin and app updates are separate. App management preserves the selected
location, ports, research, settings and account state. Removing the plugin does
not stop a running app; removing app code does not erase research.
[Update, remove and reinstall](docs/MANAGEMENT.md)

## Validation and support

[![Distribution checks](https://github.com/jlee-ax/docpin/actions/workflows/release-check.yml/badge.svg)](https://github.com/jlee-ax/docpin/actions/workflows/release-check.yml)

CI checks package integrity and documentation on macOS, Windows and Linux, not
live-app behavior or model quality. Native lifecycle and Codex integration
checks are documented in the [validation scope](docs/VALIDATION.md).
Independent review does not guarantee that every interpretation or citation is correct.

[Report a bug](https://github.com/jlee-ax/docpin/issues) with your OS, version and
redacted reproduction steps. Do not attach private PDFs, account files, tokens,
research exports or complete logs. Use
[private security reporting](https://github.com/jlee-ax/docpin/security/advisories/new)
for vulnerabilities.

## License

DocPin is **source-available, not open source**. Personal, research and internal
organizational use, including private modifications, are allowed. External
redistribution, resale and third-party hosting require permission, subject to
the GitHub-platform exceptions in the [license](LICENSE). Third-party components
retain their own [licenses and notices](THIRD_PARTY_NOTICES.md).

[Releases](https://github.com/jlee-ax/docpin/releases) · [Changelog](CHANGELOG.md) · [Security policy](SECURITY.md)
