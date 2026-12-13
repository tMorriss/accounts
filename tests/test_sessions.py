from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import pytest
from fastapi import BackgroundTasks

from accounts.application.services import sessions
from accounts.domain.models import Session, SessionClientMetadata
from accounts.domain.session_id import SessionId
from accounts.infrastructure.database import Database
from accounts.infrastructure.repositories.sessions import session_transaction

NOW = 1_800_000_000
TTL = 2_592_000
USER_ID = UUID('018f0000-0000-7000-8000-000000000001')
HANDLE = UUID('018f0000-0000-7000-8000-000000000002')


@pytest.fixture
def persistence(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(sessions, 'time', lambda: NOW)
    pool = MagicMock()
    connection = MagicMock(begin=AsyncMock(), commit=AsyncMock(), rollback=AsyncMock())
    cursor = MagicMock(execute=AsyncMock(), fetchone=AsyncMock())
    pool.acquire.return_value.__aenter__.return_value = connection
    connection.cursor.return_value.__aenter__.return_value = cursor
    database = Database(pool)
    service = sessions.SessionService(lambda: session_transaction(database), TTL, SessionId)
    return service, connection, cursor


@pytest.mark.parametrize('packed_address', [b'\xc0\x00\x02\x01', None])
def test_issue_commits_digest_before_cleanup(persistence, packed_address: bytes | None) -> None:
    service, connection, cursor = persistence
    metadata = SessionClientMetadata('Agent', 'Brand', '?0', 'OS', 'Brand version', 'OS version', 'Legacy version', packed_address)
    tasks = BackgroundTasks()

    issued = asyncio.run(service.issue(USER_ID, metadata=metadata, defer_cleanup=tasks.add_task))
    asyncio.run(tasks())
    digest = issued.session_id.hash()

    insert, cleanup = cursor.execute.await_args_list
    assert cleanup.args == ('DELETE FROM `session` WHERE `expires_at` <= %s', (NOW,))
    assert 'INSERT INTO `session`' in insert.args[0]
    assert insert.args[1] == (
        issued.session.session_handle.hex,
        digest.hex(),
        USER_ID.hex,
        NOW,
        NOW + TTL,
        'Agent',
        'Brand',
        '?0',
        'OS',
        'Brand version',
        'OS version',
        'Legacy version',
        packed_address.hex() if packed_address is not None else None,
    )
    assert issued.session.session_handle.version == 7
    assert issued.session.session_id_hash == digest
    assert issued.session_id.encode() not in repr(issued)
    assert repr(issued.session.session_id_hash) not in repr(issued.session)
    assert [entry[0] for entry in connection.mock_calls if entry[0] in {'begin', 'cursor', 'commit'}] == [
        'begin',
        'cursor',
        'commit',
        'begin',
        'cursor',
        'commit',
    ]
    connection.rollback.assert_not_awaited()


def test_issue_skips_cleanup_if_insert_fails(persistence) -> None:
    service, connection, cursor = persistence
    cursor.execute.side_effect = RuntimeError('insert failed')
    tasks = BackgroundTasks()

    with pytest.raises(RuntimeError, match='insert failed'):
        asyncio.run(service.issue(USER_ID, defer_cleanup=tasks.add_task))

    assert not tasks.tasks
    cursor.execute.assert_awaited_once()
    assert cursor.execute.await_args.args[1][5:] == (None,) * 8
    connection.commit.assert_not_awaited()
    connection.rollback.assert_awaited_once()


def test_issue_defers_cleanup_until_background_task_runs(persistence) -> None:
    service, connection, cursor = persistence
    tasks = BackgroundTasks()

    issued = asyncio.run(service.issue(USER_ID, defer_cleanup=tasks.add_task))

    assert issued.session.user_id == USER_ID
    connection.commit.assert_awaited_once()
    cursor.execute.assert_awaited_once()
    assert 'INSERT INTO `session`' in cursor.execute.await_args.args[0]

    asyncio.run(tasks())
    cursor.execute.assert_awaited_with('DELETE FROM `session` WHERE `expires_at` <= %s', (NOW,))
    assert connection.commit.await_count == 2


def test_issue_returns_committed_session_even_if_cleanup_fails(persistence, caplog) -> None:
    service, connection, cursor = persistence
    cursor.execute.side_effect = [1, RuntimeError('DB内部エラー')]
    tasks = BackgroundTasks()

    issued = asyncio.run(service.issue(USER_ID, defer_cleanup=tasks.add_task))
    asyncio.run(tasks())

    assert issued.session.user_id == USER_ID
    connection.commit.assert_awaited_once()
    connection.rollback.assert_awaited_once()
    assert caplog.messages == ['期限切れsessionの掃除に失敗しました。']


@pytest.mark.parametrize('found', [True, False])
def test_authenticate_reads_only_sessions_active_at_the_current_time(persistence, found: bool) -> None:
    service, _, cursor = persistence
    cursor.fetchone.return_value = (HANDLE.bytes, USER_ID.bytes, NOW, NOW + TTL) if found else None
    session_id = SessionId(bytes(range(32)))
    session_id_hash = session_id.hash()

    session = asyncio.run(service.authenticate(session_id))

    query, parameters = cursor.execute.await_args.args
    assert '`session_id_hash` = UNHEX(%s) AND `created_at` <= %s AND `expires_at` > %s' in query
    assert parameters == (session_id_hash.hex(), NOW, NOW)
    if found:
        assert session == Session(HANDLE, USER_ID, session_id_hash, NOW, NOW + TTL)
    else:
        assert session is None


@pytest.mark.parametrize('deleted', [0, 1])
def test_revoke_limits_deletion_to_the_requested_handle_and_owner(persistence, deleted: int) -> None:
    service, connection, cursor = persistence
    cursor.rowcount = deleted

    assert asyncio.run(service.revoke(USER_ID, HANDLE)) is bool(deleted)

    cursor.execute.assert_awaited_once_with(
        'DELETE FROM `session` WHERE `user_id` = UNHEX(%s) AND `session_handle` = UNHEX(%s)',
        (USER_ID.hex, HANDLE.hex),
    )
    connection.commit.assert_awaited_once()


def test_revoke_all_limits_deletion_to_the_requested_owner(persistence) -> None:
    service, connection, cursor = persistence
    cursor.rowcount = 3

    assert asyncio.run(service.revoke_all(USER_ID)) == 3

    cursor.execute.assert_awaited_once_with('DELETE FROM `session` WHERE `user_id` = UNHEX(%s)', (USER_ID.hex,))
    connection.commit.assert_awaited_once()
