# 実装計画（1 PR・1チャット）

この計画は、リポジトリの`README.md`、`docs/requirements.md`、`docs/architecture.md`、`docs/application-architecture.md`、`docs/database.md`、`docs/api.md`、`docs/operations.md`および`AGENTS.md`を前提に、レビュー負荷とAIが一度に扱うコンテキストを小さく保つためのPR分割を定める。各PRは独立したチャットで実装し、記載された依存PRが取り込まれてから開始する。

MariaDB接続基盤を実装時のPR 04として先行したため、以下の計画上のPR 04（session永続化・認可）は、READMEと設計書のPR 05にあたる。

## 全PR共通の指示

各PRのチャットでは、まずこのファイルの共通指示と対象PRの指示を読み、仕様資料と`AGENTS.md`を確認する。依存PRの成果物と作業ツリーも確認してから変更する。

- 対象PRに書かれた範囲だけを変更する。無関係な整理、先行PRの再設計、将来機能の追加をしない。
- 会話、PRタイトル・本文・コメント、ソース内コメントは日本語にする。API名・識別子・固有名詞は原語を保つ。
- 固定要件を変えない。signup、ユーザーID入力ログイン、Cookieへのsession ID以外の情報格納、サーバーへの秘密鍵保存、無操作期限、定期cleanup/Event Schedulerを追加しない。
- 仕様にない重要な認証・認可・セッション動作を推測で決めない。曖昧さや矛盾を見つけたら、実装を止めて該当仕様文書を更新する小さな先行PRを作り、その後に対象PRを続ける。小さな実装選択で安全性や外部動作に影響しない場合は、根拠と選択をPR説明に記録する。
- 依存ライブラリを追加・更新するPRでは、実装時点の公式仕様とメンテナンス状況を調べ、互換性を確認してバージョンを固定する。秘密値を含む設定・ログ・サンプルを追加しない。
- 初期DBスキーマは`database/initial_schema.sql`で作成する。既存DBの変更は適用SQLと運用・復旧手順をレビュー可能な形で追加し、外部キー、制約、index、可能なトランザクション境界を仕様に合わせる。
- ユーザー向けエラーを一般化し、秘密値・Cookie・平文session ID・challenge/assertion全体・DB接続文字列をログやエラーに出さない。
- PR本文には目的、変更範囲、仕様上の判断、手動確認内容、残る制約を簡潔に記す。差分が対象PRの範囲を超えた場合はさらに分割する。
- この計画だけを理由にPRを作成・公開・マージしない。各チャットはレビュー可能な変更とPR説明を用意する。

## 依存順

```text
PR 00 コードレベル設計
  └─ PR 01 基盤
      └─ PR 02 DBスキーマ
          ├─ PR 03 設定・暗号/ Cookie基礎
          │   └─ PR 04 session永続化・認可
          │       ├─ PR 05 管理CLI
          │       └─ PR 10 認証後画面の共通骨格
          └─ PR 06 challenge永続化
              └─ PR 07 WebAuthn基礎
                  ├─ PR 08 ログインAPI
                  └─ PR 09 credential追加API
                      └─ PR 11 credential管理API

PR 08 + PR 09 + PR 10 + PR 11
  └─ PR 12 ログイン・credential管理画面

PR 04 + PR 10
  └─ PR 13 session管理API・ログアウト
      └─ PR 14 session管理画面

PR 08〜14
  └─ PR 15 配布・運用構成
```

PR 10は認可済みの空の管理画面シェルと共通フロントエンド基盤だけを作る。PR 12で `/` を各管理画面へのリンクを置くトップページとし、`/passkeys` にパスキー管理を実装する。`/sessions` は準備中の案内を表示し、PR 14でセッション管理操作を追加する。開発・テストではFastAPIが `/static/` を配信し、本番でのNginxによる直接配信はPR 15で整備する。

---

## PR 00: アプリケーションコード設計の確定

**依存**: なし

**チャットに貼る指示**

