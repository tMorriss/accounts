# アプリケーションコード設計

[システム構成とセキュリティ方針](architecture.md)に基づき、Pythonアプリケーションの責務、依存関係、認証・登録・失効時の処理順序を定める。外部から見た入出力とエラーは[API・画面仕様](api.md)、保存形式と制約は[データベース設計](database.md)を参照する。

## モジュールの責務

[アプリケーション本体](../src/accounts/)では、ユースケースの依存方向を `web / cli → application → domain` とする。`application` はDBやWebAuthnの処理に必要なインターフェースを定義し、`infrastructure` がそれらを実装する。`application` と `domain` はFastAPI、Dishka、DBドライバー、WebAuthnライブラリに依存しない。

| 配置 | 責務 |
|---|---|
| `main.py`、`config.py` | FastAPIアプリの組み立て、起動・終了処理、環境設定の読み込みと検証 |
| `web/routes/` | 画面とAPIのルーティング、入力検証、サービス呼び出し、HTTP応答への変換 |
| `web/dependencies.py`、`web/security/` | セッション認証、Cookieの発行・消去、Origin検証 |
| `cli/main.py` | 管理コマンドの引数、標準入出力、監査記録 |
| `application/services/` | ユースケースごとの認可、実行順序、トランザクション境界 |
| `application/ports.py`、`application/webauthn.py` | リポジトリ、トランザクション、期限切れ行の削除、WebAuthnのインターフェースと入出力型 |
| `domain/models.py`、`domain/session_id.py` | セッション、challengeとその紐付け、一覧のデータ型、セッションIDの生成・変換 |
| `infrastructure/di.py` | WebとCLIで共有するDishkaのプロバイダー |
| `infrastructure/database.py`、`infrastructure/repositories/` | MariaDB接続プール、トランザクション、パラメーター化したSQLの実行 |
| `infrastructure/webauthn/`、`infrastructure/security/` | WebAuthnライブラリとの型変換・検証、接続元とヘッダーからの表示情報の抽出 |
| `templates/`、`static/` | 画面ごとのHTML、公開用CSSとJavaScript |

## 起動と依存関係

Uvicornが `accounts.main:app` を読み込み、`create_app()` がFastAPI、各ルーター、Dishkaの非同期コンテナを組み立てる。各ライブラリの互換バージョン範囲は [pyproject.toml](../pyproject.toml) に記載し、開発・CI・配布に使うバージョンを [uv.lock](../uv.lock) で固定する。

