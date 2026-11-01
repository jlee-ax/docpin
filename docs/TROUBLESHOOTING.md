# Troubleshooting

Start with the plugin's **status** and **doctor** actions. They inspect the owned
installation without a research question. Keep only minimal redacted diagnostics.

| Symptom | Next step | Avoid |
| --- | --- | --- |
| Plugin absent from Codex | Check source registration/install; reopen Codex after active work if stale | Deleting app/research to refresh a plugin list |
| Docker missing/not ready | Start a supported local Linux engine, complete Docker/WSL prompts, repeat setup | Installing another VM or stopping other containers |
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
