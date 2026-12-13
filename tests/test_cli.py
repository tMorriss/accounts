import json
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid7

import pytest

from accounts.cli.main import main
from accounts.domain.session_id import SessionId
from accounts.infrastructure import database


@pytest.fixture
def db(monkeypatch):
    for key, value in dict(
        DATABASE_HOST='localhost',
        DATABASE_PORT='3306',
        DATABASE_NAME='accounts',
        DATABASE_USER='accounts',
        DATABASE_PASSWORD='test-only',
        WEBAUTHN_RP_ID='localhost',
        WEBAUTHN_ORIGINS='https://localhost',
        LOG_LEVEL='INFO',
    ).items():
        monkeypatch.setenv(key, value)
    cursor = MagicMock(execute=AsyncMock(), fetchall=AsyncMock(return_value=[]))
    connection = MagicMock(begin=AsyncMock(), commit=AsyncMock(), rollback=AsyncMock())
    connection.cursor.return_value.__aenter__.return_value = cursor
    pool = MagicMock(wait_closed=AsyncMock())
    pool.acquire.return_value.__aenter__.return_value = connection
    monkeypatch.setattr(database, 'create_pool', AsyncMock(return_value=pool))
    return cursor, connection, pool


def test_create_once(db, capsys):
    cursor, connection, pool = db
    assert main(['create-user', '管理者']) == 0
    isolation, query, insert = cursor.execute.await_args_list
    assert isolation.args == ('SET TRANSACTION ISOLATION LEVEL SERIALIZABLE',)
    assert 'LIMIT 2' in query.args[0]
    key, name, created = insert.args[1]
    assert UUID(key).version == 7 and name == '管理者' and isinstance(created, int)
    assert str(UUID(key)) in capsys.readouterr().out
    connection.commit.assert_awaited_once()
    pool.wait_closed.assert_awaited_once()
    cursor.fetchall.return_value = [(UUID(key).bytes,)]
    assert main(['create-user', '別名']) == 1
    assert '作成済み' in capsys.readouterr().err
    connection.rollback.assert_awaited_once()
    assert cursor.execute.await_count == 5


@pytest.mark.parametrize('name', [' ', 'x' * 101, 'abc\n'])
def test_invalid_name(db, name):
    assert main(['create-user', name]) == 1
    db[0].execute.assert_not_awaited()


def test_missing_user(db, capsys):
    assert main(['status']) == 0
    assert '未作成' in capsys.readouterr().out
    assert main(['issue-session']) == 1
    assert not capsys.readouterr().out


def test_issue(db, capsys, caplog):
    cursor, connection, _ = db
    user = uuid7()
    cursor.fetchall.return_value = [(user.bytes,)]
    assert main(['status']) == 0
    assert capsys.readouterr().out == f'ユーザーID: {user}\n'
    assert main(['issue-session']) == 0
    output = capsys.readouterr()
    (token,) = output.out.splitlines()
    digest = SessionId.from_encoded(token).hash()
    audit = json.loads(output.err)
    assert set(audit) == {'actor', 'operation', 'time', 'user_id'}
    assert audit['user_id'] == str(user) and audit['operation'] == 'issue-session'
    assert token not in output.err + caplog.text
    assert digest.hex() not in output.err + caplog.text
    values = cursor.execute.await_args.args[1]
    assert values[1:3] == (digest.hex(), user.hex)
    assert values[4] - values[3] == 2592000
    assert values[5:] == (None,) * 8
    assert connection.commit.await_count == 3


def test_multiple_users(db, capsys):
    db[0].fetchall.return_value = [(uuid7().bytes,), (uuid7().bytes,)]
    assert main(['issue-session']) == 1
    assert not capsys.readouterr().out


def test_commit_error(db, capsys):
    cursor, connection, pool = db
    cursor.fetchall.return_value = [(uuid7().bytes,)]
    connection.commit.side_effect = [None, RuntimeError('内部情報')]
    assert main(['issue-session']) == 1
    output = capsys.readouterr()
    assert not output.out and '内部情報' not in output.err
    pool.wait_closed.assert_awaited_once()
