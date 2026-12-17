# DocPin Data Flows

Publisher: [jlee-ax](https://github.com/jlee-ax).
[Full disclosure](https://github.com/jlee-ax/docpin/blob/v0.1.50/PRIVACY.md).

Stable enrollment and update checks contact GitHub via Git, Codex CLI and the
public releases API. Verification uses public version tags, commit IDs and
package hashes. DocPin does not send PDFs, questions, answers or Pi credentials
to check for updates. Preferences and update decisions are stored with this
installation. In automatic and notification modes, DocPin periodically checks
for stable releases while running. Tabs report only local activity flags and
temporary identifiers to the local update controller, never draft contents.

- Local storage includes PDFs, parser artifacts, questions, answers, graph
  references, Vault and settings. Uninstall does not erase research. Current
  research, saved capsules, exports and backups have separate removal controls.
- Inference is not all-local. Questions, passages, selections and inspected
  images can be sent to the selected OpenAI model through Pi, including
  independent review and background knowledge work.
- Source loading contacts the requested host. Authorized external research
  contacts search providers/sites. Private uploads, selections and document
  body text are excluded from search input; verified public metadata hints may
  be used when authorized. Ordinary network metadata is transmitted.
- Preparation contacts official download hosts and package/image registries.
  Provider/account retention terms are separate; no zero-retention, regional
  processing or training-policy promise is made by this plugin.
- Pi credentials remain in the host account store, not browser storage, plugin
  bundles or research capsules. Codex and Pi authentication are separate.
- Only process material you may disclose. Never post account files, tokens,
  full logs, private papers or research exports in public support channels.

Use [Issues](https://github.com/jlee-ax/docpin/issues) for non-sensitive questions
and [private reporting](https://github.com/jlee-ax/docpin/security/advisories/new)
for vulnerabilities. GitHub applies its own policies to submitted reports.
