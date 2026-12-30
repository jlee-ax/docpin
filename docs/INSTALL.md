# Install DocPin

<p align="center"><a href="../README.md">DocPin</a> · <strong>English</strong> · <a href="INSTALL.ko.md" lang="ko">한국어</a> · <a href="INSTALL.zh-CN.md" lang="zh-CN">简体中文</a> · <a href="INSTALL.ja.md" lang="ja">日本語</a></p>

Register the plugin in Codex, then ask for setup once. Setup prepares private Python, Node and Pi runtimes and the local app. Connect your model account when DocPin opens.

## Before you start

| Requirement | What you need |
| --- | --- |
| Computer | Apple Silicon Mac or Windows x64 |
| Codex | A desktop build with plugin support, signed in under your OS user |
| Docker | Setup reuses a local Linux engine or offers to install Docker Desktop if Docker is missing. Windows uses WSL 2. |
| Resources | Recommended 16 GiB RAM, about 8 GiB available to Docker, and 10 GiB free disk after Docker setup; research needs extra storage |
| Model account | An eligible OpenAI account; connection inside DocPin is separate from Codex sign-in |

The first setup downloads runtimes and container images. Allow network access to
GitHub, official runtime downloads, npm and container registries. Using the app also
requires access to your model provider and requested source sites. Model credits
are not included; provider access conditions and usage limits apply.

Intel Mac, Windows ARM, remote Docker and multi-user/public-server hosting are not
supported by this release. Read the [data flow summary](../PRIVACY.md) before
working with confidential documents.

## 1. Register the plugin and run setup

**Already installed?** Follow the [one-time stable enrollment](MANAGEMENT.md) instead of registering a new tag over the old one. The commands below are for first installation.

Run these commands with the Codex CLI to register DocPin [v0.1.50](https://github.com/jlee-ax/docpin/releases/tag/v0.1.50).

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.50
codex plugin add docpin@docpin
```

On Windows, use the default installation folder or another short path.

Ask Codex to **run DocPin setup**. On Mac, continue in the Codex chat. On Windows, open the folder Codex shows you in File Explorer and run **DocPin Setup.cmd**.

Setup starts an existing, stopped Docker Desktop. If Docker is missing, setup asks permission before it launches the signed official installer. Review operating-system prompts and Docker’s agreement where they appear. If Windows restarts to enable WSL 2, sign back in to the **same Windows account**. The approved setup resumes automatically. You can use DocPin without installing a separate Linux distribution such as Ubuntu.

When the local engine and Compose are ready, setup downloads the pinned document analysis and search images. It opens the local DocPin address once the services are ready and DocPin responds.

**What you should see:** setup reports the installation it used and opens its
verified local address. The default is `http://127.0.0.1:8765`; use the returned
address if you chose another port.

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
| Docker installation consent or engine startup notice | To approve installation, follow the Docker prompts. The current setup continues when the engine responds. |
| Windows asks for permission and a restart to enable WSL 2 | Approve the feature change, restart and sign back in to the same account. The original setup resumes. |
| Docker is reported as incomplete after removal | Check the Windows per-user Docker installation. The uninstaller can leave files behind. DocPin preserves unrecognized remnants. |
| A port is occupied | Choose unused ports. Do not stop an unrelated process to reclaim the defaults. |
| An installation folder already has unrelated files | Keep those files and choose a separate app folder. |
| The plugin is installed, but the app is not open | Run the plugin's setup skill; plugin registration and app startup are separate. |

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

Do not paste `<PLUGIN_ROOT>` literally or guess a cache version. Use the actual
path recorded for the installed setup skill. The PowerShell execution-policy
override applies only to that process.

</details>

<details>
<summary>Check a manually downloaded release ZIP</summary>

Download [docpin-0.1.50.zip](https://github.com/jlee-ax/docpin/releases/download/v0.1.50/docpin-0.1.50.zip) from **Assets**, not a source code archive. Run the command for your platform. Compare the result with the [published SHA-256 for v0.1.50](https://github.com/jlee-ax/docpin/blob/v0.1.50/docs/INSTALL.md?plain=1#L150) or the checksum file below.

[Checksum file](https://github.com/jlee-ax/docpin/releases/download/v0.1.50/docpin-0.1.50.zip.sha256) · [File inventory](https://github.com/jlee-ax/docpin/blob/v0.1.50/release-inventory.json) · [DocPin Source-Available License 1.1](https://github.com/jlee-ax/docpin/blob/v0.1.50/LICENSE)

```sh
# macOS
shasum -a 256 docpin-0.1.50.zip
```

```powershell
# Windows
Get-FileHash .\docpin-0.1.50.zip -Algorithm SHA256
```

If the values differ, do not install the ZIP. A checksum verifies file integrity, not the publisher’s identity.

</details>

<details>
<summary>Developers only · Local build</summary>

This SHA-256 applies only to the ZIP built from this checkout with `tools/build_release.py`. Use the published checksum above for the GitHub release.

`81244d2d951d060a6cc755703668cbd65a55c7fd70e6b56e6ac100018fb5d3f6`

</details>

**After installation:** [update, stop, remove or reinstall DocPin](MANAGEMENT.md).
Removing app code does not erase research.
