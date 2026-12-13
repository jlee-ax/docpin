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

## タグを指定した更新

変更履歴と対応範囲を読み、必要に応じて Research Vault でバックアップします。エクスポートは非公開資料です。確認した新タグで GitHub マーケットプレイスの登録とプラグインを更新し、Codex が使う版を確認します。新プラグインに**既存アプリの更新**を依頼すればホーム・ポート・データを引き継ぎます。プラグインの更新だけでアプリは更新されません。返された版と状態を確認し、場所不明や使用中のエラーを避けるために別のインストールを作らないでください。

[インストールガイド](INSTALL.ja.md)と同じタグでプラグインを登録し、Codex に既存アプリの更新を依頼してください。

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.47
codex plugin add docpin@docpin
```

固定タグは将来版を自動追跡しません。同じ版の公開タグやパッケージを差し替えないでください。アプリ更新には停止時間があります。Pi の承認制のアプリ内更新は別です。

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
