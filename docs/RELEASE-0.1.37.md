# 0.1.37 Technical Note

<p align="center"><a href="../README.md">DocPin</a> · <strong>English</strong> · <a href="RELEASE-0.1.37.ko.md" lang="ko">한국어</a> · <a href="RELEASE-0.1.37.zh-CN.md" lang="zh-CN">简体中文</a> · <a href="RELEASE-0.1.37.ja.md" lang="ja">日本語</a></p>

This release carries the answer-presentation and recovery fixes prepared against
v0.1.21, with targeted corrections identified during installed QA. The broader
review-optimization experiments are excluded. Foundations selection and approval
policy, review-call budgets and citation authority are unchanged.

## Answer Preservation

New Evidence and History answers distinguish literal prose, code, math and table
cells. Presentation spans are bound to the delivered text. A damaged layout
falls back to readable text without granting a citation or changing a review
decision. Old answers are reopened without rewriting their body or review
records; formatting that was never recorded cannot always be reconstructed.

Formatting failures can retain an authored explanation for the existing review
path. Identical correction text keeps the correct review-attempt identity across
restart. A retained unreviewed draft or source extract remains explicitly
different from an approved explanation.

Citation cards distinguish a passage confirmed against the PDF from commentary
and visual interpretation. They can display a cited table row and group the
separate uses of the same passage while preserving each use's provenance.

For a selected term inside a verified mathematical span, a citation card reuses
that span's formatting without extending the selection. A partial table row
uses its original column headings and leaves unselected cells omitted. Ambiguous
matches and incomplete mathematical fragments retain their literal text. These
display operations neither rewrite the stored assertion nor confer source authority.

## Browser Startup

The app's HTTP listener requests a pending-connection backlog of 128 before
accepting connections. This accommodates simultaneous browser module requests
without changing the listener address, authentication, allowed routes or model
execution. The change is common to macOS and Windows.

## Review Handoff

The writer supplies source-use proposals rather than citation markers. Independent
reviews check the exact claims and passages; the host subsequently inserts only
approved citation occurrences. The reviewer now receives that ordering as a
trusted instruction. Missing a future host marker is not a reason to rewrite an
otherwise supported answer. Missing evidence, incorrect attribution, and omitted
quotations, bibliographic fields or page references explicitly requested by the
user remain review findings. No historical verdict is upgraded.

For a table whose layout matches the exact answer body, the same reviewers are
also instructed to read labels, cells and mathematical expressions together.
Natural-language labels participate in language identification. An operation
already expressed in the table does not require a duplicate prose statement;
unsupported counts, ambiguous operands and genuinely missing requested proof
steps remain review defects. This is interpretation guidance, not a host-side
approval rule or an additional review call.

The existing passage reviewer distinguishes source-reported inputs from a
calculated result. An input expression written inside a calculation can be a
derivation premise when the target identifies its quantities and roles and the
selected passage verifies them. Its citation supports those inputs, not a claim
that the source printed the resulting value. Missing inputs, mismatched
populations and unsupported transformations retain their independent checks.

## Further Research

Recommendations begin with the answer actually delivered. Every proposal binds
to an exact passage and a specific continuation of that explanation. For an
eligible retained explanation, including one with partial citations, the host
constructs a verification question without treating the explanation as true.
The retained body, source generation and citation list must still match.

Selecting a suggestion fills the composer; the user chooses whether to send it.
Empty suggestions are valid. Errors, source-only extracts and old records are
not backfilled. Recommendation generation neither changes the answer's review
status nor grants History knowledge authority.

## Package and Reproduction

The plugin, application and installer manifest share version 0.1.37. Each app
file is covered by the installer manifest; [release-inventory.json](../release-inventory.json)
covers the complete plugin. The release assets include the reproducible ZIP and
its SHA-256 file. The v0.1.21 tag and assets are retained unchanged.

From this tag, using a new output directory:

```sh
python3 -B tools/build_release.py --output dist
python3 -B tools/verify_release.py --archive dist/docpin-0.1.37.zip
```

The History release marker extends the previous verification record and binds
the changed runtime. Existing research capacity and source-generation rules are
preserved. Research archives, account material and QA fixtures are excluded
from the package.

## Validation

The sealed ZIP (`eaa10a432a530019b3c30cc8f0db64197dcd4c4b5e63cfec8ebae11e84b5f1d8`)
passed all 17 local package checks.

- Native macOS: a fresh install and an upgrade from stock 0.1.21 each completed
  one live provider-backed question. Restart preserved each answer body and
  review trace exactly.
- Managed macOS QA: all 34 archives and both actual 0.1.36 answers were preserved
  across the update and restart. The older rate answer was read by exact archive
  ID and rendered in a browser-local view; the latest partial answer reopened
  through the normal app. No new QA question was submitted.
- Managed macOS update: a follow-up restart verified preservation of all 1,766
  archives, saved state, and semantic, source and evidence bindings. Automatic
  timestamp and index refreshes did not change research content.
- Windows portable: private CI used the exact ZIP for a browser submission with
  a scripted worker, then restarted the server and reopened the answer in a
  fresh browser. This did not verify a native Windows installation or a Windows
  provider call.

Release requires a clean Git export that reproduces the sealed ZIP byte for byte.
Historical checks are recorded separately in [VALIDATION.md](VALIDATION.md).
