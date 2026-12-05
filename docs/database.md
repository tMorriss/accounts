# データベース設計

## 共通ルール

- DBはMariaDB。スキーマ変更はバージョン管理されたmigrationで行う。
- Unix timeはUTC基準の秒単位整数を使い、整数列（原則`BIGINT UNSIGNED`）に保存する。
- UUIDv7はアプリケーション側で生成し、MariaDBのバージョン依存のUUIDv7関数に依存しない。
- UUIDは`BINARY(16)`で保存し、APIやCLIでは標準UUID文字列表現に変換する。
- 外部キー、NOT NULL、UNIQUE、検索用INDEXをDBで定義する。
- `created_at`, `expires_at`, `last_used_at`等の時刻値をUnix秒に統一する。

## `user`

| 列 | 型の目安 | NULL制約 | PRIMARY KEY | UNIQUE | INDEX | FOREIGN KEY | CHECK | 用途 |
|---|---|---|---|---|---|---|---|---|
| `user_id` | `BINARY(16)` | NOT NULL | はい | はい（PK） | — | — | — | UUIDv7 |
| `username` | `VARCHAR(100)` | NOT NULL | — | はい | — | — | — | ログイン入力には使わない |
| `created_at` | `BIGINT UNSIGNED` | NOT NULL | — | — | — | — | — | 作成Unix時刻（秒） |

## `credential`

| 列 | 型の目安 | NULL制約 | PRIMARY KEY | UNIQUE | INDEX | FOREIGN KEY | CHECK | 用途 |
|---|---|---|---|---|---|---|---|---|
| `credential_id` | `VARBINARY(1024)` | NOT NULL | はい | はい（PK） | — | — | — | WebAuthn credential ID |
| `user_id` | `BINARY(16)` | NOT NULL | — | — | はい | `user(user_id)` | — | 所有者 |
| `public_key` | `BLOB` | NOT NULL | — | — | — | — | — | WebAuthn検証用公開鍵のシリアライズ値 |
| `sign_count` | `BIGINT UNSIGNED` | NOT NULL | — | — | — | — | — | 認証器カウンター。仕様上ゼロ/非増加があり得るため、単独で拒否条件にしない |
| `transports` | `JSON` | NULL | — | — | — | — | — | ブラウザーが返すtransportヒント |
| `aaguid` | `BINARY(16)` | NULL | — | — | — | — | — | authenticator識別情報。認証可否の信頼根拠にしない |
| `backup_eligible` | `BOOLEAN` | NULL | — | — | — | — | — | WebAuthn backup eligibility |
| `backup_state` | `BOOLEAN` | NULL | — | — | — | — | — | WebAuthn backup state |
| `display_name` | `VARCHAR(100)` | NULL | — | — | — | — | — | 利用者向けラベル。登録後は変更しない |
| `created_at` | `BIGINT UNSIGNED` | NOT NULL | — | — | — | — | — | 登録Unix時刻（秒） |
| `last_used_at` | `BIGINT UNSIGNED` | NULL | — | — | — | — | — | 最終認証Unix時刻（秒） |

credential IDはグローバル一意制約を置き、`user_id`にindexを置く。秘密鍵は保存しない。credential ID長の上限は選定したWebAuthnライブラリとブラウザー応答に合わせ、切り詰めない。

## `session`

| 列 | 型の目安 | NULL制約 | PRIMARY KEY | UNIQUE | INDEX | FOREIGN KEY | CHECK | 用途 |
|---|---|---|---|---|---|---|---|---|
| `session_handle` | `BINARY(16)` | NOT NULL | はい | はい（PK） | — | — | — | UUIDv7、管理画面の行識別子。Cookieには入れない |
| `session_id_hash` | `BINARY(32)` | NOT NULL | — | はい | — | — | — | SHA-256したCookie session ID |
| `user_id` | `BINARY(16)` | NOT NULL | — | — | はい | `user(user_id)` | — | 対象ユーザー |
| `user_agent` | `VARCHAR(2048)` | NULL | — | — | — | — | — | セッション発行リクエストの`User-Agent` |
| `sec_ch_ua` | `VARCHAR(512)` | NULL | — | — | — | — | — | `Sec-CH-UA` |
| `sec_ch_ua_mobile` | `VARCHAR(16)` | NULL | — | — | — | — | — | `Sec-CH-UA-Mobile` |
| `sec_ch_ua_platform` | `VARCHAR(128)` | NULL | — | — | — | — | — | `Sec-CH-UA-Platform` |
| `sec_ch_ua_full_version_list` | `VARCHAR(1024)` | NULL | — | — | — | — | — | `Sec-CH-UA-Full-Version-List` |
| `sec_ch_ua_platform_version` | `VARCHAR(128)` | NULL | — | — | — | — | — | `Sec-CH-UA-Platform-Version` |
| `sec_ch_ua_full_version` | `VARCHAR(128)` | NULL | — | — | — | — | — | deprecatedな`Sec-CH-UA-Full-Version`。受信時のみ保存 |
| `ip_address` | `VARBINARY(16)` | NULL | — | — | — | — | — | セッション発行元IP。IPv4は4 byte、IPv6は16 byteのpacked値 |
| `created_at` | `BIGINT UNSIGNED` | NOT NULL | — | — | — | — | — | 発行Unix時刻（秒） |
| `expires_at` | `BIGINT UNSIGNED` | NOT NULL | — | — | はい | — | — | 絶対有効期限Unix時刻（秒） |

