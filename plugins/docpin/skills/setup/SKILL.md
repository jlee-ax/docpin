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

Docker is shared: never silently install, upgrade or uninstall it. If unavailable,
guide the user through the official Docker Desktop installer, license agreement,
OS permissions and Linux-engine startup. Windows WSL may require a restart.
Then resume the same command. Do not bypass terms, elevate privileges without
approval, kill a port occupant or change the user's Docker context.

Use `start` only on a launch request, then `status`. Open only the controller's
verified loopback URL in the in-app browser. For a requested default browser,
add `--open` on macOS or `-Open` on Windows. No automatic OS startup is installed.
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
