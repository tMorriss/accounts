# アプリケーションコード設計

## 目的と適用範囲

この文書は`docs/architecture.md`のシステム構成・セキュリティ方針を、Pythonアプリケーション内のモジュール境界、依存方向、リクエスト処理、トランザクションに落とし込む。既存の要件・DB・API仕様を実装可能なコード構造へ整理するもので、新しい認証動作やAPI契約を追加するものではない。

実装時の依存バージョンとドライバー選定は、各実装PRで公式資料・保守状況・互換性を確認して固定する。WebAuthn処理には`py_webauthn`を使い、DIコンテナにはDishkaを使う。フレームワークとDBは、それぞれ既定のFastAPIとMariaDBを使う。

## アーキテクチャ方針

- FastAPI routeはHTTP入出力、認証依存の適用、アプリケーションサービス呼び出しに限定する。
- オブジェクトの生成とライフサイクル管理にはDishkaを使う。FastAPIの`Depends`はCookie・request header等のHTTP文脈を扱う依存に使い、service/repositoryを独自に組み立てない。
- 認証・登録・失効などの処理順序とユースケースはapplication層に置く。
- challengeの期限・一回消費、sessionの絶対期限、最後のcredentialを削除しない規則など、認証上の不変条件はサービスとDBクエリ/トランザクションの両方で守る。
- MariaDB、`py_webauthn`、Cookie、proxy headerなど外部仕様との接点はinfrastructureまたはweb境界に閉じる。
- DB I/Oはasync対応のrepositoryを使う。同期専用のWebAuthn検証はevent loopを塞がない実行境界に隔離する。
- 依存方向は`web / cli → application → domain`とし、`infrastructure`はapplication/domainのportを実装する。domain/applicationからFastAPI、MariaDB driver、`py_webauthn`の具体型を参照しない。
- 4つの業務テーブル以外に認証状態を保存する独自テーブルやプロセス内永続状態を作らない。credential登録のrate limitの状態保存先など、現行仕様で未確定のものは先に仕様を決める。

## パッケージ構成案

```text
src/accounts/
  __init__.py
  main.py                         # create_app、Dishka containerとrouterの登録
  config.py                       # 環境設定・起動時検証
  lifespan.py                     # DB pool等の生成と終了
  domain/
    models.py                     # User、Credential、Session、Challengeの内部表現
    session_id.py                 # SessionIdの生成・Base64URL変換・hash
    errors.py                     # ユースケース上の例外
    policies.py                   # 固定期限等の純粋な規則
  application/
    ports.py                      # repository、transaction、WebAuthn等のinterface
    services/
      authentication.py           # discoverable login options/verify
      registration.py             # credential options/verify
      credentials.py              # 一覧・削除
      sessions.py                 # session発行・認可・失効・一覧
      users.py                    # CLI用user作成・状態取得
    dto.py                        # web/CLIとの間で使う内部入出力型
  web/
    dependencies.py               # Cookie等のHTTP文脈からuser/sessionを解決
    errors.py                     # 安全なHTTPエラー変換
    routes/
      pages.py                    # /login、/、/passkeys、/sessions
      authentication.py           # /api/authentication/*
      credentials.py              # /api/credentials/*
      sessions.py                 # /api/sessions、/api/logout
    security/
      cookies.py                  # __Secure-auth発行・消去
      csrf.py                     # 状態変更要求のOrigin検証
      headers.py                  # Accept-CH等の応答header
    schemas.py                    # API request/response schema
  cli/
    main.py                       # 管理CLI entry point
    commands.py                   # user/session/status command
  infrastructure/
    database.py                   # async engine/poolとtransaction管理
    di.py                         # Dishka providersとcontainer構築
    repositories/
      users.py
      credentials.py
      sessions.py
      challenges.py
    webauthn/
      py_webauthn_adapter.py       # py_webauthn型との変換・検証
    security/
      client_metadata.py          # UA/UA-CH/IPのallowlist抽出
    logging.py                    # secretを除外した構造化logging
  templates/
  static/

database/
  initial_schema.sql              # 初回作成用のMariaDBスキーマ
```

これは責務の境界をレビューするための配置案である。実装時に小規模なモジュール統合は許容するが、依存方向とセキュリティ境界を崩さず、将来機能のためだけの抽象化を増やさない。