> `plan.md`の共通指示と既存の必読仕様を確認し、アプリケーションコードレベルの構造を設計してください。`docs/application-architecture.md`を中心に、層の責務と依存方向、Dishkaのscope/provider構成、パッケージ構成、WebAuthn/DB/CLIの境界、ユースケースのtransaction境界、仕様上の未決定事項をレビューしてください。既存のセキュリティ・DB/API要件と矛盾があれば、実装に都合よく仕様を変えず、該当仕様と設計文書を整合させてください。必要な文書修正とREADMEのリンク更新に限定し、アプリケーションコードや依存ライブラリを追加しないでください。特にDishka採用、`py_webauthn`採用とchallenge一回消費の競合制御に関する設計を明確にしてください。レビュー可能な日本語PR説明案を用意してください。

**完了条件**: コード着手前に、実装者がモジュール境界・データの流れ・transaction責任を把握でき、未確定事項と仕様変更が必要な論点を識別できる。

---

## PR 01: Pythonアプリケーション基盤と設定読込

**チャットに貼る指示**

> リポジトリの`plan.md`共通指示と必読仕様を確認し、PR 01だけを実装してください。FastAPIアプリの最小起動構成、Dishka async containerとアプリケーションライフサイクル、設定読込、依存関係の固定方法、ローカル起動に必要な非秘密の開発手順を整えてください。DishkaのFastAPI integrationを公式資料で確認し、APP/REQUEST scopeの責務を設計書に合わせて接続してください。まだ認証API、DBスキーマ、画面機能は作らないでください。追加する主要依存は公式資料とメンテナンス状況を確認して固定し、採用理由を記録してください。環境設定名と妥当性検査は`docs/operations.md`の範囲に限り、秘密値をリポジトリへ入れないでください。PR説明を日本語で用意してください。

**完了条件**: アプリの起動入口と設定境界が明確で、秘密値なしに設定不足を安全に検知できる。認証機能や勝手な設定項目を先取りしない。

## PR 02: 4テーブルの初期DBスキーマ

**依存**: PR 01

**チャットに貼る指示**

> 共通指示と必読仕様を確認し、PR 02だけを実装してください。`database/initial_schema.sql`を追加し、MariaDB向けに仕様どおり`user`、`credential`、`session`、`challenge`の4テーブルを作ってください。型、UNIQUE、外部キー、index、NULL制約、Unix秒、UUID BINARY(16)、session hash、credential公開情報を確認してください。テーブル名やMariaDB互換性に関する具体的なDDL判断は根拠を記録し、仕様にない列や認証状態を追加しないでください。空のDBへの適用手順と、既存DBに再実行しない注意を文書化してください。migration管理frameworkや自動downgradeは追加しないでください。

**完了条件**: 新規DBを単一SQLファイルから初期化でき、4テーブル以外の業務テーブルや秘密鍵格納列、migration管理frameworkがない。

## PR 03: 構成検証とsession ID/Cookie基礎

**依存**: PR 02

**チャットに貼る指示**

> 共通指示と必読仕様を確認し、PR 03だけを実装してください。必須構成値とsession TTLを読み込み、`WEBAUTHN_RP_ID`、`WEBAUTHN_ORIGINS`、`COOKIE_DOMAIN`のhost名や相互の整合性は検証しないでください。`WEBAUTHN_ORIGINS`はカンマ区切りの複数許可originとして読み込みます。session IDのCSPRNG生成・base64url表現・SHA-256保存用hash、`__Secure-auth`の発行/消去属性を実装してください。Cookieにはsession ID以外を含めず、Domain未指定はhost-onlyにしてください。WebAuthnの許可originは明示設定し、Hostから推定しないでください。認証基盤コードにはUTを追加し、`accounts`全体の分岐カバレッジを100%にしてください。DB処理やHTTP routeはまだ実装しないでください。

**完了条件**: Cookie属性とsession ID変換が一か所に集約され、必須値やsession TTLの誤りを秘密値なしで検知できる。RP ID・origin・cookie domainのhost名検証はアプリケーションに含めない。UTを追加し、`accounts`の分岐カバレッジ100%をCIで強制する。

