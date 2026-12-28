from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import pytest
from fastapi import BackgroundTasks

from accounts.application.ports import ChallengeRepository
from accounts.application.services import challenges
from accounts.application.services.challenges import ChallengeService
from accounts.domain.models import Challenge, ChallengeBinding, Session
from accounts.infrastructure.repositories.challenges import MariaDBChallengeRepository, challenge_transaction

CHALLENGE_ID = UUID(int=1)
SESSION = Session(UUID(int=2), UUID(int=3), b'\x00' * 32, 50, 1000)
AUTHENTICATION = Challenge(CHALLENGE_ID, b'\x00\xff', ChallengeBinding('authentication', None, None), 100, 160)
REGISTRATION = replace(AUTHENTICATION, binding=ChallengeBinding('registration', SESSION.user_id, SESSION.session_id_hash))


@pytest.fixture
def service_and_repository():
    repository = AsyncMock(spec=ChallengeRepository)

    @asynccontextmanager
    async def transaction():
        yield repository

    tasks = BackgroundTasks()
    return ChallengeService(transaction, tasks.add_task), repository, tasks


@pytest.mark.parametrize(
    ('binding', 'expected'),
    [(ChallengeBinding.authentication(), AUTHENTICATION), (ChallengeBinding.registration(SESSION), REGISTRATION)],
)
def test_issue_commits_insert_before_cleanup(monkeypatch, binding, expected):
    cleanup = AsyncMock(spec=ChallengeRepository)
    storage = AsyncMock(spec=ChallengeRepository)
    commits = []
    repositories = iter((storage, cleanup))
    clock = iter((100, 110))
    monkeypatch.setattr(challenges, 'time', clock.__next__)

    @asynccontextmanager
    async def transaction():
        repository = next(repositories)
        yield repository
        commits.append(repository)

    async def delete_expired(now):
        assert commits == [storage]
        storage.insert.assert_awaited_once()
        assert now == 110

    cleanup.delete_expired.side_effect = delete_expired
    tasks = BackgroundTasks()
    service = ChallengeService(transaction, tasks.add_task)

    issued = asyncio.run(service.issue(binding=binding))
    assert commits == [storage]
    asyncio.run(tasks())

    assert issued.challenge_id.version == 7
    assert len(issued.challenge_value) == 32
    assert replace(issued, challenge_id=CHALLENGE_ID, challenge_value=expected.challenge_value) == expected
    assert commits == [storage, cleanup]
    assert [call[0] for call in cleanup.mock_calls] == ['delete_expired']
    assert [call[0] for call in storage.mock_calls] == ['insert']
    storage.insert.assert_awaited_once_with(issued)


def test_issue_defers_cleanup_until_background_task_runs(monkeypatch, service_and_repository):
    service, repository, tasks = service_and_repository
    monkeypatch.setattr(challenges, 'time', lambda: 100)

    issued = asyncio.run(service.issue(binding=ChallengeBinding.authentication()))

    repository.insert.assert_awaited_once_with(issued)
    repository.delete_expired.assert_not_awaited()
    asyncio.run(tasks())
    repository.delete_expired.assert_awaited_once_with(100)


def test_issue_returns_challenge_even_if_cleanup_fails(service_and_repository, caplog):
    service, repository, tasks = service_and_repository
    repository.delete_expired.side_effect = RuntimeError('DB内部エラー')

    issued = asyncio.run(service.issue(binding=ChallengeBinding.authentication()))
    asyncio.run(tasks())

    repository.insert.assert_awaited_once_with(issued)
    assert caplog.messages == ['期限切れchallengeの掃除に失敗しました。']


def test_registration_requires_session():
    with pytest.raises(TypeError, match='認証済みsessionが必要'):
        ChallengeBinding.registration(None)


def test_issue_requires_explicit_binding(service_and_repository):
    service, repository, _ = service_and_repository

    with pytest.raises(TypeError, match='binding'):
        asyncio.run(service.issue())
    assert repository.mock_calls == []


def test_consumption_locks_then_deletes_only_once(monkeypatch, service_and_repository):
    service, repository, _ = service_and_repository
    monkeypatch.setattr(challenges, 'time', lambda: 159)
    repository.find_active_for_update.side_effect = [AUTHENTICATION, None]

    binding = ChallengeBinding.authentication()
    assert asyncio.run(service.consume(CHALLENGE_ID, binding=binding)) == AUTHENTICATION
    assert asyncio.run(service.consume(CHALLENGE_ID, binding=binding)) is None
    assert [call[0] for call in repository.mock_calls] == ['find_active_for_update', 'delete', 'find_active_for_update']
    repository.find_active_for_update.assert_awaited_with(CHALLENGE_ID, 159)
    repository.delete.assert_awaited_once_with(CHALLENGE_ID)


