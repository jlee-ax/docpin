<h1 align="center"><img src="plugins/docpin/assets/docpin-brand.png" width="44" height="44" alt=""> DocPin</h1>

<p align="center">
  <a href="#評価結果"><img src="docs/images/badges/evidence.png" width="290" height="55" alt="Evidence：原文に基づく導出"></a>
  <a href="#回答の保存と根拠の再利用"><img src="docs/images/badges/history.png" width="256" height="55" alt="History：文献をまたぐ根拠の追跡"></a>
  <br />
  <a href="#インストール"><img src="docs/images/badges/codex.png" width="95" height="24" alt="Codex プラグイン"></a>
  <a href="https://pi.dev/"><img src="docs/images/badges/pi.png" width="79" height="24" alt="モデル実行基盤 Pi"></a>
  <a href="docs/license.ja.md"><img src="docs/images/badges/license.png" width="165" height="24" alt="ソース閲覧可能なライセンス（Source-Available License）"></a>
  <a href="#インストール"><img src="docs/images/badges/windows.png" width="98" height="24" alt="Windows x64"></a>
  <a href="#インストール"><img src="docs/images/badges/macos.png" width="145" height="24" alt="macOS · Apple シリコン"></a>
</p>

<p align="center"><a href="README.md" lang="en">English</a> · <a href="README.ko.md" lang="ko">한국어</a> · <a href="README.zh-CN.md" lang="zh-CN">简体中文</a> · <strong>日本語</strong></p>

<p align="center">
  DocPin は、問いに答えるには文献からどのような根拠を得る必要があるかを整理し、問いごとに研究計画を立てます。<br />
  回答では、著者が報告した事実と、そこから DocPin が導いた結論を区別します。
</p>

<h3 align="center">目次</h3>

<p align="center">
  <a href="#インストール">インストール</a><br />
  <a href="#データの取り扱い">データの取り扱い</a><br />
  <a href="#主な機能">主な機能</a><br />
  <a href="#アーキテクチャ">アーキテクチャ</a><br />
  <a href="#評価結果">評価結果</a><br />
  <a href="#よくある質問">よくある質問</a><br />
  <a href="#利用条件">利用条件</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce) and (prefers-color-scheme: dark)" srcset="docs/images/research-workspace-dark.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/research-workspace.png">
    <source type="image/avif" srcset="docs/media/docpin-overview-1600-loop-e8d74ab2f68c.avif">
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/research-workspace-dark.png">
    <img src="docs/images/research-workspace.png" width="800" alt="研究上の問い、引用した原文、回答を並べた DocPin の画面">
  </picture>
</p>

