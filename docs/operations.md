# 運用・デプロイ

## 公開構成

- インターネット公開のため、NginxでTLSを終端し、HTTPアクセスをHTTPSへ転送する。画面とAPIはFastAPIへ転送する。
- WebAuthn RP IDは公開ホスト名、originはそのHTTPS originと一致させる。DNS、TLS証明書、originは事前に用意する。
- PodmanではアプリケーションとMariaDBを内部ネットワークで接続する。MariaDBをホストの外部ネットワークへ公開しない。
- 初期運用はアプリ1レプリカ。コンテナは非root実行、不要なLinux capability削除、read-only root filesystem等を可能な範囲で適用する。
- 永続DB volumeを設け、コンテナを再作成してもDBデータを保持する。

## 本番の静的ファイル配信

[Nginxの設定例](../deploy/nginx/accounts.conf)を使う。本番では画面と同じHTTPS originの `/static/` をNginxから直接配信する。アプリと同じリリースの `src/accounts/static/` の内容を、Nginxが読み取り専用で参照する公開ディレクトリに配置する。公開対象はブラウザーに配布するCSSやJavaScriptなどに限り、HTMLテンプレート、リポジトリ全体、設定、秘密情報を公開ディレクトリに含めない。

公開前に、公開用ファイルがCookieなしで適切な `Content-Type` 付きで取得でき、検証環境ではアプリを停止した状態でも同じファイルを取得できることを確認する。存在しない `/static/` 配下のファイルはNginxが404を返すことを確認する。管理画面への未認証アクセスはFastAPIから `/login` へ案内されることを確認する。

## ログイン・パスキー登録試行の制限と公開前確認

