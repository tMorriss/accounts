# API・画面仕様

Web画面と同一originでJSON APIを提供する。FastAPIが生成するOpenAPIでは、各経路の入力形式と応答を確認できる。プロキシでの制限、Cookieの扱い、処理順序は本書に従う。

## 認証状態

- 認証が必要な画面でセッションが無効ならCookieを消去し、303で`/login`へ案内する。管理APIは同じ場合にCookieを消去して401を返す。画面と認証・管理APIの応答には`Cache-Control: no-store`を付ける。
- 管理APIは有効なセッションを要求する。画面や管理APIで既存のセッションを照会できない場合は、Cookieを変更せずに500を返す。
- WebAuthn options発行時にchallengeをDBへ保存する。challengeは全ceremonyで60秒有効、一回限り。ブラウザーが返すWebAuthn応答をサーバー側で検証する。ログイン時はcredential IDからサーバー側で所有者を引き、応答の`userHandle`を照合する。
- すべてのPOSTとDELETEで、セッションを照会する前に`Origin`を検証する。許可済みのHTTPS originと完全一致するヘッダーが1つだけある場合に限り受け付ける。検証失敗時はCookieの有無にかかわらず403を返し、Cookieを変更しない。

## パスキーログイン

両方のPOSTで許可されたHTTPSの `Origin` が必須。欠落・重複・不一致は処理前に403で拒否する。

1. `POST /api/authentication/options` は本文不要。200のJSONから `challenge_id`（UUID文字列）と `public_key` を取得する。ブラウザーでは `PublicKeyCredential.parseRequestOptionsFromJSON(public_key)` で変換して `navigator.credentials.get` の `publicKey` に渡す。
2. `POST /api/authentication/verify` に `challenge_id` と `assertion`（取得したcredentialの `toJSON()` の結果）をJSONオブジェクトとして送る。成功時は204で新規Cookieを設定する。認証失敗時は401、検証処理中の内部エラーは500を返す。どちらの失敗時もCookieを消去し、optionsからやり直す。このAPIの204、401、500の応答には本文がない。

## パスキー登録

両方のPOSTで有効な `__Secure-auth` Cookieと許可されたHTTPSの `Origin` が必須。初回登録・復旧では管理CLIで発行した通常セッションを使う。Originの欠落・重複・不一致は403、有効なセッションがない場合は401となる。

1. `POST /api/credentials/options` は本文不要。200のJSONから `challenge_id`（UUID文字列）と `public_key` を取得する。`public_key.user.name` と `public_key.user.displayName` には認証済みアカウントのユーザー名が入る。ブラウザーでは `PublicKeyCredential.parseCreationOptionsFromJSON(public_key)` で変換して `navigator.credentials.create` の `publicKey` に渡す。
2. `POST /api/credentials/verify` に `challenge_id` と `attestation`（作成したcredentialの `toJSON()` の結果）をJSONオブジェクトとして送る。任意の `display_name` は、空白だけの値を除く1〜100文字の表示可能な文字列とする。未指定と `null` は表示名なしとして保存する。
3. 成功時は本文なしの204。無効な応答、期限切れや使用済みのchallenge、紐付けの不一致、credential IDの重複は共通の400となる。optionsを再取得してやり直す。内部処理エラーは詳細を含まない500となる。有効なセッションのCookieは更新しない。

## パスキー一覧・削除

両方のAPIで有効な `__Secure-auth` Cookieが必須。無効なセッションは401となる。削除には許可されたHTTPSの `Origin` も必要で、欠落・重複・不一致は403となる。

- `GET /api/credentials` は200で現在のユーザーのパスキーを、登録日時とcredential IDの昇順でJSON配列として返す。各要素は `credential_id`、`display_name`、`created_at`、`last_used_at`、`aaguid`、`authenticator_name`、`authenticator_icon_dark` を持つ。認証器名とダーク背景用のSVGデータURIはサーバーがAAGUIDから取得し、対応する情報がない項目は `null` となる。AAGUIDは標準UUID文字列で、未記録の場合は `null` となる。日時はUnix秒で、表示名や最終利用日時が未記録なら該当値は `null` となる。未登録なら空の配列を返す。
- `DELETE /api/credentials/{credential_id}` は一覧の `credential_id` をパスの1セグメントに渡す。IDはパディングなしの正規のBase64URLで、デコード後は1〜1024 bytesとする。URLでそのまま使用できる。
- 削除成功は本文なしの204。形式が無効、対象が存在しない、または他ユーザーに属する場合は共通の404。自分の最後の1件なら409で、別のパスキーの登録と紛失時の管理CLIによる復旧を案内する。内部処理エラーは詳細を含まない500となる。有効なセッションのCookieは更新しない。

## セッション一覧・失効・ログアウト

4つのAPIすべてで有効な `__Secure-auth` Cookieが必須。認証できない場合は401でCookieを消去する。DELETEとPOSTには許可されたHTTPSの `Origin` も必要で、欠落・重複・不一致は403となる。

