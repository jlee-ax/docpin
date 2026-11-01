---
name: manage
description: Open, inspect, stop, update or remove DocPin while preserving research and accounts. Not for paper analysis.
---

Resolve PLUGIN_ROOT two levels above this skill's directory. Confirm plugin.json,
docpin-release.json and app/ exist; quote absolute paths. Use the native bootstrap:

- macOS: `/bin/sh "<PLUGIN_ROOT>/docpin.sh" <action>`
- Windows: `powershell.exe -NoProfile -ExecutionPolicy Bypass -File "<PLUGIN_ROOT>/docpin.ps1" -Action <action>`

Actions:
- `status` / `doctor`: observed diagnostics only; never submit a model request.
- `start`: only when requested. Reuse an owned instance; open only the returned
  verified loopback URL. For an explicitly requested default browser add
  `--open` (macOS) or `-Open` (Windows).
- `stop`: respect busy responses. Add `--cancel` / `-Cancel` only on explicit
  user authorization to cancel this owned launch, never as an automatic retry.
- `update`: only when requested, using the new plugin's bootstrap. Prepare all
  dependencies before switching the app; let the controller handle rollback.
- `rollback`: restore the retained compatible version; then start only on request.
- `uninstall`: remove app releases but retain research/settings, the standalone
  controller, private runtimes and Pi account. Shared Docker is never removed.

For an explicitly chosen home, use `--home "<HOME>"` before the macOS action or
`-DocPinHome "<HOME>"` on Windows. Never silently change ports. A busy operation
does not authorize retry loops, forced process termination or data deletion.

Without an explicit home the bootstrap reuses its recorded installation, after
checking the installation id. Run `status` before proposing a new installation.
If multiple or unavailable locations are reported, ask which recorded home to
use. Never invent a new folder because the conventional default is nonempty.
Older installations can be recorded by one successful `status` with their exact
home. The locator contains only paths and installation ids, never account data.

Plugin refresh, app updates and user-approved Pi updates in DocPin settings are
distinct. For full plugin removal, stop/uninstall the app first, then use Codex
plugin removal. Removing the plugin alone does not stop an independent runtime.
Keep the reported standalone controller and private Python paths before removing
the plugin, so status/stop/removal remain available without the plugin cache.

Do not read research, documents, account stores or tokens. Do not fall back to
developer launchers, Docker/npm commands or alternate interpreters after errors.
See [management and retention](../../README.md) and [privacy](../../PRIVACY.md).
