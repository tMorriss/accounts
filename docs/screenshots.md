# 画面例

Chromiumで撮影した。パスキー管理画面の画像には、テスト用の一覧データを使用している。PCは幅1,200px、モバイルは幅390pxで表示している。ブラウザーやOSが提供するパスキー選択画面は環境によって異なる。

| 画面 | PC | モバイル |
|---|---|---|
| [ログイン](api.md#パスキーログイン) `/login` | ![ログイン](screenshots/login.png) | ![モバイルのログイン](screenshots/login-mobile.png) |
| トップ `/` | ![アカウント管理](screenshots/home.png) | ![モバイルのアカウント管理](screenshots/home-mobile.png) |
| [パスキー管理](api.md#パスキー一覧削除) `/passkeys` | ![パスキー一覧](screenshots/passkeys.png) | ![モバイルのパスキー一覧](screenshots/passkeys-mobile.png) |
| [セッション管理](api.md#セッション一覧失効ログアウト) `/sessions` | ![セッションと端末情報](screenshots/sessions.png) | ![モバイルのセッションと端末情報](screenshots/sessions-mobile.png) |

認証器名とアイコンの表示例には、アプリに同梱されている認証器情報を使用した。セッションのIPと端末情報はローカル検証環境のもの。認証器の種類や端末情報は本人確認には使わない。

## 初回登録と操作の確認

| 初回登録前 | パスキーの削除 |
|---|---|
| ![パスキー未登録](screenshots/empty.png) | ![削除対象のパスキーを確認](screenshots/delete.png) |

| セッションの個別失効 | セッションの全件失効 |
|---|---|
| ![発行日時を確認して失効](screenshots/revoke.png) | ![全端末からのログアウトを確認](screenshots/revoke-all.png) |
