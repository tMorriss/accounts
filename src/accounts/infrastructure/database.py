from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from asyncmy import create_pool
from asyncmy.connection import Connection
from asyncmy.pool import Pool
from dishka import Provider, Scope, provide

from accounts.config import Settings


@asynccontextmanager
async def transaction(pool: Pool) -> AsyncIterator[Connection]:
    """DB接続を確保し、成功時にcommit、例外時にrollbackする。"""
    async with pool.acquire() as connection:
        await connection.begin()
        try:
            yield connection
            await connection.commit()
        except BaseException:
            await connection.rollback()
            raise


class DatabaseProvider(Provider):
    @provide(scope=Scope.APP)
    async def get_pool(self, settings: Settings) -> AsyncIterator[Pool]:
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
            yield pool
        finally:
            pool.close()
            await pool.wait_closed()
