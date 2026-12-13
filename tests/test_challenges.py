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

    return ChallengeService(transaction), repository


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
    service = ChallengeService(transaction)
    tasks = BackgroundTasks()

    issued = asyncio.run(service.issue(binding=binding, defer_cleanup=tasks.add_task))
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
    service, repository = service_and_repository
    monkeypatch.setattr(challenges, 'time', lambda: 100)
    tasks = BackgroundTasks()

    issued = asyncio.run(service.issue(binding=ChallengeBinding.authentication(), defer_cleanup=tasks.add_task))

    repository.insert.assert_awaited_once_with(issued)
    repository.delete_expired.assert_not_awaited()
    asyncio.run(tasks())
    repository.delete_expired.assert_awaited_once_with(100)


def test_issue_returns_challenge_even_if_cleanup_fails(service_and_repository, caplog):
    service, repository = service_and_repository
    repository.delete_expired.side_effect = RuntimeError('DB内部エラー')
    tasks = BackgroundTasks()

    issued = asyncio.run(service.issue(binding=ChallengeBinding.authentication(), defer_cleanup=tasks.add_task))
    asyncio.run(tasks())

    repository.insert.assert_awaited_once_with(issued)
    assert caplog.messages == ['期限切れchallengeの掃除に失敗しました。']


def test_registration_requires_session():
    with pytest.raises(TypeError, match='認証済みsessionが必要'):
        ChallengeBinding.registration(None)


def test_issue_requires_explicit_binding(service_and_repository):
    service, repository = service_and_repository
    tasks = BackgroundTasks()

    with pytest.raises(TypeError, match='binding'):
        asyncio.run(service.issue(defer_cleanup=tasks.add_task))
    assert repository.mock_calls == []


def test_pending_lookup_does_not_lock_or_delete(monkeypatch, service_and_repository):
    service, repository = service_and_repository
    monkeypatch.setattr(challenges, 'time', lambda: 100)
    repository.find.return_value = REGISTRATION

    assert asyncio.run(service.find_pending(CHALLENGE_ID, binding=ChallengeBinding.registration(SESSION))) == REGISTRATION
    repository.find.assert_awaited_once_with(CHALLENGE_ID, for_update=False)
    repository.delete.assert_not_awaited()


def test_consumption_locks_then_deletes_only_once(monkeypatch, service_and_repository):
    service, repository = service_and_repository
    monkeypatch.setattr(challenges, 'time', lambda: 159)
    repository.find.side_effect = [AUTHENTICATION, None]

    binding = ChallengeBinding.authentication()
    assert asyncio.run(service.consume(CHALLENGE_ID, binding=binding)) == AUTHENTICATION
    assert asyncio.run(service.consume(CHALLENGE_ID, binding=binding)) is None
    assert [call[0] for call in repository.mock_calls] == ['find', 'delete', 'find']
    repository.find.assert_awaited_with(CHALLENGE_ID, for_update=True)
    repository.delete.assert_awaited_once_with(CHALLENGE_ID)


@pytest.mark.parametrize(
    ('challenge', 'binding', 'now'),
    [
        (AUTHENTICATION, ChallengeBinding.authentication(), 160),
        (AUTHENTICATION, ChallengeBinding.authentication(), 99),
        (REGISTRATION, ChallengeBinding.authentication(), 100),
        (AUTHENTICATION, ChallengeBinding.registration(SESSION), 100),
        (REGISTRATION, ChallengeBinding.registration(replace(SESSION, user_id=UUID(int=4))), 100),
        (REGISTRATION, ChallengeBinding.registration(replace(SESSION, session_id_hash=b'\xff' * 32)), 100),
    ],
)
def test_consumption_preserves_expired_or_mismatched_challenge(monkeypatch, service_and_repository, challenge, binding, now):
    service, repository = service_and_repository

    def clock():
        repository.find.assert_awaited_once_with(CHALLENGE_ID, for_update=True)
        return now

    monkeypatch.setattr(challenges, 'time', clock)
    repository.find.return_value = challenge

    assert asyncio.run(service.consume(CHALLENGE_ID, binding=binding)) is None
    repository.delete.assert_not_awaited()


@pytest.fixture
def connection_and_cursor():
    connection = MagicMock()
    cursor = connection.cursor.return_value.__aenter__.return_value
    cursor.execute = AsyncMock()
    cursor.fetchone = AsyncMock()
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
    ('challenge', 'user_id', 'session_hash', 'for_update'),
    [(AUTHENTICATION, None, None, False), (REGISTRATION, SESSION.user_id.bytes, SESSION.session_id_hash, True)],
)
def test_repository_maps_rows_and_chooses_locking_read(challenge, user_id, session_hash, for_update, connection_and_cursor):
    connection, cursor = connection_and_cursor
    repository = MariaDBChallengeRepository(connection)
    cursor.fetchone.side_effect = [(b'\x00\xff', challenge.binding.ceremony_type, user_id, session_hash, 100, 160), None]

    assert asyncio.run(repository.find(CHALLENGE_ID, for_update=for_update)) == challenge
    sql, params = cursor.execute.await_args.args
    assert ('FOR UPDATE' in sql) is for_update
    assert params == (CHALLENGE_ID.hex,)
    assert asyncio.run(repository.find(CHALLENGE_ID)) is None


def test_transaction_repository_deletes_by_expiry_and_id(connection_and_cursor):
    connection, cursor = connection_and_cursor
    database = MagicMock()
    database.transaction.return_value.__aenter__.return_value = connection

    async def exercise():
        async with challenge_transaction(database) as repository:
            await repository.delete_expired(160)
            cursor.execute.assert_awaited_with('DELETE FROM `challenge` WHERE `expires_at` <= %s', (160,))
            await repository.delete(CHALLENGE_ID)
            cursor.execute.assert_awaited_with('DELETE FROM `challenge` WHERE `challenge_id` = UNHEX(%s)', (CHALLENGE_ID.hex,))

    asyncio.run(exercise())
    database.transaction.assert_called_once_with()
