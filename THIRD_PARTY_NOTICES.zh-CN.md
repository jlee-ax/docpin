# 第三方组件与许可证

<p align="center"><a href="README.zh-CN.md">DocPin</a> · <a href="THIRD_PARTY_NOTICES.md" lang="en">English</a> · <a href="THIRD_PARTY_NOTICES.ko.md" lang="ko">한국어</a> · <strong>简体中文</strong> · <a href="THIRD_PARTY_NOTICES.ja.md" lang="ja">日本語</a></p>

DocPin 的源码可查阅许可不取代第三方许可证授予的权利。发行文件保留原有声明，运行时归档解压时也保留随附许可证。

## 插件内附组件

| 组件 | 许可证及署名 | 随附声明与原文 |
| --- | --- | --- |
| [PDF.js](https://github.com/mozilla/pdf.js) | Apache-2.0，Mozilla Foundation | 文件头部声明 · [许可全文](plugins/docpin/licenses/APACHE-2.0.txt) |
| [KaTeX](https://github.com/KaTeX/KaTeX) | MIT 及随附字体声明 | [LICENSE](plugins/docpin/app/vendor/katex/LICENSE) |
| [Lucide](https://github.com/lucide-icons/lucide) | ISC | [LICENSE](plugins/docpin/app/vendor/lucide/LICENSE) |
| metal-fx | MIT，Jakub Antalik | [LICENSE](plugins/docpin/app/vendor/metal-fx/LICENSE) |
| border-beam | MIT，Jakub Antalik | [LICENSE](plugins/docpin/app/vendor/border-beam/LICENSE) |
| thinking-orbs | MIT，Jakub Antalik | [LICENSE](plugins/docpin/app/vendor/thinking-orbs/LICENSE) |
| metal-fx-v2 | MIT，Jakub Antalik，含下列内联依赖 | [LICENSE](plugins/docpin/app/vendor/metal-fx-v2/LICENSE), [NOTICE](plugins/docpin/app/vendor/metal-fx-v2/NOTICE) |
| [Paper Shaders](https://github.com/paper-design/shaders) | Apache-2.0，Paper Design, Inc.，内联于 metal-fx-v2 | [NOTICE](plugins/docpin/app/vendor/metal-fx-v2/NOTICE), [许可全文](plugins/docpin/app/vendor/metal-fx-v2/APACHE-2.0.txt) |
| metal-fx-v2 中的 React 相关依赖 | MIT，Facebook/Meta 及贡献者，随 metal-fx-v2 提供 | [LICENSES.txt](plugins/docpin/app/vendor/metal-fx-v2/LICENSES.txt) |

发布清单记录每个随附文件的哈希，原有声明说明了随附版本的改动。DocPin 不会给上游代码重新授权。

## 安装时下载的依赖

| 依赖 | 版本及来源 | 条款 |
| --- | --- | --- |
| Python | 3.14.10，Astral python-build-standalone 20261026 | [Python 许可证](https://docs.python.org/3/license.html)与随附依赖声明 |
| Node.js | 24.22.2 | [Node 许可证](https://github.com/nodejs/node/blob/v24.22.2/LICENSE)及随附声明 |
| Pi | 基线为 `@earendil-works/pi-coding-agent@0.87.1`，可保留已批准的兼容 0.87.x 版本 | npm 包的许可证及依赖声明 |
| Docling Serve CPU | 镜像摘要固定在 [compose.yaml](plugins/docpin/app/compose.yaml) | [上游源码与条款](https://github.com/docling-project/docling-serve)及镜像组件和模型声明 |
| SearXNG | 镜像摘要固定在 [compose.yaml](plugins/docpin/app/compose.yaml) | [AGPL-3.0 源码与条款](https://github.com/searxng/searxng)及镜像声明 |

Docker Desktop 是独立产品。用户应核实适用的使用资格、订阅和许可条款。DocPin 不捆绑 Docker Desktop，也不对其重新授权。

OpenAI 与 GitHub 服务各有其条款。本清单列出直接捆绑或下载的组件，不是完整的传递依赖物料清单，也不代表所有部署都已获法律许可。超出受支持的本地用途分发或运行修改版时，请保留上游声明并查阅相应条款。
