-- 初期スキーマの適用とアプリ専用ユーザーの作成後に、DB管理者が実行する。
-- 実行前に <DB_USER> と <DB_CLIENT_HOST> を実際の値に置き換える。
-- データベース名が accounts と異なる場合は、その名前も置き換える。

GRANT SELECT, INSERT
  ON `accounts`.`user` TO '<DB_USER>'@'<DB_CLIENT_HOST>';

GRANT SELECT, INSERT, UPDATE, DELETE
  ON `accounts`.`credential` TO '<DB_USER>'@'<DB_CLIENT_HOST>';

GRANT SELECT, INSERT, DELETE
  ON `accounts`.`session` TO '<DB_USER>'@'<DB_CLIENT_HOST>';

GRANT SELECT, INSERT, DELETE
  ON `accounts`.`challenge` TO '<DB_USER>'@'<DB_CLIENT_HOST>';
