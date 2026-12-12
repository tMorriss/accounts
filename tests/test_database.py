from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from dishka import Provider, Scope, make_async_container, provide

from accounts.config import Settings
from accounts.infrastructure import database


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

    class SettingsProvider(Provider):
        @provide(scope=Scope.APP)
        def get_settings(self) -> Settings:
            return settings

    monkeypatch.setattr(database, 'create_pool', create_pool)
    container = make_async_container(SettingsProvider(), database.DatabaseProvider())

    async def exercise() -> None:
        resolved_pool = await container.get(database.Pool)
        assert resolved_pool is pool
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

    async def exercise() -> None:
        async with database.transaction(PoolStub()) as active_connection:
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

    async def exercise() -> None:
        with pytest.raises(ValueError, match='operation failed'):
            async with database.transaction(PoolStub()):
                raise ValueError('operation failed')

    asyncio.run(exercise())

    assert connection.begun == 1
    assert connection.committed == 0
    assert connection.rolled_back == 1
    assert released == 1
