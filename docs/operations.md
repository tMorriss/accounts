# 運用・デプロイ

## 公開構成

- インターネット公開のため、NginxでTLSを終端し、HTTPアクセスをHTTPSへ転送する。画面とAPIはFastAPIへ転送する。
- WebAuthn RP IDは公開ホスト名、originはそのHTTPS originと一致させる。DNS、TLS証明書、originは事前に用意する。
- PodmanではアプリケーションとMariaDBを内部ネットワークで接続する。MariaDBをホストの外部ネットワークへ公開しない。
- 初期運用はアプリ1レプリカ。コンテナは非root実行、不要なLinux capability削除、read-only root filesystem等を可能な範囲で適用する。
- 永続DB volumeを設け、コンテナを再作成してもDBデータを保持する。

## 本番の静的ファイル配信

Nginxの設定と配布定義は計画PR 15で追加する。本番では画面と同じHTTPS originの `/static/` をNginxから直接配信する。アプリと同じリリースの `src/accounts/static/` の内容を、Nginxが読み取り専用で参照する公開ディレクトリに配置する。公開対象はブラウザーに配布するCSSやJavaScriptなどに限り、HTMLテンプレート、リポジトリ全体、設定、秘密情報を公開ディレクトリに含めない。

公開前に、公開用ファイルがCookieなしで適切な `Content-Type` 付きで取得でき、対応するリクエストがFastAPIへ転送されないことを確認する。存在しない `/static/` 配下のファイルはNginxが404を返すことを確認する。管理画面への未認証アクセスはFastAPIから `/login` へ案内されることを確認する。

## ログイン・パスキー登録試行の制限と公開前確認

