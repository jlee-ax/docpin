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

The PowerShell execution-policy option is per process. Supported architectures
are Apple Silicon and Windows x64 only.

When the user requests installation and launch, use `setup`. A fresh installation
verifies the bundle, prepares checksum-pinned private Python/Node, the retained
Pi selection, SDK/extension loading and pinned container images, then starts.
For an existing app it opens the installed release, completing or reverting an
already approved pending launch. It never authorizes a new version. Use manage
for stable enrollment, update checks and version-specific user approval.
For installation without launch use `install`. Plugin
installation alone grants neither app installation nor permission to start.
Explain downloads and disk requirements before first setup.

### Windows desktop setup

For a Windows request to install **and open** DocPin, link the installed plugin
folder and name **DocPin Setup.cmd**. If Codex shows a folder preview, **Open**
(Open in Default app) opens that folder in File Explorer. The user opens the
named file there. The user starts
the installer from their own Windows desktop. Never launch it through another
process on their behalf or change their permissions. Keep ordinary management
and installation without launch on their existing paths.

The installer reads the signed-in user's recorded installations and asks about
Docker Desktop only when setup needs it. Explain that Windows or Docker can
request approval, and that DocPin will open in their default browser. WSL 2
preparation or an earlier Docker uninstall can require a restart. They choose
when to restart and sign back in to the same account. The same installer
continues even with Codex closed. Do not ask for a second chat
request or a second Docker decision. To withdraw approval while waiting for a
restart, the user can reopen the same installer for that location and cancel
the pending setup. A preview, starting the installer, and a
pending restart do not establish that DocPin opened.

If this request specifies a nondefault installation folder or ports, preserve
the choices. Save a new data-only JSON settings file in the user's current
shared project and supply its location. Use UTF-8, `schema` 1,
`release_manifest_sha256` equal to the lowercase SHA-256 of the installed
`docpin-release.json`, and `home` equal to the selected absolute Windows
folder or null for normal recorded-location lookup. Include integer `port`,
`docling_port` and `search_port` (defaults 8765, 5001 and 8888).
Link the installed plugin's **DocPin Setup with Settings.cmd** folder instead.
The user opens that file, selects the saved settings and sees the folder and
ports before setup proceeds. An existing installation keeps its recorded ports.
If the requested values differ, the installer shows both sets and asks whether
to continue with the recorded values. Keep research, account details, commands and
Docker approval out of the settings file. Stop if the selected location is
inaccessible. Resolve ambiguous existing installations with the user.

### macOS setup

Run `setup` first on macOS. An existing compatible local Linux engine is reused; a
stopped Docker Desktop can be started by fresh setup. Only
`state=docker_consent_required` calls for a Docker installation decision. Ask
in this chat whether to install Docker Desktop for DocPin's document analysis
and search. Offer **Install Docker Desktop** and **Not now**. Leave the Docker
license and OS permission dialogs to the user. An installation request by itself
does not answer this question.

After the user's explicit choice, continue this request yourself. Use the same
native bootstrap, home, ports and browser choice, with the exact returned
request ID. Append `--docker-decision install --request-id <id>` to
`setup`. Substitute `later` for a negative answer, or `cancel` if
the user stops an approved prerequisite. A client-side timeout is not a second
approval: follow the original process while it is running. Do not run another
installer. Show significant setup phases and wait for the result.

On `open_in_codex`, show the returned verified loopback URL in the in-app browser.
Reuse the existing tab for that URL if present. Once the DocPin page is visible,
acknowledge it with the same native setup command, decision `opened` and request
ID. If opening fails, use the same verified URL from setup again. For
`verify_open_window`, check the requested browser for the exact URL and reuse
its tab. If that browser has no such tab, open the verified address and
acknowledge the visible page in the same way. On
`opened_in_browser` or `already_completed`, the handoff is already
accounted for. An unresolved prerequisite or a pending restart is not a running
DocPin installation.

### Existing installations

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
