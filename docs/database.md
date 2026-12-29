# データベース設計

## スキーマと制約

- MariaDBに次の4テーブルを置く。全テーブルでInnoDBと `utf8mb4` を使い、外部キー・一意制約・検索用インデックスを定義する。表のINDEX列は主キーと一意制約以外のインデックスを示す。
- [初期スキーマ](../database/initial_schema.sql)は空のDBにMariaDBクライアントで一度だけ適用する。アプリ起動時の自動適用やマイグレーション管理用のテーブルは設けない。既存DBの変更には適用SQLとバックアップ・復旧手順を含め、[運用手順](operations.md#db初期スキーマ)に従って手動で適用する。
- `created_at`、`expires_at`、`last_used_at` はUTC基準のUnix秒を `BIGINT UNSIGNED` に保存する。
- ユーザーID、セッションハンドル、challenge IDにはアプリケーションが生成するUUIDv7を使う。DBにはUUIDを `BINARY(16)` で保存する。管理APIやCLIでの表示には標準UUID文字列を使い、WebAuthnのユーザーハンドルには16バイトの値を使う。
- `user` を参照する外部キーには `ON DELETE RESTRICT` を指定し、認証データが残ったままユーザーが削除されることを防ぐ。`challenge.session_id_hash` だけに `ON DELETE CASCADE` を指定し、セッションの削除時に紐付いた登録用challengeも削除する。

## `user`

| 列 | 型 | NULL制約 | PRIMARY KEY | UNIQUE | INDEX | FOREIGN KEY | CHECK | 用途 |
|---|---|---|---|---|---|---|---|---|
| `user_id` | `BINARY(16)` | NOT NULL | はい | はい（PK） | — | — | — | UUIDv7 |
| `username` | `VARCHAR(100)` | NOT NULL | — | はい | — | — | — | ログイン入力には使わない |
| `created_at` | `BIGINT UNSIGNED` | NOT NULL | — | — | — | — | — | 作成Unix時刻（秒） |

ユーザー名は空白だけの値を除く1〜100文字の表示可能な文字列とし、正規化せずに保存する。同名かどうかは `username` 列の照合順序と一意制約で判定し、重複時は管理CLIが作成を拒否する。

## `credential`

| 列 | 型 | NULL制約 | PRIMARY KEY | UNIQUE | INDEX | FOREIGN KEY | CHECK | 用途 |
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

credential IDは全ユーザーで一意とする。アプリケーションは1〜1024バイトのIDだけを受け付け、切り詰めずに格納する。

`public_key` には[検証済みのCOSE公開鍵](architecture.md#webauthn設定)をバイト列で保存し、秘密鍵は保存しない。

認証時は保存済みの`backup_eligible`が判明していれば応答と照合する。`backup_state`の変化は許容し、認証成功時に署名検証済みの値を保存する。保存値が`NULL`の場合も同じ経路で更新する。`sign_count`は保存値と応答値が両方ゼロなら許容し、いずれかが非ゼロなら応答値が保存値より大きい場合に限り許容する。検証前にcredential行を`SELECT ... FOR UPDATE`で取得して最新値を使う。成功時は同じトランザクションで`backup_state`、`sign_count`、`last_used_at`を保存し、sessionを発行する。

## `session`

| 列 | 型 | NULL制約 | PRIMARY KEY | UNIQUE | INDEX | FOREIGN KEY | CHECK | 用途 |
|---|---|---|---|---|---|---|---|---|
| `session_handle` | `BINARY(16)` | NOT NULL | はい | はい（PK） | — | — | — | UUIDv7、管理画面の行識別子。Cookieには入れない |
| `session_id_hash` | `BINARY(32)` | NOT NULL | — | はい | — | — | — | エンコード前のセッションIDのSHA-256ハッシュ |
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

セッションIDは `secrets.token_bytes(32)` で生成する。Cookieに渡すのはパディングなしのBase64URL表現で、DBに保存するのは元の32バイトのSHA-256ハッシュだけとする。平文のセッションIDは記録しない。管理APIには行識別用の `session_handle` を返す。操作対象は認証済みユーザー自身の行に限定し、ハンドルは認証には使わない。

セッションの絶対期限は[要件](requirements.md#セッション管理)に従い発行時に30日後のUnix秒を `expires_at` に保存し、延長しない。認可・登録時の再検証・一覧取得では `created_at <= now < expires_at` に加えて、発行から30日未満であることを確認する。旧設定で発行済みの行は、保存済みの期限と発行から30日後の早い方を有効期限として返す。

User-Agent、UA-CH、IPはセッション発行時の値を保存する。WebAuthnログインでは認証完了リクエストのヘッダーと接続元IPから取得する。CLI発行時はこれらの列をすべて `NULL` にする。User-AgentとUA-CHはクライアントが偽装できるため、認証・認可の判断には使わない。

UA-CHはヘッダーごとに専用の列に保存する。現在の形式は `Sec-CH-UA-Full-Version-List` であり、互換性のため非推奨の `Sec-CH-UA-Full-Version` も受信時は保存する。

ログイン画面とログイン開始・完了APIのレスポンスに`Accept-CH: Sec-CH-UA-Full-Version-List, Sec-CH-UA-Platform-Version`を付ける。端末の識別に使える情報を含むため、ブラウザーや利用者の設定によっては送られない。上表に挙げたヘッダーだけを加工せずに記録する。未受信または列の上限を超える値は `NULL` にする。Client Hintsの詳細は[MDN HTTP Client hints](https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/Client_hints)、[Sec-CH-UA-Full-Version](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Sec-CH-UA-Full-Version)、[Sec-CH-UA-Platform-Version](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Sec-CH-UA-Platform-Version)を参照。

IPはソケットの接続元、または明示的に信頼したリバースプロキシの転送情報だけから決定する。外部クライアントから直接届く`X-Forwarded-For`や`Forwarded`を無条件に信頼しない。IPv4/IPv6を標準ライブラリで検証し、バイト列で保存する。IPを取得できない場合や変換できない場合は `NULL` とする。これらの情報はセッション行の削除時に消去される。

## `challenge`

WebAuthnの認証・登録challengeを永続化する。challenge値そのものとUnix秒の有効期限を持ち、全ceremonyで有効期間は発行から60秒とする。

| 列 | 型 | NULL制約 | PRIMARY KEY | UNIQUE | INDEX | FOREIGN KEY | CHECK | 用途 |
|---|---|---|---|---|---|---|---|---|
| `challenge_id` | `BINARY(16)` | NOT NULL | はい | はい（PK） | — | — | — | UUIDv7。optionsと完了要求を対応付ける |
| `challenge_value` | `VARBINARY(255)` | NOT NULL | — | はい | — | — | — | 暗号学的乱数32バイト |
| `ceremony_type` | `VARCHAR(16)` | NOT NULL | — | — | — | — | `IN ('authentication', 'registration')` | ceremony種別 |
| `user_id` | `BINARY(16)` | NULL | — | — | はい | `user(user_id)` | — | 判明しているuser。loginではNULL |
| `session_id_hash` | `BINARY(32)` | NULL | — | — | はい | `session(session_id_hash)` | — | 認証済みcredential追加時のsession紐付け |
| `created_at` | `BIGINT UNSIGNED` | NOT NULL | — | — | — | — | — | 発行Unix時刻（秒） |
| `expires_at` | `BIGINT UNSIGNED` | NOT NULL | — | — | はい | — | — | 発行から60秒後の期限Unix時刻（秒） |

`challenge_value` はWebAuthn応答の検証に使う公開nonceであり、値そのものを保存する。`challenge_id` はブラウザーへ返す照合用のIDで、認証には使わない。`ceremony_type` の値はCHECK制約で限定し、処理種別とユーザー・セッションの紐付けはアプリケーションが照合する。

| `ceremony_type` | 用途 | 紐付け |
|---|---|---|
| `authentication` | discoverable credentialでログインする | options発行時点ではuserとsessionは未知なので両方NULL |
| `registration` | 認証済みユーザーにcredentialを追加する。初回登録も同じ経路 | 対象userとoptions発行時のsession hash |

## トランザクション境界

| 処理 | 同じトランザクションで行う操作 |
|---|---|
| challenge消費 | 応答検証前に期限条件を満たす行をロックし、紐付けを確認して削除する。消費を確定してから検証に進み、その後の処理が失敗しても再使用は許可しない |
| ログイン | challenge消費後に別のトランザクションでcredential行をロックし、応答を検証する。成功時は利用情報の更新とセッション発行を同時に確定する |
| パスキー登録 | 初回・復旧を含め、応答検証の成功後にセッション行をロックする。認証時のセッションとの一致と有効期間を確認してcredentialを追加する |
| パスキー削除 | ユーザー本人のcredential行をID順にロックして所有者と件数を確認し、最後の1件を残せる場合だけ削除する |
| セッション失効 | ユーザーIDで対象を絞り、本人の全件または指定したハンドルの行を削除する。ログアウトは現在のハンドルを使う |

challengeの消費とパスキー登録直前のセッション検証では、ロック付きSQLの発行直前に取得したサーバー時刻を `now` として、`created_at <= now < expires_at` を満たす行を選ぶ。セッションには発行から30日の上限も適用する。

## 期限切れ行の削除

セッションとchallengeの発行を確定した後に、対応するテーブルから `expires_at <= now` の行を別トランザクションで削除する。セッションは発行から30日を経過した行も削除対象とする。セッション一覧の取得に成功した場合もセッションの削除処理を登録する。[削除キュー](application-architecture.md#期限切れ行の削除)による処理はHTTP応答とは独立して実行し、別途の定期処理は設けない。

有効な行をロックしている認証・失効処理との競合を避けるため、削除対象の主キーを通常のSELECTで取得する。主キー順に1行ずつ同じ時刻を使って期限を再確認し、条件を満たす行だけを削除する。ほかの処理が既に削除した行はそのまま読み飛ばす。
