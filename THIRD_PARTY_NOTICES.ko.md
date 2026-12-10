# 외부 구성 요소와 라이선스

<p align="center"><a href="README.ko.md">DocPin</a> · <a href="THIRD_PARTY_NOTICES.md" lang="en">English</a> · <strong>한국어</strong> · <a href="THIRD_PARTY_NOTICES.zh-CN.md" lang="zh-CN">简体中文</a> · <a href="THIRD_PARTY_NOTICES.ja.md" lang="ja">日本語</a></p>

DocPin의 소스 공개형 라이선스는 제3자 라이선스가 부여하는 권리를 대체하지 않습니다. 배포 파일은 원래 고지를 보존하며 런타임 아카이브도 동봉 라이선스와 함께 해제됩니다.

## 플러그인에 포함된 구성 요소

| 구성 요소 | 라이선스·저작자 | 고지 및 원문 |
| --- | --- | --- |
| [PDF.js](https://github.com/mozilla/pdf.js) | Apache-2.0, Mozilla Foundation | 파일 헤더 · [전문](plugins/docpin/licenses/APACHE-2.0.txt) |
| [KaTeX](https://github.com/KaTeX/KaTeX) | MIT 및 번들 글꼴의 개별 고지 | [LICENSE](plugins/docpin/app/vendor/katex/LICENSE) |
| [Lucide](https://github.com/lucide-icons/lucide) | ISC | [LICENSE](plugins/docpin/app/vendor/lucide/LICENSE) |
| metal-fx | MIT, Jakub Antalik | [LICENSE](plugins/docpin/app/vendor/metal-fx/LICENSE) |
| border-beam | MIT, Jakub Antalik | [LICENSE](plugins/docpin/app/vendor/border-beam/LICENSE) |
| thinking-orbs | MIT, Jakub Antalik | [LICENSE](plugins/docpin/app/vendor/thinking-orbs/LICENSE) |
| metal-fx-v2 | MIT, Jakub Antalik. 아래 의존성 포함 | [LICENSE](plugins/docpin/app/vendor/metal-fx-v2/LICENSE), [NOTICE](plugins/docpin/app/vendor/metal-fx-v2/NOTICE) |
| [Paper Shaders](https://github.com/paper-design/shaders) | Apache-2.0, Paper Design, Inc. (metal-fx-v2에 포함) | [NOTICE](plugins/docpin/app/vendor/metal-fx-v2/NOTICE), [전문](plugins/docpin/app/vendor/metal-fx-v2/APACHE-2.0.txt) |
| metal-fx-v2의 React 관련 의존성 | MIT, Facebook/Meta 및 기여자 (metal-fx-v2에 포함) | [LICENSES.txt](plugins/docpin/app/vendor/metal-fx-v2/LICENSES.txt) |

배포 목록에는 동봉된 각 파일의 해시가 기록되며 원래 고지는 배포용 변경 사항을 설명합니다. DocPin은 상위 프로젝트에 새 라이선스를 적용하지 않습니다.

## 설치 과정에서 다운로드하는 구성 요소

| 구성 요소 | 버전·출처 | 약관 |
| --- | --- | --- |
| Python | 3.14.10 · Astral python-build-standalone 20261026 | [Python 라이선스](https://docs.python.org/3/license.html) 및 동봉된 의존성 고지 |
| Node.js | 24.22.2 | [Node 라이선스](https://github.com/nodejs/node/blob/v24.22.2/LICENSE) 및 동봉 고지 |
| Pi | 기본 `@earendil-works/pi-coding-agent@0.87.1`, 승인된 호환 0.87.x 보존 가능 | npm 배포물의 라이선스 및 의존성 고지 |
| Docling Serve CPU | [compose.yaml](plugins/docpin/app/compose.yaml)에 이미지 다이제스트 고정 | [상위 프로젝트 약관](https://github.com/docling-project/docling-serve), 이미지 구성 요소 및 모델 고지 |
| SearXNG | [compose.yaml](plugins/docpin/app/compose.yaml)에 이미지 다이제스트 고정 | [AGPL-3.0 원문과 약관](https://github.com/searxng/searxng) 및 이미지 고지 |

Docker Desktop은 별도 제품입니다. 사용자는 적용되는 이용 자격, 구독과 라이선스 조건을 확인해야 합니다. DocPin에 포함되지 않으며 DocPin이 재허가하지 않습니다.

OpenAI와 GitHub 서비스에는 각자의 약관이 적용됩니다. 이 목록은 직접 동봉하거나 내려받는 구성 요소를 다루며 전이 의존성 전체의 명세나 모든 배포에 대한 법적 승인을 뜻하지 않습니다. 수정본을 지원 범위 밖에서 배포·운영할 때에는 원래 고지를 보존하고 해당 약관을 확인하세요.
