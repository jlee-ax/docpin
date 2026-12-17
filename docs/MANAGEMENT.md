# Manage, Update And Remove

<p align="center"><a href="../README.md">DocPin</a> · <strong>English</strong> · <a href="MANAGEMENT.ko.md" lang="ko">한국어</a> · <a href="MANAGEMENT.zh-CN.md" lang="zh-CN">简体中文</a> · <a href="MANAGEMENT.ja.md" lang="ja">日本語</a></p>

Ask Codex to use **DocPin manage** for the action you want. Inspect the existing
installation first. Do not substitute developer scripts or manual Docker/npm
commands after a manager error.

| Request | Result |
| --- | --- |
| Status / doctor | Inspect installation and compatibility; no model question |
| Open DocPin | Start/reuse the existing instance and saved ports |
| Stop | Stop safely; finish active research/account work unless explicitly cancelled |
| Update | Prepare, switch release, restart if running; failed startup restores a retained compatible release |
| Remove app | Remove code; retain research, accounts, settings, private runtimes and standalone controller |
| Reinstall | Reuse the original home and retained data |

## Stable updates

Use Git and a current Codex CLI with Git marketplace support. If your pinned plugin predates `channel`, follow the [ZIP verification instructions](INSTALL.md) once. Extract the verified release into a new folder. Use that package as `<PLUGIN_ROOT>`; never extract into the app or Codex cache.

1. Ask Codex to switch the existing installation to `stable` once (`channel`). This replaces only the DocPin Git registration, not the running app. If the branch is unavailable, the current registration stays in place. Custom, disabled or managed sources need a separate decision.
2. Ask to check for updates (`check-update`). Codex may also refresh the plugin when starting. The check reports the installed app, actual running version, release link, license and ZIP digest. No scheduled service is required.
3. Approve the displayed release to switch apps (`update`). The one-use approval expires after 15 minutes. A different release, expired approval or busy session requires a fresh check. Let active work finish. A running app restarts; a stopped one waits for the next open.

Automatic updates are optional. On a Mac or Windows installation connected to `stable`, start DocPin 0.1.50 or later. Open **DocPin updates** beside the theme button. Manual checks are the default. Choose notifications to check automatically and install on request, or choose **Automatically update** to install when idle without another approval. Save your choice. A stopped app stays stopped.

| macOS | Windows PowerShell |
| --- | --- |
| `/bin/sh "<PLUGIN_ROOT>/docpin.sh" channel` | `& "<PLUGIN_ROOT>\docpin.ps1" -Action channel` |
| `/bin/sh "<PLUGIN_ROOT>/docpin.sh" check-update` | `& "<PLUGIN_ROOT>\docpin.ps1" -Action check-update` |
| `/bin/sh "<PLUGIN_ROOT>/docpin.sh" update --approve <approval>` | `& "<PLUGIN_ROOT>\docpin.ps1" -Action update -Approve <approval>` |

If interrupted, open DocPin normally. The controller verifies the selected app and its worker or restores the previous compatible app. Check `status`: `activation_pending` is not a completed update. Do not overwrite a research directory, cancel an answer or install a second instance. Pi updates remain separate. The channel uses the public GitHub release and existing Codex registration, not an official store.

## Custom Locations

Setup/manage check installation IDs. Explicit homes take priority. If a choice is
required, use the actual existing home:

```sh
/bin/sh "<PLUGIN_ROOT>/docpin.sh" --home "<EXISTING_APP_HOME>" status
```

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "<PLUGIN_ROOT>\docpin.ps1" -DocPinHome "<EXISTING_APP_HOME>" -Action status
```

Do not merge folders or copy account files. Research Vault export/import is the
supported research transfer path. Separate homes are separate research spaces.

## Remove And Reinstall

Stop/uninstall the app before removing the plugin. Retain the returned
`controller_python` and `controller` paths so the standalone controller can still
inspect/stop the installation without the plugin cache. Removing only the plugin
does not stop an independent app process.

Reinstall the plugin and run setup against the original home. Research/preferences
are reused. Shared Docker, other containers, accounts and global package caches
are not removed. No automatic OS service or lifecycle hook is installed.

## Erasure Is Separate

| Data | Removal |
| --- | --- |
| Current research | Explicit in-app erasure, refused during conflicting work |
| Saved Vault capsules | Separate saved-research removal |
| Exports/backups | Remove copies you control separately |
| Pi/OpenAI authorization | Provider/account revocation controls |
| Private runtimes/controller | Preserved by ordinary uninstall; do not delete while still needed |

Never attach research exports, credentials or entire app homes to public issues.
[Privacy](../PRIVACY.md) · [Troubleshooting](TROUBLESHOOTING.md)