- `GET /api/sessions` は200で、現在のユーザーの有効なセッションを `created_at` と `session_handle` の昇順でJSON配列として返す。日時はUnix秒で、各要素は `session_handle`、`created_at`、`expires_at`、`ip_address`、`user_agent`、`sec_ch_ua`、`sec_ch_ua_mobile`、`sec_ch_ua_platform`、`sec_ch_ua_full_version_list`、`sec_ch_ua_platform_version`、`sec_ch_ua_full_version` を持つ。IPアドレスはIPv4またはIPv6の文字列で、未取得のメタデータは `null` となる。Cookie値とそのハッシュは返さない。一覧の取得に成功すると期限切れ行の削除を登録し、完了を待たずに応答する。
- `DELETE /api/sessions/{session_handle}` は一覧に含まれるUUID文字列を受け取り、現在のユーザーに属する行を失効する。ハンドルの形式が無効、対象行が存在しない、または他ユーザーに属する場合は共通の404となる。現在のセッションを指定した場合はCookieも消去する。
- `DELETE /api/sessions` は現在のユーザーの全セッションを失効し、現在のCookieを消去する。
- `POST /api/logout` は現在のセッションを失効し、Cookieを消去する。
- 失効・ログアウトの成功は、DBの削除が確定してから本文なしの204を返す。Cookieは発行時と同じ属性で消去する。内部処理エラーは詳細を含まない500となる。

## ログイン・パスキー登録試行の制限超過

ログインとパスキー登録の開始・完了APIは、送信元IPごとに[レート制限](architecture.md#ログインパスキー登録試行のレート制限)の枠を共有する。枠を使い切ると、プロキシが4経路すべてでHTTP 429と `Cache-Control: no-store` を返す。応答にcredentialや認証状態に関する情報を含めない。アプリに届く前の拒否なので認証・登録失敗とは区別し、Cookieを変更せず、challengeの発行・消費もしない。画面からは時間を置いてoptions取得からやり直す。

## エンドポイント一覧

| Method | Path | 用途 | 認証 |
|---|---|---|---|
| `GET` | `/login` | 認証ボタンだけの画面 | 不要 |
| `POST` | `/api/authentication/options` | discoverable認証用challengeとoptionsの発行 | 不要 |
| `POST` | `/api/authentication/verify` | `challenge_id`とassertionの検証、新規sessionの発行 | 不要 |
| `POST` | `/api/logout` | 現在sessionの失効、Cookie消去 | 必要 |
| `GET` | `/` | 認証後のトップページ。各管理画面へのリンクを表示 | 必要 |
| `GET` | `/passkeys` | パスキー管理画面 | 必要 |
| `GET` | `/sessions` | セッション管理画面（一覧、失効、ログアウト） | 必要 |
| `GET` | `/api/credentials` | 自分のcredential一覧 | 必要 |
| `POST` | `/api/credentials/options` | 登録用challengeとoptionsの発行 | 必要 |
| `POST` | `/api/credentials/verify` | `challenge_id`と追加credential検証・登録。表示名は登録時に指定可能 | 必要 |
| `DELETE` | `/api/credentials/{credential_id}` | credential削除（最後の1件は拒否） | 必要 |
| `GET` | `/api/sessions` | 有効なセッション一覧（作成日時、期限、IP、User-Agent、各UA-CH項目を含む） | 必要 |
| `DELETE` | `/api/sessions/{session_handle}` | 指定セッション失効 | 必要 |
| `DELETE` | `/api/sessions` | 全セッション失効 | 必要 |

期限切れ行の削除は、新しいchallengeまたはsessionの保存を確定した後に登録する。セッション一覧の取得成功時にも期限切れsessionの削除を登録する。各応答は削除の完了を待たない。

## Cookie

- `__Secure-auth` CookieにはCSPRNGが生成したsession IDだけを格納する。
- `Secure; HttpOnly; SameSite=Lax; Path=/`を必須とする。`COOKIE_DOMAIN`設定時はその値をDomain属性に設定する。
- Cookie名は`__Secure-`接頭辞を使う。`__Host-`はDomain属性を許さないため使用しない。
- CookieのMax-Ageは発行から30日の絶対期限までの残り秒数とする。サーバーでも期限を検証し、操作による延長は行わない。既存セッションの判定と一覧の `expires_at` には、DBの期限と発行から30日後の早い方を使う。
- 認証失敗・期限切れ・ログアウト時には同じ属性でCookieを消去する。

## エラー

- 認証失敗は一般化したエラーとして返し、credential IDの存在を漏らさない。
- challenge期限切れ・再利用・期待するceremonyとの不一致は拒否し、新しいoptionsから再試行させる。期限と紐付けを満たすchallengeはWebAuthn応答の検証前に消費する。その後の検証やDB更新が失敗した場合も、新しいoptionsから再試行する。
- 最後のcredential削除要求には、CLI復旧を案内する安全なメッセージを返す。
- DBや暗号ライブラリの内部エラー、stack trace、秘密値はクライアントへ返さない。
