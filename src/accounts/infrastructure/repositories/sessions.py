from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from asyncmy.connection import Connection

from accounts.application.ports import SessionRepository
from accounts.config import SESSION_ABSOLUTE_TTL_SECONDS
from accounts.domain.models import Session, SessionClientMetadata, SessionSummary
from accounts.infrastructure.database import Database


def _effective_expiry(created_at: int, expires_at: int) -> int:
    # 旧設定で発行済みのセッションも30日を上限とし、短い期限は延ばさない。
    return min(expires_at, created_at + SESSION_ABSOLUTE_TTL_SECONDS)


class MariaDBSessionRepository(SessionRepository):
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def delete_expired(self, now: int) -> None:
        async with self._connection.cursor() as cursor:
            # 有効なセッションを巻き込む範囲ロックを避け、削除時にも同じ期限条件を適用する。
            cutoff = now - SESSION_ABSOLUTE_TTL_SECONDS
            await cursor.execute(
                'SELECT `session_handle` FROM `session` WHERE `expires_at` <= %s OR `created_at` <= %s ORDER BY `session_handle`',
                (now, cutoff),
            )
            rows = await cursor.fetchall()
            if rows:
                await cursor.executemany(
                    'DELETE FROM `session` WHERE `session_handle` = UNHEX(%s) AND (`expires_at` <= %s OR `created_at` <= %s)',
                    [(handle.hex(), now, cutoff) for (handle,) in rows],
                )

    async def insert(self, session: Session, metadata: SessionClientMetadata) -> None:
        async with self._connection.cursor() as cursor:
            await cursor.execute(
                """
                INSERT INTO `session` (
                    `session_handle`, `session_id_hash`, `user_id`, `created_at`, `expires_at`,
                    `user_agent`, `sec_ch_ua`, `sec_ch_ua_mobile`, `sec_ch_ua_platform`,
                    `sec_ch_ua_full_version_list`, `sec_ch_ua_platform_version`, `sec_ch_ua_full_version`, `ip_address`
                ) VALUES (UNHEX(%s), UNHEX(%s), UNHEX(%s), %s, %s, %s, %s, %s, %s, %s, %s, %s, UNHEX(%s))
                """,
                (
                    session.session_handle.hex,
                    session.session_id_hash.hex(),
                    session.user_id.hex,
                    session.created_at,
                    session.expires_at,
                    metadata.user_agent,
                    metadata.sec_ch_ua,
                    metadata.sec_ch_ua_mobile,
                    metadata.sec_ch_ua_platform,
                    metadata.sec_ch_ua_full_version_list,
                    metadata.sec_ch_ua_platform_version,
                    metadata.sec_ch_ua_full_version,
                    metadata.ip_address.hex() if metadata.ip_address is not None else None,
                ),
            )

    async def find_active(self, session_id_hash: bytes, now: int, *, for_update: bool = False) -> Session | None:
        query = """
            SELECT `session_handle`, `user_id`, `created_at`, `expires_at`
            FROM `session`
            WHERE `session_id_hash` = UNHEX(%s) AND `created_at` <= %s AND `expires_at` > %s AND `created_at` > %s
        """
        if for_update:
            query += ' FOR UPDATE'
        async with self._connection.cursor() as cursor:
            await cursor.execute(query, (session_id_hash.hex(), now, now, now - SESSION_ABSOLUTE_TTL_SECONDS))
            row = await cursor.fetchone()
        if row is None:
            return None
        session_handle, user_id, created_at, expires_at = row
        return Session(
            UUID(bytes=session_handle), UUID(bytes=user_id), session_id_hash, created_at, _effective_expiry(created_at, expires_at)
        )

    async def list_active(self, user_id: UUID, now: int) -> list[SessionSummary]:
        async with self._connection.cursor() as cursor:
            await cursor.execute(
                """
                SELECT `session_handle`, `created_at`, `expires_at`, `user_agent`, `sec_ch_ua`, `sec_ch_ua_mobile`,
                       `sec_ch_ua_platform`, `sec_ch_ua_full_version_list`, `sec_ch_ua_platform_version`,
                       `sec_ch_ua_full_version`, `ip_address`
                FROM `session`
                WHERE `user_id` = UNHEX(%s) AND `created_at` <= %s AND `expires_at` > %s AND `created_at` > %s
                ORDER BY `created_at`, `session_handle`
                """,
                (user_id.hex, now, now, now - SESSION_ABSOLUTE_TTL_SECONDS),
            )
            rows = await cursor.fetchall()
        return [
            SessionSummary(UUID(bytes=handle), created_at, _effective_expiry(created_at, expires_at), SessionClientMetadata(*metadata))
            for handle, created_at, expires_at, *metadata in rows
        ]

    async def delete(self, user_id: UUID, session_handle: UUID) -> bool:
        async with self._connection.cursor() as cursor:
            await cursor.execute(
                'DELETE FROM `session` WHERE `user_id` = UNHEX(%s) AND `session_handle` = UNHEX(%s)',
                (user_id.hex, session_handle.hex),
            )
            return cursor.rowcount == 1

    async def delete_all(self, user_id: UUID) -> int:
        async with self._connection.cursor() as cursor:
            await cursor.execute('DELETE FROM `session` WHERE `user_id` = UNHEX(%s)', (user_id.hex,))
            return cursor.rowcount


@asynccontextmanager
async def session_transaction(database: Database) -> AsyncIterator[MariaDBSessionRepository]:
    async with database.transaction() as connection:
        yield MariaDBSessionRepository(connection)