[ログイン・パスキー登録試行のレート制限](architecture.md#ログインパスキー登録試行のレート制限)は全アプリレプリカの手前にある単一のプロキシで適用する。状態はプロキシのワーカー間で共有するメモリに置き、判定と消費は原子的に行う。満杯に戻った枠は破棄できる。再起動で枠は初期化される。プロキシを複数台に増やす前に、同じIPの枠を全台で共有できるようにする。

- アプリへの直接接続を遮断し、同じAPIに転送する経路にはクエリ文字列やパス表記にかかわらず同じ制限を適用する。
- 検証環境では満杯の枠から始め、同じIPで4経路に要求を分けて6秒未満に計5回転送させる。補充で1トークンに達するまでは、同じIPからの次の要求が4経路すべてで[429](api.md#ログインパスキー登録試行の制限超過)になることを確認する。
- 転送ヘッダーの変更や経路の切り替えで枠が増えず、別のIPからは転送できることを確認する。制限超過時はアプリへ転送されず、CookieとDBが変化しないこと、および枠を使い切ってから約6秒後に同じIPから再び転送できることを確認する。Nginxの `limit_req` は補充速度を整数で扱うため、検証では約6.1秒待つ。登録経路の確認には有効なsessionを使う。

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

実際の秘密値はデプロイ環境の環境変数/secret注入機構で渡す。`.env`、Podman compose定義、Containerfile、CIログ、イメージへ実値をコミットしない。環境変数はプロセス情報や診断出力に露出し得るため、配布定義ではPodman secretからコンテナ起動時に環境変数へ注入する。DBのrootパスワードはDBコンテナにだけ渡す。サービス用OSアカウントやPodmanへのアクセスは管理者に限定する。

アプリケーションは`WEBAUTHN_RP_ID`、`WEBAUTHN_ORIGINS`、`COOKIE_DOMAIN`のhost名や相互の整合性を検証しない。運用者が公開hostに合う値を設定し、`WEBAUTHN_ORIGINS`にはカンマ区切りで許可するHTTPS originを列挙する。`COOKIE_DOMAIN`にはPublic Suffixではないregistrable domainを指定する。`COOKIE_DOMAIN`未設定時はhost-only cookieを使う。

## 初回セットアップ

### ホストの準備

systemdとcgroup v2を使うLinuxに、Quadletの `Notify=healthy` と `UserNS=keep-id` をサポートするPodman、Nginx、OpenSSL、ACLツールを用意する。rootless Podman専用の非特権OSアカウントを用意し、subuid/subgidを割り当てる。以下の例ではサービス用アカウントを `accounts-svc`、Nginxワーカーを `www-data` とする。

ホスト管理者が次を実行する。

```sh
sudo loginctl enable-linger accounts-svc
sudo install -d -m 0755 /var/lib/accounts
sudo install -d -m 0700 -o accounts-svc /var/lib/accounts/run
sudo setfacl -m u:www-data:--x /var/lib/accounts/run
```

Nginxはこのディレクトリの検索権限だけでUnixソケットに接続する。アプリはTCPポートを開かず、DBもホストにポートを割り当てない。ソケットへ接続できるNginxとサービス用アカウントが信頼境界になる。SELinux強制環境では、専用のソケットディレクトリと接続に必要なNginx側の許可をホストのポリシーに設定し、ワーカーから接続できることを確認する。

### イメージ・設定・DB

サービス用アカウントのログインセッションで、配布対象リリースのチェックアウトから実行する。

```sh
podman build -f Containerfile -t localhost/accounts:deployment .
install -d -m 0700 "$HOME/.config/containers/systemd" "$HOME/.config/accounts"
install -m 0644 deploy/quadlet/* "$HOME/.config/containers/systemd/"
openssl rand -hex 32 | tr -d '\n' | podman secret create accounts-db-password -
openssl rand -hex 32 | tr -d '\n' | podman secret create accounts-db-root-password -
```

権限0600の `~/.config/accounts/app.env` を作り、以下の公開設定を記入する。ホスト名と表示名は設置先に合わせる。RP IDは公開ホスト名だけ、originはHTTPSのschemeとホスト（標準外ならportも）を含め、末尾のスラッシュは付けない。親ドメインでCookieを共有する運用の場合にだけ `COOKIE_DOMAIN` を設定する。RP IDを変えると既存パスキーが利用できなくなる場合がある。

```dotenv
WEBAUTHN_RP_ID=accounts.example.invalid
WEBAUTHN_RP_NAME=Accounts
WEBAUTHN_ORIGINS=https://accounts.example.invalid
LOG_LEVEL=INFO
```

次の関数はDBコンテナ内のローカルソケットを使う。パスワードはクライアントの環境変数から渡す。以降のDB操作は同じシェルで実行する。

```sh
db_admin() {
    podman exec -i accounts-db sh -c '
        export MYSQL_PWD="$MARIADB_ROOT_PASSWORD"
        exec "$@" --protocol=socket --user=root
    ' sh "$@"
}

systemctl --user daemon-reload
systemctl --user start accounts-db.service
db_admin mariadb --execute="SHOW TABLES FROM accounts"
```

一覧が空であることを確認してから、初期スキーマを一度だけ適用する。MariaDBの初回起動が作るアプリ用ユーザーの権限を、利用する4つの操作に絞る。適用途中で失敗した場合はアプリを起動せず、DBの状態を確認してから空のvolumeで初期化をやり直す。

```sh
db_admin mariadb accounts < database/initial_schema.sql
db_admin mariadb <<'SQL'
REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'accounts'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON accounts.* TO 'accounts'@'%';
SELECT GRANTEE, PRIVILEGE_TYPE FROM information_schema.SCHEMA_PRIVILEGES
WHERE TABLE_SCHEMA = 'accounts';
SHOW TABLES FROM accounts;
SQL

systemctl --user start accounts-app.service
podman exec accounts-app accounts status
```

### HTTPS公開と最初のパスキー

ホスト管理者がアプリイメージと同じリリースから公開ファイルを配置する。

```sh
release="$(git rev-parse HEAD)"
sudo install -d -m 0755 "/srv/accounts/releases/$release/public/static"
sudo install -m 0644 src/accounts/static/*.css src/accounts/static/*.js \
    "/srv/accounts/releases/$release/public/static/"
```

[設定例](../deploy/nginx/accounts.conf)をNginxの `http` コンテキスト（例として `/etc/nginx/conf.d/accounts.conf`）に配置する。公開ホスト名、証明書・秘密鍵のパス、`RELEASE` を置き換える。DNSと有効なTLS証明書を用意し、`sudo nginx -t` が成功してからNginxを起動またはreloadする。このサービスの公開ポートはHTTPSとHTTPSへのリダイレクトに使うHTTPに限定する。

Nginxをクライアントと直接接続する構成とし、継承される `real_ip` 設定で接続元を置き換えない。Nginxは `X-Forwarded-For` と `X-Forwarded-Proto` を接続情報から上書きする。Uvicornは接続可能なプロセスが制限されたUnixソケット上で転送ヘッダーを受け入れる。HSTSはHTTPSの応答に付ける。

前述の[静的配信](#本番の静的ファイル配信)と[レート制限](#ログインパスキー登録試行の制限と公開前確認)を確認する。最初のユーザーは[管理CLI](#管理cli)で作る。発行した通常セッションを使い、管理画面でパスキーを登録する。

## DB初期スキーマ

手動で構築する開発用MariaDBでも初回だけ、空のdatabaseに`database/initial_schema.sql`を適用する。Linux上で、`DATABASE_NAME`に設定したアプリ用databaseへsudo経由で接続する。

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

- 期限切れsession rowは、新しいsessionの発行時と`GET /api/sessions` の一覧取得に成功したときに削除を登録する。期限切れchallenge rowは新しいchallengeの発行時に削除を登録する。別途のバッチやMariaDB Event Schedulerは使わない。

## 管理CLI

DB初期化と必須設定を済ませ、サービス用アカウントから次を実行する。開発環境では `podman exec accounts-app accounts` を `uv run --locked accounts` に置き換えられる。

```sh
podman exec accounts-app accounts status
podman exec accounts-app accounts create-user owner
podman exec accounts-app accounts status
```

`owner`は任意のユーザー名に置き換える。空白だけの名前は使えない。表示可能な100文字以内の名前を正規化せず保存する。同名かどうかはDBの照合順序と一意制約で判定する。別の名前で繰り返し作成できる。`status`は全ユーザーのUUIDと名前を表示する。

初回登録または全credentialを失った際の復旧では、`USER_UUID`を`status`で確認した対象者のUUIDに置き換え、記録されない端末で次を実行する。

```sh
podman exec accounts-app accounts issue-session USER_UUID
```

- 標準出力には30日間有効な通常のsession IDが一度だけ表示される。ファイルへのリダイレクト、端末の録画、ログ転送を避ける。標準エラーだけを監査用に収集する。発行時のJSONには実行UID、対象のユーザーID、操作名、発行Unix秒が含まれる。コンテナ内の実行UIDは10001で共通のため、担当者の識別にはホスト側の管理者操作の監査記録を使う。
- ユーザーごとにブラウザープロファイルを分け、公開HTTPSホストに `__Secure-auth` を設定する。属性は `Secure`、`HttpOnly`、`SameSite=Lax`、`Path=/` とし、`COOKIE_DOMAIN` を設定している場合は同じDomainを指定する。そのセッションで管理画面でパスキーを追加する。登録後に `/sessions` からログアウトしてパスキーでのログインを確認する。

## 再起動・更新・DB復旧

- アプリだけの再起動は `systemctl --user restart accounts-app.service` を使う。DBの保守時はアプリを先に停止し、DBを起動してhealthyになってからアプリを起動する。起動に失敗した場合は `journalctl --user -u accounts-db -u accounts-app` を確認する。通常の再起動やコンテナの再作成では、永続volume `accounts-data` を引き続き使う。
- リリース更新時はバックアップを取り、旧イメージと旧静的ファイルを保持する。新しいイメージと静的ファイルを同じリリースから用意し、メンテナンス時間にアプリを停止する。新イメージを `localhost/accounts:deployment` に設定し、Nginxの公開ディレクトリを切り替えて構文確認後にreloadする。アプリを起動して動作確認する。スキーマ変更を伴わないロールバックでは旧イメージと旧静的ファイルを対で戻す。
- DBバックアップはサービス用アカウントの保護されたディレクトリに作成する。ダンプには認証関連データが含まれるので、暗号化された保管先へ移し、アクセスを制限する。

```sh
umask 077
backup="$HOME/accounts-$(date -u +%Y%m%dT%H%M%SZ).sql"
db_admin mariadb-dump --single-transaction accounts > "$backup"
```

終了コードを確認し、復元テストでダンプを検証する。復旧時はアプリを停止し、障害時のvolumeを保全する。DBと `accounts-data-volume.service` を停止し、インストール済みの `accounts-data.volume` の `VolumeName` を未使用の名前に変更して `systemctl --user daemon-reload` する。DBを起動し、空の `accounts` に検証済みのダンプを復元する。ダンプに業務テーブルのDDLが含まれるため、初期スキーマの適用は不要。復元後に権限を絞り、過去のセッションが復活しないようにセッションとchallengeを失効する。

```sh
db_admin mariadb accounts < "$backup"
db_admin mariadb accounts <<'SQL'
REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'accounts'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON accounts.* TO 'accounts'@'%';
START TRANSACTION;
DELETE FROM `challenge`;
DELETE FROM `session`;
COMMIT;
SHOW TABLES;
SQL
```

アプリを起動し、ユーザー一覧とパスキーでのログインを確認する。バックアップ以降に追加・削除したパスキーを確認し、必要なら管理CLIを使って復旧する。旧volumeは復旧を確認するまで保持する。