`user_id`、`expires_at`にindexを置く。Cookieのランダムsession IDは256 bit以上とし、base64urlでエンコードして渡す。DBにはハッシュだけを置き、平文のsession IDを保存・記録しない。管理画面には`session_handle`を返すが、認証tokenとして扱わず、現在のユーザー自身の行だけを操作できるよう認可する。

session IDはPythonの`secrets.token_bytes(32)`等のCSPRNGで256 bit生成する。このように十分なランダム性を持つtokenなら、保存用digestに高速なSHA-256を使ってよく、パスワード向けの低速hashは不要。32 byteのSHA-256結果を`BINARY(32)`へ保存する。

新しいsessionを発行するとき、session insertと同じトランザクション内で`expires_at <= now`のsession rowを削除する。session認可では毎回`expires_at > now`を検証し、掃除前の期限切れrowも受け入れない。別途の定期削除ジョブは設けない。

UA、UA-CH、IPはsession発行時のスナップショットとして保存する。通常のWebAuthn loginでは認証完了リクエストのヘッダーと接続元IPから取得する。CLI発行sessionはブラウザーリクエストに由来する情報がないため、3項目はNULLにする。UAとUA-CHはクライアントが偽装可能であり、認証・認可やセキュリティ判断には使わない。

UA-CHは各headerを対応する個別カラムへ保存する。`Sec-CH-UA-Full-Version`も互換性のため受信時は専用カラムに保存するが、このheaderはdeprecatedであり、現在の形式は`Sec-CH-UA-Full-Version-List`。

レスポンスに`Accept-CH: Sec-CH-UA-Full-Version-List, Sec-CH-UA-Platform-Version`を付け、ブラウザーが提供する場合に高エントロピーhintを受信する。これらのhintはプライバシー上のfingerprinting情報になり得て、未対応・拒否・環境によって送られない場合もある。保存するのは上記allowlistに限定し、受信値を加工せず記録する。Client Hintsの詳細は[MDN HTTP Client hints](https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/Client_hints)、[Sec-CH-UA-Full-Version](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Sec-CH-UA-Full-Version)、[Sec-CH-UA-Platform-Version](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Sec-CH-UA-Platform-Version)を参照。

IPはsocket接続元、または明示的に信頼したreverse proxyの転送情報だけから決定する。外部クライアントから直接届く`X-Forwarded-For`や`Forwarded`を無条件に信頼しない。IPv4/IPv6を標準ライブラリで検証し、packed bytesで保存する。これらの情報はsession rowと同じく、session失効・削除時に消去される。

## `challenge`

WebAuthnの認証・登録challengeを永続化する。challenge値そのものとUnix秒の有効期限を持ち、全ceremonyで有効期間は発行から60秒とする。

| 列 | 型の目安 | NULL制約 | PRIMARY KEY | UNIQUE | INDEX | FOREIGN KEY | CHECK | 用途 |
|---|---|---|---|---|---|---|---|---|
| `challenge_id` | `BINARY(16)` | NOT NULL | はい | はい（PK） | — | — | — | UUIDv7。optionsと完了要求を対応付ける |
| `challenge_value` | `VARBINARY(255)` | NOT NULL | — | はい | — | — | — | WebAuthn challengeのraw bytes |
| `ceremony_type` | `VARCHAR(16)` | NOT NULL | — | — | — | — | `IN ('authentication', 'registration')` | ceremony種別 |
| `user_id` | `BINARY(16)` | NULL | — | — | はい | `user(user_id)` | — | 判明しているuser。loginではNULL |
| `session_id_hash` | `BINARY(32)` | NULL | — | — | はい | `session(session_id_hash)` | — | 認証済みcredential追加時のsession紐付け |
| `created_at` | `BIGINT UNSIGNED` | NOT NULL | — | — | — | — | — | 発行Unix時刻（秒） |
| `expires_at` | `BIGINT UNSIGNED` | NOT NULL | — | — | はい | — | — | 発行から60秒後の期限Unix時刻（秒） |

