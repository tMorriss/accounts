import json
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid7

import pytest
from asyncmy.errors import IntegrityError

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
        WEBAUTHN_RP_NAME='Test Accounts',
        WEBAUTHN_ORIGINS='https://localhost',
        LOG_LEVEL='INFO',
    ).items():
        monkeypatch.setenv(key, value)
    cursor = MagicMock(execute=AsyncMock(), fetchone=AsyncMock(return_value=(1,)), fetchall=AsyncMock(return_value=[]))
    connection = MagicMock(begin=AsyncMock(), commit=AsyncMock(), rollback=AsyncMock())
    connection.cursor.return_value.__aenter__.return_value = cursor
    pool = MagicMock(wait_closed=AsyncMock())
    pool.acquire.return_value.__aenter__.return_value = connection
    monkeypatch.setattr(database, 'create_pool', AsyncMock(return_value=pool))
    return cursor, connection, pool


def test_create_multiple_users(db, capsys):
    cursor, connection, pool = db
    ids = set()
    for username in ('管理者', '別名'):
        assert main(['create-user', username]) == 0
        key, name, created = cursor.execute.await_args.args[1]
        assert UUID(key).version == 7 and name == username and isinstance(created, int)
        assert str(UUID(key)) in capsys.readouterr().out
        ids.add(key)
    assert len(ids) == 2
    assert connection.commit.await_count == pool.wait_closed.await_count == 2


@pytest.mark.parametrize('code', [1062, 1048])
def test_insert_failure(db, capsys, code):
    cursor, connection, _ = db
    cursor.execute.side_effect = IntegrityError(code, '内部情報')
    assert main(['create-user', '管理者']) == 1
    output = capsys.readouterr()
    assert ('既に存在' in output.err) == (code == 1062)
    assert not output.out and '内部情報' not in output.err
    connection.rollback.assert_awaited_once()


@pytest.mark.parametrize('name', [' ', 'x' * 101, 'abc\n'])
def test_invalid_name(db, name):
    assert main(['create-user', name]) == 1
    db[0].execute.assert_not_awaited()


def test_missing_user(db, capsys):
    assert main(['status']) == 0
    assert '未作成' in capsys.readouterr().out
    db[0].fetchone.return_value = None
    assert main(['issue-session', str(uuid7())]) == 1
    assert db[0].execute.await_count == 2
    assert not capsys.readouterr().out


def test_issue(db, capsys, caplog):
    cursor, connection, pool = db
    user = uuid7()
    other = uuid7()
    cursor.fetchall.return_value = [(other.bytes, '先頭'), (user.bytes, '対象')]
    assert main(['status']) == 0
    assert capsys.readouterr().out == f'{other}\t先頭\n{user}\t対象\n'
    pool.close.reset_mock()
    cursor.fetchall.return_value = []

    def check_connection_during_cleanup(query, parameters):
        if 'SELECT `session_handle` FROM `session`' in query:
            pool.close.assert_not_called()

    cursor.execute.side_effect = check_connection_during_cleanup
    assert main(['issue-session', str(user)]) == 0
    lookup = cursor.execute.await_args_list[1]
    assert 'WHERE `user_id` = UNHEX(%s)' in lookup.args[0]
    assert lookup.args[1] == (user.hex,)
    output = capsys.readouterr()
    (token,) = output.out.splitlines()
    digest = SessionId.from_encoded(token).hash()
    audit = json.loads(output.err)
    assert set(audit) == {'actor', 'operation', 'time', 'user_id'}
    assert audit['user_id'] == str(user) and audit['operation'] == 'issue-session'
    assert token not in output.err + caplog.text
    assert digest.hex() not in output.err + caplog.text
    insert, cleanup = cursor.execute.await_args_list[-2:]
    assert 'INSERT INTO `session`' in insert.args[0]
    assert 'SELECT `session_handle` FROM `session`' in cleanup.args[0]
    values = insert.args[1]
    assert values[1:3] == (digest.hex(), user.hex)
    assert values[4] - values[3] == 2592000
    assert values[5:] == (None,) * 8
    assert connection.commit.await_count == 4
    pool.close.assert_called_once()


@pytest.mark.parametrize('args', [[], ['invalid']])
def test_issue_requires_uuid(db, args):
    with pytest.raises(SystemExit) as error:
        main(['issue-session', *args])
    assert error.value.code == 2
    db[0].execute.assert_not_awaited()


def test_commit_error(db, capsys):
    cursor, connection, pool = db
    connection.commit.side_effect = [None, RuntimeError('内部情報')]
    assert main(['issue-session', str(uuid7())]) == 1
    output = capsys.readouterr()
    assert not output.out and '内部情報' not in output.err
    pool.wait_closed.assert_awaited_once()