## PR 04: sessionリポジトリと認証依存

**依存**: PR 03

**チャットに貼る指示**

> 共通指示と必読仕様を確認し、PR 04だけを実装してください。MariaDBへのasyncなsession発行・hash検索・期限検証・個別失効・全件失効を実装し、認証済みHTTP処理で使う共通認可依存を用意してください。期限判定は毎回サーバー側で`created_at`/`expires_at`を検証し、`expires_at <= now`を無効にしてください。通常のsession発行時は新規rowの保存をcommitしてから、別トランザクションで期限切れrowを削除します。無操作期限、アクセスごとの延長、期限切れrowの定期掃除を実装しないでください。接続元IPは直接接続か明示的に信頼したproxyだけから得て、UA/UA-CHは認可に使わないでください。

**完了条件**: DBにはhashのみが保存され、認証共通処理が期限切れ・失効済みCookieを拒否する。状態変更APIが使う共通CSRF依存で、送信元のOriginを`WEBAUTHN_ORIGINS`のHTTPS originと完全一致で検証する。

**指示への補足**: 状態変更APIが共有するCSRF依存として、architecture仕様で許容されている厳密なOrigin検証を用意する。接続元IPは直接接続か明示的に信頼したproxyだけから取得する。

## PR 05: 管理CLIのuser作成・session発行

**依存**: PR 04

**チャットに貼る指示**

> 共通指示と必読仕様を確認し、PR 05だけを実装してください。user作成（複数対応、同名は拒否）、UUID指定による通常session発行、ユーザー一覧表示を行う管理CLIを追加してください。session発行はPR 04の通常session発行経路を共有し、session IDを標準出力へ一度だけ表示してファイルやログへ保存しないでください。監査記録は実行者・対象・操作・時刻を記録し、session IDやhashは記録しないでください。破壊的操作があればこのPRに含めず、別途仕様を確認してください。CLI利用・初回credential登録手順を既存運用文書に追記してください。

**完了条件**: signupやsetup tokenなしで初期登録・復旧のsessionを発行でき、出力以外に平文IDが残らない。

## PR 06: challengeの永続化・一回消費

**依存**: PR 02

**チャットに貼る指示**

> 共通指示と必読仕様を確認し、PR 06だけを実装してください。challenge発行時の期限切れrow掃除、challengeの保存、完了時のトランザクションロック・ceremony/期限/紐付け確認・一回だけの消費を実装してください。challengeは発行時から60秒で期限切れとし、challenge IDは照合IDとしてのみ使います。無効応答に使われたchallengeも再利用不能にしてください。同時完了要求で二重成功しないようDBトランザクション境界を明示してください。WebAuthnライブラリやHTTP APIはまだ追加しないでください。

**完了条件**: challenge状態はプロセス外に永続化され、期限検証がcleanupの実行有無に依存しない。

## PR 07: py_webauthnによるサーバー検証層

**依存**: PR 06

**チャットに貼る指示**

> 共通指示と必読仕様を確認し、PR 07だけを実装してください。WebAuthnライブラリは`py_webauthn`を使用し、実装時点の公式仕様・メンテナンス状況・async特性を確認して互換性のあるバージョンを固定してください。discoverable credential、`userVerification` required、origin/RP ID、署名・RP ID hash等をサーバーで検証する薄いアダプターを用意し、challengeリポジトリと接続してください。同期専用の暗号処理がイベントループを塞ぐ場合の扱いを明示してください。HTTP endpointや画面はまだ作らず、秘密鍵を保存しないでください。未確定のプロトコル判断は先に仕様文書を更新してください。

**完了条件**: ライブラリ固有型が境界内に閉じ、ログイン・登録の両方で同じ固定設定を安全に参照できる。

## PR 08: パスキーログインAPI

**依存**: PR 04、PR 06、PR 07

**チャットに貼る指示**

