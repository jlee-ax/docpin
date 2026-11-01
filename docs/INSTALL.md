# Install DocPin

[Overview](../README.md) · [한국어](INSTALL.ko.md) · [Manage/update](MANAGEMENT.md)

## Requirements

| Component | Supported configuration |
| --- | --- |
| Computer | Apple Silicon Mac or Windows x64 |
| Codex | A desktop build with plugin support, signed in under your OS user |
| Docker | A working local Linux engine; Windows uses Docker Desktop with WSL2/Linux containers |
| Resources | Recommended 16 GiB RAM, about 8 GiB available to Docker, 10 GiB free disk after Docker setup; research needs extra storage |
| Model access | An eligible OpenAI account connected inside DocPin through Pi; provider limits apply |
| Network | GitHub, official runtime downloads, npm, container registries, model provider and requested source sites |

Intel Mac, Windows ARM, remote Docker and multi-user/public-server deployments are
not supported. You do not need system Python or Node. First setup downloads
runtimes and images; it is not an offline installer.

## 1. Add The Plugin

In Codex, request:

> Add the DocPin plugin marketplace from https://github.com/jlee-ax/docpin at tag v0.1.21 and install DocPin. Then help me set it up without replacing existing research or accounts.

The official CLI equivalent is:

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.21
codex plugin add docpin@docpin
```

The source and plugin are both named **DocPin**. This is a GitHub repository source,
not an official-directory listing. If the desktop list is stale, finish active
Codex work and reopen Codex. A CLI receipt does not prove desktop GUI compatibility.

An existing private-test `DocPin Local` source is separate. Do not run two setup
requests concurrently. When replacing it, remove only its Codex plugin entry,
not the app/data folder. The public setup skill checks the existing installation
ID and reuses its recorded home instead of creating another app.

## 2. Run Setup

Run the plugin's **setup** skill or ask Codex to set up and open DocPin.
The packaged native entrypoints used by the skill are:

```sh
# macOS; use the installed plugin's actual absolute path
/bin/sh "<PLUGIN_ROOT>/docpin.sh" setup
```

```powershell
# Windows; use the installed plugin's actual absolute path
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "<PLUGIN_ROOT>\docpin.ps1" -Action setup
```

The execution-policy override is process-only. Do not paste `<PLUGIN_ROOT>`
literally or guess a cache version. Codex should use the installed skill's path.

Setup verifies payload/download hashes; prepares private Python 3.14.10, Node
24.22.2 and baseline Pi 0.87.1; checks Docker; prepares digest-pinned parser/search
images; installs and starts the app. An approved compatible Pi 0.87.x choice is
preserved. System PATH/Python/Node are not replaced.

If Docker is missing or stopped, complete its official setup/start steps first.
You must review licenses, OS permissions and Windows WSL/restart prompts. DocPin
does not accept them for you, silently update shared Docker or stop other apps'
containers. Repeat the same setup request to resume preparation.

## 3. Connect And Open A PDF

Open only the verified loopback URL returned by setup. The default is
`http://127.0.0.1:8765`, but a conflicting port may require a user-selected alternate.
Do not stop an unrelated process to free a port.

DocPin may ask you to authorize Pi on OpenAI's official page. **This is separate
from Codex sign-in.** Never paste passwords/tokens in chat. New installations use
light mode and GPT-6 Luna; saved preferences survive updates. If that model is
unavailable to your account, choose an available model in Model settings and
complete its connection check. There is no silent substitution.

Open a PDF URL or upload a PDF. Quick can work while parsing prepares Evidence.
History requires reviewed knowledge from the current research. Read
[privacy](../PRIVACY.md) before processing confidential documents.

## Locations And Verification

- macOS app home: `~/Library/Application Support/DocPin`
- Windows app home: `%LOCALAPPDATA%\DocPin`
- Private runtimes: adjacent to the selected app home.
- Default app/parser/search ports: 8765/5001/8888; saved choices are retained.

Location records let later conversations find the same app. Multiple installations
or a missing location require a choice, not an automatic fresh installation.

Releases provide a plugin ZIP, SHA256 file and file inventory. The ZIP is a portable
plugin package, not a signed native OS installer. Normal installation uses the
repository marketplace. To check an independently downloaded ZIP:

```sh
shasum -a 256 docpin-0.1.21.zip
```

```powershell
Get-FileHash .\docpin-0.1.21.zip -Algorithm SHA256
```

Compare with the SHA256 file on the same official release. A checksum is an
integrity check, not a publisher signature. Do not trust unrelated mirror hashes.

[Manage/update/remove](MANAGEMENT.md) · [Troubleshooting](TROUBLESHOOTING.md)
