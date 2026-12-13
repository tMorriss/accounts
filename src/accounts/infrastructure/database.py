from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from asyncmy import create_pool
from asyncmy.connection import Connection
from asyncmy.pool import Pool

from accounts.config import Settings


class Database:
    def __init__(self, pool: Pool) -> None:
        self.__pool = pool

    @asynccontextmanager
    async def transaction(self, *, read_committed: bool = False) -> AsyncIterator[Connection]:
        """DB接続を確保し、成功時にcommit、例外時にrollbackする。"""
        async with self.__pool.acquire() as connection:
            if read_committed:
                async with connection.cursor() as cursor:
                    await cursor.execute('SET TRANSACTION ISOLATION LEVEL READ COMMITTED')
            await connection.begin()
            try:
                yield connection
                await connection.commit()
            except BaseException:
                await connection.rollback()
                raise


@asynccontextmanager
async def open_database(settings: Settings) -> AsyncIterator[Database]:
    """接続poolの寿命を管理し、トランザクションの開始口を提供する。"""
    pool = await create_pool(
        host=settings.database_host,
        port=settings.database_port,
        user=settings.database_user,
        password=settings.database_password.get_secret_value(),
        db=settings.database_name,
        charset='utf8mb4',
        autocommit=False,
        # 起動時に接続を1つ確立し、同時接続は最大10本に制限する。
        minsize=1,
        maxsize=10,
        connect_timeout=10,
    )
    try:
        yield Database(pool)
    finally:
        pool.close()
        await pool.wait_closed()