> 共通指示と必読仕様を確認し、PR 08だけを実装してください。`POST /api/authentication/options`と`POST /api/authentication/verify`を実装してください。optionsはdiscoverable認証challengeをDBへcommitしてから掃除をアプリケーションのキューに登録し、verifyはchallengeを一度だけ消費し、ブラウザー申告user IDに頼らずcredential所有者を特定・検証してください。challengeの消費を応答検証前に確定します。検証成功時はcredential更新と新規session発行を同一トランザクションで確定します。commit後に期限切れsession掃除をアプリケーションのキューに登録します。既存IDの昇格は行いません。一般化エラー、失敗時Cookie消去、成功時の指定Cookie属性、UA/allowlist UA-CH/IPスナップショットも反映してください。ログイン画面はこのPRに含めないでください。

**完了条件**: 認証検証はすべてサーバー側で、credential有無を外部へ区別して漏らさない。

**credential更新**: challengeの消費を確定した後、別のトランザクションでcredential行を`SELECT ... FOR UPDATE`で取得して検証する。成功時は同じトランザクションで署名検証済みの`backup_state`と`sign_count`、`last_used_at`を保存し、sessionを発行する。バックアップ状態の変化と既存の`NULL`を反映する。

**指示への補足**: 認証試行をレート制限する。閾値や状態管理方式が現行仕様から決まらない場合、推測せず仕様更新PRを先に作る。

## PR 09: credential追加API

**依存**: PR 04、PR 06、PR 07

**チャットに貼る指示**

> 共通指示と必読仕様を確認し、PR 09だけを実装してください。認証済みユーザーの`POST /api/credentials/options`と`POST /api/credentials/verify`を実装してください。初回登録も通常の登録経路とし、challengeをuserと発行時session hashに紐付けて60秒・一回限りにします。discoverable credentialとuser verificationを必須にし、公開鍵等の検証情報だけを保存してください。表示名は登録時のみ指定し、秘密鍵は保存しないでください。challengeの消費を応答検証前に確定し、検証成功後にcredentialを作成してください。検証失敗は一般化してください。画面はまだ実装しないでください。

**完了条件**: 初回と追加登録で例外的なbootstrap route/tokenを作らず、セッション認証を要求する。

**指示への補足**: credential登録にもレート制限を設ける。具体的な閾値等が未規定なら、仕様更新PRで先に決める。

## PR 10: 管理画面の共通骨格

**依存**: PR 04

**チャットに貼る指示**

> 共通指示と必読仕様を確認し、PR 10だけを実装してください。`GET /`で共通認証依存により保護される空の管理画面シェルを追加してください。公開用CSSやJavaScriptは `src/accounts/static/` に置き、開発・テストではFastAPIで同一originの `/static/` から配信してください。管理画面のHTMLは認証済みルートから提供してください。未認証時はloginへ案内し、ユーザー提供文字列をHTMLへ挿入するとき適切にescapeしてください。まだcredential/sessionの操作UIや認証API呼び出しを追加しないでください。CSPその他のヘッダーをここで実装する場合は、WebAuthnブラウザーAPIと必要なinline/script方式に適合する方針を記録してください。

**完了条件**: 認証前後の画面境界があり、後続画面PRが機能ごとに差分を分けて追加できる。

## PR 11: credential一覧・削除API

**依存**: PR 04、PR 09

**チャットに貼る指示**

> 共通指示と必読仕様を確認し、PR 11だけを実装してください。`GET /api/credentials`と`DELETE /api/credentials/{credential_id}`を実装してください。自分のuserに属するcredentialだけを扱い、削除は競合に強いトランザクションで件数確認と削除を行い、最後の1件を拒否してください。credential IDの外部表現、URL encoding、ユーザー向け一般化エラーを確認し、別userの有無を漏らさないでください。追加登録APIを変更せず、UIもこのPRに含めないでください。

**完了条件**: 最後のcredentialを並行要求でも削除できず、他ユーザーのcredentialを列挙・操作できない。

## PR 12: ログインとcredential管理画面

**依存**: PR 08、PR 09、PR 10、PR 11

**チャットに貼る指示**

