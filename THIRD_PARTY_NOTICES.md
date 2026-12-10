# Third-Party Components

<p align="center"><a href="README.md">DocPin</a> · <strong>English</strong> · <a href="THIRD_PARTY_NOTICES.ko.md" lang="ko">한국어</a> · <a href="THIRD_PARTY_NOTICES.zh-CN.md" lang="zh-CN">简体中文</a> · <a href="THIRD_PARTY_NOTICES.ja.md" lang="ja">日本語</a></p>

DocPin's source-available terms do not replace the rights granted by third-party
licenses. The shipped files retain their original notices. Runtime archives are
extracted with their accompanying license files intact.

## Included In The Plugin

| Component | License / attribution | Included notice |
| --- | --- | --- |
| [PDF.js](https://github.com/mozilla/pdf.js) | Apache-2.0, Mozilla Foundation | Embedded file headers; [full license](plugins/docpin/licenses/APACHE-2.0.txt) |
| [KaTeX](https://github.com/KaTeX/KaTeX), including bundled fonts | MIT and included font notices | [LICENSE](plugins/docpin/app/vendor/katex/LICENSE) |
| [Lucide](https://github.com/lucide-icons/lucide) | ISC | [LICENSE](plugins/docpin/app/vendor/lucide/LICENSE) |
| metal-fx | MIT, Jakub Antalik | [LICENSE](plugins/docpin/app/vendor/metal-fx/LICENSE) |
| border-beam | MIT, Jakub Antalik | [LICENSE](plugins/docpin/app/vendor/border-beam/LICENSE) |
| thinking-orbs | MIT, Jakub Antalik | [LICENSE](plugins/docpin/app/vendor/thinking-orbs/LICENSE) |
| metal-fx-v2 | MIT, Jakub Antalik; inlined dependencies below | [LICENSE](plugins/docpin/app/vendor/metal-fx-v2/LICENSE), [NOTICE](plugins/docpin/app/vendor/metal-fx-v2/NOTICE) |
| [Paper Shaders](https://github.com/paper-design/shaders), inlined in metal-fx-v2 | Apache-2.0, Paper Design, Inc. | [NOTICE](plugins/docpin/app/vendor/metal-fx-v2/NOTICE), [full license](plugins/docpin/app/vendor/metal-fx-v2/APACHE-2.0.txt) |
| React-related bundled dependencies in metal-fx-v2 | MIT, Facebook/Meta and contributors | [LICENSES.txt](plugins/docpin/app/vendor/metal-fx-v2/LICENSES.txt) |

The release inventory records hashes of the exact bundled files. Existing notices
describe the vendored adaptations. No upstream code is relicensed by DocPin.

## Downloaded During Setup

| Dependency | Pinned release/source | Terms |
| --- | --- | --- |
| Python | 3.14.10, Astral python-build-standalone 20261026 | [Python license](https://docs.python.org/3/license.html) and bundled dependency notices |
| Node.js | 24.22.2 | [Node license](https://github.com/nodejs/node/blob/v24.22.2/LICENSE) and bundled notices |
| Pi | Baseline `@earendil-works/pi-coding-agent@0.87.1`; approved compatible 0.87.x may be retained | Package license and dependency notices from the npm distribution |
| Docling Serve CPU | Exact image digest in [compose.yaml](plugins/docpin/app/compose.yaml) | [Upstream source/terms](https://github.com/docling-project/docling-serve) and image component/model notices |
| SearXNG | Exact image digest in [compose.yaml](plugins/docpin/app/compose.yaml) | [AGPL-3.0 source/terms](https://github.com/searxng/searxng) and image notices |

Docker Desktop is a separate user-installed product; its applicable eligibility,
subscription and license terms must be reviewed by the user. It is not included
or relicensed in this package. OpenAI and GitHub services have separate terms.

This inventory describes direct bundled/downloaded components, not a claim of a
complete transitive software bill of materials or legal clearance for every future
deployment. Preserve upstream notices and consult the relevant terms before
redistributing or operating modified components outside the supported local use.
