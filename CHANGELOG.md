# Changelog

<p align="center"><a href="README.md">DocPin</a> · <strong>English</strong> · <a href="CHANGELOG.ko.md" lang="ko">한국어</a> · <a href="CHANGELOG.zh-CN.md" lang="zh-CN">简体中文</a> · <a href="CHANGELOG.ja.md" lang="ja">日本語</a></p>

## 0.1.50 - Release candidate

DocPin can now check for updates in the app, notify you of a new release, or install it automatically when idle. The updater waits for active requests, unsaved drafts and Research Vault transfers.

## 0.1.49 - Release candidate

- Citation cards preserve equation numbers and inline math in their original context.
- A later review can exclude a rejected passage and its dependent conclusions while retaining independently approved paragraphs and their citations.

## 0.1.48 - Unreleased

Optional GitHub stable updates. Plugin refresh and approval of a specific app version are separate. Reopening completes an interrupted switch or restores the previous compatible app.

## 0.1.47 - 2026-12-14

- Activity updates keep previous answers on screen. The History library refreshes changed rows without moving focus or resetting the scroll position.
- Quick, Evidence and History no longer mark empty replies as complete. After a restart, DocPin reuses an intact saved answer without another model call. If no text remains, the reply is marked incomplete and can be retried.
- This release includes DocPin Source-Available License 1.1.

## 0.1.45 - 2026-12-11

- For an explicitly brief conceptual overview with complete local source coverage,
  Evidence checks whether the answer explains the requested relationships without
  requiring a separate verdict on every preparatory detail. Semantic, mathematical
  and citation-passage review still run. Existing requests retain their review scope.

## 0.1.44 - 2026-12-09

- **DocPin Setup** starts DocPin on Apple silicon Macs and Windows x64. If
  Docker is missing, setup asks for approval before launching the signed
  official Docker Desktop installer.
- If enabling WSL 2 requires a restart, setup resumes automatically after the
  same Windows user signs back in.
- Verified the update from 0.1.43 and rollback with existing PDFs, annotations,
  saved answers, and History references.

## 0.1.43 - 2026-12-03

- **History → Theoretical foundations** can assess a dependency for a specific
  use supported by the selected source passages. Independent review checks the
  claimed dependency and the boundaries of that use before publication. Restated
  uses count once. A Shared assessment requires evidence of distinct uses.
- Existing research and review decisions stay available after an update.

## 0.1.42 - 2026-12-03

- In **History → Theoretical foundations**, the model selects supporting passages
  by ID. DocPin supplies the exact source text for independent review and display.
  If a 0.1.41 draft exhausted both attempts on a quotation error, the owner can
  request one new assessment using the same passages.
- A queued Quick, Evidence or History question takes priority when the current
  background step can save its result. When both are ready, a requested
  foundation reassessment and automatic relation searches take turns.
- A temporary connection failure releases the background slot before retry.
  If DocPin already saved the draft, review resumes from that draft.
- Restarting DocPin with an unchanged research graph no longer queues fresh
  searches for relations that already failed. New evidence can still trigger
  a new search.

## 0.1.41 - 2026-12-03

- A requested retry for a failed **Theoretical foundations** draft can wait
  while DocPin works on another task. The retry uses the original theory and
  source passages and still requires independent review. For a failure from
  before 0.1.40, the owner can request recovery after a new job has replaced
  the old one if two local journal snapshots confirm the original failure and
  its replacement.

## 0.1.40 - 2026-12-03

- In **History → Theoretical foundations**, a draft that fails output validation
  can be written once more using the same theory and source passages. The
  replacement must pass validation and independent review before DocPin can
  classify the theory as Local or Shared.

## 0.1.39 - Review candidate

- Further research can recover a saved suggestion after a delivery interruption
  without generating it again. An unconfirmed generation is distinguished
  from an intentionally empty result. Neither changes the original answer.

## 0.1.38 - Local Candidate

- Select a **Further research** question to send it once in Evidence mode.
  With an unsent draft, choose **Replace and send** or **Cancel**. The draft
  stays intact if the recommendation expires or the send fails. A question
  selected against an older answer cannot replace a newer request.

## 0.1.37 - 2026-11-27

- New Evidence and History answers can distinguish prose, code, equations and
  table cells. Their layout is checked against the delivered body; formatting
  cannot create a source citation. Existing answers are read without rewriting
  their text or review records.
- Citation details can show the relevant table row and group multiple uses of
  a passage. An identical correction can resume without confusing two review
  attempts. An unreviewed draft does not gain verified citations.
- Citation cards use the verified answer layout to render selected mathematical
  terms and table cells. Unselected cells remain omitted; the saved assertion,
  original passage and review decision do not change.
- The app listener accepts a larger bounded burst of pending connections during
  browser startup. Binding, authentication and static-file permissions are unchanged.
- Evidence reviewers are instructed to distinguish host-added citation markers
  from missing source support, rather than request a rewrite solely because
  the host has not appended its markers yet. Passage checks and explicitly requested
  quotations, bibliographic details and page references remain required.
- For body-verified tables, reviewers read cells with their labels and equations.
  The guidance distinguishes an explicit tabular calculation from a missing
  reasoning step, without demanding a duplicate prose explanation. Source
  support, requested proofs and negative findings keep their existing checks.
- The passage reviewer distinguishes source-reported inputs within a calculation
  from its derived result. Premise citations still require exact source support;
  they do not assert that the source states the calculated conclusion.
- Further research can suggest a question tied to the answer that was actually
  delivered. Selecting it fills the composer; sending is a separate action.
  Eligible retained explanations with partial citations can also receive
  source-verification questions without upgrading the answer's review status.
  Older results are not backfilled; an empty recommendation remains valid.

See the [technical note and validation scope](docs/RELEASE-0.1.37.md).
The v0.1.21 tag and assets remain unchanged. Broader review-optimization
experiments are not included.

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
