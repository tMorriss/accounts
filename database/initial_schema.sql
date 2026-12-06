-- 空のアプリ用MariaDB databaseに一度だけ適用する初期スキーマ。
-- session IDのhashのみを保存し、credential秘密鍵は保存しない。

CREATE TABLE `user` (
    `user_id` BINARY(16) NOT NULL,
    `username` VARCHAR(100) NOT NULL,
    `created_at` BIGINT UNSIGNED NOT NULL,
    CONSTRAINT `pk_user` PRIMARY KEY (`user_id`),
    CONSTRAINT `uq_user_username` UNIQUE (`username`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `credential` (
    `credential_id` VARBINARY(1024) NOT NULL,
    `user_id` BINARY(16) NOT NULL,
    `public_key` BLOB NOT NULL,
    `sign_count` BIGINT UNSIGNED NOT NULL,
    `transports` JSON NULL,
    `aaguid` BINARY(16) NULL,
    `backup_eligible` BOOLEAN NULL,
    `backup_state` BOOLEAN NULL,
    `display_name` VARCHAR(100) NULL,
    `created_at` BIGINT UNSIGNED NOT NULL,
    `last_used_at` BIGINT UNSIGNED NULL,
    CONSTRAINT `pk_credential` PRIMARY KEY (`credential_id`),
    CONSTRAINT `fk_credential_user_id_user`
        FOREIGN KEY (`user_id`) REFERENCES `user` (`user_id`) ON DELETE RESTRICT,
    INDEX `ix_credential_user_id` (`user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `session` (
    `session_handle` BINARY(16) NOT NULL,
    `session_id_hash` BINARY(32) NOT NULL,
    `user_id` BINARY(16) NOT NULL,
    `user_agent` VARCHAR(2048) NULL,
    `sec_ch_ua` VARCHAR(512) NULL,
    `sec_ch_ua_mobile` VARCHAR(16) NULL,
    `sec_ch_ua_platform` VARCHAR(128) NULL,
    `sec_ch_ua_full_version_list` VARCHAR(1024) NULL,
    `sec_ch_ua_platform_version` VARCHAR(128) NULL,
    `sec_ch_ua_full_version` VARCHAR(128) NULL,
    `ip_address` VARBINARY(16) NULL,
    `created_at` BIGINT UNSIGNED NOT NULL,
    `expires_at` BIGINT UNSIGNED NOT NULL,
    CONSTRAINT `pk_session` PRIMARY KEY (`session_handle`),
    CONSTRAINT `uq_session_session_id_hash` UNIQUE (`session_id_hash`),
    CONSTRAINT `fk_session_user_id_user`
        FOREIGN KEY (`user_id`) REFERENCES `user` (`user_id`) ON DELETE RESTRICT,
    INDEX `ix_session_user_id` (`user_id`),
    INDEX `ix_session_expires_at` (`expires_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `challenge` (
    `challenge_id` BINARY(16) NOT NULL,
    `challenge_value` VARBINARY(255) NOT NULL,
    `ceremony_type` VARCHAR(16) NOT NULL,
    `user_id` BINARY(16) NULL,
    `session_id_hash` BINARY(32) NULL,
    `created_at` BIGINT UNSIGNED NOT NULL,
    `expires_at` BIGINT UNSIGNED NOT NULL,
    CONSTRAINT `pk_challenge` PRIMARY KEY (`challenge_id`),
    CONSTRAINT `uq_challenge_challenge_value` UNIQUE (`challenge_value`),
    CONSTRAINT `ck_challenge_ceremony_type`
        CHECK (`ceremony_type` IN ('authentication', 'registration')),
    CONSTRAINT `fk_challenge_session_id_hash_session`
        FOREIGN KEY (`session_id_hash`) REFERENCES `session` (`session_id_hash`) ON DELETE CASCADE,
    CONSTRAINT `fk_challenge_user_id_user`
        FOREIGN KEY (`user_id`) REFERENCES `user` (`user_id`) ON DELETE RESTRICT,
    INDEX `ix_challenge_user_id` (`user_id`),
    INDEX `ix_challenge_session_id_hash` (`session_id_hash`),
    INDEX `ix_challenge_expires_at` (`expires_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
