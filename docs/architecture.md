# アーキテクチャとセキュリティ

## 構成

```text
ブラウザー -- HTTPS --> ホスト側プロキシ（TLS終端）
                         └─ HTTP 127.0.0.1:8084 → Nginx（コンテナ内8080）
                            ├─ /static/<BUILD_TAG>/ → CSSとJavaScriptを直接配信
                            └─ 画面・API → FastAPI -- async DB接続 --> MariaDB
```

本番ではPodman上でアプリケーションとNginxを運用する。MariaDBは配布構成の外で管理し、プライベート経路で接続する。ホスト側プロキシがTLSを終端する。Nginxは画面・APIをPod内のループバック（`127.0.0.1:8000`）経由でFastAPIへ転送する。CSSやJavaScriptなどの公開用静的ファイルは、画面と同じHTTPS originの `/static/` からNginxが直接配信する。管理画面のHTMLと認証が必要なAPIはFastAPIでセッションを検証してから応答する。アプリコンテナやDBポートをインターネットへ直接公開しない。リバースプロキシ配下では信頼するproxy headerを限定し、クライアントが偽装した転送ヘッダーを無条件に採用しない。

FastAPIでHTTP要求を受け、`asyncmy`の接続プールを介してMariaDBへ非同期にアクセスする。WebAuthnの応答解析と検証には`py_webauthn`を使い、同期処理はワーカースレッドで実行する。依存バージョンは`uv.lock`で固定する。

## WebAuthn設定

