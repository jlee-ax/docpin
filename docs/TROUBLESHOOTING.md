# Troubleshooting

<p align="center"><a href="../README.md">DocPin</a> · <strong>English</strong> · <a href="TROUBLESHOOTING.ko.md" lang="ko">한국어</a> · <a href="TROUBLESHOOTING.zh-CN.md" lang="zh-CN">简体中文</a> · <a href="TROUBLESHOOTING.ja.md" lang="ja">日本語</a></p>

Start with the plugin's **status** and **doctor** actions. They inspect the owned
installation without a research question. Keep only minimal redacted diagnostics.

| Symptom | Next step | Avoid |
| --- | --- | --- |
| Plugin absent from Codex | Check source registration/install; reopen Codex after active work if stale | Deleting app/research to refresh a plugin list |
| Docker missing or starting | Follow the current setup’s Docker prompts. If Windows needs a WSL 2 restart, sign back in to the same account to resume | Starting a second setup while the first is pending |
| Incomplete Docker installation after a Windows per-user uninstall | Check what the Docker uninstaller left in the user installation folder. DocPin preserves unrecognized remnants | Deleting unrelated Docker data |
| Port in use | Reuse the owned instance or explicitly select alternate ports | Killing an unknown process |
| Nonempty unmanaged folder | Confirm correct home and installation record | Overwriting or silently creating another research space |
| Multiple installations | Choose the intended existing home | Merging folders/copying account files |
| Authentication required | Complete DocPin's official OpenAI flow | Pasting secrets in chat/copying Codex credentials |
| Model unavailable | Choose an available model in Model settings; connection-check before saving | Expecting silent model substitution |
| Loading document / Model settings persists | Check status/doctor, reload once, report if persistent | Resetting research or repeated blind refreshes |
| Quick works, Evidence preparing | Check parser readiness; allow initial parsing to finish | Treating Quick as independently reviewed Evidence |
| History unavailable | Wait for reviewed knowledge to enter current research | Assuming every PDF immediately creates a graph |
| Busy update/stop | Finish work or explicitly authorize cancellation | Force-killing/retrying indefinitely |
| Download/hash failure | Retry once on reliable connection; report persistent failure | Disabling verification/unverified mirrors |

## A theoretical foundation has no new assessment

If the draft fails output validation, DocPin can use its remaining author attempt
with the same passages and model settings. The background worker resumes when
the research is idle. An independent review still determines whether to publish
an assessment. A second invalid draft ends the attempt. Its diagnostic records
the validation rule and omits the draft and the source text.

### An exhausted quotation error from 0.1.41

On 0.1.42, the installation owner can request one new assessment for a
candidate whose retained 0.1.41 job spent both drafting attempts and recorded
a `quote` error before independent review. Send the following JSON to the
installation's private `POST /api/history/foundations` endpoint. Use the
original failed job's `scope_id` and `input_hash`, and the candidate's key
in that job's `inputs`.

```json
{
  "action": "retry_failed_author",
  "scope_id": "<original research scope>",
  "input_hash": "<original job input hash>",
  "candidate_id": "<affected candidate id>"
}
```

An `accepted` value of `true` means the request is queued. DocPin checks
the original source passages and model settings again before starting. The
new draft selects passages by ID, and DocPin supplies their exact text to an
independent reviewer. The original failure stays on record. An independent
reviewer's rejection remains final for those inputs.

### A retained 0.1.39 job with an unused drafting attempt

Version 0.1.39 recorded some author failures without their cause. If the local
runtime log identifies an author output validation failure, the owner can request
one retry of the retained job through the private
`POST /api/history/foundations` endpoint. Send `action` set to
`retry_failed_author` with the retained job's `scope_id`, `input_hash` and
the affected `candidate_id` from its `inputs`. The scope, source fingerprints,
frozen passages, model settings and unused attempt must still match. DocPin
saves an accepted request even while other research is running. The worker
uses the remaining attempt when it can resume, then sends a valid draft for
independent review.

### A 0.1.39 job displaced on 0.1.40 with an unused drafting attempt

For this older recovery procedure, the installation owner can
stage an earlier local journal and a journal captured after displacement.
Both snapshots must come from the same uninterrupted research history on
this installation. The journals must account for the intervening model calls
through the current state and show that the failed draft's remaining attempt
was never spent. Use the SHA-256 digests recorded for those two files. From the installed app directory, run
the bundled helper with the installation's Python:

```sh
python -B scripts/foundation_recovery_import.py --data-dir "<existing data directory>" --prior "<earlier journal>" --prior-sha256 "<earlier SHA-256>" --displaced "<later journal>" --displaced-sha256 "<later SHA-256>" --candidate-id "<candidate id>" --input-hash "<job input hash>"
```

Then send the same private retry request described above. Staging leaves
the active journal and its current task intact. Keep both journals local
because they contain research passages. If their records cannot establish
an unused attempt, the helper declines the import.

## Known First-Open Observation

One Windows Codex first-open view remained on loading labels while APIs/startup
assets responded normally. One reload restored document/model display without
reinstall or account changes. The cause was not established. This is an observed
limitation, not a claim that every loading issue has that cause or remedy.

## Report A Problem

Use [Issues](https://github.com/jlee-ax/docpin/issues) with release version, OS/CPU,
relevant Codex/Docker versions, steps, expected/actual result and minimal redacted
error text. Use a non-confidential reproduction. Do not include personal paths,
tokens, account files, private documents, exports or full logs. Use
[private reporting](https://github.com/jlee-ax/docpin/security/advisories/new) for security.
