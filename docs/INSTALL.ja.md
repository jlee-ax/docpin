# DocPin のインストール

<p align="center"><a href="../README.ja.md">DocPin</a> · <a href="INSTALL.md" lang="en">English</a> · <a href="INSTALL.ko.md" lang="ko">한국어</a> · <a href="INSTALL.zh-CN.md" lang="zh-CN">简体中文</a> · <strong>日本語</strong></p>

Codex にプラグインを登録し、セットアップを一度依頼します。DocPin 専用の Python、Node、Pi とローカルアプリが準備されます。モデルのアカウントはアプリが開いてから連携します。

## 事前に用意するもの

| 項目 | 必要なもの |
| --- | --- |
| パソコン | Apple シリコン搭載 Mac または x64 版 Windows |
| Codex | プラグイン対応のデスクトップ版。使用する OS ユーザーでサインイン |
| Docker | 既存のローカル Linux コンテナエンジンを使用。未導入時は Docker Desktop のインストールを提案。Windows では WSL 2 を使用 |
| リソース | 推奨メモリ 16 GiB、Docker が使用できるメモリ約 8 GiB、Docker 設定後の空き容量 10 GiB。研究データの容量は別途必要 |
| モデル用アカウント | 対象モデルを利用できる OpenAI アカウント。DocPin での連携は Codex へのサインインとは別 |

初回は GitHub、公式ランタイム配布元、npm、コンテナレジストリへの接続が必要です。利用時はモデル提供元や指定した文献のサイトにも接続します。モデルの利用枠は付属せず、提供元の利用条件と上限が適用されます。Intel Mac、Windows ARM、リモート Docker、複数ユーザーやインターネット向けのサーバー運用は対象外です。機密文書を扱う前に[データの取り扱い](../PRIVACY.ja.md)を確認してください。

## 1. プラグインの登録とセットアップ

**すでにインストール済みの場合**は新しいタグを重ねて登録せず、[安定チャネルへの移行手順](MANAGEMENT.ja.md)に従ってください。以下は初回登録用です。

