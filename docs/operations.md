# 運用・デプロイ

## 公開構成

- インターネット公開のため、信頼できるリバースプロキシでTLSを終端し、HTTPアクセスをHTTPSへ転送する。
- WebAuthn RP IDは公開ホスト名、originはそのHTTPS originと一致させる。DNS、TLS証明書、originは事前に用意する。
- PodmanではアプリケーションとMariaDBを内部ネットワークで接続する。MariaDBをホストの外部ネットワークへ公開しない。
- 初期運用はアプリ1レプリカ。コンテナは非root実行、不要なLinux capability削除、read-only root filesystem等を可能な範囲で適用する。
- 永続DB volumeを設け、コンテナを再作成してもDBデータを保持する。

## 環境変数

以下は設定名の仕様であり、値をリポジトリへ追加しない。開発用サンプルを作る場合もダミー値だけにする。

| 変数 | 秘密 | 用途 |
|---|---:|---|
| `DATABASE_HOST` | いいえ | MariaDB hostname |
| `DATABASE_PORT` | いいえ | MariaDB port |
| `DATABASE_NAME` | いいえ | schema名 |
| `DATABASE_USER` | いいえ | 接続ユーザー |
| `DATABASE_PASSWORD` | はい | DB接続パスワード |
| `WEBAUTHN_RP_ID` | いいえ | WebAuthn RP ID |
| `WEBAUTHN_ORIGIN` | いいえ | 許可する完全一致origin |
| `COOKIE_DOMAIN` | いいえ | 任意。未設定ならhost-only、設定時はCookieを共有するregistrable親ドメイン。Public Suffix不可 |
| `SESSION_ABSOLUTE_TTL_SECONDS` | いいえ | 初期値2592000秒（30日） |
| `LOG_LEVEL` | いいえ | ログレベル |

実際の秘密値はデプロイ環境の環境変数/secret注入機構で渡す。`.env`、Podman compose定義、Containerfile、CIログ、イメージへ実値をコミットしない。環境変数はプロセス情報や診断出力に露出し得るため、Podman secret相当の仕組みが利用可能ならsecret mountを優先し、アプリの設定層で安全に読み込む方式を検討する。

## 初回セットアップ

1. DNS、HTTPS、RP ID、originを確定する。公開ホスト名が変わると既存credentialを使えなくなる可能性がある。
2. MariaDBを起動し、最小権限のアプリ用DBユーザーを作成する。
3. デプロイ環境に環境変数とDB secretを注入する。
4. migrationを適用する。
5. 管理CLIで唯一のuserを作成する。
6. 管理CLIで通常sessionを発行する。session IDは一度だけ表示されるため、ブラウザーcookie managerで`__Secure-session` Cookieとして安全に設定する（Secure、HttpOnly、SameSite=Lax、Path=/、Domainは`COOKIE_DOMAIN`と同じ設定）。
7. 管理画面からcredentialを追加し、その後はパスキーでログインする。

## DB migration

スキーマ変更はAlembicのmigrationとして管理し、アプリ起動時には自動適用しない。migrationコマンドを実行する環境にPython依存を用意し、`DATABASE_HOST`、`DATABASE_PORT`、`DATABASE_NAME`、`DATABASE_USER`、`DATABASE_PASSWORD`を環境から注入する。`DATABASE_PASSWORD`をコマンド引数や設定ファイルへ書かない。

```powershell
uv sync --locked --group migrations
uv run --locked --group migrations alembic -c alembic.ini upgrade head
```

適用済みrevisionは`alembic_version`で確認できる。直前のmigrationを巻き戻す場合は次を実行する。

```powershell
uv run --locked --group migrations alembic -c alembic.ini downgrade -1
```

初期migrationをすべて巻き戻すには`downgrade base`を使う。downgradeは4業務テーブルとそのデータを削除するため、対象環境を確認してから実行する。migration実行用PyMySQLは同期CLI専用であり、アプリケーションのasync DB driver選定は後続PRで行う。

## 運用コマンドの要件

実装CLIは少なくとも以下を提供する。

- user作成（初回のみ、username指定）
- 通常session発行（WebAuthnを迂回する管理機能。session IDは一度だけ表示し、発行者を監査記録）
- 状態表示（秘密値を表示しない）
- 必要なら管理者による全session失効

破壊的操作は対象userと操作を明示し、dry-runまたは確認手順を設ける。CLIがsession IDをファイルへ保存しない。

## 期限切れデータ処理

- sessionとchallengeの期限切れrowは、それぞれ新しいsession発行時・新しいchallenge発行時にアプリケーションが削除する。別途のバッチやMariaDB Event Schedulerは使わない。
