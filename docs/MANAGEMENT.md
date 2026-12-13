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

## Update Through A Tag

1. Read the new release's changelog/support scope. Back up research through Research
   Vault when appropriate. Exports are private material.
2. Add/update the GitHub marketplace at the new verified tag and install the new
   plugin. Confirm which plugin version Codex will use.
3. Ask the new plugin to **update the existing app**, preserving home, ports and
   data. Plugin refresh alone does not update a running app.
4. Confirm the returned app version/health. Do not create a second installation
   to bypass missing-location or busy errors.

Register the plugin at the same tag as the [installation guide](INSTALL.md), then request the app update in Codex.

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.47
codex plugin add docpin@docpin
```

Pinned tags do not follow future versions automatically. Future releases provide
their own tag. Never replace published tag/package bytes under the same version.
App updates are not zero-downtime. Pi's user-approved in-app update is separate.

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
