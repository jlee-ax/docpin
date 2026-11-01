<p align="center"><img src="plugins/docpin/assets/docpin-brand.png" width="88" alt="DocPin"></p>

# DocPin

**Read papers, inspect the evidence, and connect what you learn.**

DocPin is a PDF research app installed and managed through a Codex desktop plugin.
Keep the document beside the conversation, follow citations back to their source,
and build a research history across papers.

[Get started](#get-started) · [한국어](README.ko.md) · [Releases](https://github.com/jlee-ax/docpin/releases) · [Installation guide](docs/INSTALL.md)

![DocPin's light-mode PDF reader and conversation workspace, before opening a document](docs/images/workspace.png)

*The actual first-open workspace. Your documents and conversations are not included in the download.*

## From Reading To Research

| Mode | Use it for | What changes |
| --- | --- | --- |
| **Quick** | Questions while reading, finding passages, navigation and highlights | A lighter document workflow, without Evidence's independent review pipeline |
| **Evidence** | Questions that need traceable support and deeper explanation | Exact source evidence, independent review, citation previews and authorized external research |
| **History** | Connecting findings across accumulated research | A knowledge graph for navigation, with answers grounded in freshly fetched source evidence |

- **Stay close to the source.** Preview a citation without losing your place; click to open its document location. Mathematical expressions are rendered locally.
- **Follow the work.** Activity separates retrieval, drafting, revision and review, including unresolved checks.
- **Keep building.** History accumulates reviewed knowledge. Research Vault lets you save, switch and export research spaces.
- **Choose the next question.** Contextual research suggestions appear when useful, rather than after every answer.

Evidence and History provide stronger source tracking, not a guarantee that every
interpretation or citation is correct. Check material claims against the source.

## Get Started

**Supported:** Apple Silicon Mac and Windows x64. You need a plugin-capable Codex
desktop app, a local Linux Docker engine, and an eligible OpenAI account connected
inside DocPin. Windows uses Docker Desktop with WSL2/Linux containers.

Recommended: **16 GiB RAM**, about **8 GiB available to Docker**, and **10 GiB free
disk space after Docker setup**, plus space for your research.

In a Codex conversation, ask:

> Add the DocPin plugin marketplace from https://github.com/jlee-ax/docpin at tag v0.1.21, install DocPin, then help me set it up. Preserve existing installations and data.

If using the Codex CLI, the equivalent registration and plugin installation are:

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.21
codex plugin add docpin@docpin
```

Then run **DocPin setup** in Codex. Setup prepares private Python, Node and Pi
runtimes, checks Docker, downloads pinned parser/search images, and opens the
verified local app address. Docker installation, license prompts and OpenAI
authorization still require your confirmation. System Python/Node are not replaced.

Open a PDF by URL or upload, select a mode, and ask a question. History becomes
available after reviewed knowledge has been added; opening a PDF alone is not enough.

[Full installation and first-run guide →](docs/INSTALL.md)

## Local App, Explicit External Processing

Your research files and saved state live on your computer. **Model inference is
not entirely local:** questions, document passages and inspected images may be
sent through Pi to your selected OpenAI model, including background research work.
External research also contacts search providers and source websites.

Codex sign-in and DocPin's Pi/OpenAI sign-in are separate. Normal provider access
requirements and usage limits apply; this project does not include model credits
or guarantee access to a particular model. The default path does not require a
separately supplied provider API key.

[Data flows and retention](PRIVACY.md) · [Security reporting](SECURITY.md)

## Install Once, Keep Your Research

Plugin updates and app updates are separate. The app manager preserves the chosen
installation location, ports, research, settings and account state. Removing the
plugin does **not** stop an already-running app; removing app code does **not** erase
research. Use the documented stop, update, uninstall and reinstall workflows.

[Manage and update](docs/MANAGEMENT.md) · [Troubleshooting](docs/TROUBLESHOOTING.md)

## Release Scope

This is the first public GitHub release, **0.1.21**. It packages the tested 0.1.20
runtime with public documentation, notices and plugin metadata. Answer generation,
review policy and research storage code are unchanged. Installation/lifecycle
checks cover Apple Silicon macOS and Windows x64; Intel Mac, Windows ARM,
remote Docker and multi-user hosting are outside this release's supported scope.

The package is **not yet listed in the official plugin directory**. GitHub is the
installation source. See [validation scope and known limits](docs/VALIDATION.md)
and the [changelog](CHANGELOG.md).

## Support And License

Use [GitHub Issues](https://github.com/jlee-ax/docpin/issues) for redacted bug reports
and questions. Never post account files, tokens, private PDFs, research exports
or complete diagnostic logs. Report vulnerabilities privately through
[Security Advisories](https://github.com/jlee-ax/docpin/security/advisories/new).

**Source-available, not an open-source license.** You may inspect, install, use
and privately modify DocPin for personal, research and internal organizational
work. External redistribution, resale and third-party hosting require separate
permission, except for the GitHub-platform rights stated in the license.
Third-party components retain their own licenses.

[License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
