# Install DocPin

[DocPin](../README.md) / Installation · [한국어](INSTALL.ko.md)

Install the plugin in Codex, let setup prepare the local app, then connect your
model account. You do not need to clone this repository or install system Python
and Node yourself.

## Before you start

| Requirement | What you need |
| --- | --- |
| Computer | Apple Silicon Mac or Windows x64 |
| Codex | A desktop build with plugin support, signed in under your OS user |
| Docker | A running local Linux engine; on Windows, Docker Desktop with WSL2/Linux containers |
| Resources | Recommended 16 GiB RAM, about 8 GiB available to Docker, and 10 GiB free disk after Docker setup; research needs extra storage |
| Model account | An eligible OpenAI account; connection inside DocPin is separate from Codex sign-in |

The first setup downloads runtimes and container images. Allow network access to
GitHub, official runtime downloads, npm and container registries. Using the app also
requires access to your model provider and requested source sites. Model credits
are not included; provider access conditions and usage limits apply.

Intel Mac, Windows ARM, remote Docker and multi-user/public-server hosting are not
supported by this release. Read the [data flow summary](../PRIVACY.md) before
working with confidential documents.

## 1. Add the plugin and run setup

In a Codex conversation, send:

> Add the DocPin plugin marketplace from https://github.com/jlee-ax/docpin at tag
> v0.1.21, install DocPin, and run its setup skill. Preserve existing installations,
> research and accounts.

Both the marketplace and plugin are named **DocPin**. This installs from GitHub;
DocPin is not yet in the official plugin directory. Review the installation and
startup requests in Codex. Installing the plugin alone does not start the app.

Setup checks the package and download hashes, prepares dedicated runtimes, checks
Docker, and downloads digest-pinned parser and search images. It then installs and
starts the app. System PATH, Python and Node are not replaced.

**What you should see:** setup reports the installation it used and opens its
verified local address. The default is `http://127.0.0.1:8765`; use the returned
address if you chose another port.

<details>
<summary>Use the Codex CLI instead</summary>

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.21
codex plugin add docpin@docpin
```

Then ask Codex to run **DocPin setup**. A CLI installation receipt alone does not
confirm that your desktop app has loaded the plugin. If its list is stale, finish
active work and reopen Codex before trying again.

</details>

<details>
<summary>Already have DocPin or a “DocPin Local” test installation?</summary>

Setup checks the saved installation ID and location before reusing an app.
Do not run two setup requests concurrently. The private-test `DocPin Local` source
is separate from the public source. When replacing it, remove only its Codex plugin
entry, not the app or research folder. If multiple installations are found, choose
the one you want to keep using. See [management and data preservation](MANAGEMENT.md).

</details>

## 2. Connect your model account

If DocPin asks you to sign in, follow its Pi/OpenAI authorization flow on OpenAI's
official page. **Codex login and DocPin login are separate.** Never paste a password
or token into a conversation. The default setup does not require a provider API key.

New installations start in light mode with GPT-6 Luna. Existing preferences survive
updates. If your account cannot use the selected model, choose an available model
in **Model settings** and complete the connection check. DocPin does not silently
substitute a different model.

**What you should see:** the app shows the selected model after settings load.
If it remains on “Model settings”, inspect the connection state there rather than
assuming that sign-in succeeded.

## 3. Open your first paper

Paste a PDF URL into the document input or use PDF upload. HTML pages are not
accepted as active documents. Quick can work while the parser prepares Evidence.

Try **Quick** with “Find the paragraph describing the main experiment.” Once
Evidence is ready, switch to **Evidence** and ask what the result establishes and
which assumptions it depends on. Hover over a citation to inspect its card; click
to move to the document location.

**What you should see:** the PDF beside the conversation and, for Evidence answers
with citations, links back to the sources. History becomes available after reviewed
knowledge is added. It is not ready merely because a PDF has opened.

## If setup pauses

| What you see | What to do |
| --- | --- |
| Docker is missing or stopped | Complete its official installation or start the engine, then repeat the same setup request. |
| A license, OS permission or Windows WSL/restart prompt | Review it yourself. DocPin does not accept licenses or bypass permissions for you. |
| A port is occupied | Choose unused ports. Do not stop an unrelated process to reclaim the defaults. |
| An installation folder already has unrelated files | Keep those files and choose a separate app folder. |
| The plugin is installed, but the app is not open | Ask Codex to run DocPin setup; plugin registration and app startup are separate. |

Setup does not silently update shared Docker or stop other applications' containers.
For account, document-loading and model issues, see [troubleshooting](TROUBLESHOOTING.md).

## Installation details

<details>
<summary>Runtime versions, locations and ports</summary>

The packaged baseline is Python **3.14.10**, Node **24.22.2** and Pi **0.87.1**.
An approved compatible Pi **0.87.x** choice is preserved. Runtimes are private to
DocPin and live adjacent to the selected app home.

| Setting | Default |
| --- | --- |
| macOS app home | `~/Library/Application Support/DocPin` |
| Windows app home | `%LOCALAPPDATA%\DocPin` |
| App / parser / search ports | `8765` / `5001` / `8888` |

Chosen locations and ports are recorded so a later conversation can find the same
app. A missing location or multiple installations require a choice, not an automatic
fresh installation.

</details>

<details>
<summary>Native setup commands for troubleshooting</summary>

The setup skill invokes these entrypoints using the installed plugin's actual path:

```sh
# macOS
/bin/sh "<PLUGIN_ROOT>/docpin.sh" setup
```

```powershell
# Windows
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "<PLUGIN_ROOT>\docpin.ps1" -Action setup
```

Do not paste `<PLUGIN_ROOT>` literally or guess a cache version. Ask Codex to use
the path of its installed setup skill. The PowerShell execution-policy override
applies only to that process.

</details>

<details>
<summary>Check a manually downloaded release ZIP</summary>

Normal installation uses the repository marketplace. The ZIP on the
[release page](https://github.com/jlee-ax/docpin/releases/tag/v0.1.21) is a portable
plugin package, not a signed native OS installer. It comes with a SHA256 file and
file inventory.

```sh
# macOS
shasum -a 256 docpin-0.1.21.zip
```

```powershell
# Windows
Get-FileHash .\docpin-0.1.21.zip -Algorithm SHA256
```

Compare the output with the SHA256 file from the same official release. A checksum
checks integrity; it is not a publisher signature. Do not use unrelated mirror hashes.

</details>

**After installation:** [update, stop, remove or reinstall DocPin](MANAGEMENT.md).
Removing app code does not erase research.
