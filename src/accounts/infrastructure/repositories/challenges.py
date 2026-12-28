from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from asyncmy.connection import Connection

from accounts.application.ports import ChallengeRepository
from accounts.domain.models import Challenge, ChallengeBinding
from accounts.infrastructure.database import Database


class MariaDBChallengeRepository(ChallengeRepository):
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def delete_expired(self, now: int) -> None:
        async with self._connection.cursor() as cursor:
            # 範囲DELETEによる有効行とのロック競合を避け、対象を主キー順に削除する。
            await cursor.execute('SELECT `challenge_id` FROM `challenge` WHERE `expires_at` <= %s ORDER BY `challenge_id`', (now,))
            rows = await cursor.fetchall()
            if rows:
                await cursor.executemany(
                    'DELETE FROM `challenge` WHERE `challenge_id` = UNHEX(%s) AND `expires_at` <= %s',
                    [(key.hex(), now) for (key,) in rows],
                )

    async def insert(self, challenge: Challenge) -> None:
        binding = challenge.binding
        async with self._connection.cursor() as cursor:
            await cursor.execute(
                """
                INSERT INTO `challenge` (
                    `challenge_id`, `challenge_value`, `ceremony_type`, `user_id`, `session_id_hash`, `created_at`, `expires_at`
                ) VALUES (UNHEX(%s), UNHEX(%s), %s, UNHEX(%s), UNHEX(%s), %s, %s)
                """,
                (
                    challenge.challenge_id.hex,
                    challenge.challenge_value.hex(),
                    binding.ceremony_type,
                    binding.user_id.hex if binding.user_id is not None else None,
                    binding.session_id_hash.hex() if binding.session_id_hash is not None else None,
                    challenge.created_at,
                    challenge.expires_at,
                ),
            )

    async def find_active_for_update(self, challenge_id: UUID, now: int) -> Challenge | None:
        query = """
            SELECT `challenge_value`, `ceremony_type`, `user_id`, `session_id_hash`, `created_at`, `expires_at`
            FROM `challenge`
            WHERE `challenge_id` = UNHEX(%s)
                AND `created_at` <= %s
                AND `expires_at` > %s
            FOR UPDATE
        """
        async with self._connection.cursor() as cursor:
            await cursor.execute(query, (challenge_id.hex, now, now))
            row = await cursor.fetchone()
        if row is None:
            return None
        value, ceremony_type, user_id, session_id_hash, created_at, expires_at = row
        binding = ChallengeBinding(ceremony_type, UUID(bytes=user_id) if user_id is not None else None, session_id_hash)
        return Challenge(challenge_id, value, binding, created_at, expires_at)

    async def delete(self, challenge_id: UUID) -> None:
        async with self._connection.cursor() as cursor:
            await cursor.execute('DELETE FROM `challenge` WHERE `challenge_id` = UNHEX(%s)', (challenge_id.hex,))


@asynccontextmanager
async def challenge_transaction(database: Database) -> AsyncIterator[MariaDBChallengeRepository]:
    async with database.transaction() as connection:
        yield MariaDBChallengeRepository(connection)