- `WEBAUTHN_RP_ID`: 公開ホスト名（例示値を設定ファイルに実値として置かない）。
- `WEBAUTHN_RP_NAME`: 登録optionsの`rp.name`に渡す利用者向けのサービス表示名。必須。
- `WEBAUTHN_ORIGINS`: 許可するoriginのカンマ区切り一覧。各originはscheme、hostname、必要時のportを含む完全一致値として明示する。公開環境ではHTTPSを必須とする。ローカル開発ではRP IDが `localhost` で、許可originに `http://localhost:8000` を明示した場合に限り、このHTTP originをCSRF検査とWebAuthn検証の両方で許可する。
- `Accept-CH` response headerで`Sec-CH-UA-Full-Version-List`と`Sec-CH-UA-Platform-Version`を要求する。ブラウザーはhintを送らない場合がある。
- 認証と登録の両方で`userVerification: required`を指定し、サーバーでもユーザー検証を必須とする。
- credential作成時はdiscoverable credentialを必須にし、credentialのユーザー検証を要求する。
- WebAuthn ceremonyごとに暗号学的乱数challengeを生成し、MariaDBに保存する。challengeは全ceremonyで発行から1分で失効し、一回限り使用する。
- assertionの署名、challenge、origin、RP ID hash、user presence、user verification、credential IDの一致をサーバーで検証する。
- assertionの認証器カウンターはDBの保存値と照合する。両方ゼロは許容し、いずれかが非ゼロの場合は増加を要求する。
- ログイン時は許可credential一覧を空にする。credential IDでサーバー側の所有者を特定し、assertionの`userHandle`がその所有者のUUIDの16 byte表現と一致することを確認する。登録optionsでも同じ表現を使う。
- ブラウザーから受け取る`clientDataJSON.origin`は設定済みの許可originと完全一致させ、`crossOrigin`が示すクロスオリジン埋め込みからのceremonyは拒否する。
- 登録optionsは`residentKey: required`と`attestation: none`を指定する。discoverabilityはブラウザーと認証器の作成条件で要求する。サーバーは登録応答の検証情報を確認し、ブラウザー申告の拡張結果を信頼判定に使わない。attestationの署名を持つ形式はライブラリで検証し、認証器の機種を認可条件に使わない。
- [WebAuthnのcredentialPublicKey](https://www.w3.org/TR/webauthn-3/#credentialpublickey)に従い、保存するCOSE鍵は鍵種別、アルゴリズム、公開鍵を表す必須パラメーターだけを含むものに限る。秘密鍵成分などの余分な項目を含む登録応答は拒否する。
- RP ID変更は既存パスキーを使えなくする可能性があるため、運用上の破壊的変更として扱う。

## ログイン・パスキー登録試行のレート制限

Nginxコンテナで、アプリへ転送する前に送信元IPごとに制限する。個人利用でのパスキー選択のやり直しを許容しつつ、challenge発行と署名検証の連続実行を抑えるため、初期値は次のとおりとする。

- 対象はログインの `POST /api/authentication/options` と `POST /api/authentication/verify`、およびパスキー登録の `POST /api/credentials/options` と `POST /api/credentials/verify`。送信元IPごとに1つの枠を設け、4経路で共有する。初回登録や復旧時も同じ枠を使う。
- 枠は容量5のトークンバケットとし、初期状態は満杯、毎秒1/6トークンの速度で連続的に補充する（4経路合計で毎分10リクエスト）。成功・失敗を問わず転送時に1トークンを消費する。開始と完了を1回ずつ送る操作は計2トークンを使う。1未満なら待たせず拒否し、消費しない。
- キーにはホスト側プロキシが直接観測し、信頼済み経路で転送した接続元IPを使う。クライアント指定の転送ヘッダー、Cookie、credential IDには依存しない。同じNAT配下では枠を共有するため、登録の試行が同じIPからのログインにも影響する。複数IPからの分散試行はこの制限だけでは防げない。

## 認証フロー

1. ブラウザーが認証開始を要求する。
2. サーバーがdiscoverable credential向けの認証optionsと一時challengeを作り、challenge rowをMariaDBへcommitしてからoptionsを返す。
3. ブラウザーがnavigator.credentials.getを呼び、ユーザーがパスキーを選んでユーザー検証を行う。
4. ブラウザーがoptions応答の`challenge_id`と取得したassertionをサーバーへ返す。
5. サーバーは期限条件を満たすchallenge行をロックし、ceremonyとユーザー/セッションの紐付けを確認してから、行の削除をcommitする。
6. 別のトランザクションでcredential IDに対応する行をロックし、その行の情報を使ってWebAuthn応答を検証する。成功時は同じトランザクションでcredentialの利用情報を更新し、新しいセッションを作成する。セッションIDはCSPRNGによる256 bit以上の値をbase64url表現し、DBにはSHA-256ハッシュを保存する。
7. Cookieには平文のセッションIDだけを設定する。ユーザーID、credential ID、権限、期限などはCookieに含めない。

challengeはプロセス内に保持せず、専用の`challenge`テーブルに保存する。アプリ再起動や複数レプリカでも同じchallenge状態を参照できる。challenge rowはceremony種別と、必要に応じてuserおよび認証済みsession hashに紐付ける。challenge値自体はWebAuthn応答で署名対象となる公開nonceであり、生の値を保存してよい。発行時刻と期限を記録し、期限は発行から60秒後とする。

期限切れchallenge rowは、新しいchallengeの保存をcommitした後、別のトランザクションで削除する。発行に伴ってバックグラウンドで実行する。challenge完了処理でも期限を必ず検証するため、掃除がまだ行われていない期限切れrowを有効扱いしない。

options応答にはUUIDv7の`challenge_id`とWebAuthn challengeを含める。`challenge_id`は応答との対応付け用であり、認証資格情報として扱わない。完了APIではWebAuthn応答の検証前に期限条件を満たすDB行をロックし、ceremonyとユーザー/セッションの紐付けを確認して削除をcommitする。同じchallengeへの並行要求のうち検証に進めるのは1件だけとなる。検証や後続のDB更新が失敗した場合は、新しいoptionsを取得して再試行する。

challengeの消費とパスキー登録直前のセッション検証では、ロック付きSQLの発行直前に取得したサーバー時刻で有効期間を判定する。ロックの待機中に期限に達した行も、判定時点で有効なら処理の対象となる。

## CLIによる初期登録・復旧

1. 管理者がCLIでuserを作成する。
2. 管理者が対象userのUUIDを指定し、CLIが通常sessionと同じ形式の256 bit以上のsession IDを生成し、DBにhash、user、発行時刻、有効期限を保存する。
3. CLIはsession IDを一度だけ標準出力する。IDをログやシェル履歴へ残さない。CLI実行はWebAuthnを迂回する強い管理権限として扱い、実行者と対象userを監査記録する。
4. 管理者はCLIが表示したCookie値を、アプリのHTTPSホストに対する`__Secure-auth` Cookieとして安全にブラウザーへ設定する。属性は通常と同じ`Secure; HttpOnly; SameSite=Lax; Path=/`とし、`COOKIE_DOMAIN`が設定されていれば同じDomain値を付ける。
5. そのsessionで管理画面を開き、通常のcredential追加フローから最初のパスキーを登録する。

全credentialを失った場合もCLIで通常sessionを新規発行し、同じ方法で管理画面へ入りcredentialを追加する。専用の登録token、bootstrap用DB列、setup endpointは作らない。

## セッション管理

- 各リクエストでCookie値をハッシュし、DBの有効なsession hashと照合する。
- 無操作期限は設けず、新規セッションの有効期限は発行から30日後とする。サーバーはDBに保存された `created_at` と `expires_at` に基づいてセッションの有効期間を判定する。
- 認証成功後は必ず新しいsession IDを発行し、古い匿名challengeや既存sessionを認証済みとして昇格させない。
- 失効したsessionはCookieを消し、DB上で直ちに無効とする。新しいsessionの保存をcommitした後、別のトランザクションで[有効期限に達した行](database.md#期限切れ行の削除)を削除する。`GET /api/sessions` で一覧の取得に成功した場合にも同じ削除を登録する。削除はバックグラウンドで実行し、CLIは終了前に登録済みの処理を待つ。定期処理は設けない。
- セッション管理画面で現在のCookie値やそのハッシュを表示しない。
- 認証完了時にUser-Agent、受信したallowlist対象UA-CH、信頼できる接続情報から得た発行元IPをsession rowへスナップショット保存する。CLI発行sessionではこれらをNULLにする。UAとUA-CHは偽装可能なので認証判断には使わない。
- セッション一覧には発行元IP、User-Agent、UA-CHを表示できる。値は未取得または解析不能の場合があり、利用者の正当性を証明する情報とはみなさない。

## ブラウザー攻撃への対策

- cookie認証の状態変更操作には、SameSite属性と送信元のOrigin検査を組み合わせる。`Origin`ヘッダーが一つあり、`WEBAUTHN_ORIGINS`に明示した許可originと完全一致する要求を許可する。送信先と異なるoriginも、許可一覧にあれば通す。
- HTMLへ値を挿入するときは適切にエスケープする。CSP等のセキュリティヘッダーを設定する。
- challengeをWebAuthn応答の検証前にDB上で消費し、ログイン・登録再送でリプレイできないようにする。
- authentication、credential登録にレート制限を設ける。単一利用者であってもインターネット公開のため適用する。
- reverse proxyでHTTPSを強制し、HSTSはTLS終端設定に合わせて適用する。

## 機密情報・ログ

DBパスワード等のデプロイ設定は環境変数から受け取る。ログへ記録しない値: Cookie、生のsession ID、challenge/credential assertion全体、DB接続文字列。CLIがsession IDを標準出力する場合はアプリログへ転送しない。ログはイベント種別、結果、時刻、相関IDなど必要最低限とし、ユーザー入力を無害化する。
