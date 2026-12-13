# Data Flows And Privacy

<p align="center"><a href="README.md">DocPin</a> · <strong>English</strong> · <a href="PRIVACY.ko.md" lang="ko">한국어</a> · <a href="PRIVACY.zh-CN.md" lang="zh-CN">简体中文</a> · <a href="PRIVACY.ja.md" lang="ja">日本語</a></p>

> For the current release, see the [privacy notice included with the plugin](plugins/docpin/PRIVACY.md).

**Release:** 0.1.21. **Maintainer:** [jlee-ax](https://github.com/jlee-ax).
DocPin is a local application, not a hosted research service supplied by this
repository. Local storage does not mean all-local inference.

## What Leaves Your Computer

Stable enrollment and update checks contact GitHub to verify the repository, tag, release and package hash. They do not send research documents, prompts, answers or Pi credentials. The registered profile and temporary approval stay on this computer.

| Operation | Recipient | Material involved |
| --- | --- | --- |
| Model answers, independent review and background knowledge work | Your selected OpenAI model through the host Pi runtime | Questions, document passages, selected content and inspected document images as needed |
| Open a public PDF URL | The requested source host | The URL and ordinary network metadata |
| Authorized external research | Configured search providers and fetched sites | Bounded public queries and network metadata; verified public title/source/host hints may be used when explicitly authorized |
| Install and prepare dependencies | GitHub, official runtime hosts, npm and container registries | Package/image requests and ordinary network metadata |
| Ask Codex to manage DocPin | Your Codex environment and its providers | Management conversation and requested diagnostics; do not attach private research or account secrets |

Private uploads, selections and document body text are excluded from the external
search input. This does not prohibit their use by the model that answers your
question. External research and model inference have different data boundaries.

Provider retention, training, residency and account terms depend on your account
and the provider. DocPin does not override them or promise zero retention. Only
process documents you are authorized to disclose to the relevant services.

## What Stays On Disk

DocPin stores PDF files, parser artifacts, questions, answers, graph references,
settings and saved Research Vault capsules in the chosen local installation's
data area. Exports, diagnostics and backups can also contain private research.
These files remain until you erase them through the corresponding app functions
or deliberately remove your copies. They are not automatically erased at logout
or uninstall. Protect access to your OS account and backups.

Pi owns its OAuth credentials in the host user's account store. Credentials are
not included in the plugin bundle, browser storage, release manifest or research
capsules. Codex authentication and DocPin's Pi authentication are separate.

## Removal Is Not Erasure

- Archiving a Library source removes its active influence; it does not erase files.
- Erase current research affects the active research, not saved Vault capsules.
- Saved capsules, exported files and external backups require separate removal.
- App uninstall preserves research, settings, accounts and management runtimes.
- Plugin removal alone does not stop an already-running app.

See [management and retention](docs/MANAGEMENT.md). Account revocation is handled
through the corresponding provider/account controls, not by deleting a plugin.

## Contact And Reports

Use [Issues](https://github.com/jlee-ax/docpin/issues) for non-sensitive questions.
GitHub stores submitted issues under its own policies and public issues are public.
Use [private vulnerability reporting](https://github.com/jlee-ax/docpin/security/advisories/new)
for security reports. Never upload account files, access tokens, private papers,
research exports or full logs. Redact diagnostics before sending them.

This disclosure describes this release, not every future configuration or
third-party service. Changes to data handling must be documented with the release.
