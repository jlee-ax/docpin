<p align="center"><img src="plugins/docpin/assets/docpin-brand.png" width="72" alt="DocPin logo"></p>
<h1 align="center">DocPin</h1>
<p align="center"><strong>PDF research inside Codex</strong><br>Keep the paper beside the answer, and the evidence one click away.</p>
<p align="center"><a href="#get-started">Get started</a> · <a href="#work-with-the-paper">Features</a> · <a href="#questions-before-installing">FAQ</a> · <a href="README.ko.md">한국어</a></p>
<p align="center">Apple Silicon macOS · Windows x64 · <a href="https://github.com/jlee-ax/docpin/releases/tag/v0.1.21">v0.1.21</a></p>

DocPin keeps a PDF beside your conversation. Ask about a proof, find an experiment,
or compare findings from earlier reading. You can inspect the passages behind an
answer without leaving the conversation, then follow a citation back to the document.

<picture>
  <source media="(max-width: 640px)" srcset="docs/images/citation-preview-mobile.png">
  <img src="docs/images/citation-preview.png" alt="DocPin citation preview with a source passage, page number and rendered mathematics">
</picture>

*Citation preview rendered with the released UI and authored example data. This illustrates the interface, not a recorded model answer.*

## Get started

You'll need a **plugin-capable Codex desktop app**, a **local Linux Docker engine**,
and an **eligible OpenAI account**. On Windows, use Docker Desktop with WSL2/Linux
containers. Recommended: 16 GiB RAM, about 8 GiB available to Docker, and 10 GiB
free disk after Docker setup, plus space for your papers.

### 1. Install through Codex

Paste this into a Codex conversation:

> Add the DocPin plugin marketplace from https://github.com/jlee-ax/docpin at tag
> v0.1.21, install DocPin, and run its setup skill. Preserve existing installations,
> research and accounts.

Setup prepares dedicated Python, Node and Pi runtimes, checks Docker, and downloads
the pinned parser and search images. It does not replace system Python or Node.
Docker installation, OS permissions and license prompts need your confirmation.

<details>
<summary>Prefer the Codex CLI?</summary>

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.21
codex plugin add docpin@docpin
```

Then ask Codex to run **DocPin setup**. Installing the plugin alone does not install
or start the app.

</details>

### 2. Connect your account

Open the local address returned by setup. If DocPin asks you to sign in, complete
the Pi/OpenAI authorization on OpenAI's official page. **This is separate from
Codex sign-in.** You do not need to supply a provider API key for the default setup.
Your account's access conditions and usage limits apply; model credits are not included.
Files are stored locally, but model processing sends selected content to OpenAI.
See [what leaves your computer](PRIVACY.md).

### 3. Open a PDF and ask

Paste a PDF URL or upload a file. Start with **Quick** while Evidence preparation
finishes, or use **Evidence** for a question that needs closer source inspection.
History becomes available once reviewed knowledge has been added to your research.

| Try this kind of question | Mode |
| --- | --- |
| “Find the paragraph that describes the main experiment.” | Quick |
| “What assumptions does this result depend on? Explain how they enter the proof.” | Evidence |
| “Which assumptions do these methods share, and where do they differ?” | History |

Need help with Docker, ports or an existing installation? See the
[installation walkthrough](docs/INSTALL.md).

## Work with the paper

### Inspect an answer, not just its bibliography

In **Evidence**, source retrieval, answer drafting and independent review are
separate steps. Hover over an inline citation to read its source card; click to
open the document location. Cards preserve page references and render mathematics.
Where claim-level details are available, they distinguish direct support from a
premise used in a derivation. Authorized external research can supplement the PDF.

**Quick** keeps ordinary reading tasks lighter: questions, passage search,
navigation and highlights, without Evidence's independent review pipeline.

<details>
<summary>See the full reading workspace</summary>

![DocPin's first-open workspace, with the PDF reader on the left and conversation on the right](docs/images/workspace.png)

The actual first-open screen. No documents or conversations are bundled with the app.

</details>

### Carry what you learn into the next paper

**History** connects reviewed concepts, methods and findings in a knowledge graph.
The graph guides exploration; it is not used as a substitute for source evidence.
History answers retrieve the underlying document passages again, including the
sources on both sides of a supported comparison.

Research Vault lets you save, switch and export separate research collections.
When useful, follow-up questions offer a way to investigate a gap or take the
research further. They are not attached to every answer.

Activity shows retrieval, drafting, revision and review as work progresses.
These checks make an answer inspectable, **not infallible**. Read important
claims against their sources. [Validation scope and known limits](docs/VALIDATION.md)

## Questions before installing

<details>
<summary>Does everything stay on my computer?</summary>

Research files and saved state stay local, but model inference is remote.
Questions, document passages and inspected images may be sent through Pi to your
selected OpenAI model, including during background research processing. External
research also contacts search providers and source websites. See [data flows and retention](PRIVACY.md).

</details>

<details>
<summary>What happens when I update or remove DocPin?</summary>

Plugin updates and app updates are separate. The app manager retains your chosen
location, ports, research, settings and account state. Removing the plugin does not
stop a running app; removing app code does not erase research. Follow the
[update, remove and reinstall guide](docs/MANAGEMENT.md).

</details>

<details>
<summary>Which computers and installation methods are supported?</summary>

This release supports Apple Silicon Mac and Windows x64 with a local Linux Docker
engine. Intel Mac, Windows ARM, remote Docker and multi-user hosting are outside
the supported scope. Install through the GitHub plugin source above: DocPin is not
yet listed in the official plugin directory. Release ZIPs are portable plugin
packages, not signed native OS installers.

</details>

## Documentation and help

[Installation](docs/INSTALL.md) · [Update and remove](docs/MANAGEMENT.md) · [Troubleshooting](docs/TROUBLESHOOTING.md) · [Changelog](CHANGELOG.md)

Questions or a reproducible bug? [Open an issue](https://github.com/jlee-ax/docpin/issues)
with your OS, version and redacted steps. Do not attach account files, tokens,
private PDFs, research exports or complete logs. Report vulnerabilities
[privately](https://github.com/jlee-ax/docpin/security/advisories/new).

## License

DocPin is **source-available, not open source**. Personal, research and internal
organizational use, including private modifications, are allowed. External
redistribution, resale and third-party hosting require permission, subject to the
GitHub-platform exceptions in the [license](LICENSE). Third-party components keep
their own [licenses and notices](THIRD_PARTY_NOTICES.md).
