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

This candidate does not include changes to Foundations selection, review input
compression, model-call budgets or review optimization experiments.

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

Local results are not installed macOS or Windows results. Release sign-off
still requires each installed package to reopen archived answers and complete
a new question through final display, with equations, table cell contents and
source navigation checked. No live-model quality, CodeQL, marketplace approval
or publication outcome is claimed by this packaging report.