`challenge_value`はWebAuthn応答に含める公開nonceであり、DB保存値は応答検証用に必要なchallenge値そのものとする。`challenge_id`はブラウザーへ返すopaqueな照合用IDで、セッション認証の代わりにはならない。`expires_at`と`challenge_value`にindexを設ける。challenge rowは`ceremony_type`とuser/sessionの紐付けに合う処理だけで使い、完了処理ではトランザクションでロックして一度だけ消費する。無効応答を含め完了要求に使ったchallengeは再利用せず破棄する。

`ceremony_type`はWebAuthnプロトコル上の処理の種類を表す。現在の仕様ではこの値とアプリケーション上の目的が一対一なので、別の`flow_type`は持たない。

| `ceremony_type` | 用途 | 紐付け |
|---|---|---|
| `authentication` | discoverable credentialでログインする | options発行時点ではuserとsessionは未知なので両方NULL |
| `registration` | 認証済みユーザーにcredentialを追加する。初回登録も同じ経路 | 対象userとoptions発行時のsession hash |

処理時に期待する`ceremony_type`を照合するため、authentication用challengeをregistration検証に流用することはできない。将来、一つのWebAuthn ceremonyを複数のアプリケーションフローで使う要件ができた場合に、別のcontext列を追加する。

新しいchallengeを発行するとき、期限切れchallenge rowを`expires_at <= now`で削除してから新しいrowを保存する。`expires_at` indexで対象を絞る。challenge完了APIは常に期限を検証し、掃除前の期限切れrowも拒否する。別途の定期削除ジョブは設けない。

## トランザクション境界

- 認証成功: credentialの利用情報更新とsession作成を確定する。
- challenge完了: rowをロックして期限・flow・所有者を検証し、challengeを一度だけ消費する。
- credential追加: 初回を含め、credential作成とchallenge消費を同一トランザクションで行う。
- credential削除: 同一ユーザーのcredential数確認と削除を競合に強いトランザクションで行い、最後の1件を削除しない。
- session全件失効: 対象ユーザーの全sessionを同一操作で無効化する。

実装開始時に、この文書の型を対象MariaDBの対応型と選定ライブラリに照らしてmigrationへ落とし込む。

## 初期migrationのDDL判断

- migrationはAlembicで管理し、Alembic管理用の`alembic_version`以外に業務テーブルを追加しない。適用は運用コマンドから明示実行し、アプリ起動時には行わない。
- SQLAlchemyのMariaDB/MySQL dialectで`BINARY`、`VARBINARY`、`BIGINT UNSIGNED`、`BLOB`、`JSON`を指定する。全業務テーブルをInnoDBにし、外部キーを有効にする。文字列用charsetは`utf8mb4`とする。
- 仕様どおりテーブル名は単数形`user`とし、SQLAlchemyに識別子をquoteさせる。制約とindexには固定名を付け、後続migrationから安定して参照できるようにする。
- credential/sessionからuserへの削除動作と`challenge.user_id`からuserへの削除動作は`RESTRICT`とし、認証データの暗黙削除を防ぐ。`ON DELETE CASCADE`は`challenge.session_id_hash`から`session.session_id_hash`への外部キーだけに指定し、session削除時に紐づくchallengeを削除する。
- `challenge.ceremony_type`には仕様の2値だけを許すCHECK制約を置く。ユーザーID/セッションhash/期限の検索indexと、仕様で定めた一意制約を明示する。

Alembic、SQLAlchemy、PyMySQLは`pyproject.toml`に互換範囲を宣言し、`uv.lock`で実際に利用するバージョンを固定する。SQLAlchemyはMariaDB dialect、Alembicはrevisionの適用・巻き戻しとSQLAlchemy統合を提供し、PyMySQLはmigration CLIの同期接続だけに用いる。PyPIと公式資料でPython 3.15対応およびMariaDB dialect対応を確認した。実行時アプリ用のasync DB driver/ORMはこのPRで決めない。
