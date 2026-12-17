# DocPin Codex Plugin

Install and manage a local PDF research app through Codex. Apple Silicon macOS and
Windows x64 are supported. This desktop-only plugin uses setup/manage skills,
not lifecycle hooks or a remote hosted service.

[Overview](https://github.com/jlee-ax/docpin)
· [Installation](https://github.com/jlee-ax/docpin/blob/v0.1.50/docs/INSTALL.md)
· [한국어 설치](https://github.com/jlee-ax/docpin/blob/v0.1.50/docs/INSTALL.ko.md)
· [Management](https://github.com/jlee-ax/docpin/blob/v0.1.50/docs/MANAGEMENT.md)

## Setup

Use the setup skill from this installed plugin. Native entrypoints:

```text
macOS: /bin/sh "<PLUGIN_ROOT>/docpin.sh" setup
Windows: powershell.exe -NoProfile -ExecutionPolicy Bypass -File "<PLUGIN_ROOT>\docpin.ps1" -Action setup
```

The Windows execution-policy override is process-only. Setup verifies payload,
prepares private pinned Python/Node/Pi, checks Docker and digest-pinned images,
then starts the owned app. System Python/Node/PATH are not replaced. Docker
licenses, OS prompts and OpenAI authorization require user action. Plugin
installation alone does not authorize app installation or start.

Recommended: 16 GiB RAM, about 8 GiB available to Docker, 10 GiB free disk after
Docker setup, plus research storage. Windows uses WSL2/Linux containers. Intel
Mac, Windows ARM and remote Docker are unsupported. Inference is not all-local.

## Management And Retention

Use the manage skill for `status`, `doctor`, `start`, `stop`, `rollback`
or `uninstall`. `install` prepares/installs without starting; `prepare` only
prepares dependencies. Respect active work; cancellation is an explicit choice.

For a GitHub stable installation, open **DocPin updates** beside the theme
button. Manual is the default. Choose automatic checks with a notification or
automatic installation when idle. Changes take effect when saved. The app
checks while running, not as a login service. It defers switching during research.

For a pinned installation, first opt in with `channel` from this verified
package. Codex CLI and Git are required. On the CLI, use `check-update` to refresh the
plugin and inspect the stable release. Only after approval, run `update` with
`--approve <value>` or `-Approve <value>` from that check. Existing installations
open their saved app until an approved switch. If the first start is interrupted,
open again. A failed launch restores the last verified compatible app when idle.

Default homes: `~/Library/Application Support/DocPin` (Mac),
`%LOCALAPPDATA%\DocPin` (Windows). Explicit `--home` before the macOS action or
`-DocPinHome` on Windows selects a custom home. Otherwise the manager checks
recorded installation IDs and reuses a unique valid installation. Do not create
a fresh folder to bypass a missing/ambiguous record.

Updates preserve saved ports, research, settings and accounts. Plugin refresh,
app update and approved Pi updates are separate. Stop before uninstall. App
uninstall preserves research, Vault, settings, accounts, private runtimes and a
standalone controller; keep its returned paths for later management. Plugin
removal alone does not stop an already-running app. Research erasure is separate.
Shared Docker and other applications are untouched.

Codex login and DocPin's Pi/OpenAI authorization are separate. Never copy account
files or paste tokens in chat. See [privacy](PRIVACY.md), [license](LICENSE) and
[third-party notices](NOTICE.md).