Codex CLI で DocPin [v0.1.50](https://github.com/jlee-ax/docpin/releases/tag/v0.1.50) を登録します。

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.50
codex plugin add docpin@docpin
```

Windows では既定のインストール先か、パスの短いフォルダーを使用してください。

Codex に DocPin のセットアップを依頼します。Mac ではチャット内で続け、Windows では案内されたフォルダーをエクスプローラーで開き、**DocPin Setup.cmd** をダブルクリックします。停止中の Docker Desktop は起動され、未導入の場合は許可を得てから署名済みの公式インストーラーが開きます。Docker の規約と OS の権限要求を確認してください。WSL 2 を有効にするための再起動後は、同じ Windows アカウントにサインインすれば承認済みのセットアップが再開します。Ubuntu などの別ディストリビューションは不要です。

ローカルエンジンと Compose が使える状態になると、指定バージョンの解析・検索用イメージを取得します。各サービスが準備できアプリが応答すると、使用したインストール先を表示し、確認済みのローカルアドレスを開きます。既定は `http://127.0.0.1:8765` です。ポートを変えた場合は表示されたアドレスを使ってください。

## 既存の DocPin または DocPin Local がある場合

セットアップは保存済みのインストール ID と場所を確認します。同時に複数のセットアップを実行しないでください。試験用 DocPin Local は別の配布元です。切り替える際は古い Codex プラグインの登録だけを削除し、アプリや研究フォルダーは残してください。複数のインストールが見つかった場合は使うものを選びます。[管理とデータの保持](MANAGEMENT.ja.md)

## 2. モデルアカウントの連携

サインインを求められたら、OpenAI の公式ページで Pi を認証します。Codex へのサインインとは別です。パスワードやトークンをチャットに貼らないでください。既定の構成に API キーは不要です。新規インストールはライトテーマと GPT-6 Luna で開始し、更新では設定を引き継ぎます。利用できないモデルが選ばれている場合は **Model settings** で選び直して接続を確認してください。自動的に別のモデルへ切り替わることはありません。設定の読み込み後にモデル名が出ず Model settings のままなら、その画面で接続状態を確認してください。

## 3. 最初の論文を開く

PDF の URL を貼り付けるか PDF をアップロードします。HTML は対象外です。解析中でも Quick に「主な実験を説明している段落を探して」と頼めます。Evidence が使えるようになったら、結果から何が言えて、どの仮定に依存するかを尋ねてください。PDF と会話が並び、引用にポインターを合わせるとプレビュー、クリックすると原文へ移動します。History は検証済みの知識がグラフに追加された後に使えるようになります。

## セットアップが止まったとき

作業中のセットアップの Docker 案内に従い、再起動後は同じアカウントを使います。Windows でユーザー単位の Docker 削除後に不完全なインストールと表示される場合は、残存ファイルを確認してください。DocPin は不明なファイルを削除しません。ポート競合時は空きポートを、無関係なファイルがある場合は別フォルダーを選びます。他のプロセスを強制終了したり、上書きしたりしないでください。プラグインを登録しただけなら setup を実行してください。共有 Docker の自動更新や他のコンテナの停止は行いません。[トラブルシューティング](TROUBLESHOOTING.ja.md)

## バージョン、保存場所、ポート

基準バージョンは Python 3.14.10、Node 24.22.2、Pi 0.87.1。承認済みの互換 Pi 0.87.x は保持されます。専用ランタイムはアプリのホームに隣接する場所に置かれます。既定のホームは macOS で `~/Library/Application Support/DocPin`、Windows で `%LOCALAPPDATA%\DocPin`。アプリ・パーサー・検索の既定ポートは順に 8765、5001、8888 です。選んだ場所とポートは記録されます。場所が不明、または候補が複数ある場合は選び直し、無断で新規インストールしません。

### トラブル調査用の起動コマンド

プレースホルダーは、インストール済みプラグインの setup に記録された実際のパスに置き換えます。キャッシュのバージョンを推測しないでください。PowerShell の実行ポリシー変更はこのプロセスだけに適用されます。

```sh
# macOS
/bin/sh "<PLUGIN_ROOT>/docpin.sh" setup
```

```powershell
# Windows
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "<PLUGIN_ROOT>\docpin.ps1" -Action setup
```

### 手動でダウンロードした ZIP の検証

リリースの **Assets** から、ソースコードのアーカイブではなく [docpin-0.1.50.zip](https://github.com/jlee-ax/docpin/releases/download/v0.1.50/docpin-0.1.50.zip) をダウンロードします。お使いの OS に対応するコマンドの出力を、[v0.1.50 の公式 SHA-256](https://github.com/jlee-ax/docpin/blob/v0.1.50/docs/INSTALL.ja.md?plain=1#L74) または以下のチェックサムファイルと照合してください。

[チェックサムファイル](https://github.com/jlee-ax/docpin/releases/download/v0.1.50/docpin-0.1.50.zip.sha256) · [ファイル一覧](https://github.com/jlee-ax/docpin/blob/v0.1.50/release-inventory.json) · [DocPin Source-Available License 1.1](https://github.com/jlee-ax/docpin/blob/v0.1.50/LICENSE)

```sh
# macOS
shasum -a 256 docpin-0.1.50.zip
```

```powershell
# Windows
Get-FileHash .\docpin-0.1.50.zip -Algorithm SHA256
```

値が一致しない場合はインストールしないでください。チェックサムはファイルの完全性を確認するもので、配布者の署名ではありません。[更新・停止・削除・再インストール](MANAGEMENT.ja.md)。アプリを削除しても研究データは残ります。

<details>
<summary>開発者向け · ローカルビルドの確認</summary>

以下の SHA-256 は、このソースから `tools/build_release.py` で作成した ZIP 専用です。GitHub のリリースには上記の公式チェックサムをお使いください。

`81244d2d951d060a6cc755703668cbd65a55c7fd70e6b56e6ac100018fb5d3f6`

</details>
