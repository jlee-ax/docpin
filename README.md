<h1 align="center"><img src="plugins/docpin/assets/docpin-brand.png" width="44" height="44" alt=""> DocPin</h1>

<p align="center"><strong>PDF research with provenance-bound agent execution.</strong></p>
<p align="center">
  <a href="#installation">Install</a> ·
  <a href="#evidence-execution-architecture">Architecture</a> ·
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

DocPin is a Codex plugin and local PDF research application. A Python HTTP server
owns document state and research storage; PDF.js renders the reader; Docling
produces structured document records; a host-side Pi runtime executes model calls
and document tools. Quick, Evidence and History have separate execution paths.

## Evidence execution architecture

The managed Evidence path couples **role-scoped model execution** with
**claim-level source attribution**. The host assembles research, authoring and
review contexts from retained records, assigns permitted tools, and persists
call reservations before dispatch. Source acquisition, answer validity and
passage attribution produce separate records with different acceptance scopes.

The central operation qualifies a source passage's use in a written derivation.
It combines exact source bindings, independently reported dependency relations
and derivation findings to reuse an existing passage-review record as premise
support. The resulting citation records `derivation_premise`, rather than
asserting that the source directly states the conclusion.

<a href="docs/images/evidence-method.svg">
  <img src="docs/images/evidence-method.png" alt="DocPin Evidence execution harness, with the source-use qualification algorithm expanded below: research and exact sources, explanation and derivation, separate reviews, scoped premise reuse and durable delivery">
</a>

<sub>Managed execution and the expanded source-use qualification operation. The figure depicts the reviewed-output path. [Full-resolution SVG](docs/images/evidence-method.svg)</sub>

### Execution state and role isolation

Context transfer is explicit: each phase receives the applicable request, source,
answer and review records. The host validates their bindings before reuse or
restart. Model and reasoning settings are fixed by the request snapshot.

| Record | Binding enforced by the host |
| :--- | :--- |
| Request checkpoint | `request_id`, `claim_id`, source generation, `input_receipt`, model and runtime revision |
| Source ledger | Exact fetched Evidence IDs, source-generation identity and authorized external-support scope |
| Review component | `answer_sha256`, `input_sha256`, review context, model context and review generation |
| Prepared delivery | Retained result payload and the server's matching stored-answer receipt |

