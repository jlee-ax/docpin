# Installation and rollback checks for 0.1.44

<p align="center"><a href="../../README.md">DocPin</a> · <strong>English</strong> · <a href="installation.ko.md" lang="ko">한국어</a> · <a href="installation.zh-CN.md" lang="zh-CN">简体中文</a> · <a href="installation.ja.md" lang="ja">日本語</a></p>

The tested ZIP and the ZIP downloaded from the v0.1.44 release had the same SHA-256 digest, `d508794ef444b9c40214ac1c91fb1b5ed3a51ebe789321c98fed4d4c44273521`. The checks below used that package. [Release](https://github.com/jlee-ax/docpin/releases/tag/v0.1.44) · [Release workflow](https://github.com/jlee-ax/docpin/actions/runs/48295603263)

| Environment | Observed outcome |
| --- | --- |
| Apple silicon Mac, Docker absent | After consent, Docker started, the parser and search service became ready, and DocPin opened. |
| Windows x64 VM, Docker absent, WSL 2 ready | A standard user started setup and reached the application. |
| Windows x64 VM, virtualization features requiring a restart | Two earlier attempts at administrator authentication failed. In the approved run, setup resumed once after the restart when the same standard user signed in. No second setup command or installation consent was needed. |
| Update from 0.1.43 on both platforms | A port was deliberately occupied so that 0.1.44 could not start. Both installations rolled back to 0.1.43. After the port was freed, the existing test PDF, annotations and answers could be reopened. |

The update checks covered the existing installation path and port, research data and settings. Synthetic settings were used to test preservation of account configuration. No model calls were made during these installation checks. [Recorded outcomes and source digests](records/install-receipts.json)
