# 運用・デプロイ

## 公開構成

- インターネット公開のため、ホスト側プロキシでTLSを終端し、公開HTTPをHTTPSへリダイレクトする。Nginxコンテナから画面とAPIをFastAPIへ転送する。
- WebAuthn RP IDは公開ホスト名、originはそのHTTPS originと一致させる。DNS、TLS証明書、originは事前に用意する。
- PodmanではNginxとアプリケーションを実行する。アプリは管理外のMariaDBへプライベートネットワークで接続する。
- 初期運用はアプリ1レプリカ。コンテナは非root実行、不要なLinux capability削除、read-only root filesystem等を可能な範囲で適用する。
- DBの永続化とバックアップはMariaDBの管理側で行う。

## 本番の静的ファイル配信

[Nginxの設定例](../deploy/nginx/nginx.conf)を使う。本番では画面と同じHTTPS originの `/static/` をNginxから直接配信する。アプリと同じリリースの `src/accounts/static/` の内容を、Nginxが読み取り専用で参照する公開ディレクトリに配置する。公開対象はブラウザーに配布するCSSやJavaScriptなどに限り、HTMLテンプレート、リポジトリ全体、設定、秘密情報を公開ディレクトリに含めない。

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

実際の秘密値はデプロイ環境の環境変数/secret注入機構で渡す。`.env`、Podman compose定義、Containerfile、CIログ、イメージへ実値をコミットしない。環境変数はプロセス情報や診断出力に露出し得るため、配布定義ではPodman secretからコンテナ起動時に環境変数へ注入する。アプリに渡す資格情報は専用DBユーザーのものに限る。サービス用OSアカウントやPodmanへのアクセスは管理者に限定する。

アプリケーションは`WEBAUTHN_RP_ID`、`WEBAUTHN_ORIGINS`、`COOKIE_DOMAIN`のhost名や相互の整合性を検証しない。運用者が公開hostに合う値を設定し、`WEBAUTHN_ORIGINS`にはカンマ区切りで許可するHTTPS originを列挙する。`COOKIE_DOMAIN`にはPublic Suffixではないregistrable domainを指定する。`COOKIE_DOMAIN`未設定時はhost-only cookieを使う。

## 初回セットアップ

### ホストの準備

systemdとcgroup v2を使うLinuxに、Quadlet対応Podmanを用意する。専用の非特権OSアカウント（以下は `accounts-svc`）にsubuid/subgidを割り当てる。

```sh
sudo loginctl enable-linger accounts-svc
```

ホストの起動時はsystemdユーザーマネージャーが `accounts-pod.service` を起動し、Podの依存関係でFastAPIとNginxも起動する。

NginxとFastAPIは `UserNS=nomap` の同じPodで動く。コンテナ内のUID/GID 10001にはホストのsubuid/subgidが割り当てられる。NginxからFastAPIにはPod内の `127.0.0.1:8000` で接続する。Nginxの設定はイメージに含める。FastAPIのポートはPod内のループバックに限定する。ホストの `127.0.0.1:8084` をNginxコンテナのHTTPポート `8080` に転送する。ホスト側プロキシは同じホストから接続する。

### 外部MariaDBの準備

