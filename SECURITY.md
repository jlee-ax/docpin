# Security Reporting

<p align="center"><a href="README.md">DocPin</a> · <strong>English</strong> · <a href="SECURITY.ko.md" lang="ko">한국어</a> · <a href="SECURITY.zh-CN.md" lang="zh-CN">简体中文</a> · <a href="SECURITY.ja.md" lang="ja">日本語</a></p>

For vulnerabilities in the latest public release, use
[Report a vulnerability](https://github.com/jlee-ax/docpin/security/advisories/new).
Do not disclose credentials or exploit details in a public issue. If the private
form is unavailable, open a non-sensitive issue requesting a private contact
channel; do not include the vulnerability details there.

Include the DocPin version, OS/CPU, affected component and minimal redacted
reproduction. Do not send OAuth/account files, private PDFs, research exports,
complete logs or personal filesystem paths. There is no guaranteed response-time
or paid support SLA.

## Scope

This distribution supports a single local user on Apple Silicon macOS or Windows
x64. It is not a multi-tenant service or a supported internet-facing deployment.
Do not expose the app, parser or search ports to public interfaces. Do not add
remote execution or lifecycle hooks to resolve installation problems.

Release hashes detect changed files relative to the published inventory. They
are not a code-signing identity or a security audit. Use the official repository
and tagged release; never accept a checksum from an unrelated download site.

Updates should preserve research and accounts. Back up research through Research
Vault before changing installations. Do not post exports to support tickets.