@pytest.mark.parametrize('after_lock', [99, 160])
def test_consumption_rechecks_time_after_lock(monkeypatch, service_and_repository, after_lock):
    service, repository, _ = service_and_repository
    clock = iter((159, after_lock))
    monkeypatch.setattr(challenges, 'time', clock.__next__)
    repository.find_active_for_update.return_value = AUTHENTICATION

    assert asyncio.run(service.consume(CHALLENGE_ID, binding=ChallengeBinding.authentication())) is None
    repository.find_active_for_update.assert_awaited_once_with(CHALLENGE_ID, 159)
    repository.delete.assert_not_awaited()


@pytest.mark.parametrize(
    ('challenge', 'binding'),
    [
        (None, ChallengeBinding.authentication()),
        (REGISTRATION, ChallengeBinding.authentication()),
        (AUTHENTICATION, ChallengeBinding.registration(SESSION)),
        (REGISTRATION, ChallengeBinding.registration(replace(SESSION, user_id=UUID(int=4)))),
        (REGISTRATION, ChallengeBinding.registration(replace(SESSION, session_id_hash=b'\xff' * 32))),
    ],
)
def test_consumption_preserves_expired_or_mismatched_challenge(monkeypatch, service_and_repository, challenge, binding):
    service, repository, _ = service_and_repository
    monkeypatch.setattr(challenges, 'time', lambda: 100)
    repository.find_active_for_update.return_value = challenge

    assert asyncio.run(service.consume(CHALLENGE_ID, binding=binding)) is None
    repository.find_active_for_update.assert_awaited_once_with(CHALLENGE_ID, 100)
    repository.delete.assert_not_awaited()


@pytest.fixture
def connection_and_cursor():
    connection = MagicMock()
    cursor = connection.cursor.return_value.__aenter__.return_value
    cursor.execute = AsyncMock()
    cursor.fetchone = AsyncMock()
    cursor.fetchall = AsyncMock(return_value=[])
    cursor.executemany = AsyncMock()
    return connection, cursor


@pytest.mark.parametrize('challenge', [AUTHENTICATION, REGISTRATION])
def test_repository_inserts_binary_values_with_bound_parameters(challenge, connection_and_cursor):
    connection, cursor = connection_and_cursor
    repository = MariaDBChallengeRepository(connection)

    asyncio.run(repository.insert(challenge))

    sql, params = cursor.execute.await_args.args
    user, session_hash = (SESSION.user_id.hex, SESSION.session_id_hash.hex()) if challenge == REGISTRATION else (None, None)
    assert 'INSERT INTO `challenge`' in sql
    assert params == (CHALLENGE_ID.hex, '00ff', challenge.binding.ceremony_type, user, session_hash, 100, 160)


@pytest.mark.parametrize(
    ('challenge', 'user_id', 'session_hash'),
    [(AUTHENTICATION, None, None), (REGISTRATION, SESSION.user_id.bytes, SESSION.session_id_hash)],
)
def test_repository_maps_rows_with_locking_read(challenge, user_id, session_hash, connection_and_cursor):
    connection, cursor = connection_and_cursor
    repository = MariaDBChallengeRepository(connection)
    cursor.fetchone.side_effect = [(b'\x00\xff', challenge.binding.ceremony_type, user_id, session_hash, 100, 160), None]

    assert asyncio.run(repository.find_active_for_update(CHALLENGE_ID, 100)) == challenge
    sql, params = cursor.execute.await_args.args
    assert 'FOR UPDATE' in sql
    assert '`created_at` <= %s' in sql
    assert '`expires_at` > %s' in sql
    assert params == (CHALLENGE_ID.hex, 100, 100)
    assert asyncio.run(repository.find_active_for_update(CHALLENGE_ID, 100)) is None


def test_transaction_repository_deletes_by_expiry_and_id(connection_and_cursor):
    connection, cursor = connection_and_cursor
    database = MagicMock()
    database.transaction.return_value.__aenter__.return_value = connection

    async def exercise():
        async with challenge_transaction(database) as repository:
            await repository.delete_expired(160)
            cursor.execute.assert_awaited_with(
                'SELECT `challenge_id` FROM `challenge` WHERE `expires_at` <= %s ORDER BY `challenge_id`', (160,)
            )
            cursor.executemany.assert_not_awaited()
            cursor.fetchall.return_value = [(CHALLENGE_ID.bytes,)]
            await repository.delete_expired(160)
            cursor.executemany.assert_awaited_once_with(
                'DELETE FROM `challenge` WHERE `challenge_id` = UNHEX(%s) AND `expires_at` <= %s',
                [(CHALLENGE_ID.hex, 160)],
            )
            await repository.delete(CHALLENGE_ID)
            cursor.execute.assert_awaited_with('DELETE FROM `challenge` WHERE `challenge_id` = UNHEX(%s)', (CHALLENGE_ID.hex,))

    asyncio.run(exercise())
    database.transaction.assert_called_once_with()
