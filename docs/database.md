# データベース設計

## 共通ルール

- DBはMariaDB。初期スキーマは`database/initial_schema.sql`で作成する。既存DBのスキーマ変更はレビュー可能な適用SQLと運用・復旧手順を追加し、アプリ起動時に自動適用しない。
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
| `sign_count` | `BIGINT UNSIGNED` | NOT NULL | — | — | — | — | — | 最後に確定した登録・認証応答の認証器カウンター |
| `transports` | `JSON` | NULL | — | — | — | — | — | ブラウザーが返すtransportヒント |
| `aaguid` | `BINARY(16)` | NULL | — | — | — | — | — | authenticator識別情報。認証可否の信頼根拠にしない |
| `backup_eligible` | `BOOLEAN` | NULL | — | — | — | — | — | WebAuthn backup eligibility |
| `backup_state` | `BOOLEAN` | NULL | — | — | — | — | — | 最後に確定した登録・認証応答のバックアップ状態 |
| `display_name` | `VARCHAR(100)` | NULL | — | — | — | — | — | 利用者向けラベル。登録後は変更しない |
| `created_at` | `BIGINT UNSIGNED` | NOT NULL | — | — | — | — | — | 登録Unix時刻（秒） |
| `last_used_at` | `BIGINT UNSIGNED` | NULL | — | — | — | — | — | 最終認証Unix時刻（秒） |

credential IDはグローバル一意制約を置き、`user_id`にindexを置く。秘密鍵は保存しない。credential ID長の上限は選定したWebAuthnライブラリとブラウザー応答に合わせ、切り詰めない。

公開鍵は検証済み登録応答から抽出したCOSEのbytesを保持する。認証時は保存済みの`backup_eligible`が判明していれば応答と照合する。`backup_state`の変化は許容し、認証成功時に署名検証済みの値を保存する。保存値が`NULL`の場合も同じ経路で更新する。`sign_count`は保存値と応答値が両方ゼロなら許容し、いずれかが非ゼロなら応答値が保存値より大きい場合に限り許容する。検証前にcredential行を`SELECT ... FOR UPDATE`で取得して最新値を使う。成功時は同じトランザクションで`backup_state`、`sign_count`、`last_used_at`を保存し、sessionを発行する。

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

新しいsessionを発行するとき、sessionのinsertをcommitしてから、別のトランザクションで`expires_at <= now`のsession rowを削除する。認証済みの `/sessions` 表示時も同じバックグラウンド削除を登録する。session認可では毎回`expires_at > now`を検証し、掃除前の期限切れrowも受け入れない。別途の定期削除ジョブは設けない。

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

`challenge_value`はWebAuthn応答に含める公開nonceであり、DB保存値は応答検証用に必要なchallenge値そのものとする。`challenge_id`はブラウザーへ返すopaqueな照合用IDで、セッション認証の代わりにはならない。`expires_at`と`challenge_value`にindexを設ける。challenge rowは`ceremony_type`とuser/sessionの紐付けに合う処理だけで使い、WebAuthn応答の検証前にトランザクションでロックし、条件に合う行の削除をcommitして一度だけ消費する。検証や後続のDB更新に失敗しても消費は確定したままとする。

`ceremony_type`はWebAuthnプロトコル上の処理の種類を表す。現在の仕様ではこの値とアプリケーション上の目的が一対一なので、別の`flow_type`は持たない。

| `ceremony_type` | 用途 | 紐付け |
|---|---|---|
| `authentication` | discoverable credentialでログインする | options発行時点ではuserとsessionは未知なので両方NULL |
| `registration` | 認証済みユーザーにcredentialを追加する。初回登録も同じ経路 | 対象userとoptions発行時のsession hash |

処理時に期待する`ceremony_type`を照合するため、authentication用challengeをregistration検証に流用することはできない。将来、一つのWebAuthn ceremonyを複数のアプリケーションフローで使う要件ができた場合に、別のcontext列を追加する。

新しいchallengeを発行するとき、新しいrowの保存をcommitしてから、別のトランザクションで期限切れchallenge rowを`expires_at <= now`で削除する。`expires_at` indexで対象を絞る。challenge完了APIは常に期限を検証し、掃除前の期限切れrowも拒否する。別途の定期削除ジョブは設けない。

session・challengeとも、発行結果の返却は期限切れ行の削除完了を待たない。掃除はHTTP応答の送信とは独立して実行する。管理CLIとWebアプリは通常終了時に登録済みの掃除を完了してからDB接続を閉じる。

## トランザクション境界

- 認証: challenge消費の確定後に別のトランザクションを開始し、credential行をロックしてからWebAuthn応答を検証する。成功時はcredentialの利用情報更新とsession作成を同時に確定する。
- challenge消費: WebAuthn応答の検証前にrowをロックし、期限・ceremony・user/sessionの紐付けを確認して削除を確定する。
- credential追加: 初回を含め、WebAuthn応答の検証成功後にsession rowをロックし、失効状態と有効期限を再確認してからcredential作成を確定する。
- credential削除: 同一ユーザーのcredential数確認と削除を競合に強いトランザクションで行い、最後の1件を削除しない。
- session全件失効: 対象ユーザーの全sessionを同一操作で無効化する。

初期スキーマSQLはこの文書の型と制約をMariaDB向けに表現する。

## 初期スキーマSQLのDDL判断

- 初期スキーマは単一のSQLファイルで管理し、空のDBに対してMariaDBクライアントから明示実行する。アプリ起動時のDDL実行やmigration管理用テーブルは設けない。
- `BINARY`、`VARBINARY`、`BIGINT UNSIGNED`、`BLOB`、`JSON`を使う。全業務テーブルをInnoDBにし、外部キーを有効にする。文字列用charsetは`utf8mb4`とする。
- 仕様どおりテーブル名は単数形`user`とし、SQL識別子をquoteする。制約とindexには固定名を付ける。
- credential/sessionからuserへの削除動作と`challenge.user_id`からuserへの削除動作は`RESTRICT`とし、認証データの暗黙削除を防ぐ。`ON DELETE CASCADE`は`challenge.session_id_hash`から`session.session_id_hash`への外部キーだけに指定し、session削除時に紐づくchallengeを削除する。
- `challenge.ceremony_type`には仕様の2値だけを許すCHECK制約を置く。ユーザーID/セッションhash/期限の検索indexと、仕様で定めた一意制約を明示する。

初期スキーマ適用はMariaDBクライアントを使い、アプリ用のPython DB driver/ORMは後続PRで選定する。既存DBの将来変更では、手動適用するSQLとバックアップ・復旧手順を同じ変更に含める。
