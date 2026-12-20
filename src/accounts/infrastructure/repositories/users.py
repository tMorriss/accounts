from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from asyncmy.connection import Connection
from asyncmy.errors import IntegrityError

from accounts.infrastructure.database import Database


class MariaDBUserRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def list_users(self) -> list[tuple[UUID, str]]:
        async with self._connection.cursor() as cursor:
            await cursor.execute('SELECT `user_id`, `username` FROM `user` ORDER BY `user_id`')
            return [(UUID(bytes=key), name) for key, name in await cursor.fetchall()]

    async def exists(self, user_id: UUID) -> bool:
        async with self._connection.cursor() as cursor:
            await cursor.execute('SELECT 1 FROM `user` WHERE `user_id` = UNHEX(%s)', (user_id.hex,))
            return await cursor.fetchone() is not None

    async def find_username(self, user_id: UUID) -> str | None:
        async with self._connection.cursor() as cursor:
            await cursor.execute('SELECT `username` FROM `user` WHERE `user_id` = UNHEX(%s)', (user_id.hex,))
            row = await cursor.fetchone()
        return row[0] if row is not None else None

    async def insert(self, user_id: UUID, username: str, created_at: int) -> bool:
        async with self._connection.cursor() as cursor:
            try:
                await cursor.execute(
                    'INSERT INTO `user` (`user_id`, `username`, `created_at`) VALUES (UNHEX(%s), %s, %s)',
                    (user_id.hex, username, created_at),
                )
            except IntegrityError as error:
                if error.args[0] == 1062:
                    return False
                raise
            return True


@asynccontextmanager
async def user_transaction(database: Database) -> AsyncIterator[MariaDBUserRepository]:
    async with database.transaction() as connection:
        yield MariaDBUserRepository(connection)
