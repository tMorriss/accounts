import asyncio
import json
from ipaddress import ip_address
from unittest.mock import AsyncMock, MagicMock, Mock
from uuid import UUID

import pytest
from test_main import set_environment

from accounts.application.services import sessions
from accounts.config import Settings
from accounts.domain.session_id import SessionId
from accounts.infrastructure import database
from accounts.web.security.cookies import SESSION_COOKIE_NAME

USER_ID = UUID(int=1)
CURRENT_HANDLE = UUID(int=2)
OTHER_HANDLE = UUID(int=3)
ORIGIN = 'https://accounts.example'
NOW = 100


@pytest.fixture(params=[None, 'accounts.example'])
def endpoint(monkeypatch, request):
    set_environment(monkeypatch)
    monkeypatch.setenv('WEBAUTHN_ORIGINS', ORIGIN)
    if request.param is not None:
        monkeypatch.setenv('COOKIE_DOMAIN', request.param)
    else:
        monkeypatch.delenv('COOKIE_DOMAIN', raising=False)
    monkeypatch.setattr(sessions, 'time', lambda: NOW)

    from accounts.main import create_app

    pool = MagicMock(wait_closed=AsyncMock())
    connection = MagicMock(begin=AsyncMock(), commit=AsyncMock(), rollback=AsyncMock())
    cursor = MagicMock(
        execute=AsyncMock(), fetchone=AsyncMock(return_value=(CURRENT_HANDLE.bytes, USER_ID.bytes, 90, 400)), fetchall=AsyncMock()
    )
    pool.acquire.return_value.__aenter__.return_value = connection
    connection.cursor.return_value.__aenter__.return_value = cursor
    monkeypatch.setattr(database, 'create_pool', AsyncMock(return_value=pool))
    app = create_app(Settings())
    session_id = SessionId.generate()
    cookie = f'{SESSION_COOKIE_NAME}={session_id.encode()}'.encode()

    async def send_request(method, path='/api/sessions', *, authenticated=True, origins=()):
        headers = [(b'cookie', cookie)] if authenticated else []
        headers.extend((b'origin', origin.encode()) for origin in origins)
        scope = dict(type='http', method=method, path=path, headers=headers, query_string=b'')
        receive = AsyncMock(return_value={'type': 'http.request', 'body': b''})
        send = AsyncMock()
        await app(scope, receive, send)
        start, end = [call.args[0] for call in send.await_args_list]
        return start['status'], dict(start['headers']), end['body']

    return app, send_request, cursor, connection, request.param, session_id


def test_list_sessions(endpoint, monkeypatch):
    app, request, cursor, _, _, session_id = endpoint
    schedule_cleanup = Mock()
    monkeypatch.setattr(sessions.SessionService, 'schedule_cleanup', schedule_cleanup)

    async def exercise():
        async with app.router.lifespan_context(app):
            assert (await request('GET', authenticated=False))[0] == 401
            schedule_cleanup.assert_not_called()
            metadata = ('Agent', 'Brand', '?0', 'OS', 'Brand version', 'OS version', 'Legacy version')
            cursor.fetchall.return_value = [
                (CURRENT_HANDLE.bytes, 90, 400, *metadata, ip_address('192.0.2.1').packed),
                (OTHER_HANDLE.bytes, 91, 401, *metadata, ip_address('2001:db8::1').packed),
                (UUID(int=4).bytes, 92, 402, *(None,) * 8),
            ]
            status, headers, body = await request('GET')
            schedule_cleanup.assert_called_once_with()
            assert status == 200
            assert headers[b'cache-control'] == b'no-store'
            assert b'set-cookie' not in headers
            keys = (
                'user_agent',
                'sec_ch_ua',
                'sec_ch_ua_mobile',
                'sec_ch_ua_platform',
                'sec_ch_ua_full_version_list',
                'sec_ch_ua_platform_version',
                'sec_ch_ua_full_version',
            )
            assert json.loads(body) == [
                {
                    'session_handle': str(CURRENT_HANDLE),
                    'created_at': 90,
                    'expires_at': 400,
                    'ip_address': '192.0.2.1',
                    **dict(zip(keys, metadata, strict=True)),
                },
                {
                    'session_handle': str(OTHER_HANDLE),
                    'created_at': 91,
                    'expires_at': 401,
                    'ip_address': '2001:db8::1',
                    **dict(zip(keys, metadata, strict=True)),
                },
                {'session_handle': str(UUID(int=4)), 'created_at': 92, 'expires_at': 402, 'ip_address': None, **dict.fromkeys(keys)},
            ]
            assert session_id.encode().encode() not in body
            assert session_id.hash().hex().encode() not in body
            query, params = cursor.execute.await_args.args
            assert 'session_id_hash' not in query
            assert 'WHERE `user_id` = UNHEX(%s) AND `created_at` <= %s AND `expires_at` > %s' in query
            assert 'ORDER BY `created_at`, `session_handle`' in query
            assert 'AND `created_at` > %s' in query
            assert params == (USER_ID.hex, NOW, NOW, NOW - 2_592_000)

            cursor.fetchall.return_value = []
            assert (await request('GET'))[::2] == (200, b'[]')
            cursor.fetchall.side_effect = RuntimeError('DB内部エラー')
            assert (await request('GET'))[::2] == (500, b'')
            assert schedule_cleanup.call_count == 2

    asyncio.run(exercise())