[ログイン・パスキー登録試行のレート制限](architecture.md#ログインパスキー登録試行のレート制限)は全アプリレプリカの手前にある単一のプロキシで適用する。状態はプロキシのワーカー間で共有するメモリに置き、判定と消費は原子的に行う。満杯に戻った枠は破棄できる。再起動で枠は初期化される。プロキシを複数台に増やす前に、同じIPの枠を全台で共有できるようにする。

- アプリへの直接接続を遮断し、同じAPIに転送する経路にはクエリ文字列やパス表記にかかわらず同じ制限を適用する。
- 検証環境では満杯の枠から始め、同じIPで4経路に要求を分けて6秒未満に計5回転送させる。補充で1トークンに達するまでは、同じIPからの次の要求が4経路すべてで[429](api.md#ログインパスキー登録試行の制限超過)になることを確認する。
- 転送ヘッダーの変更や経路の切り替えで枠が増えず、別のIPからは転送できることを確認する。制限超過時はアプリへ転送されず、CookieとDBが変化しないこと、および最後の転送から6秒後には同じIPから再び転送できることを確認する。登録経路の確認には有効なsessionを使う。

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
| `WEBAUTHN_RP_NAME` | いいえ | 必須。パスキー登録時にブラウザーや認証器へ渡すサービス表示名。空文字や空白のみの値は使用不可 |
| `WEBAUTHN_ORIGINS` | いいえ | WebAuthnと状態変更APIで許可するHTTPS originのカンマ区切り一覧。各originを完全一致で照合する |
| `COOKIE_DOMAIN` | いいえ | 任意。未設定ならhost-only、設定時はCookieを共有するregistrable親ドメイン。Public Suffix不可 |
| `SESSION_ABSOLUTE_TTL_SECONDS` | いいえ | 初期値2592000秒（30日） |
| `LOG_LEVEL` | いいえ | ログレベル |

実際の秘密値はデプロイ環境の環境変数/secret注入機構で渡す。`.env`、Podman compose定義、Containerfile、CIログ、イメージへ実値をコミットしない。環境変数はプロセス情報や診断出力に露出し得るため、Podman secret相当の仕組みが利用可能ならsecret mountを優先し、アプリの設定層で安全に読み込む方式を検討する。

アプリケーションは`WEBAUTHN_RP_ID`、`WEBAUTHN_ORIGINS`、`COOKIE_DOMAIN`のhost名や相互の整合性を検証しない。運用者が公開hostに合う値を設定し、`WEBAUTHN_ORIGINS`にはカンマ区切りで許可するHTTPS originを列挙する。`COOKIE_DOMAIN`にはPublic Suffixではないregistrable domainを指定する。`COOKIE_DOMAIN`未設定時はhost-only cookieを使う。

## 初回セットアップ

1. DNS、HTTPS、RP ID、originを確定する。公開ホスト名が変わると既存credentialを使えなくなる可能性がある。
2. MariaDBを起動し、最小権限のアプリ用DBユーザーを作成する。
3. デプロイ環境に環境変数とDB secretを注入する。
4. 空のアプリ用databaseに[`database/initial_schema.sql`](../database/initial_schema.sql)を適用する。手順は次の節を参照する。
5. 管理CLIで最初のuserを作成する。
6. 管理CLIで通常sessionを発行する。session IDは一度だけ表示されるため、ブラウザーcookie managerで`__Secure-auth` Cookieとして安全に設定する（Secure、HttpOnly、SameSite=Lax、Path=/、Domainは`COOKIE_DOMAIN`と同じ設定）。
7. 管理画面からcredentialを追加し、その後はパスキーでログインする。

## DB初期スキーマ

初回だけ、空のdatabaseに`database/initial_schema.sql`を適用する。Linux上で、`DATABASE_NAME`に設定したアプリ用databaseへsudo経由で接続する。

```sh
sudo mariadb "$DATABASE_NAME"
```

接続後、MariaDBプロンプトで次を実行する。

```sql
SOURCE database/initial_schema.sql;
```

このSQLは`CREATE TABLE`のみを行い、既存テーブルへ繰り返し適用するものではない。アプリケーション起動時に自動実行しない。初期化前に対象databaseが空であることを確認する。

スキーマ適用版の自動記録や自動downgradeは行わない。将来、稼働中databaseのスキーマを変更するときは、適用SQL、バックアップ、復旧手順を明記し、対象databaseと影響を確認して手動適用する。

## 運用コマンドの要件

実装CLIは少なくとも以下を提供する。

- user作成（username指定、複数作成可能）
- 通常session発行（WebAuthnを迂回する管理機能。session IDは一度だけ表示し、発行者を監査記録）
- 状態表示（秘密値を表示しない）
- 必要なら管理者による全session失効

破壊的操作は対象userと操作を明示し、dry-runまたは確認手順を設ける。CLIがsession IDをファイルへ保存しない。

## 期限切れデータ処理

- sessionとchallengeの期限切れrowは、それぞれ新しいsession発行時・新しいchallenge発行時にアプリケーションが削除する。別途のバッチやMariaDB Event Schedulerは使わない。

## 管理CLI

ホスト管理者だけが実行できる環境で、DB初期化と必須環境変数の注入を済ませる。リポジトリのルートで次を実行する。

```sh
uv run --locked accounts status
uv run --locked accounts create-user owner
uv run --locked accounts status
```

`owner`は任意のユーザー名に置き換える。空白だけの名前は使えない。表示可能な100文字以内の名前を正規化せず保存する。同名かどうかはDBの照合順序と一意制約で判定する。別の名前で繰り返し作成できる。`status`は全ユーザーのUUIDと名前を表示する。

初回登録または全credentialを失った際の復旧では、`USER_UUID`を`status`で確認した対象者のUUIDに置き換え、記録されない端末で次を実行する。

```sh
uv run --locked accounts issue-session USER_UUID
```

- 標準出力には30日間有効な通常のsession IDが一度だけ表示される。ファイルへのリダイレクト、端末の録画、ログ転送を避ける。標準エラーだけを監査用に収集する。発行時のJSONには実行者（Unixでは実UID、それ以外ではユーザー名）、対象のユーザーID、操作名、発行Unix秒が含まれる。
- ユーザーごとにブラウザープロファイルを分け、初回セットアップの手順6に従ってCookieを設定し、管理画面でパスキーを追加する。登録後にログアウトしてパスキーでのログインを確認する。管理画面とログアウトが提供されるまでは、検証環境で[パスキー登録API](api.md#パスキー登録)を使って登録を確認できる。
