# Changelog

[한국어](CHANGELOG.ko.md)

## 0.1.33 - Local Review Candidate

- New Evidence and History answers can distinguish prose, code, equations and
  table cells. Their layout is checked against the delivered body; formatting
  cannot create a source citation. Existing answers are read without rewriting
  their text or review records.
- Citation details can show the relevant table row and group multiple uses of
  a passage. An identical correction can resume without confusing two review
  attempts. An unreviewed draft does not gain verified citations.
- Further research can suggest a question tied to the answer that was actually
  delivered. Selecting it fills the composer; sending is a separate action.
  Older results are not backfilled.

See the [technical note and validation limits](docs/RELEASE-0.1.33.md). This
candidate has not been published. The v0.1.21 tag and assets have not changed.

## 0.1.21 - 2026-11-02

First public GitHub distribution.

- Public English/Korean introduction, installation and lifecycle documentation.
- Publisher, repository and policy metadata for the Codex plugin.
- Source-available usage terms and consolidated third-party notices.
- Release inventory, reproducible ZIP packaging and distribution checks.
- No changes to answer generation, independent review, History authority,
  account handling or research storage code compared with 0.1.20.

## Verified Private Candidates

- **0.1.20:** Existing DocPin logo exposed in Codex plugin/composer surfaces.
- **0.1.19:** Rediscovery of an existing non-default installation using its exact
  installation ID; preserve explicit locations and user-selected ports.
- **0.1.18:** GPT-6 Luna and light theme for new installations; preserve explicitly
  saved model and theme preferences.
- **0.1.17:** Integrated installation/lifecycle baseline on Apple Silicon Mac and
  Windows x64.

These earlier candidates are not advertised as public releases. Their validation
scope is summarized in [VALIDATION.md](docs/VALIDATION.md).