<sub>[紹介アニメーションを見る（58 秒）](docs/media/docpin-overview-1600-loop-e8d74ab2f68c.avif?raw=1) · [アニメーションの制作方法](docs/SCREENSHOTS.ja.md#animated-overview)</sub>

1. DocPin は、PDF 文献を使った研究のための Codex プラグインです。問いごとに、結論を導くのに必要な前提を整理し、読んでいる文献からその根拠を探します。必要に応じて外部の文献も参照します。そこで見いだした概念や概念間の関係は、次の研究の手がかりになります。
2. **軽量言語モデル**でも、論文で省略された計算を補い、結果が成り立つ条件を明らかにできます。別途、埋め込みモデルやローカル GPU を用意する必要はありません。DocPin は回答の作成から検証まで参照資料を固定し、根拠からその推論が成り立つか、問いにどこまで答えられたかを、モデルに独立した工程で検証させます。モデルの呼び出しには実行基盤 **Pi** と、連携した OpenAI アカウントを使用します。新規インストール時の設定は GPT‑6 Luna です。モデルは変更でき、推論の強度も役割ごとに調整できます。[GPT‑5.5 と GPT‑6 Luna の評価記録](#評価結果)
3. **Quick** は、読んでいる文献についての質問に答え、依頼に応じて該当箇所を探したり注釈を編集したりします。**Evidence** は、問いに答えるための前提を原典で確かめ、そこから導ける結論を示します。**History** は、これまでの研究で蓄積した概念やその関係をたどって関連文献を見つけ、新しい問いに応じて原文を読み直します。

### DocPin の活用例

- 難解な一節を選び、用語の意味や著者の論証の流れを尋ねる。
- 同じ概念を各研究がどう定義し、どのような仮定を置いているかを比較する。
- 発表済みの手法を別の条件に当てはめ、どの結論が維持でき、どの仮定に追加の裏付けが必要かを調べる。

## インストール

DocPin は **Apple シリコン搭載の Mac と x64 版 Windows PC** で動作します。この手順では [v0.1.50](https://github.com/jlee-ax/docpin/releases/tag/v0.1.50) を使用します。バージョンごとの変更点は[変更履歴](CHANGELOG.ja.md)をご覧ください。

**<img src="docs/images/badges/step-register.png" width="43" height="22" alt="手順 1"> プラグインを登録** → **<img src="docs/images/badges/step-launch.png" width="43" height="22" alt="手順 2"> DocPin をインストールして開く**

<details open>
<summary><img src="docs/images/badges/step-register.png" width="43" height="22" alt="手順 1"> Codex プラグインの登録</summary>

[ChatGPT デスクトップアプリをダウンロード](https://chatgpt.com/download/) · [Codex CLI をインストール](https://learn.chatgpt.com/docs/codex/cli)

macOS ではターミナル、Windows では PowerShell で次のコマンドを実行します。

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.50
codex plugin add docpin@docpin
```

<sub>バージョンタグを指定して登録した場合は、一度[安定チャネルに切り替える](docs/MANAGEMENT.ja.md)と、以降はプラグインが自動で更新されます。</sub>

</details>

**<img src="docs/images/badges/step-launch.png" width="43" height="22" alt="手順 2"> DocPin をインストールして開く**

ChatGPT デスクトップアプリで **Codex のチャット**を開き、次のように依頼します。

```text
Install DocPin and open it.
```

- **Mac：** Codex がインストールを開始します。
- **Windows：** エクスプローラーで Codex が指定したフォルダーを開き、**DocPin Setup.cmd** をダブルクリックします。拡張子を非表示にしている場合は **DocPin Setup** と表示されます。

<details open>
<summary>Docker Desktop と OpenAI アカウント</summary>

- Docker が未導入の場合は、DocPin が許可を求めてから **Docker Desktop** の公式インストーラーを開きます。Docker の利用規約を確認し、システムから権限を求められたら画面の指示に従ってください。途中で Windows の再起動が必要になった場合は、同じ Windows アカウントにサインインするとインストールが自動的に再開します。[Docker Desktop ドキュメント](https://docs.docker.com/desktop/)
- **Sign in to Pi** が表示されたら、モデルの呼び出しに使う OpenAI アカウントを連携してください。Pi へのアクセス許可は、Codex へのサインインとは別に必要です。[Pi について](https://pi.dev/) · [Pi の OpenAI アカウント認証ガイド](https://docs.pi.dev/latest/subscriptions#chatgpt-plan)

</details>

DocPin 0.1.50 からは、**Automatically update** を一度有効にすると、新しい安定版が公開されるたびに承認を求められることなくアプリが更新されます。DocPin は研究作業の状況に応じて、インストールと再起動のタイミングを決めます。

**Notify me when updates are available** を選ぶと、新しいバージョンの通知を受け取り、インストールのタイミングは自分で決められます。初期設定の **Manual updates** では、手動で操作したときだけ更新の有無を確認します。

<sub>**Automatically update** は Apple シリコン搭載の Mac と x64 版 Windows PC の両方で動作を確認しています。`stable` に接続した DocPin で利用できます。</sub>

<table align="center">
  <thead>
    <tr><th align="center">Automatic Update Settings</th></tr>
  </thead>
  <tbody>
    <tr>
      <td align="center">
        <a href="docs/images/automatic-update-settings.png"><img src="docs/images/automatic-update-settings.png" width="472" alt="DocPin 0.1.50 で Automatically update を選び、テスト版 0.1.51 のリリース情報を展開した画面" title="画面の 0.1.51 は更新の検証に使用したテスト版です。"></a>
      </td>
    </tr>
  </tbody>
</table>

[インストールガイド](docs/INSTALL.ja.md) · [アップデートの設定](docs/MANAGEMENT.ja.md#github-安定チャネルで更新する) · [トラブルシューティング](docs/TROUBLESHOOTING.ja.md) · [インストールと復旧の検証記録](docs/evaluation/installation.ja.md)

## データの取り扱い

| 処理 | データの取り扱い |
| --- | --- |
| 研究データの保存 | 元の PDF、注釈、質問、回答、知識グラフはローカルのデータディレクトリに保存されます。 |
| モデルによる推論 | 回答の作成、独立した検証、バックグラウンド分析の際に、質問、文献の一節、選択した内容、ページ画像を、Pi を通じて選択した OpenAI モデルに送信することがあります。送信した資料の利用と保持には、連携したアカウントのポリシーが適用されます。 |
| 外部文献の検索 | 検索サービスには検索語を送り、選定したサイトから文献を取得します。アップロードした PDF、文書の本文、選択した箇所は検索リクエストに含めません。 |
| データの保持 | アプリを削除しても、研究データと設定はお使いのコンピューターに残ります。 |

端末の外部に送信される情報は[プライバシーポリシー](PRIVACY.ja.md)に、脆弱性の報告手順は[セキュリティポリシー](SECURITY.ja.md)に記載しています。

## 主な機能

数式に現れる変数の定義域、表の数値を測定した条件、グラフの軸や凡例が表すものを確認できます。検証済みの引用を開くと、回答に使われた原文や図を参照できます。たとえば、論文が二つの手法の費用と成功率を報告していれば、費用の仮定を変えて損益分岐点を計算できます。

二つの論文が同じ仮定を置いているときは、それぞれが何を示すためにその仮定を必要とするのかを比較できます。DocPin は、これまでに読んだ文献をまたいでこうした関係を記録します。**Theoretical foundations（理論的基盤）** では、研究の結論が依存する前提と、結果を説明する原理を参照できます。

### 研究モードの選び方

<table>
  <thead>
    <tr>
      <th width="136">モード</th>
      <th>用途</th>
      <th>利用時の着眼点</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td><img src="docs/images/badges/mode-quick.png" width="22" height="22" align="middle" alt="">&nbsp;<strong>Quick</strong></td>
      <td>文献を読みながら概念の意味を確かめる、該当箇所を探す、下線を引く、メモを編集する。</td>
      <td>ある解釈を以後の推論の前提にする際は、 <strong>Evidence</strong>に切り替えて原文と照合し、推論を独立に検証する。</td>
    </tr>
    <tr>
      <td><img src="docs/images/badges/mode-evidence.png" width="22" height="22" align="middle" alt="">&nbsp;<strong>Evidence</strong></td>
      <td>複数の根拠を組み合わせて結論を導く、あるいは条件を変えても結果が成り立つかを調べる。</td>
      <td>原文が報告している事実と、追加の仮定や計算に依存する結論を区別する。</td>
    </tr>
    <tr>
      <td><img src="docs/images/badges/mode-history.png" width="22" height="22" align="middle" alt="">&nbsp;<strong>History</strong></td>
      <td>これまでに調べた概念から関連文献をたどる、あるいは同じ仮定が複数の研究で果たす役割を比較する。</td>
      <td>グラフ上のつながりは関連文献への手がかり。比較の根拠は、回答の引用をたどって各文献の記述で確認する。</td>
    </tr>
  </tbody>
</table>

### 使用例

<table>
  <tbody>
    <tr>
      <td width="33%" valign="top">
        <strong>Quick</strong><br />
        <a href="docs/media/research-examples/01-Quick-Reading-Notes-Shorter-Transitions.gif"><img src="docs/media/research-examples/01-Quick-Reading-Notes-Shorter-Transitions.gif" alt="該当箇所を探し、選択した文章にメモを保存する様子" width="100%"></a><br />
        <a href="docs/media/research-examples/01-Quick-Reading-Notes-Shorter-Transitions.gif"><img src="docs/images/badges/mode-quick.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>文献について質問し、注釈を編集する</strong></a><br />
        Quick は開いている文献と直近のやり取りを踏まえて回答します。関連箇所に移動して、自分で下線を引いたりメモを編集したりするほか、Quick に変更を依頼することもできます。
      </td>
      <td width="33%" valign="top">
        <strong>Evidence</strong><br />
        <a href="docs/media/research-examples/02-Evidence-Simulator-Follow-Up.gif"><img src="docs/media/research-examples/02-Evidence-Simulator-Follow-Up.gif" alt="報告された測定値から導いたしきい値とその計算過程" width="100%"></a><br />
        <a href="docs/media/research-examples/02-Evidence-Simulator-Follow-Up.gif"><img src="docs/images/badges/mode-evidence.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>報告済みの結果から新たな結論を導く</strong></a><br />
        論文で確かめられている前提と、ユーザーが加えた仮定を区別します。定量的な結果については、用いた数式や測定値、途中の計算を確認できます。
      </td>
      <td width="33%" valign="top">
        <strong>Evidence</strong><br />
        <a href="docs/media/research-examples/03-Evidence-Neal-Positivity.gif"><img src="docs/media/research-examples/03-Evidence-Neal-Positivity.gif" alt="選択した数式、成立に必要な条件、提案された追加の質問" width="100%"></a><br />
        <a href="docs/media/research-examples/03-Evidence-Neal-Positivity.gif"><img src="docs/images/badges/mode-evidence.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>結論が成り立つ条件を調べる</strong></a><br />
        導出に必要な仮定を原文と照合できます。PDF 上で数式や図を選び、その箇所を指定して質問することもできます。追加の質問が提案された場合は、それを選んで残った論点を掘り下げられます。
      </td>
    </tr>
    <tr>
      <td width="33%" valign="top">
        <strong>History</strong><br />
        <a href="docs/media/research-examples/04-History-Replay-Provenance.gif"><img src="docs/media/research-examples/04-History-Replay-Provenance.gif" alt="知識グラフにある関係の根拠となった一節を開いた画面" width="100%"></a><br />
        <a href="docs/media/research-examples/04-History-Replay-Provenance.gif"><img src="docs/images/badges/mode-history.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>概念間の関係を原典までたどる</strong></a><br />
        知識グラフ上で関係を選ぶと、その関係の根拠となった記述を原文で開けます。
      </td>
      <td width="33%" valign="top">
        <strong>History</strong><br />
        <a href="docs/media/research-examples/05-History-One-Shot-and-Replay.gif"><img src="docs/media/research-examples/05-History-One-Shot-and-Replay.gif" alt="論文間で実験条件を比較した回答と引用元の表" width="100%"></a><br />
        <a href="docs/media/research-examples/05-History-One-Shot-and-Replay.gif"><img src="docs/images/badges/mode-history.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>複数の文献の根拠を比較する</strong></a><br />
        回答の引用をたどり、各研究の仮定・手法・結果を比較して、どの結論が研究条件に依存するかを確認できます。
      </td>
      <td width="33%" valign="top">
        <strong>History</strong><br />
        <a href="docs/media/research-examples/06-History-Local-to-Shared-v3.gif"><img src="docs/media/research-examples/06-History-Local-to-Shared-v3.gif" alt="理論的基盤が Local から Shared に変わった例と、その根拠となる記述" width="100%"></a><br />
        <a href="docs/media/research-examples/06-History-Local-to-Shared-v3.gif"><img src="docs/images/badges/mode-history.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>理論的基盤の順位と再評価を確認する</strong></a><br />
        DocPin は、結論の導出に不可欠な前提を、結果の説明に用いる原理より先に示します。各分類の中では、原文から複数の異なる用途を確認できた項目（<code>Shared</code>）を優先します。再評価により、概念の分類や順位が変わることがあります。
      </td>
    </tr>
  </tbody>
</table>

## アーキテクチャ

<a name="what-a-citation-supports-and-how-a-derivation-is-checked"></a>

### 引用が裏付ける範囲と導出過程の検証

<img src="docs/images/badges/mode-evidence.png" width="20" height="20" align="middle" alt="">&nbsp;<strong>Evidence</strong>は、個々の推論に必要な前提を記録します。たとえば、論文にある参加者数から新たな割合を計算する場合、人数をすべて正しく転記しても、分母の選び方を誤れば結果は正しくなりません。確かめられない前提があるときは、その限界を記録したうえで、手元の根拠から何が導けるかを別に評価します。

[![Evidence の処理の流れと、後の推論が先の推論と同じ箇所を前提の根拠として引用できる条件](docs/images/evidence-method.png)](docs/images/evidence-method.svg)

*図 1. 上段は、問いに沿って原文を調べ、回答を作成し、独立に検証するまでの流れです。下段は、後の推論が、先の推論と同じ一節を前提の根拠として引用できる条件を示しています。*

**Pi** はモデルの呼び出しとセッションを管理し、**DocPin** は各役割に渡す入力と使用可能なツールを定めます。回答の作成と検証には、同じ版の文献から同じ箇所を用います。意味内容の検証では、回答が原文に即し、問いに答えているかを確認します。それとは独立した数理・科学的な検証では、明示された条件と中間の推論から結論が導けるかを調べます。DocPin は SHA-256 ハッシュを使い、各検証記録を対象の回答本文と入力にひも付けます。回答を修正した場合は、同じ資料に照らして再度検証します。

計算結果には、その入力値を与えた箇所を引用できます。先の推論で使った引用を再利用するには、まず、その一節が同じ前提を裏付けると原文の照合で確認されている必要があります。さらに、意味内容と数理の両方の検証で、後の推論がその前提に依存することを確認します。どの原文と回答本文が検証の対象だったかはソフトウェアが照合し、推論の妥当性はモデルが判断します。

- <img src="docs/images/badges/mode-quick.png" width="20" height="20" align="middle" alt="">&nbsp;<strong>Quick</strong>は、開いている文献と直近の対話を基に回答し、必要に応じて追加のページ本文を取得します。注釈を変更する前に、対象のテキスト範囲または注釈 ID を特定し、文書と注釈のバージョンを照合します。Quick の回答は、Evidence の独立検証を経由しません。

### 回答の保存と根拠の再利用

DocPin は回答と検証記録を保存してからサーバーに送ります。中断した処理を再開する際は、リクエスト、文献のバージョン、実行設定を照合します。サーバーから受領確認が届いていなければ保存済みの回答を再送し、サーバーが返したリクエスト ID、状態、保存済みの本文を確かめます。知識グラフの更新中でも、検証を通過した回答は閲覧できます。

[![回答を届ける処理と、検証済みの知識をグラフに追加する別経路](docs/images/evidence-execution-continuity.png)](docs/images/evidence-execution-continuity.svg)

*図 2. サーバーは条件を満たす回答を保存する際、後で History が処理できるよう、その回答の引用も記録します。後続処理の遅延や失敗は、保存済みの回答に影響しません。*

- <img src="docs/images/badges/mode-history.png" width="20" height="20" align="middle" alt="">&nbsp;<strong>History</strong>は、質問をする前から PDF 内の概念とその関係を抽出できます。その版の文献の分析が済むと、検証を経た Evidence の回答で引用された箇所からも、知識グラフに情報を追加できます。
  - **候補の選定。** DocPin は SQLite を照会し、有効な文献と、現在の文献バージョンへの参照を持つノードを取得します。モデルは概念名、別名、要約を比較して対象文献を絞り込み、同じ概念を表す可能性や、応用・拡張などの関係を調べるべきノードの組を選びます。
  - **関係の判定。** 候補の組ごとに、両方の文献の該当バージョンから原文を取得します。独立検証で同じ概念と確認された場合はノードを統合し、特定の関係が確認された場合は、その種類と向きを持つ辺として記録します。両端それぞれの文献 ID、解析バージョン、原文の項目 ID は SQLite に保存されます。
  - **新しい問いに対する検索。** 概念名、別名、要約の部分文字列一致から起点ノードを特定します。起点を先に返し、そこから最大 4 ホップで到達できる他のノードをパーソナライズド PageRank で順位付けします。**Theoretical foundations** に挙がっている概念でも、新しい回答の論拠に使うには該当箇所を再取得します。文献間の比較は、双方の原文に照らして独立に検証します。

  > <sub>検索は語句の一致を起点に、グラフ上で近接する関係をたどります。異なる用語を使う文献には、起点から 4 ホップ以内で到達できなければ、検索が及ばないことがあります。</sub>

[研究計画と前提の依存関係](plugins/docpin/app/extensions/evidence-obligation-graph.js) · [Evidence の実行処理](plugins/docpin/app/scripts/pi_evidence_answer.mjs) · [回答と引用の検証](plugins/docpin/app/extensions/answer-quality.js) · [Quick の文書検索](plugins/docpin/app/extensions/quick-reader.js) · [History の原文検索](plugins/docpin/app/extensions/history-mode.js)

## 評価結果

Evidence と History の記録には **1,031 件のリクエスト**があり、質問文は重複を除いて **477 種類**ありました。うち 243 件の回答では、ローカル文献からの引用をすべて照合するために必要な版の文献が残っていました。<strong>そのうち 242 件（99.6%）</strong>では、すべてのローカル引用を原文の項目と掲載ページまでたどれました。

この 242 件から異なる質問を 36 件選び、質問ごとに一つの引用箇所と、それに対応する回答の記述を照合しました。36 箇所のうち <strong>13 箇所（36.1%）</strong>は記述を直接裏付け、<strong>20 箇所（55.6%）</strong>は推論に使われた入力値や前提を与えていました。同じ標本のうち 5 問について数値を独立に再計算したところ、**4 問**で DocPin の回答と一致しました。[評価範囲と個別の判定](docs/evaluation/citation-audit.ja.md)

以下の 2 例は、DocPin の回答をどのような基準で評価したかを示しています。第 1 の例では、最後の周期が途中で終わる場合の損失差を導き、得られた下界から C = 2 のときに何が言えるかを説明できることを基準としました。第 2 の例では、それぞれの原文から識別できる因果の向きと、確定できない向きを区別できるかを見ています。画面は、元の韓国語の質問を再度入力した際の実際の回答です。

<table>
  <thead>
    <tr>
      <th width="50%" align="left" valign="top">Evidence · 最後の周期が途中で終わっても、長期平均の損失差は残るか？</th>
      <th width="50%" align="left" valign="top">History · 与えられた仮定の下で、それぞれの例ではどの因果の向きを識別できるか？</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td width="50%" align="left" valign="top"><a href="docs/evaluation/images/evidence-focus.png"><img src="docs/evaluation/images/evidence-focus.png" width="100%" alt="① 論文が示す 3 ステップの下界、② 残り 1 または 2 ステップについて回答が補った計算、③ 境界の場合 C = 2"></a></td>
      <td width="50%" align="left" valign="top"><a href="docs/evaluation/images/history-focus.png"><img src="docs/evaluation/images/history-focus.png" width="100%" alt="① Neal の文献の引用箇所、② Runge の例で識別できる構造、③ Neal の図から識別できる範囲"></a></td>
    </tr>
    <tr>
      <td width="50%" align="left" valign="top"><strong>① 論文が示した下界。</strong> 3 ステップの 1 周期について、論文は Adam の累積損失から最適な固定選択での累積損失を引いた差の下界を 2C − 4 としています。C は最初のステップの損失係数です。</td>
      <td width="50%" align="left" valign="top"><strong>① 共通の前提。</strong> どちらの例も、因果マルコフ条件と忠実性の仮定の下で、観測された独立関係から因果構造を推論します。</td>
    </tr>
    <tr>
      <td width="50%" align="left" valign="top"><strong>② 回答で補った計算。</strong> 余ったステップが一つなら損失差の増分はちょうど 2C、二つならその合計は 2C − 2 を上回ります。いずれも独立に行った計算と一致しました。</td>
      <td width="50%" align="left" valign="top"><strong>② Runge の例で識別できる構造。</strong> 再実行時の回答では、隠れた交絡がないという仮定の下、観測された独立関係と時間順序から、両端の変数間に直接の辺がないこと、中央の変数がコライダーであることを導きました。 <a href="docs/evaluation/images/runge-focus.png">Box 2 と回答</a></td>
    </tr>
    <tr>
      <td width="50%" align="left" valign="top"><strong>③ 下界から言えること。</strong> C &gt; 2 なら長期平均の損失差には正の下界があります。C = 2 では、平均の損失差がゼロに収束するかどうかは、この下界だけでは判断できません。</td>
      <td width="50%" align="left" valign="top"><strong>③ Neal の例で決まらない向き。</strong> 連鎖構造と共通原因を持つ構造では、同じ条件付き独立関係が成立します。回答は、その情報だけでは両者を識別できない理由を、図 11.2 と整合する形で説明しました。</td>
    </tr>
    <tr>
      <td width="50%" align="left" valign="top"><a href="docs/evaluation/research-cases.ja.md#evidence">証明の該当箇所（10–11 ページ）、再実行と計算の照合</a> · <a href="docs/evaluation/images/evidence.png">画面全体</a></td>
      <td width="50%" align="left" valign="top"><a href="docs/evaluation/research-cases.ja.md#history">原文の比較と再実行結果</a> · <a href="docs/evaluation/images/history.png">画面全体</a></td>
    </tr>
  </tbody>
</table>

> <sub>いずれも DocPin 0.1.43 と GPT‑6 Luna を使用しています。[実行条件](docs/evaluation/research-cases.ja.md#run-conditions) · [評価基準](docs/evaluation/research-cases.ja.md#assessment-criteria) · [GPT‑5.5 での回答作成・検証時間](docs/evaluation/writing-time.ja.md)</sub>

## よくある質問

<img src="docs/images/badges/faq-q.png" width="22" height="22" alt="質問"> **今の OpenAI アカウントで利用できますか？ API キーは必要ですか？**<br />
<img src="docs/images/badges/faq-a.png" width="22" height="22" alt="回答"> Codex モデルを利用できる OpenAI アカウントであれば、別途 API キーを用意せずに Pi と連携できます。利用上限はそのアカウントに従います。**Model settings** でモデルを選んで接続を確認してください。

<img src="docs/images/badges/faq-q.png" width="22" height="22" alt="質問"> **初めて PDF を開いたら Quick しか使えません。Evidence と History はいつ使えますか？**<br />
<img src="docs/images/badges/faq-a.png" width="22" height="22" alt="回答"> PDF の本文・表・図の処理が終わると Evidence を利用できます。独立検証を通過した概念やその関係が現在のプロジェクトの知識グラフに追加されると、History も利用できるようになります。

<img src="docs/images/badges/faq-q.png" width="22" height="22" alt="質問"> **プロジェクトごとに文献や知識グラフを分けられますか？**<br />
<img src="docs/images/badges/faq-a.png" width="22" height="22" alt="回答"> **Research Vault → New research** を選ぶと、現在のプロジェクトを保存して新しい研究を始められます。保存済みのプロジェクトを開き直せば、その文献と知識グラフを使って研究を続けられます。

<img src="docs/images/badges/faq-q.png" width="22" height="22" alt="質問"> **別のパソコンにサインインすれば、同じ研究データを使えますか？**<br />
<img src="docs/images/badges/faq-a.png" width="22" height="22" alt="回答"> 研究データは保存元のパソコンに残ります。**Research Vault** から `.docpin` ファイルをエクスポートし、もう一方のパソコンの DocPin で **Import** を選んで取り込んでください。そこでモデルを使うには、そのパソコンでもアカウントの連携が必要です。

## 利用条件

[**DocPin Source-Available License 1.1**](docs/license.ja.md) は、個人利用、研究、社内業務を含む組織内での利用と非公開の改変を認めています。公式リリースをそのまま使う場合は、外部向けの無料 Web サービスを運営できます。改変版を無料でホスティングする場合や、複製物を組織外に別途配布する場合は、事前に書面で許諾を得てください。原版・改変版の販売と、外部利用者に料金を課すホスティングは禁止されています。詳しい条件は [v0.1.50 に同梱のライセンス](https://github.com/jlee-ax/docpin/blob/v0.1.50/LICENSE) をご覧ください。

不具合や改善案は [GitHub Issues](https://github.com/jlee-ax/docpin/issues) で、コードや文書の変更はフォークからのプルリクエスト（PR）で受け付けています。著作権は貢献者に帰属します。PR の提出時に、GitHub の公式リリースおよびプラグインマーケットでの配布に同意してください。`main` へのマージはメンテナーが判断します。

### サードパーティ製コンポーネント

> **プラグインに同梱**<br>
> [PDF.js](https://mozilla.github.io/pdf.js/) はブラウザーで PDF の原文を表示し、[KaTeX](https://katex.org/) は回答に含まれる数式を組版します。
>
> **インストール時に取得**<br>
> [Pi](https://pi.dev/) は連携した OpenAI アカウントを通じて、選択したモデルを呼び出します。[Docling Serve](https://github.com/docling-project/docling-serve) は文献から本文や表を抽出し、[SearXNG](https://docs.searxng.org/) は外部資料を検索します。

各コンポーネントには、それぞれのライセンスが適用されます。詳細は[コンポーネントとライセンスの一覧](THIRD_PARTY_NOTICES.ja.md)をご覧ください。
