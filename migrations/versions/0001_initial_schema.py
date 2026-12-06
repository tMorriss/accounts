"""4業務テーブルの初期スキーマを作成する。

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-05
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql
from sqlalchemy.sql.elements import quoted_name

revision = '0001_initial_schema'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        quoted_name('user', True),
        sa.Column('user_id', mysql.BINARY(16), nullable=False),
        sa.Column('username', sa.String(length=100), nullable=False),
        sa.Column('created_at', mysql.BIGINT(unsigned=True), nullable=False),
        sa.PrimaryKeyConstraint('user_id', name='pk_user'),
        sa.UniqueConstraint('username', name='uq_user_username'),
        mysql_engine='InnoDB',
        mysql_charset='utf8mb4',
    )

    op.create_table(
        'credential',
        sa.Column('credential_id', mysql.VARBINARY(length=1024), nullable=False),
        sa.Column('user_id', mysql.BINARY(16), nullable=False),
        sa.Column('public_key', mysql.BLOB(), nullable=False),
        sa.Column('sign_count', mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column('transports', sa.JSON(), nullable=True),
        sa.Column('aaguid', mysql.BINARY(16), nullable=True),
        sa.Column('backup_eligible', sa.Boolean(), nullable=True),
        sa.Column('backup_state', sa.Boolean(), nullable=True),
        sa.Column('display_name', sa.String(length=100), nullable=True),
        sa.Column('created_at', mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column('last_used_at', mysql.BIGINT(unsigned=True), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['user.user_id'], name='fk_credential_user_id_user', ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('credential_id', name='pk_credential'),
        mysql_engine='InnoDB',
        mysql_charset='utf8mb4',
    )
    op.create_index('ix_credential_user_id', 'credential', ['user_id'], unique=False)

    op.create_table(
        'session',
        sa.Column('session_handle', mysql.BINARY(16), nullable=False),
        sa.Column('session_id_hash', mysql.BINARY(32), nullable=False),
        sa.Column('user_id', mysql.BINARY(16), nullable=False),
        sa.Column('user_agent', sa.String(length=2048), nullable=True),
        sa.Column('sec_ch_ua', sa.String(length=512), nullable=True),
        sa.Column('sec_ch_ua_mobile', sa.String(length=16), nullable=True),
        sa.Column('sec_ch_ua_platform', sa.String(length=128), nullable=True),
        sa.Column('sec_ch_ua_full_version_list', sa.String(length=1024), nullable=True),
        sa.Column('sec_ch_ua_platform_version', sa.String(length=128), nullable=True),
        sa.Column('sec_ch_ua_full_version', sa.String(length=128), nullable=True),
        sa.Column('ip_address', mysql.VARBINARY(length=16), nullable=True),
        sa.Column('created_at', mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column('expires_at', mysql.BIGINT(unsigned=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['user.user_id'], name='fk_session_user_id_user', ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('session_handle', name='pk_session'),
        sa.UniqueConstraint('session_id_hash', name='uq_session_session_id_hash'),
        mysql_engine='InnoDB',
        mysql_charset='utf8mb4',
    )
    op.create_index('ix_session_user_id', 'session', ['user_id'], unique=False)
    op.create_index('ix_session_expires_at', 'session', ['expires_at'], unique=False)

    op.create_table(
        'challenge',
        sa.Column('challenge_id', mysql.BINARY(16), nullable=False),
        sa.Column('challenge_value', mysql.VARBINARY(length=255), nullable=False),
        sa.Column('ceremony_type', sa.String(length=16), nullable=False),
        sa.Column('user_id', mysql.BINARY(16), nullable=True),
        sa.Column('session_id_hash', mysql.BINARY(32), nullable=True),
        sa.Column('created_at', mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column('expires_at', mysql.BIGINT(unsigned=True), nullable=False),
        sa.CheckConstraint("ceremony_type IN ('authentication', 'registration')", name='ck_challenge_ceremony_type'),
        sa.ForeignKeyConstraint(
            ['session_id_hash'], ['session.session_id_hash'], name='fk_challenge_session_id_hash_session', ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(['user_id'], ['user.user_id'], name='fk_challenge_user_id_user', ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('challenge_id', name='pk_challenge'),
        sa.UniqueConstraint('challenge_value', name='uq_challenge_challenge_value'),
        mysql_engine='InnoDB',
        mysql_charset='utf8mb4',
    )
    op.create_index('ix_challenge_user_id', 'challenge', ['user_id'], unique=False)
    op.create_index('ix_challenge_session_id_hash', 'challenge', ['session_id_hash'], unique=False)
    op.create_index('ix_challenge_expires_at', 'challenge', ['expires_at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_challenge_expires_at', table_name='challenge')
    op.drop_index('ix_challenge_session_id_hash', table_name='challenge')
    op.drop_index('ix_challenge_user_id', table_name='challenge')
    op.drop_table('challenge')
    op.drop_index('ix_session_expires_at', table_name='session')
    op.drop_index('ix_session_user_id', table_name='session')
    op.drop_table('session')
    op.drop_index('ix_credential_user_id', table_name='credential')
    op.drop_table('credential')
    op.drop_table(quoted_name('user', True))