## モジュールの責務

### Composition root、Dishka、設定

`main.py`はFastAPI appとDishka async container、routerを組み立てるcomposition rootにする。アプリケーション独自のDishka `Provider`は`infrastructure/di.py`に集め、設定、application service、repository、DB資源の依存関係を一か所で結ぶ。domain/application層はDishka APIをimportせず、containerの詳細を知らない。

Dishka `APP` scopeには設定、DB engine/pool等のアプリケーション寿命資源を置く。HTTP要求ではDishkaのFastAPI integrationが`REQUEST` scopeを管理し、repositoryやrequestに閉じるDB session等を提供する。transactionはHTTP要求全体に暗黙に結び付けず、serviceがユースケースの原子性を明示する。scopeは短命なobjectが長命なobjectを保持しないよう設定する。

FastAPI handlerはDishkaの`FromDishka`と`@inject`（または同integrationのroute機能）でserviceを受け取る。CookieやheaderなどFastAPI固有の値を読む認証dependencyは`web/dependencies.py`に置き、必要なserviceはDishkaから注入する。DishkaのFastAPI integrationにある`FastapiProvider`、`setup_dishka`、scope終了時のcontainer closeを使ってrequest/applicationの寿命を接続する。CLIは同じprovider定義からasync containerを構築し、各commandの実行中に短命scopeを開いて同じapplication serviceを解決する。

`lifespan.py`でcontainerとDB pool等の資源を起動・終了する。設定は`config.py`が環境から読み、必須値とsession TTLを検証する。RP ID、origin、任意の`COOKIE_DOMAIN`のhost名や相互の整合性はアプリケーションで検証せず、運用者が設定時に確認する。設定オブジェクトやDB接続情報をログへ出さない。

### Web境界

route handlerはJSON/schemaの検証、web固有の認証依存、application serviceの呼び出し、HTTP status/header/cookieへの変換を担当する。SQL、challenge消費、credential所有権判定、WebAuthnの直接呼び出しをrouteに書かない。

`dependencies.py`はCookieから`SessionId`を復元し、Dishkaから注入された`SessionService`に渡す。サービスがIDをhash化し、repositoryのSQLで有効期限を満たすsessionを取得してuserを解決する。各認証済みAPIで同じ認可経路を使う。状態を変更するCookie認証要求には共通の厳密なOrigin検証を適用する。エラー変換は内部例外やDB情報をHTTP応答に露出させず、ログにも秘密値を含めない。

### Application/domain

serviceは1ユースケースの手順とtransaction境界を持つ。DB操作はport越しに行う。domain modelはDB rowや外部ライブラリ型をそのまま公開せず、session ID、session hash、credential ID、時刻などを明示して扱う。認証の成功/失敗理由のうち、外部へ返す詳細を限定する。

repository interfaceはasyncメソッドとし、永続化の都合をserviceへ漏らさない。複数repositoryをまたぐ原子的処理はUnit of Workまたはtransaction scopeでまとめる。transaction境界の一覧は後述のフローに従う。

### Infrastructure

database moduleはasync接続pool、接続終了、transaction contextを管理する。各repositoryは1つの業務テーブルを中心に永続化し、パラメータ化SQL/ORMを使う。初期スキーマはMariaDBクライアントから明示適用し、アプリ起動時にDDLを実行しない。既存DBの変更は適用SQLと運用・復旧手順を明記して手動実行する。

`py_webauthn_adapter.py`だけが`py_webauthn`のoption/credential型を知る。application serviceへは内部DTOと正規化された検証結果を返し、例外詳細をそのまま上位へ渡さない。ライブラリの公開関数が同期処理である場合、同期検証をworker thread等へ隔離する方式を実装時に確認し、I/Oを同期化しない。

`domain/session_id.py`の`SessionId`は、生の32 byteを保持する値オブジェクト。`generate()`でCSPRNGから新しいIDを作り、`encode()`でCookieやCLIに渡すpaddingなしBase64URL文字列に変換する。Cookie認証では`from_encoded()`で正規形式を検証して復元する。どちらの経路でも`hash()`は生の32 byteからSHA-256 hashを作る。Dishkaの`Scope.APP`は生成・復元の入口となる`SessionId`のクラスを提供する。発行後の`Session`とDBにはhashを格納し、平文IDを保持する`SessionId`はオブジェクトの表示文字列に生値を含めない。