@pytest.mark.parametrize(
    ('method', 'path'),
    [('DELETE', f'/api/sessions/{OTHER_HANDLE}'), ('DELETE', '/api/sessions'), ('POST', '/api/logout')],
)
def test_mutations_require_session_and_one_allowed_origin(endpoint, method, path):
    app, request, cursor, _, _, _ = endpoint

    async def exercise():
        async with app.router.lifespan_context(app):
            status, headers, _ = await request(method, path, authenticated=False, origins=(ORIGIN,))
            assert status == 401 and b'Max-Age=0' in headers[b'set-cookie']
            assert headers[b'cache-control'] == b'no-store'
            for origins in ((), ('https://other.example',), (ORIGIN, ORIGIN)):
                for authenticated in (True, False):
                    status, headers, _ = await request(method, path, authenticated=authenticated, origins=origins)
                    assert status == 403 and b'set-cookie' not in headers
                    assert headers[b'cache-control'] == b'no-store'
            cursor.execute.assert_not_awaited()

    asyncio.run(exercise())


def test_session_lookup_error_preserves_cookie_and_hides_internal_details(endpoint):
    app, request, cursor, _, _, _ = endpoint

    async def exercise():
        async with app.router.lifespan_context(app):
            cursor.fetchone.side_effect = RuntimeError('internal database details')
            status, headers, body = await request('GET')
            assert status == 500 and b'internal' not in body
            assert headers[b'cache-control'] == b'no-store'
            assert b'set-cookie' not in headers

    asyncio.run(exercise())


def test_individual_revocation_matches_owner_and_handle(endpoint):
    app, request, cursor, _, _, _ = endpoint

    async def exercise():
        async with app.router.lifespan_context(app):
            malformed = await request('DELETE', '/api/sessions/invalid', origins=(ORIGIN,))
            assert malformed[0] == 404
            cursor.execute.assert_awaited_once()
            cursor.rowcount = 0
            missing = await request('DELETE', f'/api/sessions/{OTHER_HANDLE}', origins=(ORIGIN,))
            assert missing == malformed
            assert cursor.execute.await_args.args == (
                'DELETE FROM `session` WHERE `user_id` = UNHEX(%s) AND `session_handle` = UNHEX(%s)',
                (USER_ID.hex, OTHER_HANDLE.hex),
            )
            cursor.rowcount = 1
            status, headers, body = await request('DELETE', f'/api/sessions/{OTHER_HANDLE}', origins=(ORIGIN,))
            assert (status, body) == (204, b'')
            assert b'set-cookie' not in headers
            assert (await request('GET'))[0] == 200

    asyncio.run(exercise())


@pytest.mark.parametrize(
    ('method', 'path', 'parameters'),
    [
        ('DELETE', f'/api/sessions/{CURRENT_HANDLE}', (USER_ID.hex, CURRENT_HANDLE.hex)),
        ('DELETE', '/api/sessions', (USER_ID.hex,)),
        ('POST', '/api/logout', (USER_ID.hex, CURRENT_HANDLE.hex)),
    ],
)
def test_revoking_current_session_commits_and_clears_cookie(endpoint, method, path, parameters):
    app, request, cursor, connection, domain, _ = endpoint

    async def exercise():
        async with app.router.lifespan_context(app):
            cursor.rowcount = 1
            status, headers, body = await request(method, path, origins=(ORIGIN,))
            assert (status, body) == (204, b'')
            assert cursor.execute.await_args.args[1] == parameters
            assert connection.commit.await_count == 2
            cookie = headers[b'set-cookie']
            for attribute in (b'__Secure-auth=""', b'Max-Age=0', b'Path=/', b'Secure', b'HttpOnly', b'SameSite=lax'):
                assert attribute in cookie
            if domain is None:
                assert b'Domain=' not in cookie
            else:
                assert b'Domain=' + domain.encode() in cookie
            cursor.fetchone.return_value = None
            assert (await request('GET'))[0] == 401

    asyncio.run(exercise())


@pytest.mark.parametrize(
    ('method', 'path'),
    [('DELETE', f'/api/sessions/{CURRENT_HANDLE}'), ('DELETE', '/api/sessions'), ('POST', '/api/logout')],
)
def test_revocation_failure_rolls_back_and_keeps_cookie(endpoint, method, path):
    app, request, cursor, connection, _, _ = endpoint

    async def exercise():
        async with app.router.lifespan_context(app):
            cursor.execute.side_effect = [1, RuntimeError('DB内部エラー')]
            status, headers, body = await request(method, path, origins=(ORIGIN,))
            assert (status, body) == (500, b'')
            assert b'set-cookie' not in headers
            connection.rollback.assert_awaited_once()

    asyncio.run(exercise())
