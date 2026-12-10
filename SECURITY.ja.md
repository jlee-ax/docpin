# セキュリティ上の問題の報告

<p align="center"><a href="README.ja.md">DocPin</a> · <a href="SECURITY.md" lang="en">English</a> · <a href="SECURITY.ko.md" lang="ko">한국어</a> · <a href="SECURITY.zh-CN.md" lang="zh-CN">简体中文</a> · <strong>日本語</strong></p>

最新の公開版の脆弱性は[非公開の報告フォーム](https://github.com/jlee-ax/docpin/security/advisories/new)からお知らせください。フォームを使えない場合は [Issues](https://github.com/jlee-ax/docpin/issues) で非公開の連絡手段を求め、認証情報や脆弱性の詳細は記載しないでください。

DocPin のバージョン、OS・CPU、対象コンポーネント、機密情報を除いた最小限の再現手順を添えてください。OAuth・アカウントファイル、非公開 PDF、研究のエクスポート、完全なログ、個人のファイルパスは送らないでください。応答時間の保証や有償サポートの SLA はありません。

## 対象環境と注意事項

Apple シリコン搭載 Mac または Windows x64 のローカル単一ユーザー環境が対象です。アプリ・パーサー・検索のポートはインターネットに公開せず、インストール問題の回避にリモート実行やライフサイクルフックを追加しないでください。

公開ハッシュで確認できるのは配布一覧との一致です。コード署名による発行者の確認やセキュリティ監査の代わりにはなりません。公式リポジトリとタグ付きリリースを使い、別サイトのチェックサムを信用しないでください。更新では研究とアカウントが保持される設計です。インストール環境を変更する前に Research Vault でバックアップし、エクスポートをサポート依頼に添付しないでください。
