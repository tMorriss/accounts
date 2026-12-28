# アカウント管理基盤

個人利用を想定した、パスキー認証によるアカウント管理Webアプリケーション。ユーザーの公開登録機能は設けず、管理用CLIで作成した各ユーザーが、自分のパスキーとログインセッションを管理する。

## 採用方針

- Python + FastAPIを採用し、データベースなどI/O処理は可能な範囲で非同期化する。
- MariaDBを利用する。ユーザー、パスキーcredential、session、WebAuthn challengeの4テーブルを持つ。
- WebAuthnのdiscoverable credential（resident key）を使い、ログイン画面にユーザーID入力欄を設けない。
- 初期ユーザーはCLIで作成し、同じCLIで通常のsessionを発行して初回credentialを登録する。専用登録tokenやsetup画面は設けない。
- Cookieに入れるのはランダムなセッションIDだけとし、ユーザー情報やcredential情報は入れない。
- インターネット公開を前提にHTTPSを必須とする。
- 構成上の秘密情報はデプロイ時の環境変数から渡し、リポジトリに秘密値を保存しない。

## ドキュメント

- [要件](docs/requirements.md)
- [アーキテクチャとセキュリティ](docs/architecture.md)
- [アプリケーションコード設計](docs/application-architecture.md)
- [データベース](docs/database.md)
- [API概要](docs/api.md)
- [運用・デプロイ](docs/operations.md)
- [コーディングエージェント向け指示](AGENTS.md)

## 現在の状態

PR 01でFastAPIの最小起動入口、Dishkaのasync container、環境設定読込を追加した。PR 02で初期DBスキーマSQLを追加し、PR 03で構成検証とsession ID/Cookieの基礎を追加した。PR 04でasyncmyを使うMariaDB接続poolを追加し、PR 05でsessionの発行・認可・失効と、HTTPの共通認証・CSRF依存を追加した。実装計画のPR 05で[管理CLI](docs/operations.md#管理cli)、PR 06でchallengeの永続化と一回消費、PR 07でWebAuthn認証・登録のoptions生成とサーバー検証を追加した。PR 08でパスキーログインAPI、PR 09で[パスキー登録API](docs/api.md#パスキー登録)、PR 10でセッション認証付きの管理画面の骨格を追加した。計画PR 11で[パスキー一覧・削除API](docs/api.md#パスキー一覧削除)を追加した。

計画PR 12で `/login` からのパスキーログインを追加した。ログイン後のトップページ（`/`）から、パスキー一覧・追加・削除を行う `/passkeys` と、セッション管理の `/sessions` に移動できる。計画PR 13で[セッション一覧・失効・ログアウトAPI](docs/api.md#セッション一覧失効ログアウト)を追加した。計画PR 14で `/sessions` に有効なセッションの一覧、個別・全件失効、ログアウトの操作を追加した。

## 本番デプロイ

計画PR 15で、FastAPIとNginxのrootless Podman用Quadlet、外部MariaDBへの接続手順を追加した。初回起動、DB初期化、パスキー登録、復旧は[運用・デプロイ](docs/operations.md)を参照する。

## ローカル起動（開発用）

開発時はFastAPIが `/static/` を配信する。

Python 3.15以上と、`pyproject.toml`の`required-version`を満たすuvを用意する。リポジトリのルートでlockfileに記録された依存関係をインストールする。

```powershell
uv sync --locked
```

アプリは起動時に必須環境変数を検査し、MariaDBに接続する。[DB初期化](#db初期化)を済ませ、以下の例を開発用DBに合わせて設定する。`DATABASE_PASSWORD`には開発環境だけで使う値を設定する。

```powershell
$env:DATABASE_HOST = 'localhost'
$env:DATABASE_PORT = '3306'
$env:DATABASE_NAME = 'accounts'
$env:DATABASE_USER = 'accounts'
$env:DATABASE_PASSWORD = 'development-only'
$env:WEBAUTHN_RP_ID = 'localhost'
$env:WEBAUTHN_RP_NAME = 'Accounts (development)'
$env:WEBAUTHN_ORIGINS = 'https://localhost,https://accounts.localhost'
$env:LOG_LEVEL = 'INFO'
uv run --locked uvicorn accounts.main:app --app-dir src --reload
```

不足・不正な設定がある場合は変数名だけを表示する。設定値や環境変数の一覧はログへ出さない。実運用では`DATABASE_PASSWORD`をsecret注入機構から渡す。

## lint

`uv`でlint依存を含む開発環境を作成し、Ruffでlintとformatを確認する。

```powershell
uv sync --locked --group lint
uv run --locked ruff check .
uv run --locked ruff format --check .
```

## UT

UTはpytestで実行し、`accounts`全体の分岐カバレッジ100%を必須にする。

```powershell
uv sync --locked --group test
uv run --locked pytest
```

依存範囲を変更したとき、または依存を意図的に更新するときは`uv lock`（全依存の更新は`uv lock --upgrade`）で`uv.lock`を更新し、差分を確認する。

## DB初期化

4テーブルの初期DDLは[database/initial_schema.sql](database/initial_schema.sql)、適用手順は[運用・デプロイ](docs/operations.md#db初期スキーマ)を参照する。

GitHub Actionsの`CI` workflowはpull requestと手動実行でRuffとUTを実行し、`accounts`の分岐カバレッジ100%を確認する。
