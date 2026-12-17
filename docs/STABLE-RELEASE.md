# Promoting a GitHub release to stable

A DocPin Git registration follows a **branch**, not the latest release page.
Keep that branch separate from main. Never point it at a prerelease or an
unpublished build. A hotfix is a higher version, not a forced branch rewind.
[App consent and recovery](MANAGEMENT.md) remain local to each installation.

## Native qualification before a tag

Build once, outside the checkout. Use that **identical archive**, its SHA-256,
and the same four test files on an Apple Silicon Mac and an x64 Windows host.
The test uses a local Linux Docker engine, Git, a native Codex CLI supporting
Git marketplaces, Python 3.12 or newer, and three free loopback ports. No
model login, cloud credentials or user library are needed. Use a new, short,
writable output path on a volume shared with the engine. Do not copy or
mount an existing DocPin home. The runner exits if the path exists.

```sh
python -B tools/build_release.py --output <new-directory>
python -B tools/stable_upgrade_qa.py --archive <zip> --sha256 <digest> --output <new-path>
```

Use the shell's actual paths in place of placeholders. Select a different
first port with `--port`, or supply the system Docker Compose plugin location
with `--compose-dir`. With a nondefault Docker context, explicitly select a
local socket or named pipe in the QA process environment. The runner isolates
Codex, Git configuration, Pi, installation, runtime and research. It downloads
public dependencies and uses the host Docker cache. It does not publish refs,
change Docker settings, or prune unrelated images. It removes only its own
stopped containers and networks. Check cleanup before removing test output.

The candidate supplies the installer and fixed controller. The test advances
a disposable Git mirror across the published tags pinned in
`tools/stable_upgrade_qa.py`; public immutable release digests are checked
against the plugin bytes. These are real older app payloads, not claims that
a future release is already public. When changing the historical corpus,
review the tag commits and asset hashes independently. Never create a fake
GitHub release or bypass verification to make a candidate eligible.

1. Confirm that only the plugin advances before consent. A wrong approval,
   an active claim and an undelivered result must all block the app switch.
2. Confirm a normal update. Kill the update process just after replacing
   the app pointer and before committing the next journal state. Reopen
   normally with an intact candidate; repeat with an unusable candidate.
   Verify automatic restoration, not just a pointer change.
3. Compare the running instance and worker, PDF bytes and aliases, research
   identity, request archive, settings, Pi version pin and read-back answers.
   Verify there is no duplicate dispatch. The synthetic Quick client claims
   and completes real HTTP requests; this does not test model accuracy.
4. Retain original `result.json` and `observations.jsonl` files outside the
   checkout. Check the hosts, command logs, script and archive hashes, and
   the reported SHA-256 values. Transfer files in binary mode. A verifier
   checks exact native serialization; a digest is not hardware attestation.

Only after both runs and independent review, record the two reviewed results
on the release branch before merge:

```sh
python -B tools/stable_gate.py record --archive <zip> --macos <mac-result> <mac-sha> --windows <windows-result> <windows-sha>
python -B tools/stable_gate.py verify --archive <zip>
```

The record is a separate file in `docs/evaluation`, outside the plugin inventory.
Review it for privacy and include it in the same change. This is not a substitute
for the standard three-runner distribution matrix. A changed package or native
driver invalidates the record. The tag workflow checks native evidence before
CI reuse. The published-release workflow only reads the assets.

Reader-only guide and media changes on pull requests to main and main pushes
run the offline documentation, link and package checks on Ubuntu. They issue
no OS receipts. Tag the release commit with the full main matrix, not a later
documentation-only commit. Changes to plugin Markdown, CI, native evidence or
any unrecognized path still require all three runners. Manual dispatch always
runs the full matrix; it cannot replace a main push for promotion.

## Publisher controls

Configure enforced restrictions on creating, updating, deleting and force
pushing `refs/heads/stable` before first use. Limit the bypass list to the
designated release identity and audit that list; active rule names alone do
not identify bypass actors. Reserve `stable` exclusively for this branch.
Enable immutable releases before publication. A tag, a release and advancing
the branch are separate decisions. Ordinary CI is read-only, and these checks
do not prevent a repository administrator from using other GitHub interfaces.

After approval, use a clean checkout of the exact tagged main commit. Keep
the verified ZIP and adjacent checksum outside the checkout. Verify the
published-release workflow, GitHub CLI release and asset attestations, and
the exact main push's three OS receipts within 24 hours. Use GitHub.com for
both repository and workflow API calls. First run the read-only command:

```sh
python -B tools/promote_stable.py --archive <zip>
```

A designated publisher may repeat it with `--publish-sha256 <digest>` only
after reviewing the output and authorizing that exact distribution. It
does not create tags or publish releases. It requires a higher version,
unchanged plugin permissions and catalog, and a fast-forward to the
published commit. If anything fails, keep the previous stable ref. After
promotion, verify a clean Codex profile against the public branch and repeat
the consent and restart checks before announcing availability.

Codex owns plugin refresh and may read a Git marketplace before the app
gets control. Branch protection and publisher review are therefore essential.
The pinned helper verifies the app, not every operation of the Codex client.
No scheduler, automatic app activation or guarantee of refresh while closed
is implied.
