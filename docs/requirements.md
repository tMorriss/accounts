# 要件

## 目的と利用者

インターネットから利用できる個人用のアカウント管理基盤を提供する。当面は1人で利用するが、管理者はCLIで複数のユーザーを作成できる。各ユーザーが管理できるパスキーとセッションは自分のものに限る。一般ユーザー向けsignupは実装しない。

このサービス自身の認証方式はパスキーのみとする。パスワード、メールアドレス、ユーザーID入力によるログイン、外部IdPログインは対象外。

## 機能要件

### ログイン

- ログイン画面には認証を開始するボタンだけを表示する。ユーザーID入力欄は置かない。
- discoverable credentialによるWebAuthn認証を行い、ブラウザーのパスキー選択・確認UIにユーザー識別を委ねる。
- WebAuthn認証・登録challengeはMariaDBに保存し、発行から1分で失効させる。一回だけ使用できる。
- サーバー側でchallenge、origin、RP ID、署名、credentialの所有者を検証する。
- 成功ごとに新しい暗号学的乱数のセッションIDを発行し、既存IDを再利用しない。
- 認証失敗の詳細から、登録済みcredentialの有無などを第三者に漏らさない。試行をレート制限する。

### 初期登録と復旧

- 管理用CLIでユーザーを作成し、同CLIで対象ユーザーのUUIDを明示して通常のsession rowを発行する。sessionは通常と同じ30日絶対期限を持ち、DBにはsession IDのhashを保存する。
- CLIはsession IDを一度だけ標準出力し、アプリログへ出力しない。管理者はそのCookie値を対象ホストのブラウザーへ安全に設定し、認証済み管理画面から最初のcredentialを登録する。
- CLI発行sessionはWebAuthnを経由しない管理者専用の認証迂回手段であり、CLI実行権限を持つホスト管理者のみが使う。session発行を監査ログに記録するが、session IDは記録しない。
- signup、専用登録token、setupページ、誰でも使える初回登録モードは設けない。
- 全credentialを失った場合もCLIで通常sessionを発行し、認証済み画面からcredentialを追加する。

### パスキー管理

- 認証済み管理画面から、登録済みパスキーの一覧、追加、削除を行える。
- 複数のパスキーを登録できる。新しいパスキーの追加と削除には有効なログインセッションを要求する。
- credential登録時のWebAuthn challengeも他のchallengeと同じく発行から1分で失効し、一回だけ使用できる。
- UIから最後の1件を削除できない。最後のcredentialを失った場合はCLI復旧を使う。
- credentialの表示名は追加時に設定でき、登録後の変更機能は設けない。表示名は認証上の信頼情報として扱わない。

### セッション管理

- 認証済み管理画面で有効なセッションを一覧表示し、作成日時、有効期限、発行元IP、User-Agent、保存されたUA-CHを確認して、個別または全件を失効できる。
- 明示的なログアウトは現在のセッションをサーバー側で失効し、Cookieも消去する。
- Webログインと管理CLIが新規発行するセッションの有効期限は発行から30日後（2,592,000秒）に固定し、環境変数による変更は受け付けない。[アプリケーション設定](../src/accounts/config.py)を参照。旧設定で発行済みのセッションも含め、サーバーはDBに保存された `expires_at` を期限として判定する。無操作による期限切れは設けない。
- 新しいセッションの発行時と、セッション一覧の取得に成功したときに、期限切れsession rowの削除を登録する。別途の定期バッチは設けず、認証時に期限判定とDB行削除を分けて扱う。
- セッションCookie名は`__Secure-auth`とし、`Secure`、`HttpOnly`、`SameSite=Lax`、`Path=/`を付ける。
- `COOKIE_DOMAIN`環境変数が未設定ならhost-only cookieとして発行元ホストだけに送る。設定されていれば`Domain`属性にその値を設定し、対象の親ドメインとそのサブドメインに送る。
- `COOKIE_DOMAIN`にはアプリのホストと同じか、その親にあたるregistrable domainを指定する。`.com`や`.co.jp`などのTLD/Public Suffixは指定しない。RP ID、origin、cookie domainの整合性は運用者が設定時に確認し、アプリケーションはhost名の妥当性や相互の整合性を検証しない。
- DBにセッションIDそのものを保存せず、ハッシュを保存する。CookieにはセッションIDだけを入れる。
- WebAuthn login時のUser-Agent、受信したUA-CH（Full-Version-ListとPlatform-Versionを含む）、信頼済みproxyから得た発行元IPをsession rowに保存する。CLI発行sessionでは未取得値をNULLにする。
- User-AgentとUA-CHはクライアントが偽装可能な表示用メタデータとし、認証・認可には使わない。session rowが削除されるとき同時に削除する。

### 画面

- `/login`: 認証ボタンのみを表示する。
- `/` は認証後のトップページとし、各管理画面へのリンクを表示する。
- `/passkeys` でパスキーの一覧・追加・削除を行う。
- `/sessions` でセッションの一覧・失効とログアウトを行う。
- 認証・登録処理中のエラーは、秘密情報や内部構造を含まない利用者向けメッセージにする。

## 非機能要件

- 公開環境ではHTTPSを必須とする。ローカル開発ではRP IDが `localhost` で、許可originに `http://localhost:8000` を明示した場合に限り、このHTTP originをCSRF検査とWebAuthn検証の両方で許可する。WebAuthn RP IDと許可originを明示設定し、Hostヘッダーから推測しない。
- DB接続、HTTP処理などのI/Oは非同期対応ライブラリを使う。暗号処理やWebAuthnライブラリが同期専用の場合はイベントループを長時間ブロックしない。
- DBはMariaDBとする。アプリケーションはPodman上で動作する。
- 時刻はUnix timeの秒単位、UTC基準の整数値で保存する。
- credential秘密鍵はサーバーへ保存しない。サーバーにはcredential IDと公開鍵等の検証情報のみを保存する。
- 秘密の設定値は環境変数から受け取る。実値をソース、設定例、ログ、イメージに含めない。
- challengeはMariaDBに保存するため、challenge状態はアプリ再起動後も有効期限内であれば共有される。

## セッション期限の根拠

新規発行するセッションの絶対期限は30日とし、これはNIST SP 800-63B-4のAAL1向け推奨（全体再認証期限は30日以内が望ましい）を基準にしている。同規格ではAAL1の無操作期限は必須ではないため、本システムでも設定しない。本システムがNIST AAL1適合を主張するものではなく、30日はこの個人用アプリのセッション期限を決める際の参考値である。

参考: [OWASP Session Management Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)、[NIST SP 800-63B-4, Reauthentication](https://pages.nist.gov/800-63-4/sp800-63b.html)