Research roles receive bounded document and authorized external tools. Authoring
and correction use frozen source records; review contexts are assembled for the
whole answer or an assigned passage group. Dispatch counters and completed
records survive restart. These constraints are implemented in
[`pi_evidence_answer.mjs`](plugins/docpin/app/scripts/pi_evidence_answer.mjs)
and independently validated by the Python
[`_validate_job`](plugins/docpin/app/scripts/pi_evidence_runner.py#L5275) path.

### Research representation and source acquisition

The planner represents a question as explanation units with source obligations
and derivations. Each derivation records `depends_on` obligation IDs. Coverage
records join those obligations to fetched document, external and visual Evidence
IDs; unresolved obligations remain explicit. The host validates identifier sets
and provenance joins in
[`evidence-obligation-graph.js`](plugins/docpin/app/extensions/evidence-obligation-graph.js).
Relevance and sufficiency are model judgments.

Three acquisition paths populate the composition context:

- **Document:** inventory traversal selects exact records; tool-result receipts
  establish which records were fetched for the bound source generation.
- **Visual:** an authorized page read produces anchor-bound observations, followed
  by a separate source audit. Composition receives checked observations and their
  bindings; page pixels are confined to visual inspection.
- **External:** query construction, candidate selection, SSRF-safe fetching and
  authority review run as a bounded transaction. Accepted fragments retain their
  obligation IDs and support scope. Search snippets provide discovery metadata;
  `orientation` support is restricted to background framing.

The author receives a frozen ledger and proposes exact source uses alongside the
answer. Host-resolved literal spans retain the original source fields used by
the explanation. A deduction may be reviewed from available premises while a
source obligation remains unresolved; its acceptance leaves that coverage record
unchanged. The request and source projections are constructed by
[`qualityInputs`](plugins/docpin/app/extensions/answer-quality.js#L768).

### Review composition and premise qualification

Semantic review evaluates claim support and explanatory adequacy; mathematical
review evaluates source fidelity and validity as written. Both report
segment-level dependencies. Source selections pass between reviews while each
review retains its own verdicts. Passage attribution evaluates a narrower tuple:
**source passage, target statement and proposed use**.

[`inheritCheckedPassagePremises`](plugins/docpin/app/extensions/answer-quality.js#L3402)
operates on unapproved `local_attribution`, `direct_fact` or `derivation_premise`
proposals. A *segment* is an answer-review unit;
a *statement* is an identified text span within it. Reuse requires all of the
following conditions:

1. **Source identity.** The target and an initially approved earlier premise have
   identical source bindings and `obligation_id` values. Local links use a null
   obligation key. Orientation-only sources are excluded.
2. **Endpoint eligibility.** Each statement's containing segment has a
   `supported` or `conditional` semantic verdict; each statement has a
   `faithful: true` mathematical finding. The premise occurs earlier in the
   answer text.
3. **Dependency agreement.** Traversal of each review's `retention_context` reaches
   the premise segment from the target segment. The condition is common
   reachability; the two paths may differ.
4. **Derivation eligibility.** The target occurs in a reported `shown` step of a
   derivation with `complete: true` and `premises_available: true`. When written
   validity is supplied, both its verdict and retained observation must be true.
5. **Step membership.** Within one segment, premise and target occur in the same
   shown step. Across segments, the target segment belongs to the derivation's
   reported segment set.

An eligible proposal receives the initial passage-review record with
`inherited_use: "derivation_premise"` and `premise_statement_id`. The initial
approval set is snapshotted before traversal, so inherited approvals cannot
recursively authorize further reuse. Applicable content findings and explicit
external-attribution rejections remain effective during decision composition.

### Correction, delivery and residual error

Correction operates within persisted attempt budgets and the same frozen source
ledger. Model-authored corrections require fresh full-answer review. A separate
terminal-retention path can return unchanged reviewed segments whose dependencies
are also retained. It records the parent reviews and retained-text hashes and
marks the result `reviewed_limited`.

A prepared payload is checkpointed before submission; recovery resends retained
output and checks the server acknowledgment. Revoked request ownership or
source-generation bindings prevent successful delivery under the old checkpoint.

The acceptance procedure combines deterministic binding checks with fallible
model judgments. Separate reviewer invocations can have correlated errors.
Warning-marked unreviewed text, original-source extracts and failure exits have
distinct handling outside the figure's reviewed-output path.

<details>
<summary>Research context and evaluation scope</summary>

[RARR](https://aclanthology.org/2023.acl-long.910/) studies post-hoc attribution and
revision; [ALCE](https://aclanthology.org/2023.emnlp-main.398/) evaluates citation
correctness and completeness; [OpenScholar](https://www.nature.com/articles/s41586-025-10072-4)
combines scientific retrieval, self-feedback and citation verification. DocPin's
description here concerns the implemented execution and source-use protocol.
Comparative quality, latency and cost results are not established by the
architecture diagram or the distribution tests below.

</details>

### Citation interface

Evidence and History citations expose source excerpts, page references and local
KaTeX rendering on hover; activation navigates to the source document. Available
claim-level records expose the attribution rationale and distinguish direct
support from derivation premises. Activity renders bounded execution events.
Follow-up questions are conditional outputs rather than a required answer footer.

<a href="docs/images/citation-preview.png">
<picture>
  <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="docs/images/citation-preview-mobile-dark.png">
  <source media="(max-width: 640px)" srcset="docs/images/citation-preview-mobile.png">
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/citation-preview-dark.png">
  <img src="docs/images/citation-preview.png" alt="An open citation card showing the source excerpt, page number and locally rendered mathematics">
</picture>
</a>

## Quick: text-range resolution

Quick returns model text and validated reader actions. Its
[`docpin_quick_read`](plugins/docpin/app/extensions/quick-reader.js#L12) tool
searches cached PDF text and saved annotations. Observed text ranges carry page
offsets and a text-version hash; the host resolves highlights and notes against
those anchors. Source identity, research scope, PDF fingerprint and annotation
revision checks reject stale lookup results. Quick remains available while
Docling prepares structured records and runs without Evidence's review protocol.

## History: persistent knowledge and source-grounded synthesis

History ingestion has two inputs: a whole-source baseline for each PDF generation
and enrichment from accepted Evidence interactions. A separate reviewer evaluates
proposed nodes and typed edges before storage. Graph records retain semantic
labels, summaries and exact source/Evidence references. Archiving or a parser
generation change removes inactive support from the current graph.

History inference traverses this graph, selects source records and fetches exact
Evidence before answer submission. A cross-source relationship requires evidence
from each source side on which the claim depends. Graph summaries and association
scores are retrieval context; factual attribution is evaluated against fetched
original passages. The graph schema and inference path are defined in
[`history_sqlite_schema.sql`](plugins/docpin/app/paper_agent/history_sqlite_schema.sql)
and [`history-mode.js`](plugins/docpin/app/extensions/history-mode.js).

<a href="docs/images/research-history.png">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/research-history-dark.png">
  <img src="docs/images/research-history.png" alt="History graph with topic communities, a selected gradient-descent node, its relationships and exact source references; authored example data">
</picture>
</a>

**Theoretical foundations** classifies candidate concepts as
`formal_prerequisite`, `explanatory_principle` or `not_foundational` using fetched
original passages. Positive assessments require exact quotations supporting both
ends of each claimed dependency and a separate source review. Each retained
assessment is keyed to its source generations, direct graph neighborhood, policy
and implementation revision; changes invalidate that assessment. The
[`assessment policy`](plugins/docpin/app/scripts/pi_history_foundations.py#L42)
and [`cache validation`](plugins/docpin/app/paper_agent/history_foundations.py#L33)
govern this analysis view. Results are separate from topology-based centrality
and do not control answer generation.

Library controls source activation and archival. Research Vault switches and
exports the app-owned research state while preserving model and account settings.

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
