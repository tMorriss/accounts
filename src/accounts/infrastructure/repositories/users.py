from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from asyncmy.connection import Connection

from accounts.infrastructure.database import Database


class MariaDBUserRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def find_only(self) -> UUID | None:
        async with self._connection.cursor() as cursor:
            await cursor.execute('SELECT `user_id` FROM `user` LIMIT 2')
            rows = await cursor.fetchall()
            if len(rows) > 1:
                raise RuntimeError('利用者を特定できません。')
            return UUID(bytes=rows[0][0]) if rows else None

    async def insert(self, user_id: UUID, username: str, created_at: int) -> None:
        async with self._connection.cursor() as cursor:
            await cursor.execute(
                'INSERT INTO `user` (`user_id`, `username`, `created_at`) VALUES (UNHEX(%s), %s, %s)',
                (user_id.hex, username, created_at),
            )


@asynccontextmanager
async def user_transaction(database: Database) -> AsyncIterator[MariaDBUserRepository]:
    # 空テーブルの確認と挿入が並行しても両方は確定させない。
    async with database.transaction(serializable=True) as connection:
        yield MariaDBUserRepository(connection)
