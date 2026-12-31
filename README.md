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
- [API・画面仕様](docs/api.md)
- [画面例](docs/screenshots.md)
- [運用・デプロイ](docs/operations.md)
- [コーディングエージェント向け指示](AGENTS.md)

## 利用の流れ

1. 管理者が[管理CLI](docs/operations.md#管理cli)でユーザーを作成し、初回登録用に通常のセッションを発行する。対象ホストにCookieを設定して `/passkeys` で最初のパスキーを登録し、`/sessions` からログアウトする。
2. `/login` で「ログイン」を押す。認証後、トップページ（`/`）から各管理画面へ移動する。
3. `/passkeys` でパスキーを一覧表示・追加・削除する。最後の1件は削除できない。すべてのパスキーを失った場合は管理CLIでセッションを発行して復旧する。
4. `/sessions` で有効なセッションと発行時の端末情報を確認し、個別失効・全件失効・ログアウトを行う。

## 本番デプロイ

ホスト側プロキシでTLSを終端し、FastAPIとNginxをrootless Podmanの同じPodで動かす。外部のMariaDBにはプライベート経路で接続する。Quadletの配置、初回起動、DB初期化、パスキー登録、復旧は[運用・デプロイ](docs/operations.md)を参照する。

## ローカル起動（開発用）

開発時はFastAPIが `/static/` を配信する。Nginxの試行制限は適用されないため、開発サーバーはループバックだけで待ち受ける。

Python 3.15以上とuv 0.14系を用意する。CIとコンテナビルドではuv 0.14.0を使用する。リポジトリのルートでlockfileに記録された依存関係をインストールする。

```powershell
uv sync --locked
```

アプリは起動時に[必須環境変数](docs/operations.md#環境変数)を検査し、MariaDBに接続する。[DB初期化](#db初期化)を済ませ、開発用DBに接続する。以下はPowerShell 7.1以降の例。起動後はChromiumで `http://localhost:8000/login` を開く。開発証明書やプロキシは不要。WebAuthnのRP IDと一致するよう、URLには `localhost` を使う。Cookieはポート間で共有されるため、開発専用のブラウザープロファイルを推奨する。

```powershell
$env:DATABASE_HOST = 'localhost'
$env:DATABASE_PORT = '3306'
$env:DATABASE_NAME = 'accounts'
$env:DATABASE_USER = 'accounts'
$env:DATABASE_PASSWORD = Read-Host '開発用DBのパスワード' -MaskInput
$env:WEBAUTHN_RP_ID = 'localhost'
$env:WEBAUTHN_RP_NAME = 'Accounts (development)'
$env:WEBAUTHN_ORIGINS = 'http://localhost:8000'
Remove-Item Env:COOKIE_DOMAIN -ErrorAction SilentlyContinue
$env:LOG_LEVEL = 'INFO'
uv run --locked uvicorn accounts.main:app --app-dir src --reload --host 127.0.0.1 --port 8000 --no-proxy-headers --no-access-log
```

不足・不正な設定がある場合は変数名だけを表示する。設定値や環境変数の一覧はログへ出さない。実運用では`DATABASE_PASSWORD`をsecret注入機構から渡す。

## lint

`uv`でlint依存を含む開発環境を作成し、Ruffでlintとformatを確認する。

```powershell
uv sync --locked --group lint
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
```

## UT

UTはpytestで実行し、`accounts`全体の分岐カバレッジ100%を必須にする。

```powershell
uv sync --locked --group test
uv run --no-sync pytest
```

GitHub Actionsの`CI` workflowはpull requestと手動実行でRuffとUTを実行し、`accounts`の分岐カバレッジ100%を確認する。

## 依存関係の更新

依存範囲を変更したとき、または依存を意図的に更新するときは`uv lock`（全依存の更新は`uv lock --upgrade`）で`uv.lock`を更新し、差分を確認する。

## DB初期化

4テーブルの初期DDLは[database/initial_schema.sql](database/initial_schema.sql)、適用手順は[運用・デプロイ](docs/operations.md#db初期スキーマ)を参照する。
