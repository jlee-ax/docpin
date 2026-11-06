<h1 align="center"><img src="plugins/docpin/assets/docpin-brand.png" width="44" height="44" alt=""> DocPin</h1>

<p align="center"><strong>Source-linked PDF research in Codex.</strong></p>
<p align="center">
  <a href="#installation">Install</a> ·
  <a href="#evidence-source-bound-reasoning">Technical overview</a> ·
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

Open a PDF URL or upload a file, select a passage and ask a question without
leaving the document. The reader and conversation stay side by side.

## Evidence: source-bound reasoning

Evidence is DocPin's central research workflow. It distinguishes **what a source
states** from **what an answer derives from that source**, and preserves those
relationships through research, writing, review and revision. The Pi harness
carries the question, exact source records, current answer and applicable review
findings between roles, with explicit tool permissions and bounded attempts.

<a href="docs/images/evidence-method.svg">
  <img src="docs/images/evidence-method.png" alt="DocPin Evidence execution harness, with the source-use qualification algorithm expanded below: research and exact sources, explanation and derivation, separate reviews, scoped premise reuse and durable delivery">
</a>

<sub>One diagram: the reviewed-output execution path above and its premise-qualification operation below. [Full-resolution SVG](docs/images/evidence-method.svg)</sub>

### How the method works

1. **Plan the research.** Separate source requirements from explanation goals and
   record which premises a planned derivation needs. Inspect document structure,
   fetch exact passages and, when authorized, read page images or obtain external
   sources. External support is reviewed against its specific research requirement.
2. **Compose from fixed sources.** Write with a frozen set of observed source
   records and coverage findings. State definitions, assumptions and derivation
   steps. A remaining source gap does not by itself rule out a deduction from
   available premises; accepting that deduction does not close the original gap.
3. **Review the written answer.** Separate semantic and mathematical reviews assess
   meaning, explanatory adequacy and validity as written. Passage attribution
   checks the proposed source-to-statement links. These judgments have distinct
   scopes and are bound to the answer they examined.
4. **Qualify premise reuse.** An existing citation proposal may reuse an initially
   accepted passage review only when exact source bindings match, both dependency
   traversals reach the earlier premise, and the reported derivation satisfies the
   written-step conditions. Reuse records premise support, not a source's direct
   endorsement of the conclusion. Applicable negative findings remain in force.
5. **Revise and deliver.** Bounded correction preserves the sources and spent
   attempts; a changed answer receives fresh full-answer review. A prepared result
   is retained before delivery, and retries check the server's stored answer.

The model proposes explanations and judges their meaning; the host enforces
source identity, review applicability and execution state. Separate review calls
can still share model errors. The diagram shows reviewed outputs; warning-marked
unreviewed text, source-extract fallbacks and failure exits are outside that path.

<details>
<summary>Implementation and research context</summary>

The implementation is available in the distributed app:

- [Research obligations and derivation dependencies](plugins/docpin/app/extensions/evidence-obligation-graph.js)
- [Managed execution and role contexts](plugins/docpin/app/scripts/pi_evidence_answer.mjs)
- [Answer review and premise qualification](plugins/docpin/app/extensions/answer-quality.js), including `inheritCheckedPassagePremises`
- [Checkpointed recovery and delivery](plugins/docpin/app/scripts/pi_evidence_runner.py)

Related work includes [RARR](https://aclanthology.org/2023.acl-long.910/) on
post-hoc attribution and revision, [ALCE](https://aclanthology.org/2023.emnlp-main.398/)
on citation evaluation, and [OpenScholar](https://www.nature.com/articles/s41586-025-10072-4)
on scientific retrieval, feedback and citation verification. This overview
documents DocPin's implemented protocol. It does not establish algorithmic
novelty, comparative superiority or formal verification of scientific reasoning.

</details>

### Inspect the evidence

Hover over a citation to read its source passage, page reference and mathematics.
Click to navigate to the document. Where claim-level details are available,
the card shows why the passage was used and distinguishes direct support from
premises used in a derivation. Activity reports the work performed; contextual
follow-up suggestions offer further research when useful.

<a href="docs/images/citation-preview.png">
<picture>
  <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="docs/images/citation-preview-mobile-dark.png">
  <source media="(max-width: 640px)" srcset="docs/images/citation-preview-mobile.png">
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/citation-preview-dark.png">
  <img src="docs/images/citation-preview.png" alt="An open citation card showing the source excerpt, page number and locally rendered mathematics">
</picture>
</a>

## Quick: read, locate and annotate

Ask reading questions, find passages, highlight text or insert a note through
chat. Document actions resolve to the reader's text ranges rather than
model-supplied coordinates. Quick remains available while the parser prepares
the document and follows its own response path, without Evidence's independent
review stages.

## History: continue research across papers

History maintains concepts, claims, methods and results in a source-linked graph.
It receives independently reviewed whole-document knowledge as well as separately
reviewed enrichment from accepted Evidence interactions. The stored knowledge
retains its original source references; it is not an archive of answer prose.

For a new question, the agent follows graph relationships to relevant documents,
reads exact evidence and develops a new explanation or cross-paper comparison.
Material relationships require support from the source sides they depend on.
The graph supplies navigation context, while the answer cites the fetched originals.

<a href="docs/images/research-history.png">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/research-history-dark.png">
  <img src="docs/images/research-history.png" alt="History graph with topic communities, a selected gradient-descent node, its relationships and exact source references; authored example data">
</picture>
</a>

**Theoretical foundations** examines source-supported conceptual dependencies:
which definitions, assumptions or principles support other concepts, and why.
Candidates and their neighboring concepts are assessed against original passages
and a separate review. The result is a scoped analysis shown with the graph,
rather than a ranking by document count or a control signal for answer generation.

Library manages source documents. Research Vault saves, switches and exports
research collections. These facilities support continuing research alongside the
Evidence method, with their own processing and review paths.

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
