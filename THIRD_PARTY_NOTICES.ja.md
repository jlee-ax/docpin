# サードパーティ製コンポーネントとライセンス

<p align="center"><a href="README.ja.md">DocPin</a> · <a href="THIRD_PARTY_NOTICES.md" lang="en">English</a> · <a href="THIRD_PARTY_NOTICES.ko.md" lang="ko">한국어</a> · <a href="THIRD_PARTY_NOTICES.zh-CN.md" lang="zh-CN">简体中文</a> · <strong>日本語</strong></p>

DocPin のソース閲覧可能なライセンスは、第三者のライセンスが与える権利を置き換えません。配布ファイルの原表示と、展開したランタイムに同梱されるライセンスは保持されます。

## プラグインに同梱するもの

| コンポーネント | ライセンス・帰属 | 同梱の表示・原文 |
| --- | --- | --- |
| [PDF.js](https://github.com/mozilla/pdf.js) | Apache-2.0、Mozilla Foundation | ファイルヘッダー · [全文](plugins/docpin/licenses/APACHE-2.0.txt) |
| [KaTeX](https://github.com/KaTeX/KaTeX) | MIT および同梱フォントの個別表示 | [LICENSE](plugins/docpin/app/vendor/katex/LICENSE) |
| [Lucide](https://github.com/lucide-icons/lucide) | ISC | [LICENSE](plugins/docpin/app/vendor/lucide/LICENSE) |
| metal-fx | MIT、Jakub Antalik | [LICENSE](plugins/docpin/app/vendor/metal-fx/LICENSE) |
| border-beam | MIT、Jakub Antalik | [LICENSE](plugins/docpin/app/vendor/border-beam/LICENSE) |
| thinking-orbs | MIT、Jakub Antalik | [LICENSE](plugins/docpin/app/vendor/thinking-orbs/LICENSE) |
| metal-fx-v2 | MIT、Jakub Antalik。以下の依存関係を含む | [LICENSE](plugins/docpin/app/vendor/metal-fx-v2/LICENSE), [NOTICE](plugins/docpin/app/vendor/metal-fx-v2/NOTICE) |
| [Paper Shaders](https://github.com/paper-design/shaders) | Apache-2.0、Paper Design, Inc.（metal-fx-v2 に内包） | [NOTICE](plugins/docpin/app/vendor/metal-fx-v2/NOTICE), [全文](plugins/docpin/app/vendor/metal-fx-v2/APACHE-2.0.txt) |
| metal-fx-v2 の React 関連依存 | MIT、Facebook/Meta およびコントリビューター（metal-fx-v2 に同梱） | [LICENSES.txt](plugins/docpin/app/vendor/metal-fx-v2/LICENSES.txt) |

配布一覧には同梱ファイルのハッシュを記録し、同梱時の変更は各表示に記載されています。上流のコードに DocPin のライセンスを適用することはありません。

## セットアップ時に取得するもの

| 依存関係 | バージョン・提供元 | 条件 |
| --- | --- | --- |
| Python | 3.14.10、Astral python-build-standalone 20261026 | [Python ライセンス](https://docs.python.org/3/license.html)と同梱依存関係の表示 |
| Node.js | 24.22.2 | [Node ライセンス](https://github.com/nodejs/node/blob/v24.22.2/LICENSE)と同梱表示 |
| Pi | 基準は `@earendil-works/pi-coding-agent@0.87.1`。承認済みの互換 0.87.x は保持可能 | npm 配布物のライセンスと依存関係の表示 |
| Docling Serve CPU | [compose.yaml](plugins/docpin/app/compose.yaml) にイメージのダイジェストを固定 | [上流のコード・条件](https://github.com/docling-project/docling-serve)およびイメージ内の構成要素・モデルの表示 |
| SearXNG | [compose.yaml](plugins/docpin/app/compose.yaml) にイメージのダイジェストを固定 | [AGPL-3.0 のソース・条件](https://github.com/searxng/searxng)とイメージ内の表示 |

Docker Desktop は独立した製品です。利用資格、サブスクリプション、ライセンス条件は利用者が確認してください。DocPin に同梱せず、再ライセンスも行いません。

OpenAI と GitHub のサービスには各社の条件が適用されます。この一覧は直接同梱・取得するものを対象とし、推移的依存をすべて含む部品表や、将来のあらゆる配布の法的承認ではありません。対応するローカル利用を超えて改変物を配布・運用する際は上流の表示を保ち、該当する条件を確認してください。
