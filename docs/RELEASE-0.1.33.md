# 0.1.33 Technical Review Note

This is an unpublished review candidate. Installation instructions in the public
guides still refer to the last published tag, v0.1.21.

## What changed

New grounded answers keep prose literal and can record the exact ranges of
code, inline and display math, and table cells. Review and readback check the presentation against
the same body. A citation has a separate source and position binding; a marker
that merely looks like a citation is not enough. If a new layout cannot be
verified, the text remains readable. Legacy rendering is a read-time compatibility
path, not a migration: missing structure or citation authority cannot always be
reconstructed.

In Evidence, a preserved explanation may enter the ordinary review path after a
formatting failure. A correction with identical wording retains its own review
attempt, including across a restart. An unreviewed draft or an extract is not a
reviewed explanation and cannot confer verified citations or History authority.
Citation previews group uses of the same passage and can show the cited table row.

Further research uses a passage from the delivered answer. For eligible new
unreviewed explanations, the suggested question asks the reader to **verify**
the passage rather than assume it is true. Extracts, errors and legacy records
do not acquire new authority or recommendations. Generating no suggestion is a
valid result. Selecting a suggestion does not submit a question.

Foundations selection and approval policy are unchanged. This candidate does
not change model-call budgets or include review input compression or other
review optimization experiments.

## Package identity

| Item | SHA-256 |
| --- | --- |
| Published v0.1.21 ZIP | `51ce84306d123c0c26ba4c02b6b5baa3d68982df5c7830d2fde1206d95afd7c4` |
| Frozen app source manifest | `a1f73f1ee5b7d1f8d45613ac58064bb2909e8ed25923b2a49a176d2e56275bc6` |
| 0.1.33 app payload | `e692d45cc042897ec67c3d1fe83bd79cd332d4746ea87b3a46cc062e44a5718f` |
| 0.1.33 plugin ZIP | `cb015a6a4490f718b92a9fb0f533964b459e22151ee252bb61738db14f7f97ac` |

Of the 248 frozen app files, only the release version in `package.json` and the
derived History marker differ in the ZIP. The installer manifest covers every app
file; the [release inventory](../release-inventory.json) covers all 260 package
members. The marketplace catalog selects `plugins/docpin`; its descriptor has
no version field. The selected plugin and its app both declare 0.1.33.

## Reproduction and scope

With a new, empty output path:

```sh
python3 -B tools/build_release.py --output dist
python3 -B tools/verify_release.py --archive dist/docpin-0.1.33.zip
```

The local build produced the ZIP hash above with two independent writers.
The packaged installer verified the bundle without installing it. The old
History marker was rejected on the candidate bytes. The new marker binds the
tested runtime and extends the full prior gate: 168 published entries plus the
intermediate candidate entry remain unchanged. The sealed app passed fresh
History activation, persisted SQLite selection, restart and migration checks
with temporary synthetic state. The released 20,000-node/60,000-edge capacity
policy is unchanged; this is not a new scale measurement.

Staged tests also exercised Evidence and History presentation, correction and
review restart paths with scripted responses, citation binding, and follow-up
eligibility and lifecycle with synthetic records. No user archive, account
material or test fixture is distributed.

An inherited browser replay passed 15 of 17 cases. The two timeouts were
expectations for a direct-source blockquote without matching PDF origin
information. Both previews showed the expected text as an unverified excerpt.
In a separate Google Chrome replay of the same ZIP, all 19 cases passed:
a matching passage in the source record and identified PDF became a direct
quote; commentary absent from both did not. The checks also covered the table
cells, grouped citation details and navigation to the precise PDF region.
Both replays used synthetic responses, not an installed service.

## Platform checks

**Apple Silicon macOS.** The fresh install and the update from v0.1.21 both
installed the candidate files, but neither first launch reached the app: the
host's default Docker network address pools were exhausted. In a separate run
with explicitly provisioned QA network bridges, the unmodified package completed
one new Evidence question on each path. Each real-provider answer was independently
reviewed as sufficient. After a native restart, the same body and review were
read back; the math, table cells, quoted passage and navigation to its PDF
location were verified again. This does not establish default-network startup.

Two legacy checks have narrower results:

- **Nonmatching PDF:** The seeded v0.1.21 archive stayed byte-identical on
  upgrade. Its saved quote matched the evidence record but was absent from the
  PDF. The table, code, math and last-cell citation reopened before and after
  restart, with **Unverified excerpt**, not **Direct source**. The original
  direct-quote expectation failed both times; this is a negative control, not
  a passing legacy citation with a matching PDF.
- **Rollback:** After returning to v0.1.21, the pre-existing archives were
  byte-identical and the older app returned the original answer body and review
  trace. This verifies storage preservation, not the older viewer's rendering
  of new markup. A positive native reopen of a legacy answer with a matching
  PDF is not claimed here.

**Windows x64.** On an existing standard private CI runner, the portable app
reopened a synthetic answer written by v0.1.21, displayed a scripted worker
answer to a new question submitted in the browser, and preserved math, table
cells and the exact citation after restart. The runner had a Windows-container
engine, not the Linux-container backend required by the native app. Native
fresh install and upgrade were not run; neither was a live-provider answer.

## Review and follow-up

On a separate managed QA installation, two real-provider answers to synthetic
questions were delivered. Neither earned a sufficient verdict:

| Outcome | What was verified | Further research |
| --- | --- | --- |
| Partially supported answer retained | The calculation, table and exact PDF passage displayed correctly. The archive and reader agreed: no approval for the whole answer. | Unavailable for this retained answer. |
| Independently reviewed, limited answer | The review accepted the cited support but not fulfillment of the request. The prepared verdict, stored body and verified citation survived restart. | Closed with no suggestions (`empty`). |

Separately, one real recommendation call on an eligible synthetic unreviewed
draft returned one answer-anchored verification question (`ready`). It reopened
unchanged, without another foreground review or a change to the answer's verdict.
That check does not imply that every eligible answer should receive a suggestion.

Public release remains on hold. These observations do not establish native
Windows compatibility, general model quality or marketplace approval.