- `config.py` は `pydantic-settings` で[環境変数](operations.md#環境変数)を読み取る。`.env` は読み込まない。設定の読み込み時に許可originを一度だけ絞り込み、CSRF検査とWebAuthn検証で同じ一覧を参照する。必須値に不備があれば値を伏せて項目名を報告する。`DATABASE_PASSWORD` は `SecretStr` で保持し、接続時にドライバーへ渡す。RP ID、origin、Cookie Domainのホスト名と相互の整合性は運用者が確認する。
- Dishkaの `Scope.APP` で設定、DB接続プール、各サービス、WebAuthnアダプター、期限切れ行の削除キューを共有する。サービスは利用者やリクエストごとの状態を保持しない。
- `FastapiProvider` と `setup_dishka` による [FastAPI連携](https://dishka.readthedocs.io/en/latest/integrations/fastapi.html) がHTTP要求ごとの `Scope.REQUEST` を管理する。ルートと認証処理は `@inject` と `FromDishka` でサービスを受け取る。CookieやHTTPヘッダーに応じた検査にはFastAPIの `Depends` を使う。
- FastAPIのlifespan開始時に `Database` を取得し、`asyncmy` でMariaDBに接続する。プールは1接続で開始し、上限は10接続、文字セットは `utf8mb4`、自動コミットは無効とする。[初期スキーマ](operations.md#db初期スキーマ)は別途手動で適用する。
- CLIはコマンド単位で非同期コンテナとスコープを開き、Webと共通のプロバイダーからサービスを取得する。Web、CLIともに終了時にコンテナを閉じる。

## HTTP認証と認可

`resolve_session` は保護対象へのリクエストごとに `__Secure-auth` から `SessionId` を復元する。受け付ける値は32バイトをパディングなしのBase64URLで表した正規形式の43文字に限る。`SessionService.authenticate()` は元の32バイトのSHA-256ハッシュとサーバー時刻でDBを検索し、`created_at <= now < expires_at` を満たすセッションからユーザーを特定する。有効期限はアクセスで延長しない。新規発行には `config.py` の定数 `SESSION_ABSOLUTE_TTL_SECONDS` を使う。旧設定で発行済みのセッションにも[DBに保存済みの期限](database.md#session)を使う。

| 対象 | 認証処理 | セッションが無効な場合 |
|---|---|---|
| `/login`、ログイン開始・完了API、`/static/` | セッション認証不要 | ログイン操作を開始できる |
| `/`、`/passkeys`、`/sessions` | `require_page_session` | Cookieを消去し、303で `/login` に案内する |
| 管理API | `require_session` | Cookieを消去し、401を返す |

ログインを含むすべてのPOST・DELETEでは、セッション照会に先立って `require_allowed_origin` を適用する。`Origin` ヘッダーが1つで、`WEBAUTHN_ORIGINS` に列挙した[許可origin](architecture.md#webauthn設定)のいずれかと完全一致することを要求する。検査に失敗した場合はCookieを変更せず403を返す。認証・登録の開始と完了には、本番のNginxで[送信元IPごとのレート制限](architecture.md#ログインパスキー登録試行のレート制限)も適用する。

Origin検証で拒否した場合は、ルートの定義パスと `origin_header_count` をWARNINGで記録する。件数が0ならヘッダー欠落、1なら許可一覧との不一致、2以上なら重複を示す。受信したOrigin値は記録しない。

セッション照会中のDBエラーではCookieを保持したまま500を返す。認証失敗の応答からcredentialの有無を区別できないようにする。エラー応答やログにはCookie値、challengeやWebAuthn応答の全文、DB接続情報、内部例外の詳細を含めない。

## 処理フローとトランザクション境界

サービスは処理単位でトランザクションを開始する。リポジトリは `Database.transaction()` がプールから借りた接続を使う。複数テーブルの更新を同時に確定する場合は同じ接続を共有する。正常終了時にコミットし、例外時はロールバックする。

### challengeの発行と一回消費

1. `ChallengeService.issue()` は照合用のUUIDv7と、暗号学的乱数32バイトのchallenge値を生成する。ログイン時は `ChallengeBinding.authentication()` でユーザーとセッションを未指定にする。登録時は `ChallengeBinding.registration(session)` で認証済みユーザーのIDとセッションIDのハッシュに紐付ける。
2. 挿入直前のサーバー時刻を起点に60秒の有効期限を設定し、MariaDBへの保存をコミットする。`WebAuthnService` は保存したchallenge値でoptionsを作成する。ブラウザーには照合用の `challenge_id` と `public_key` を返す。
3. 完了時は `ChallengeService.consume()` が主キーとクエリ発行直前のサーバー時刻による `created_at <= now < expires_at` を条件に [SELECT … FOR UPDATE](https://mariadb.com/kb/en/for-update/) で行をロックする。取得した行の処理種別、ユーザーID、セッションIDのハッシュが一致する場合だけ、同じ接続で行を削除してコミットする。
4. 削除を確定した要求だけがWebAuthnの応答検証に進む。同じchallengeを使う並行要求は、先行する削除の確定後に行を取得できない。応答が不正な場合や後続のDB更新が失敗した場合も使用済みとなり、再試行には新しいoptionsが必要になる。

### WebAuthn検証

認証と登録は共通の `PyWebAuthnAdapter` で、設定済みRP IDと許可されたoriginを使って[WebAuthnの検証条件](architecture.md#webauthn設定)を適用する。[py_webauthn](https://github.com/duo-labs/py_webauthn) 固有の型はアダプター内で扱い、同期の応答解析・検証は `asyncio.to_thread()` で実行する。検証結果は `VerifiedAuthentication` または `VerifiedRegistration` に変換し、検証失敗時は `None` を返す。

### ログイン

1. `WebAuthnService.authentication_options()` はユーザーを指定せずにdiscoverable credential向けの認証を開始する。
2. `AuthenticationService.verify()` はchallengeの消費を確定し、別のトランザクションでassertionのcredential IDに対応する行をロックする。ロック取得後の所有者、公開鍵、カウンター、バックアップ適格性を使って検証する。保存済みカウンターは `credential_current_sign_count` としてライブラリに渡す。
3. 成功時はロックを保持したまま、署名を検証した `backup_state` と `sign_count`、サーバー時刻の `last_used_at` を更新し、`SessionService.issue_in_transaction()` で新規セッションを保存する。利用情報の更新とセッション発行を同時にコミットした後、ルートが新しいIDをCookieに設定する。

### パスキー登録

1. `RegistrationService.options()` は認証済みのセッションからユーザーIDを取得し、DBから読み取ったユーザー名とともに登録optionsに使う。初回登録と復旧でも同じ経路を使う。
2. `RegistrationService.verify()` は `WebAuthnService` を通じてユーザーとセッションに紐付いたchallengeを消費する。その後、DBのロックを保持せずに登録応答を検証する。
3. 検証成功後、別のトランザクションでクエリ発行直前のサーバー時刻を使って期限条件を満たすセッション行をロックする。取得した行がリクエスト認証時のセッションと一致する場合にcredentialを保存する。credential IDが重複した場合は他の登録失敗と共通の応答を返す。秘密鍵は保存せず、任意の表示名は登録時のみ指定できる。

### パスキー一覧と削除

`CredentialService` は認証済みユーザーのパスキーだけを扱う。一覧では表示と削除に使う項目だけを取得する。削除時は本人のcredential行をID順に `SELECT … FOR UPDATE` でロックし、対象が含まれ、かつ2件以上ある場合だけ同一トランザクションで削除する。削除条件にはユーザーIDとcredential IDの両方を使う。並行要求でも最後の1件を残し、他人のIDと存在しないIDには同じ応答を返す。

### セッション発行・一覧・失効

- 発行時は `SessionId.generate()` で暗号学的乱数から新しいIDを作る。DBと `Session` にはハッシュを格納し、平文IDはオブジェクトの表示文字列から除外する。ブラウザー用のCookieと管理CLIの出力には `SessionId.encode()` を使う。
- ログイン完了時に `get_client_metadata()` が許可されたUser-Agent・UA-CHとASGIサーバーから渡された接続元IPを取得する。アプリで転送ヘッダーを直接解釈しない。これらの値は表示専用とする。
- 一覧には取得時点で有効な本人のセッションだけを返す。個別失効とログアウトでは `user_id` と `session_handle`、全件失効では `user_id` で削除対象を絞る。現在のセッションを失効させる操作では、DBの削除をコミットした後にCookieを消去する。

### 期限切れ行の削除

セッションまたはchallengeの発行をコミットした後に、同じ種類の期限切れ行の削除をキューに登録する。`GET /api/sessions` で一覧の取得に成功したときもセッションの削除処理を登録する。

`CleanupProvider` のワーカーは待機中の同じ処理をまとめ、HTTP応答とは独立して別トランザクションで[有効期限に達した行](database.md#期限切れ行の削除)を削除する。失敗時は固定の警告だけを記録し、残った行は次の削除処理の対象とする。通常終了時は登録済みの処理が完了してからDB接続プールを閉じる。有効期限は削除処理の成否にかかわらず毎回検証する。定期処理は設けない。

## 管理CLI

[管理CLI](operations.md#管理cli)の `create-user` と `status` は `UserService` でユーザーを作成・一覧表示する。`issue-session` は指定されたUUIDのユーザーが存在することを確認し、ログインと同じ `SessionService` で通常のセッションを発行する。ブラウザー由来の情報はすべて `NULL` とする。

監査用の標準エラーには実行者、対象ユーザーのUUID、操作名、発行時刻をJSONで記録する。セッションIDとそのハッシュは監査記録に含めない。平文IDは標準出力へ一度だけ表示する。

## 画面と静的ファイル

FastAPIは `templates/` のHTMLを返し、HTMLとログイン画面へのリダイレクトに `Cache-Control: no-store` を付ける。開発・テストではFastAPIの `StaticFiles` が `/static/` を配信する。本番ではアプリと同じビルドタグのCSS・JavaScriptをNginxから `/static/<BUILD_TAG>/` で直接配信する。

各画面は同一originの外部JavaScript、CSS、API接続をCSPで許可し、インラインスクリプト、`eval`、他ページからの埋め込みを禁止する。利用者の入力や端末情報は `textContent` で表示する。`api.js` は同一originのAPIにのみCookie付きのリクエストを送り、管理APIの401応答を受けた画面は `/login` へ移動する。

- `/login` ではボタンからWebAuthn認証を開始し、成功後に `/` へ移動する。トップページには2つの管理画面へのリンクを置く。ログインとパスキー追加はHTTPSのトップレベル文書でWebAuthnを呼び出し、検証はサーバーが行う。
- `/passkeys` ではパスキーの追加・削除後に一覧を再取得する。削除前に対象をダイアログで確認し、最後の1件の削除を拒否された場合は別のパスキーの登録と紛失時のCLI復旧を案内する。
- `GET /api/credentials` はAAGUIDを公開ディレクトリ外の `web/aaguid.json`（[配布元](https://github.com/passkeydeveloper/passkey-authenticator-aaguids/blob/22c5ac904d55fcc865192805042591748ba3a62c/aaguid.json)）と照合する。パスキー管理画面は対応する認証器名とダーク背景用のアイコンを表示する。画像データURIはこの画面のCSPだけで許可する。
- `/sessions` ではサーバーが取得時点で有効と判定した一覧を表示する。発行日時と絶対期限はUTCで示す。IP、User-Agent、UA-CHは本人確認に使えない参考情報であることを明記し、値がない項目は「未取得」と表示する。個別・全件失効はダイアログで確認する。現在のセッションを失効させるかログアウトした場合はログイン画面へ戻る。
