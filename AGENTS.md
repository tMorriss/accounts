# コーディングエージェント向け指示

## 使用言語

- プロジェクトに関する対話、コードレビュー、サマリー、PRのタイトル・本文・コメントは日本語で作成する。
- ソースコード内のコメントも日本語で記述する。ユーザーが別の言語を明示した場合は、その指定に従う。
- API名、変数名、ライブラリ名、規格名など、原語のまま扱う識別子や固有名詞は翻訳しない。

このリポジトリは個人用アカウント管理基盤を実装する。変更を加える前に、次の仕様を読む。

- `README.md`
- `docs/requirements.md`
- `docs/architecture.md`
- `docs/application-architecture.md`
- `docs/database.md`
- `docs/api.md`
- `docs/operations.md`

## 固定する要件

- signupを追加しない。最初のuserは管理CLIで作る。
- ログイン画面にはボタンだけを置き、ユーザーID入力を求めない。
- discoverable WebAuthn credentialを使い、認証検証をブラウザーではなくサーバーで行う。
- Cookieにはランダムsession IDのみを保存する。Cookieの安全属性とサーバー側失効を実装する。
- DBはMariaDB。user、credential、session、challengeの4テーブル。時刻はUnix秒。
- sessionは無操作期限を設けず、発行から30日で失効させる。WebAuthn challengeはDBに保存し、1分で失効させ一回だけ使用する。Cookie Domainは任意の`COOKIE_DOMAIN`で設定し、接頭辞は`__Secure-`を使う。
- 期限切れsession rowは新しいsession発行時、期限切れchallenge rowは新しいchallenge発行時についでに削除する。定期バッチやEvent Schedulerを追加しない。期限検証は必ずサーバー側で行う。
- credentialの秘密鍵をサーバーへ保存しない。session IDの平文をDB・アプリログへ保存しない。CLI発行session IDは一度だけ表示する管理秘密として扱う。
- インターネット公開・HTTPSを前提にorigin、RP ID、CSRF、レート制限、エラー応答を安全に扱う。
- 構成秘密値をソースやリポジトリ内設定ファイルへ書かない。環境から注入する。

## 実装の進め方

- 仕様にない重要な認証・セッション動作を独自に変更しない。必要な変更は先に該当ドキュメントを更新する。
- PythonのI/O処理はasync対応ライブラリを優先する。同期専用処理がイベントループを塞がないようにする。
- 初期DBスキーマは`database/initial_schema.sql`で管理する。既存DBのスキーマ変更では適用SQLと運用・復旧手順を明記し、制約と可能なトランザクション境界を保つ。スキーマ変更をアプリ起動時に自動適用しない。
- WebAuthn challengeはDB上で期限付き・一回限りにし、検証エラーを一般化する。
- 依存ライブラリは実装時点で公式仕様とメンテナンス状況を確認し、バージョンを固定する。
- ログ、エラー、デバッグ出力、サンプル設定に秘密情報を含めない。

## コミットメッセージ

- マージコミットを除き、コミットメッセージに `[skip ci]` を含めない。

## PRの作成

- PRは、ユーザーから別途指示がない限りドラフトで作成する。
