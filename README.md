<h1 align="center"><img src="plugins/docpin/assets/docpin-brand.png" width="44" height="44" alt=""> DocPin</h1>

<p align="center"><strong>Source-grounded PDF research in Codex.</strong></p>
<p align="center">
  <a href="#installation">Install</a> ·
  <a href="#evidence-execution-architecture">Architecture</a> ·
  <a href="docs/INSTALL.md">Documentation</a> ·
  <a href="https://github.com/jlee-ax/docpin/releases/tag/v0.1.44">Published release v0.1.44</a> ·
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

DocPin is a Codex plugin for PDF research, with a local reader, a host-side Pi
agent runtime and persistent research storage.

**Release notes:** [0.1.44 changes and validation scope](CHANGELOG.md).

## Evidence execution architecture

Evidence combines **structured research planning**, **derivation-aware source
attribution** and a **host-managed execution harness**. The harness carries the
question, source-generation records, current answer and applicable review
findings between research, authoring and review roles.

<a href="docs/images/evidence-method.svg">
  <img src="docs/images/evidence-method.png" alt="DocPin Evidence execution harness and its expanded premise-support qualification algorithm">
</a>

<sub>Reviewed-output execution path and its source-use qualification algorithm. [Full-resolution SVG](docs/images/evidence-method.svg)</sub>

- **Research context.** The planner separates explanation goals, source
  requirements and derivation dependencies. Structured document records,
  source-audited visual observations and authority-reviewed external passages
  retain exact provenance. Authoring and correction use the same frozen sources;
  unresolved source requirements remain explicit when a deduction is evaluated.
- **Derivation-aware attribution.** Answer-level semantic and mathematical reviews
  are separate from passage-level attribution. Reusing an approved passage as a
  derivation premise requires matching source bindings, agreement between both
  dependency traversals and eligible written steps. Reuse preserves premise-only
  support and applicable negative findings; inherited approvals cannot authorize
  further reuse.
- **Execution control.** The host configures each role's context and permitted
  tools, binds reviews to the answer they examined, and persists call budgets
  across restart. Model-authored corrections require fresh review. Prepared
  output is retained before delivery and checked against the server's stored
  answer on retry.

These mechanisms enforce source identity, review applicability and execution
bounds. Source sufficiency and reasoning correctness remain model judgments.

[Research representation](plugins/docpin/app/extensions/evidence-obligation-graph.js) ·
[Execution harness](plugins/docpin/app/scripts/pi_evidence_answer.mjs) ·
[Review and attribution](plugins/docpin/app/extensions/answer-quality.js)

## Research modes

| Mode | Role | Result |
| :--- | :--- | :--- |
| **Quick** | Read and annotate the current document | Passage search, highlights and chat-created notes |
| **Evidence** | Investigate a question using document and authorized external sources | Reviewed explanations and derivations, inspectable citations and contextual follow-up questions |
| **History** | Synthesize accumulated research across documents | Source-grounded comparisons, knowledge relationships and theoretical-foundation analysis |

## Mode implementation and guarantees

### Quick

Quick resolves document actions against observed text ranges, using PDF.js text
while structured parsing proceeds separately. Versioned anchors bind a range to
its source, page and text. **Enforced scope:** source, research-scope, fingerprint
and annotation-revision mismatches reject stale lookup results before their use.
Passage relevance remains a model judgment.
[Implementation](plugins/docpin/app/extensions/quick-reader.js)

### Evidence

Claim-linked citation cards expose the source excerpt, page, mathematics and,
where recorded, the reason for selecting that passage. Activity reports execution
events; follow-up questions extend the research when relevant.
**Enforced scope:** verified citations refer to fetched source records and
applicable attribution reviews. Direct factual support and derivation-premise
support retain distinct meanings; an attribution approval does not approve the
whole answer.

<a href="docs/images/citation-preview.png">
<picture>
  <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="docs/images/citation-preview-mobile-dark.png">
  <source media="(max-width: 640px)" srcset="docs/images/citation-preview-mobile.png">
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/citation-preview-dark.png">
  <img src="docs/images/citation-preview.png" alt="Citation preview with a source passage, page reference and rendered mathematics">
</picture>
</a>

### History

Whole-document baselines and accepted Evidence interactions contribute separately
reviewed concepts and typed relations to a persistent graph. History uses this
graph to locate sources, then fetches exact passages for a new synthesis.
**Enforced scope:** references remain source-generation-bound, inactive support
is excluded, and cross-source claims require evidence from each source side on
which they depend. Graph summaries are navigation context, not citation authority.
[Implementation](plugins/docpin/app/extensions/history-mode.js)

Within History, **Theoretical foundations** assesses formal prerequisites and
explanatory principles from original passages. Positive dependencies require
support for both endpoints and a separate source review. Assessments are
invalidated when their source or graph context changes; they are separate from
centrality rankings and do not control answer generation.
[Assessment policy](plugins/docpin/app/scripts/pi_history_foundations.py#L42)

<a href="docs/images/research-history.png">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/research-history-dark.png">
  <img src="docs/images/research-history.png" alt="History graph with typed knowledge relationships, source references and theoretical-foundation analysis; authored example data">
</picture>
</a>

Library manages source activation and archival. Research Vault switches and
exports research collections while preserving model and account settings.

## Installation

**Apple Silicon macOS · Windows x64**

DocPin is a Codex plugin that runs document analysis and search on your computer.
Install a plugin-capable Codex desktop app and the Codex CLI. [Desktop download](https://chatgpt.com/download/) · [Codex CLI setup](https://learn.chatgpt.com/docs/codex/cli)

<details>
<summary>System requirements and supported scope</summary>

Recommended: 16 GiB RAM, about 8 GiB available to Docker, and 10 GiB free disk after
Docker setup, plus research storage. Initial setup requires internet access.
On Windows, use Docker Desktop with WSL2/Linux containers.

Intel Mac, Windows ARM, remote Docker and multi-user hosting are outside this
release's supported scope. Release ZIPs are plugin packages, not signed OS installers.

</details>

Run these commands to register DocPin 0.1.44.

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.44
codex plugin add docpin@docpin
```

Ask Codex to **run DocPin setup** once. On Mac, continue in the Codex chat.
On Windows, open **DocPin Setup.cmd** in the folder Codex shows you. Setup reuses a running
local Docker engine. If Docker is missing, setup asks permission and then launches the
official Docker Desktop installer.

Review any Docker agreement and operating-system permission prompts. If Windows restarts
to enable WSL 2, sign back in to the same Windows account. The original setup resumes
automatically and opens DocPin once the document analysis and search services are ready.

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