DB管理者が、空の専用データベースとアプリ専用ユーザーを用意する。アプリ実行ホストからのプライベート経路に接続を限定し、管理者権限で [初期スキーマ](#db初期スキーマ) を一度だけ適用する。アプリユーザーには対象データベースの `SELECT`、`INSERT`、`UPDATE`、`DELETE` を付与する。接続経路は管理側で保護する。アプリは起動時にDDLを実行しない。

### イメージと設定

サービス用アカウントで、同じリリースから両イメージをビルドする。Quadletの生成には `envsubst` を使う。

```sh
export BUILD_TAG="$(date +%Y%m%d%H%M%S%N)-$(git rev-parse HEAD)"
podman build --pull=newer --build-arg "BUILD_TAG=$BUILD_TAG" -f Containerfile -t "localhost/accounts:$BUILD_TAG" .
podman build --pull=newer --build-arg "BUILD_TAG=$BUILD_TAG" -f deploy/nginx/Containerfile -t "localhost/accounts-nginx:$BUILD_TAG" .
unit_dir="$HOME/.config/containers/systemd/accounts"
install -d -m 0700 "$unit_dir"
for template in deploy/quadlet/*.template; do
    unit=${template##*/}
    envsubst '$BUILD_TAG' < "$template" > "$unit_dir/${unit%.template}"
done
```

Jenkinsからデプロイする場合は、[フリースタイル・プロジェクトの設定](#jenkinsからのデプロイ)に従う。手動起動の場合は、`DATABASE_PASSWORD` 以外の設定を `~/.config/containers/systemd/accounts/app.env` に `名前=値` 形式で記入し、権限を0600にする。DBパスワードは秘密管理ツールから末尾改行なしで `podman secret create --replace accounts-database-password -` の標準入力に渡す。

RP IDには公開ホスト名だけを、originにはHTTPSのschemeとホスト（標準外ならportも）を指定し、末尾のスラッシュは付けない。親ドメインでCookieを共有する場合だけ `COOKIE_DOMAIN` を設定する。RP IDの変更は既存パスキーに影響する。

公開ホスト名の振り分けと検証はホスト側プロキシのVirtualHostで行う。TLS証明書とHSTSもホスト側で管理する。ホスト側がNginxの場合は、TLSを終端する公開サーバーの `location /` を次のように設定する。

```nginx
location / {
    proxy_pass http://127.0.0.1:8084;
    proxy_set_header Host $http_host;
    proxy_set_header X-Forwarded-For $remote_addr;
}
```

ホスト側プロキシはクライアントが送った `X-Forwarded-For` を上書きする。PodはPodmanの既定ネットワークを使い、NginxはPod内の全IPv4アドレスの8080番で待ち受ける。Nginxは転送元がループバックまたはPod自身の待ち受けIPの場合にヘッダーのIPを採用する。それ以外の接続では直接の接続元IPを使う。採用したIPはレート制限とFastAPIへの転送に使う。公開側のschemeはHTTPSとしてFastAPIに渡す。ホストの8084番には同じホストのプロセスが接続できるため、ホスト上のプロセスも信頼境界に含める。

```sh
systemctl --user daemon-reload
systemctl --user start accounts-nginx.service
podman exec accounts-nginx nginx -t
podman exec accounts-app accounts status
```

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

- 再起動は `systemctl --user restart accounts-app.service accounts-nginx.service` を使う。失敗時は `journalctl --user -u accounts-app -u accounts-nginx` を確認する。
- DB復旧時はアプリを停止し、DB管理側でダンプを検証して復元する。公開を再開する前に、復元先で過去のセッションとchallengeを失効させる。

```sql
START TRANSACTION;
DELETE FROM `challenge`;
DELETE FROM `session`;
COMMIT;
```

DB接続先が変わった場合はJenkinsの環境変数を更新して再デプロイする。手動運用では `app.env` を更新する。アプリを起動し、管理CLIでユーザー一覧を確認する。バックアップ以降に追加・削除したパスキーを確認し、必要なら管理CLIで復旧する。

## Jenkinsからのデプロイ

Jenkinsでフリースタイル・プロジェクトを作り、Git SCMのブランチを `*/main`、実行ノードをサービス用OSアカウントで動く `accounts-deploy` に設定する。ビルド手順「シェルの実行」には `bash deploy/jenkins.sh` を指定する。対象ノードにはGit、Bash、Podman、`envsubst`、`flock` とsystemdユーザーマネージャーが必要。

`DATABASE_PASSWORD` はJenkins CredentialsのSecret textとしてビルド環境にバインドする。他の設定はJenkinsの環境変数として渡す。

- 必須のDB設定は `DATABASE_HOST`、`DATABASE_PORT`、`DATABASE_NAME`、`DATABASE_USER`、`DATABASE_PASSWORD`。
- 必須のWebAuthn・ログ設定は `WEBAUTHN_RP_ID`、`WEBAUTHN_RP_NAME`、`WEBAUTHN_ORIGINS`、`LOG_LEVEL`。
- 任意の設定は `SESSION_ABSOLUTE_TTL_SECONDS` と `COOKIE_DOMAIN`。TTLを省略した場合は2592000秒を登録し、Cookie Domainを省略した場合はhost-only Cookieを使う。

ジョブはQuadletを `~/.config/containers/systemd/accounts/` に配置する。旧配置からの再デプロイ時は、親ディレクトリにある同名のAccountsユニットを削除する。通常設定をサービス用アカウントの `~/.config/containers/systemd/accounts/app.env` に書き出し、`DATABASE_PASSWORD` だけをPodman secretに登録する。Jenkinsの `BUILD_TAG` はJenkins実行ホストのローカル年月日（ホストがJSTなら日本時間）、コミットSHAの先頭7文字、ジョブのビルド番号をハイフンで連結する。同じ `BUILD_TAG` をFastAPIとNginxのイメージタグと静的ファイルのURLに使い、`--pull=newer` でベースイメージの更新を確認してビルドし、デプロイ後に起動とDB接続を確認する。失敗した場合はジョブをエラーで終了する。