> 共通指示と必読仕様を確認し、PR 12だけを実装してください。`/login`には認証開始ボタンだけを置き、WebAuthnブラウザーAPIでoptions取得・credential assertion送信・一般化エラー表示を行ってください。認証後の画面にはcredential一覧、追加（表示名入力を含む）、削除を実装してください。最後のcredential削除拒否を利用者に分かるメッセージにし、UIから表示名変更機能を提供しないでください。サーバーが返す検証情報をクライアント側で信頼判定に使わず、状態変更要求にはPR 04で用意した共通CSRF防御を適用してください。認証に関する新しい仕様決定が必要なら先に文書PRを作ってください。

**完了条件**: ログインにID入力欄がなく、ログイン・追加・削除をサーバー検証API経由で行える。

## PR 13: session一覧・失効・ログアウトAPI

**依存**: PR 04、PR 10

**チャットに貼る指示**

> 共通指示と必読仕様を確認し、PR 13だけを実装してください。`GET /api/sessions`、`DELETE /api/sessions/{session_handle}`、`DELETE /api/sessions`、`POST /api/logout`を実装してください。有効なsessionのみを一覧に含め、作成日時・期限・IP・User-Agent・仕様のUA-CH各項目を返してください。session_handleは現在userの行に限定して認可し、Cookie値やhashを返さないでください。個別/全件失効とログアウトはサーバー側で即時無効化し、ログアウトと全件失効では現在のCookieを同じ属性で消去してください。状態変更のCSRF保護を実装し、Rate limit等の値が未規定なら勝手に固定せず仕様を更新してください。

**完了条件**: 失効後のCookieは次回要求で拒否され、UA/IP情報は表示メタデータとしてのみ扱われる。

## PR 14: session管理画面

**依存**: PR 13

**チャットに貼る指示**

> 共通指示と必読仕様を確認し、PR 14だけを実装してください。`/sessions` に有効session一覧と、個別失効・全件失効・現在sessionのログアウト操作を追加してください。発行日時、絶対期限、発行元IP、User-Agent、利用可能なUA-CHを表示し、欠損値を適切に示してください。値は偽装可能な参考情報であると誤認させない文言にし、session ID/hashは一切表示しないでください。状態変更はサーバー側APIと確定済みCSRF方式を使ってください。

**完了条件**: 仕様で定めたsession確認・失効を画面から行え、期限切れsessionを有効と誤表示しない。

## PR 15: Podman配布・運用手順

**依存**: PR 08〜14

**チャットに貼る指示**

> 共通指示と必読仕様を確認し、PR 15だけを実装してください。アプリケーションとNginxを実行し、管理外のMariaDBへプライベート経路で接続するPodman向け配布定義、非root・不要capability削減・read-only filesystem等の実現可能なhardening、`database/initial_schema.sql`の初期適用手順、起動・復旧手順を整備してください。インターネット側へDB/app portを直接公開せず、秘密値を含む`.env`や実値入りサンプルをコミットしないでください。proxy trust、HTTPS/HSTS、RP ID/origin、COOKIE_DOMAINの運用上の整合を説明し、初回セットアップは管理CLIを使って記載してください。別のcleanup定期処理やEvent Schedulerを導入しないでください。

> 本番では、アプリと同じリリースの公開用静的ファイルをNginxに配置し、画面と同一のHTTPS originにある `/static/` から直接配信してください。画面とAPIはFastAPIに転送してください。配信対象と公開前の確認項目は[運用・デプロイ](docs/operations.md#本番の静的ファイル配信)に従ってください。

**完了条件**: 空の環境から仕様どおりに安全な初回セットアップを追える文書とPodman構成が揃い、公開用静的ファイルをNginxから直接取得できる。

---

## 各チャットでの完了報告

各PRチャットは最後に、日本語で次を報告する。

1. 変更したファイルと目的
2. 仕様に対する実装範囲と未実装項目
3. 実施した確認と結果（未実施の場合は理由）
4. セキュリティ上の判断・依存ライブラリの根拠
5. PRタイトル・本文案

次のPRへ進む前に、前PRをレビュー・マージし、ブランチに反映する。1チャットで複数PRを進めない。
