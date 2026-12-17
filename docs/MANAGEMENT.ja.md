# 管理・更新・削除

<p align="center"><a href="../README.ja.md">DocPin</a> · <a href="MANAGEMENT.md" lang="en">English</a> · <a href="MANAGEMENT.ko.md" lang="ko">한국어</a> · <a href="MANAGEMENT.zh-CN.md" lang="zh-CN">简体中文</a> · <strong>日本語</strong></p>

Codex に **DocPin manage** で必要な操作を依頼し、既存のインストールを確認してください。管理操作のエラーを開発スクリプトや Docker・npm の手動操作で回避しないでください。

| 依頼 | 動作 |
| --- | --- |
| Status / doctor | インストールと互換性を確認。モデルへの質問は行いません。 |
| Open DocPin | 保存済みポートで既存のインスタンスを起動または再利用。 |
| Stop | 研究・アカウント操作の終了後に安全に停止。途中でキャンセルする場合は明示的に許可。 |
| Update | リリースを切り替え、起動中だった場合は再起動。失敗時は保持していた互換版に復帰。 |
| Remove app | コードを削除し、研究・アカウント・設定・専用ランタイム・単独コントローラーを保持。 |
| Reinstall | 元のホームと保存済みデータを使用。 |

## GitHub 安定チャネルで更新する

Git と Git マーケットプレイス対応の最新 Codex CLI が必要です。今のプラグインに `channel` がなければ、最初の一度だけ[インストール手順](INSTALL.ja.md)に従い公式 ZIP を検証して新しいフォルダーに展開してください。ここが `<PLUGIN_ROOT>` です。アプリや Codex のキャッシュには上書きしません。

1. 既存のインストールを `stable` に切り替えるよう依頼します（`channel`）。DocPin の Git 登録だけを変更し、アプリはそのままです。チャネルが未公開の場合は既存登録を維持します。独自の登録、無効化された登録、管理者の設定は自動変更しません。
2. 更新確認を依頼します（`check-update`）。Codex の起動時にプラグインだけが先に更新される場合もあります。インストール版、実行中の版、対象リリース、ライセンス、ZIP のハッシュを確認します。常駐サービスは不要です。
3. 提示された版を承認するとアプリが切り替わります（`update`）。承認は15分間、一度だけ有効です。対象の変更や期限切れ、処理中の場合は作業完了後に再確認してください。実行中なら再起動し、停止中なら次に開く際に確認します。

`stable` に接続した 0.1.50 以降のアプリで、テーマボタンの横にある **DocPin updates** を開きます。初期設定は手動確認です。通知を選ぶと、自動で確認し、インストールの時期は自分で決められます。**Automatically update** を選んで保存すると、作業終了後に追加の承認なしでインストールします。アプリの終了中は次回の起動まで待ちます。

| macOS | Windows PowerShell |
| --- | --- |
| `/bin/sh "<PLUGIN_ROOT>/docpin.sh" channel` | `& "<PLUGIN_ROOT>\docpin.ps1" -Action channel` |
| `/bin/sh "<PLUGIN_ROOT>/docpin.sh" check-update` | `& "<PLUGIN_ROOT>\docpin.ps1" -Action check-update` |
| `/bin/sh "<PLUGIN_ROOT>/docpin.sh" update --approve <approval>` | `& "<PLUGIN_ROOT>\docpin.ps1" -Action update -Approve <approval>` |

中断したら通常どおり開きます。アプリと回答ワーカーが起動しない場合は以前の互換版に復帰します。`status` で `activation_pending` が真なら未確定です。研究フォルダーの上書き、回答の強制中止、二重インストールは避けてください。Pi の更新は別です。公式ストアではなく GitHub の公開リリースと Codex の登録を使用します。

## 設置先を指定する場合

セットアップと管理ではインストール ID を確認し、明示したホームを優先します。実在する既存のホームを指定してください。

```sh
/bin/sh "<PLUGIN_ROOT>/docpin.sh" --home "<EXISTING_APP_HOME>" status
```

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "<PLUGIN_ROOT>\docpin.ps1" -DocPinHome "<EXISTING_APP_HOME>" -Action status
```

異なるホームは別の研究空間です。フォルダーの統合やアカウントファイルのコピーはせず、Research Vault のエクスポート・インポートで移します。

## 削除と再インストール

プラグインを削除する前にアプリを停止・削除します。表示された `controller_python` と `controller` のパスを保持すれば、プラグインキャッシュなしで確認・停止できます。プラグインだけを削除しても独立プロセスは動き続けます。再導入時は元のホームを指定すると研究と設定を再利用できます。共有 Docker、他のコンテナ、アカウント、グローバルキャッシュは削除せず、OS サービスやフックの自動登録も行いません。

## データの消去は個別に

現在の研究はアプリで明示的に消去し、競合する処理中は消去できません。保存済みカプセルは Vault で個別に削除し、エクスポート・バックアップは保有するコピーを消します。Pi/OpenAI の許可は提供元で取り消します。通常の削除後も残る専用ランタイムとコントローラーは必要な間は保持してください。公開 Issue に研究のエクスポート、認証情報、ホーム全体を添付しないでください。[プライバシー](../PRIVACY.ja.md) · [問題の解決](TROUBLESHOOTING.ja.md)
