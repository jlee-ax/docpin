# 0.1.44 のインストールとロールバック試験

<p align="center"><a href="../../README.ja.md">DocPin</a> · <a href="installation.md" lang="en">English</a> · <a href="installation.ko.md" lang="ko">한국어</a> · <a href="installation.zh-CN.md" lang="zh-CN">简体中文</a> · <strong>日本語</strong></p>

試験に使った ZIP と v0.1.44 の配布 ZIP の SHA-256 は、いずれも `d508794ef444b9c40214ac1c91fb1b5ed3a51ebe789321c98fed4d4c44273521` です。以下はこのパッケージでの結果です。[リリース](https://github.com/jlee-ax/docpin/releases/tag/v0.1.44) · [配布ワークフロー](https://github.com/jlee-ax/docpin/actions/runs/48295603263)

| 環境 | 観測された結果 |
| --- | --- |
| Apple シリコン搭載 Mac、Docker なし | 同意後に Docker が起動し、パーサーと検索サービスの準備が済むと DocPin が開きました。 |
| Windows x64 VM、Docker なし、WSL 2 準備済み | 標準ユーザーがセットアップを開始し、アプリを開けました。 |
| Windows x64 VM、仮想化有効化に再起動が必要 | 先行する管理者認証は 2 回失敗。承認した実行では、再起動後に同じ標準ユーザーがサインインすると 1 回だけ再開し、追加コマンドや再同意は不要でした。 |
| 両環境で 0.1.43 から更新 | 意図的にポートを占有して 0.1.44 を起動できなくしました。両方とも 0.1.43 に戻り、ポート解放後に既存の試験 PDF、注釈、回答を再び開けました。 |

更新時にはインストール先、ポート、研究データ、設定を確認しました。アカウント構成の保持には試験用設定を使い、モデル呼び出しは行っていません。[結果と元記録のハッシュ](records/install-receipts.json)
