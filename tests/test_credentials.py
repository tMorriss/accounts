import asyncio
import json
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import pytest
from test_main import set_environment

from accounts.application.services import sessions
from accounts.config import Settings
from accounts.domain.session_id import SessionId
from accounts.infrastructure import database
from accounts.web.security.cookies import SESSION_COOKIE_NAME

USER_ID = UUID(int=11)
ORIGIN = 'https://accounts.example'
CREDENTIAL_ID = b'\xfb\xff'


@pytest.fixture
def endpoint(monkeypatch):
    set_environment(monkeypatch)
    monkeypatch.setenv('WEBAUTHN_ORIGINS', ORIGIN)
    monkeypatch.setattr(sessions, 'time', lambda: 100)
    from accounts.main import create_app

    pool = MagicMock(wait_closed=AsyncMock())
    connection = MagicMock(begin=AsyncMock(), commit=AsyncMock(), rollback=AsyncMock())
    cursor = MagicMock(
        execute=AsyncMock(), fetchone=AsyncMock(return_value=(UUID(int=2).bytes, USER_ID.bytes, 90, 400)), fetchall=AsyncMock()
    )
    pool.acquire.return_value.__aenter__.return_value = connection
    connection.cursor.return_value.__aenter__.return_value = cursor
    monkeypatch.setattr(database, 'create_pool', AsyncMock(return_value=pool))
    app = create_app(Settings())
    cookie = f'{SESSION_COOKIE_NAME}={SessionId.generate().encode()}'.encode()

    async def request(method, path='', *, authenticated=True, origin=None):
        headers = [(b'cookie', cookie)] if authenticated else []
        if origin is not None:
            headers.append((b'origin', origin.encode()))
        scope = dict(type='http', method=method, path='/api/credentials' + path, headers=headers, query_string=b'')
        receive = AsyncMock(return_value={'type': 'http.request', 'body': b''})
        send = AsyncMock()
        await app(scope, receive, send)
        start, end = [call.args[0] for call in send.await_args_list]
        return start['status'], dict(start['headers']), end['body']

    return app, request, cursor, connection


def test_list_credentials(endpoint):
    app, request, cursor, _ = endpoint

    async def exercise():
        async with app.router.lifespan_context(app):
            assert (await request('GET', authenticated=False))[0] == 401
            known_aaguid = UUID('7c30bcef-f035-4e21-9175-5c985b4b239c')
            cursor.fetchall.return_value = [
                (CREDENTIAL_ID, '予備キー', 80, 99, known_aaguid.bytes),
                (b'unknown', None, 85, None, UUID(int=7).bytes),
                (b'other', None, 90, None, None),
            ]
            status, headers, body = await request('GET')
            assert status == 200
            assert headers[b'cache-control'] == b'no-store'
            items = json.loads(body)
            assert items[0].pop('authenticator_icon_dark').startswith('data:image/svg+xml;base64,')
            assert items == [
                {
                    'credential_id': '-_8',
                    'display_name': '予備キー',
                    'created_at': 80,
                    'last_used_at': 99,
                    'aaguid': str(known_aaguid),
                    'authenticator_name': 'TeamPass',
                },
                {
                    'credential_id': 'dW5rbm93bg',
                    'display_name': None,
                    'created_at': 85,
                    'last_used_at': None,
                    'aaguid': str(UUID(int=7)),
                    'authenticator_name': None,
                    'authenticator_icon_dark': None,
                },
                {
                    'credential_id': 'b3RoZXI',
                    'display_name': None,
                    'created_at': 90,
                    'last_used_at': None,
                    'aaguid': None,
                    'authenticator_name': None,
                    'authenticator_icon_dark': None,
                },
            ]
            query, params = cursor.execute.await_args.args
            assert 'WHERE `user_id` = UNHEX(%s)' in query
            assert params == (USER_ID.hex,)
            cursor.fetchall.return_value = []
            assert (await request('GET'))[::2] == (200, b'[]')
            cursor.fetchall.side_effect = RuntimeError('internal')
            assert (await request('GET'))[::2] == (500, b'')

    asyncio.run(exercise())


@pytest.mark.parametrize('invalid_id', ['A', '-_9', '-_8=', '日本語', 'A' * 1367])
def test_delete_rejects_invalid_id(endpoint, invalid_id):
    app, request, cursor, _ = endpoint

    async def exercise():
        async with app.router.lifespan_context(app):
            status, _, body = await request('DELETE', '/' + invalid_id, origin=ORIGIN)
            assert status == 404 and json.loads(body) == {'detail': 'パスキーが見つかりません。'}
            cursor.execute.assert_awaited_once()

    asyncio.run(exercise())


def test_delete_requires_session_and_origin(endpoint):
    app, request, cursor, _ = endpoint

    async def exercise():
        async with app.router.lifespan_context(app):
            assert (await request('DELETE', '/-_8', authenticated=False, origin=ORIGIN))[0] == 401
            for authenticated in (True, False):
                for origin in (None, 'https://other.example'):
                    status, headers, _ = await request('DELETE', '/-_8', authenticated=authenticated, origin=origin)
                    assert status == 403 and b'set-cookie' not in headers
            cursor.execute.assert_not_awaited()

    asyncio.run(exercise())


def test_delete_credential(endpoint):
    app, request, cursor, connection = endpoint

    async def exercise():
        async with app.router.lifespan_context(app):
            cursor.fetchall.return_value = [(b'other',)]
            status, _, body = await request('DELETE', '/-_8', origin=ORIGIN)
            assert status == 404 and json.loads(body) == {'detail': 'パスキーが見つかりません。'}
            query, params = cursor.execute.await_args.args
            assert 'FOR UPDATE' in query and 'WHERE `user_id` = UNHEX(%s)' in query
            assert params == (USER_ID.hex,)
            cursor.fetchall.return_value = [(CREDENTIAL_ID,)]
            status, _, body = await request('DELETE', '/-_8', origin=ORIGIN)
            assert status == 409 and '管理CLI' in json.loads(body)['detail']
            assert 'FOR UPDATE' in cursor.execute.await_args.args[0]
            cursor.fetchall.return_value = [(CREDENTIAL_ID,), (b'other',)]
            status, headers, body = await request('DELETE', '/-_8', origin=ORIGIN)
            assert status == 204 and body == b'' and b'set-cookie' not in headers
            query, params = cursor.execute.await_args.args
            assert query == 'DELETE FROM `credential` WHERE `user_id` = UNHEX(%s) AND `credential_id` = UNHEX(%s)'
            assert params == (USER_ID.hex, CREDENTIAL_ID.hex())
            cursor.fetchall.side_effect = RuntimeError('internal')
            assert (await request('DELETE', '/-_8', origin=ORIGIN))[::2] == (500, b'')
            connection.rollback.assert_awaited_once()

    asyncio.run(exercise())