`client_metadata.py`は許可されたUser-Agent/UA-CH headerと信頼できる接続情報からsession作成時の表示用metadataを抽出する。転送headerの信頼proxy設定を一元化し、metadataを認証・認可へ渡さない。

### CLI

CLIは同じDishka provider群からapplication service、repository、transaction管理を解決し、独自のsession発行実装を持たない。session IDを表示するコマンドは標準出力へ一度だけ書き、loggerを通さない。監査記録はsession発行イベント、操作者、user、時刻を記録するが、session ID/hashを含めない。手動のDB初期化とアプリの通常起動を混同しない。

## 主要処理フローとtransaction境界

### ログイン

1. authentication options routeがserviceを呼ぶ。
2. serviceが認証用challengeを保存・commitし、期限切れchallengeの掃除をアプリケーションのキューに登録する。
3. serviceが`py_webauthn_adapter`でdiscoverable credential向けoptionsを生成し、options DTOを返す。routeがchallenge値を含むoptionsとopaqueなchallenge IDをブラウザーへ返す。
4. verify routeはassertionとchallenge IDをserviceへ渡す。repositoryは期限条件付きのSQLでchallenge rowをロックして返し、serviceはceremony・user/sessionの紐付けを確認して削除をcommitする。
5. challenge消費のトランザクションがcommitした後、別のトランザクションを開始する。assertionのcredential IDで対象行を`SELECT ... FOR UPDATE`で取得し、その行の所有者・公開鍵・カウンター・バックアップ適格性を使ってWebAuthn応答を検証する。
6. 検証成功時はcredentialの行ロックを保持したまま、同じトランザクションでカウンターを含む利用情報を更新し、`issue_in_transaction()`で新規session hashを保存する。同じcredentialを使う並行要求はロック取得後に最新の情報で検証する。
7. 認証成功処理はcommit後に期限切れsessionの掃除を登録し、routeがsession ID平文をCookieへ設定する。応答は削除完了を待たない。WebAuthn失敗の詳細やcredential有無は応答から区別できない。

> 一回使用はchallenge rowの削除を消費として扱う。削除をcommitした要求だけが暗号検証に進む。検証や後続のDB更新が失敗しても、消費は確定済みなので新しいoptionsを取得して再試行する。具体的なSQLと分離レベルは「計画PR 06のchallenge永続化」を参照。

### credential登録

1. 認証済みsession dependencyが有効なuserとsession hashを解決する。
2. options serviceはuser IDとsession hashに紐付けた新challengeを保存・commitし、掃除をアプリケーションのキューに登録する。
3. verify serviceは期限条件付きSQLでchallenge rowをロックし、ceremony・user/sessionの紐付けを確認して削除をcommitする。その後、DB lock外で`py_webauthn`により登録応答を検証する。
4. 検証成功後、別のtransactionで期限条件付きSQLによりsession rowをロックし、認証時のsessionと一致することを確認してからcredential insertを確定する。credential IDの重複は安全な一般化エラーにする。
5. credential秘密鍵は保存しない。追加時に指定された表示名だけを保存し、更新APIを作らない。

### credential削除

`CredentialService`は、認証済みセッションのuser IDを使って一覧・削除を行う。一覧は表示用の項目だけをDBから取得する。

削除時は対象ユーザーのcredential IDを同じ順序で `SELECT ... FOR UPDATE` し、所有と件数を確認する。対象行があり2件以上ある場合に限り、同一トランザクションでuser IDとcredential IDを条件に削除する。並行する削除はロックを待ち、先行処理の確定後の状態で件数を判定する。所有者の異なるcredential IDと存在しないIDは共通の応答を返す。

### sessionとログアウト

