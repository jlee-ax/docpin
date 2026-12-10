# Validation Scope

<p align="center"><a href="../README.md">DocPin</a> · <strong>English</strong> · <a href="VALIDATION.ko.md" lang="ko">한국어</a> · <a href="VALIDATION.zh-CN.md" lang="zh-CN">简体中文</a> · <a href="VALIDATION.ja.md" lang="ja">日本語</a></p>

Prior app validation and this release's distribution checks are separate. No
universal installation success or error-free model output is claimed.

The [0.1.37 technical note](RELEASE-0.1.37.md) records its exact-package checks
separately from the historical results below. A file-integrity check, a scripted
answer and a real installed provider answer establish different properties;
none substitutes for all the others.

## Runtime Baseline

- **0.1.17:** Actual native install, failed-update recovery, remove/reinstall on
  Apple Silicon Mac and Azure Windows x64. Quick/Evidence/History real-model
  smoke tests exercised connectivity, not universal semantic accuracy.
- **0.1.19:** Windows CI installation-location, lifecycle, preservation and SDK
  checks. Actual services were tested separately; CI without Docker is not a
  full app environment.
- **0.1.20:** Native updates and actual Codex setup/icons, install/reinstall and
  restart observations on Mac/Windows. Research/account hashes and installation
  identities were checked for preservation.

0.1.21 changes documentation, notices and plugin metadata. The app `package.json`
version changes; all other app payload bytes and the History approval are identical
to frozen 0.1.20. Distribution verification checks that boundary, not new model quality.

## Distribution Checks

The release check covers exact inventories, safe paths, case collisions, metadata,
no hooks/MCP addition, known credential patterns, documentation links and
reproducible ZIP contents. GitHub Actions checks the distribution on macOS,
Windows and Linux; these are not Docker service or Codex GUI tests.

Release work also checks anonymous dependency availability and the GitHub
marketplace registration/install path in isolated Codex configuration. User
accounts and research are excluded from public evidence and CI artifacts.

## Known Limits

- Only Apple Silicon macOS and Windows x64 are supported.
- One Windows first-open loading state cleared after reload; cause unconfirmed.
  See [troubleshooting](TROUBLESHOOTING.md).
- Reviewed answers and mathematical interpretations can still be wrong or
  incomplete. Completion is not proof of correctness.
- Provider/model availability, external access and parsing can fail. Quick is
  not a verified Evidence fallback.
- Existing dark-theme contrast and a login-related mock-test limitation were not
  changed here. This is not a claim that every historical UI/mock test passed
  or a full accessibility certification.
- A few successful answers are not a general quality benchmark.

Private QA/research/account diagnostics remain private. This summary does not
expose them or imply a third-party audit.
