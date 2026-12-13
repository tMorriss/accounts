from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock

import pytest
from dishka import make_async_container

from accounts.config import Settings
from accounts.infrastructure import database
from accounts.infrastructure.di import ApplicationProvider, DatabaseProvider


def make_settings() -> Settings:
    return Settings(
        DATABASE_HOST='localhost',
        DATABASE_PORT=3306,
        DATABASE_NAME='accounts',
        DATABASE_USER='accounts',
        DATABASE_PASSWORD='test-only',
        WEBAUTHN_RP_ID='localhost',
        WEBAUTHN_ORIGINS=['https://localhost'],
        LOG_LEVEL='INFO',
    )


def test_database_provider_creates_and_closes_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = make_settings()
    calls: list[dict[str, object]] = []

    class PoolStub:
        closed = 0
        waited = 0

        def close(self) -> None:
            self.closed += 1

        async def wait_closed(self) -> None:
            self.waited += 1

    pool = PoolStub()

    async def create_pool(**kwargs: object) -> PoolStub:
        calls.append(kwargs)
        return pool

    monkeypatch.setattr(database, 'create_pool', create_pool)
    container = make_async_container(ApplicationProvider(settings), DatabaseProvider())

    async def exercise() -> None:
        resolved_database = await container.get(database.Database)
        assert isinstance(resolved_database, database.Database)
        await container.close()

    asyncio.run(exercise())

    assert calls == [
        {
            'host': 'localhost',
            'port': 3306,
            'user': 'accounts',
            'password': 'test-only',
            'db': 'accounts',
            'charset': 'utf8mb4',
            'autocommit': False,
            'minsize': 1,
            'maxsize': 10,
            'connect_timeout': 10,
        }
    ]
    assert pool.closed == 1
    assert pool.waited == 1


def test_transaction_commits_on_success() -> None:
    class ConnectionStub:
        begun = 0
        committed = 0
        rolled_back = 0

        async def begin(self) -> None:
            self.begun += 1

        async def commit(self) -> None:
            self.committed += 1

        async def rollback(self) -> None:
            self.rolled_back += 1

    connection = ConnectionStub()
    released = 0

    @asynccontextmanager
    async def acquire() -> AsyncIterator[ConnectionStub]:
        nonlocal released
        try:
            yield connection
        finally:
            released += 1

    class PoolStub:
        def acquire(self):
            return acquire()

    db = database.Database(PoolStub())

    async def exercise() -> None:
        async with db.transaction() as active_connection:
            assert active_connection is connection

    asyncio.run(exercise())

    assert connection.begun == 1
    assert connection.committed == 1
    assert connection.rolled_back == 0
    assert released == 1


def test_transaction_rolls_back_and_releases_on_exception() -> None:
    class ConnectionStub:
        begun = 0
        committed = 0
        rolled_back = 0

        async def begin(self) -> None:
            self.begun += 1

        async def commit(self) -> None:
            self.committed += 1

        async def rollback(self) -> None:
            self.rolled_back += 1

    connection = ConnectionStub()
    released = 0

    @asynccontextmanager
    async def acquire() -> AsyncIterator[ConnectionStub]:
        nonlocal released
        try:
            yield connection
        finally:
            released += 1

    class PoolStub:
        def acquire(self):
            return acquire()

    db = database.Database(PoolStub())

    async def exercise() -> None:
        with pytest.raises(ValueError, match='operation failed'):
            async with db.transaction():
                raise ValueError('operation failed')

    asyncio.run(exercise())

    assert connection.begun == 1
    assert connection.committed == 0
    assert connection.rolled_back == 1
    assert released == 1


def test_read_committed_is_set_before_begin() -> None:
    pool = MagicMock()
    connection = MagicMock()
    pool.acquire.return_value.__aenter__.return_value = connection
    cursor = connection.cursor.return_value.__aenter__.return_value
    cursor.execute = AsyncMock()
    connection.commit = AsyncMock()
    db = database.Database(pool)

    async def begin() -> None:
        cursor.execute.assert_awaited_once_with('SET TRANSACTION ISOLATION LEVEL READ COMMITTED')

    connection.begin = AsyncMock(side_effect=begin)

    async def exercise() -> None:
        async with db.transaction(read_committed=True):
            connection.begin.assert_awaited_once()

    asyncio.run(exercise())
    connection.commit.assert_awaited_once()