session認可は各requestでCookie IDをhash化し、SQLで期限内のsessionを取得する。新規session発行では保存をcommitした後、別transactionで期限切れrowを削除する。session一覧の取得時はサーバー時刻を基準にSQLで有効rowを絞り、画面はAPIが返した取得時点の一覧を表示する。個別/全件失効とlogoutはDBを更新する。全件失効・logoutと、現在sessionの個別失効では、削除のcommit後にrouteがCookieを消去する。`GET /api/sessions` は一覧の取得に成功した後に `SessionService.schedule_cleanup()` で同じ掃除を登録する。掃除の完了は待たず、定期処理も設けない。

## HTTP routeとservice対応

| Route | 主なservice | 境界上の注意 |
|---|---|---|
| `GET /login` | なし | 認証ボタンだけの画面 |
| `POST /api/authentication/options` | authentication | options commit後に応答 |
| `POST /api/authentication/verify` | authentication, sessions | 一般化エラー、新session発行 |
| `GET /` | 認証dependency | 管理画面へのリンク |
| `GET /passkeys` | 認証dependency | パスキー管理画面 |
| `GET /sessions` | 認証dependency | セッション管理画面 |
| `POST /api/credentials/options` | registration | 認証済sessionとchallenge紐付け |
| `POST /api/credentials/verify` | registration | challenge消費を検証前に確定 |
| `GET /api/credentials` | credentials | 自分のcredentialのみ |
| `DELETE /api/credentials/{credential_id}` | credentials | 最後のcredentialを残す |
| `GET /api/sessions` | sessions | 有効sessionと表示用metadataのみ |
| `DELETE /api/sessions/{session_handle}` | sessions | 自分の行に限定 |
| `DELETE /api/sessions` | sessions | 全件失効後Cookie消去 |
| `POST /api/logout` | sessions | 現在session失効とCookie消去 |

正確なschema、status code、error codeは`docs/api.md`と実装時OpenAPIを一致させる。route名やresponse fieldの追加・変更を設計書だけで確定しない。

## フロントエンド境界

サーバーは`/login`と認証後の管理画面、および同一originのJSON APIを配信する。画面はWebAuthn browser APIを開始し、challenge IDと応答をAPIへ送るが、認証成否や公開鍵検証を判断しない。CSRF対策としてAPI側で送信元のOriginを検査する。HTMLへ表示するcredential名、User-Agent等はescapeする。

画面実装に大きなSPA frameworkが必要な要件は現時点でない。静的HTMLと最小のJavaScriptを第一候補とし、依存追加が必要ならPR内に理由を記す。CSPはWebAuthnと選択したasset方式を許しつつ、不要なinline/evalを避ける。

トップページと各管理画面のルーターには `require_page_session`、管理APIのルーターには `require_session` を共通依存に設定する。どちらも `resolve_session` で有効なsessionを確認する。`/login`、ログイン開始・完了API、`/static/` はセッション認証なしで提供する。

トップページと各管理画面は、認証に成功すると `src/accounts/templates/` のHTMLを返す。認証できない場合はCookieを消去し、`303 See Other` で `/login` へ案内する。HTMLとリダイレクトには `Cache-Control: no-store` を付ける。ログイン成功後に開く `/` は、`/passkeys` と `/sessions` へのリンクを表示する。ユーザー提供の表示項目はHTML側でエスケープするか、JavaScriptで `textContent` に設定する。

公開用CSSやJavaScriptは `src/accounts/static/` に置き、画面は同一originの `/static/` を参照する。開発・テストではFastAPIの `StaticFiles` で配信する。本番ではNginxから直接配信する。管理画面と利用者ごとのデータはFastAPIの認証済みルートから提供する。

