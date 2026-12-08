---
name: setup
description: Install and open DocPin on Apple Silicon macOS or Windows x64 using its private runtimes. Not for answering paper questions.
---

Resolve PLUGIN_ROOT two levels above this skill's directory. Confirm plugin.json,
docpin-release.json and app/ exist. Never assume the working directory. Quote
absolute paths. Read [requirements](../../README.md) and [privacy](../../PRIVACY.md).

Use the native bootstrap, never a system Python or Node:

- macOS: `/bin/sh "<PLUGIN_ROOT>/docpin.sh" <action>`
- Windows: `powershell.exe -NoProfile -ExecutionPolicy Bypass -File "<PLUGIN_ROOT>/docpin.ps1" -Action <action>`

The PowerShell execution-policy override is per process, not a machine change.
Supported architectures are Apple Silicon and Windows x64 only.

When the user requests installation and launch, use `setup`. It verifies the
bundle, prepares checksum-pinned private Python/Node, the retained exact Pi
selection, SDK/extension loading and pinned container images, installs or safely
updates, then starts. For installation without launch use `install`. Plugin
installation alone grants neither app installation nor permission to start.
Explain downloads and disk requirements before first setup.

Run `setup` first. An existing compatible local Linux engine is reused; a
stopped Docker Desktop can be started by fresh setup. Only
`state=docker_consent_required` calls for a Docker installation decision. Ask
in this chat whether to install Docker Desktop for DocPin's document analysis
and search. Offer **Install Docker Desktop** and **Not now**. On Windows say
that WSL 2 may need installation or an update and a restart, and that the same
user's next sign-in can finish setup and open DocPin in their default browser
even if Codex is closed. Leave the Docker license and OS permission dialogs to
the user. An installation request by itself does not answer this question.

After the user's explicit choice, continue this request yourself. Use the same
native bootstrap, home, ports and browser choice, with the exact returned
request ID. On macOS append `--docker-decision install --request-id <id>` to
`setup`; on Windows append `-DockerDecision install -RequestId <id>` to
`-Action setup`. Substitute `later` for a negative answer, or `cancel` if
the user stops an approved prerequisite. A client-side timeout is not a second
approval: follow the original process while it is running. Do not run another
installer. Show significant setup phases and wait for the result.

On `restart_pending`, tell the user to restart Windows when convenient and
sign back in to the same account. Its one-time continuation takes over. On
`open_in_codex`, show the returned verified loopback URL in the in-app browser.
Reuse the existing tab for that URL if present. Once the DocPin page is visible,
acknowledge it with the same native setup command, decision `opened` and request
ID. If opening fails, use the same verified URL from setup again. For
`verify_open_window`, check the requested browser for the exact URL and reuse
its tab. If that browser has no such tab, open the verified address and
acknowledge the visible page in the same way. On
`opened_in_browser` or `already_completed`, the handoff is already
accounted for. An unresolved prerequisite or a pending restart is not a running
DocPin installation.

Use `start` only on a launch request, then `status`. Open only the controller's
verified loopback URL in the in-app browser. For a requested default browser,
add `--open` on macOS or `-Open` on Windows. DocPin does not start at every login.
Pi/OpenAI sign-in remains user-owned, distinct from Codex login; authorization
happens on OpenAI, never by pasting credentials into chat.

For an explicitly chosen nondefault home use `--home "<HOME>"` before the action
on macOS or `-DocPinHome "<HOME>"` on Windows, consistently across commands.
Use port options only for user-chosen ports. A preparation failure leaves the
previous app active; report the specific prerequisite and resume only after it
is addressed. Do not replace this controller with ad hoc Docker/npm/launcher
commands or a development checkout. Do not inspect research or account stores.
Without an explicit home the bootstrap reuses a recorded installation after
checking its installation id. Check `status` before proposing a new folder.
If it reports multiple or unavailable recorded locations, ask for the intended
existing home instead of creating another installation. Preserve that choice.
Keep Quick/Evidence/History analysis in DocPin, not this management conversation.