`GET /api/credentials` は各パスキーのAAGUIDを、サーバーに同梱した [AAGUID一覧](https://github.com/passkeydeveloper/passkey-authenticator-aaguids/blob/22c5ac904d55fcc865192805042591748ba3a62c/aaguid.json) と照合し、対応する認証器名とダーク背景用のアイコンを返す。AAGUID一覧のJSONは公開用の静的ファイルディレクトリの外に配置する。管理画面はAPI応答から認証器名とアイコンを表示する。

画面のCSPは同一originの外部JavaScript、CSS、API接続を許可し、インラインスクリプト、`eval`、他ページからの埋め込みを禁止する。パスキー管理画面のCSPでは、認証器アイコン用の画像データURIも許可する。ログインとパスキー追加はHTTPSのトップレベル文書でWebAuthnを呼び出し、同一originのAPIへ `fetch()` する。管理画面は追加・削除の確定後に一覧を再取得し、管理APIの401応答では `/login` へ案内する。

Dishka integrationの使い方と利用APIは[公式FastAPI integration資料](https://dishka.readthedocs.io/en/latest/integrations/fastapi.html)を参照する。導入時にFastAPI/Pythonとの互換バージョンを確認して固定する。

### PR 01の起動構成

`src/accounts/main.py`の`create_app`が設定を読み、`make_async_container`でasync containerを作り、`setup_dishka`でFastAPIへ接続する。設定は`ApplicationProvider`から`Scope.APP`で提供する。`FastapiProvider`を登録し、HTTP要求ごとの`Scope.REQUEST`はDishkaのFastAPI integrationに管理させる。現時点でREQUEST scopeの業務依存はまだ登録しない。アプリケーションlifespan終了時に同じcontainerをasyncでcloseする。

設定は`pydantic-settings`で`docs/operations.md`に定義された環境変数だけを読む。必須値の欠落・形式エラーは環境変数名のみを報告し、Pydanticの例外本文や入力値をそのまま表示しない。`.env`ファイルは読み込まない。`DATABASE_PASSWORD`は`SecretStr`として扱う。

直接依存は`pyproject.toml`で互換バージョン範囲を宣言し、`uv.lock`で開発・CI・配布時に使用する解決バージョンを固定する。FastAPIはHTTP framework、Dishkaは設計で決めたscope付きDI、`pydantic-settings`は環境変数の型検証、UvicornはASGI開発サーバーとして採用する。PR 01、02ではDB driver/ORMやWebAuthn libraryを追加しない。

### PR 04のMariaDB接続pool

`asyncmy`をasync MariaDB driverとして使い、依存バージョンを固定する。`DatabaseProvider`はDishkaの`Scope.APP`で`Database`を提供する。アプリlifespan開始時に`Database`を解決してDB接続を確立し、container終了時にpoolを閉じる。DB passwordは接続生成時だけdriverへ渡し、接続文字列や設定値をログへ出さない。poolは`utf8mb4`、自動commit無効を既定にする。起動時DDLは実行しない。

接続poolは`infrastructure/database.py`の内部に閉じる。DB操作では`async with database.transaction()`で接続を借り、ブロックの正常終了時にcommit、例外時にrollbackする。repository/serviceはユースケース単位でtransaction境界を作り、借りた接続はそのブロック内で使う。

### PR 05のsession永続化と共通HTTP依存

`SessionService`は新規sessionの発行・認可・失効をまとめる。発行時は新規行を保存・commitしてから、別のトランザクションで`expires_at <= now`の行を削除する。認可は一意のsession hashとserviceから渡す`now`で行を取得し、SQLの`created_at <= %s`と`expires_at > %s`で有効期限を判定する。取得した`user_id`は外部キーで参照整合性を保証する。個別失効は`user_id`と`session_handle`、全件失効は`user_id`で削除対象を絞る。

`require_session`は有効なCookieからsessionを解決し、認証できなければ共通の401応答でCookieを消去する。状態変更routeには`require_allowed_origin`を適用する。`Origin`ヘッダーが一つあり、`WEBAUTHN_ORIGINS`のHTTPS originと完全一致する場合に通し、それ以外は403を返す。別originのブラウザーコードからCookie付きの`fetch()`を利用する場合は、CORS設定も必要になる。

セッション発行に渡すメタデータは、許可されたヘッダーとASGIサーバーから取得した接続元IPに限る。DB列に収まるヘッダーは受信値をそのまま保存し、列長を超える値やIPに変換できない接続元は`NULL`にする。

### 計画PR 06のchallenge永続化

呼び出し側は発行・消費のたびに、`ChallengeBinding.authentication()` または `ChallengeBinding.registration(session)` で処理の種類を明示する。登録用の紐付けには認証済みsessionが必須となる。

`ChallengeService`は照合用UUIDv7と暗号学的乱数32 byteを生成する。認証用はuser/sessionの両方を`NULL`とし、登録用は認証済みsessionからuser IDとsession hashを取る。発行時は新規行を`INSERT`してcommitした後、別のトランザクションで`DELETE FROM challenge WHERE expires_at <= %s`を実行する。有効期間の起点はINSERT直前のサーバー時刻とする。

session・challenge発行サービスは期限切れ行の削除完了を待たず、発行のcommit後に掃除を登録して結果を返す。Dishkaの`APP` scopeがサービスと掃除用のキューを提供する。ワーカーはHTTP応答やリクエストscopeの終了と独立して、キューに入った掃除を順に実行する。同じ種類の掃除が待機中なら登録をまとめる。管理CLIとWebアプリは通常終了時に、登録済みの掃除を完了してからDB接続poolを閉じる。掃除に失敗した場合は秘密値を含まない固定の警告を記録する。取り残した期限切れ行は後続の発行時に再度掃除の対象となる。期限切れsessionの掃除は一覧取得の成功時にも登録する。

WebAuthn応答の検証前にInnoDBの明示トランザクション内でserviceから渡す`now`を使った期限条件`created_at <= %s`、`expires_at > %s`付きの主キー`SELECT … FOR UPDATE`を実行する。SQLが返したchallengeのceremony、user ID、session hashをサービスが確認し、一致した行を同じ接続で主キー指定の`DELETE`により消費する。並行要求はロックを待ち、先行要求が削除をcommitした後のlocking readでは行が取得できない。期限判定に使う`now`はロック待ちより前に取得されるため、待機中に期限を過ぎる場合がある。`consume()`は削除のcommit後にchallengeを返す。WebAuthn応答の検証と後続のDB更新はこのトランザクションの終了後に行う。異なるceremonyや紐付けを持つ行は削除しない。[MariaDBのFOR UPDATE](https://mariadb.com/kb/en/for-update/)

### 計画PR 07のWebAuthn検証境界

2026年12月19日に公式README、v3.1.0の実装とリリース履歴、PyPIの配布情報を確認した。2026年9月25日の3.0.1に続き、2026年12月18日に3.1.0が公開されている。上流はPython 3.10以上をサポートする。確認済みの3.1.0を下限とする互換範囲`webauthn>=3.1.0,<4`を宣言し、解決した3.1.0を`uv.lock`で固定する。[公式README](https://github.com/duo-labs/py_webauthn/tree/v3.1.0#readme)・[公式リリース](https://github.com/duo-labs/py_webauthn/releases/tag/v3.1.0)・[PyPI](https://pypi.org/project/webauthn/3.1.0/)

認証と登録で共有するアダプターに、同じ設定済みRP IDとHTTPS origin一覧を渡す。同期の応答解析と検証は`asyncio.to_thread()`で実行する。options生成はDBへ保存済みのnonceを使い、ブラウザーには照合用のchallenge IDとWebAuthn optionsを返す。登録optionsのアカウント情報は認証済みsessionとサーバー側のユーザー情報から作る。登録応答の返却値は保存用の公開鍵等に限定する。送信された応答やライブラリ例外の詳細はログへ出さない。

認証ではcredential IDでロックした行から所有者・公開鍵・最新の保存済みカウンターを取得する。保存済みカウンターをライブラリの`credential_current_sign_count`に渡す。カウンター値は署名の対象に含まれ、検証済みの値を呼び出し側へ返す。

ログインでは`AuthenticationService`が消費済みのchallenge値を`WebAuthnService`に渡す。`WebAuthnService`は呼び出し側のトランザクションでロックしたcredentialを使って応答を検証し、署名検証済みの`backup_state`や`sign_count`を返す。ログインと登録それぞれのトランザクション境界は[ログイン](#ログイン)と[credential登録](#credential登録)を参照する。

## 仕様上の未決定事項

次は既存仕様から一意に決まらないため、実装時に安全な具体策を選んで根拠を記録するか、重要な外部挙動を固定する必要があれば該当仕様文書を先に更新する。

- MariaDBの採用バージョンとPython async driver/ORMの組合せ
- APIの最終status code、error code、request/response schema
- user名の正規化・重複時のCLI動作
- proxyの信頼CIDRと転送headerの設定方法

上記の判断で固定要件や重要な認証動作を変える必要が生じたら、この設計書だけを書き換えず、先にrequirements/architecture/database/APIの該当仕様を更新する。
