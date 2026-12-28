import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import pytest
from test_main import set_environment
from test_webauthn import CREDENTIAL_ID, ORIGIN, RP_ID, SESSION, assertion, decode
from test_webauthn import private_key as private_key
from test_webauthn import public_key as public_key

from accounts.application.services import challenges
from accounts.config import Settings
from accounts.domain.session_id import SessionId
from accounts.infrastructure import database
from accounts.infrastructure.webauthn.py_webauthn_adapter import PyWebAuthnAdapter
from accounts.web.routes import authentication as authentication_routes


@pytest.fixture
def endpoint(monkeypatch):
    set_environment(monkeypatch)
    monkeypatch.setenv('WEBAUTHN_ORIGINS', ORIGIN)
    monkeypatch.setenv('WEBAUTHN_RP_ID', RP_ID)
    from accounts.main import create_app

    pool = MagicMock(wait_closed=AsyncMock())
    connection = MagicMock(begin=AsyncMock(), commit=AsyncMock(), rollback=AsyncMock())
    cursor = MagicMock(execute=AsyncMock(), fetchone=AsyncMock(), fetchall=AsyncMock(return_value=[]))
    pool.acquire.return_value.__aenter__.return_value = connection
    connection.cursor.return_value.__aenter__.return_value = cursor
    monkeypatch.setattr(database, 'create_pool', AsyncMock(return_value=pool))
    app = create_app(Settings())

    async def post(path, body=None, origin=ORIGIN):
        headers = [
            (b'origin', origin.encode()),
            (b'user-agent', b'test'),
            (b'sec-ch-ua-platform-version', b'123'),
            (b'x-forwarded-for', b'192.0.2.1'),
            (b'cookie', b'__Secure-auth=old'),
        ]
        scope = dict(
            type='http', method='POST', path='/api/authentication/' + path, headers=headers, query_string=b'', client=('127.0.0.1', 80)
        )
        receive = AsyncMock(return_value={'type': 'http.request', 'body': json.dumps(body).encode()})
        send = AsyncMock()
        await app(scope, receive, send)
        start, end = [call.args[0] for call in send.await_args_list]
        return start['status'], dict(start['headers']), end['body']

    return app, post, cursor, connection


@pytest.mark.parametrize(
    'case',
    ['success', 'zero', 'unknown', 'owner', 'key', 'counter', 'eligible', 'replay', 'rollback', 'missing', 'expired', 'wrong_ceremony'],
)
def test_login(endpoint, private_key, public_key, case, monkeypatch):
    app, post, cursor, connection = endpoint

    async def exercise():
        async with app.router.lifespan_context(app):
            status, headers, data = await post('options')
            assert status == 200 and headers[b'cache-control'] == b'no-store'
            assert b'Sec-CH-UA-Platform-Version' in headers[b'accept-ch']
            options = json.loads(data)
            nonce = decode(options['public_key']['challenge'])
            params = cursor.execute.await_args_list[0].args[1]
            assert params[:3] == (UUID(options['challenge_id']).hex, nonce.hex(), 'authentication')
            monkeypatch.setattr(challenges, 'time', lambda: params[-1] if case == 'expired' else params[-2])
            challenge = (nonce, 'authentication', None, None, *params[-2:])
            owner = SESSION.user_id.bytes
            credential = {
                'unknown': None,
                'owner': (bytes(16), public_key, 0, None),
                'key': (owner, b'other', 0, None),
                'counter': (owner, public_key, 2, 1),
                'eligible': (owner, public_key, 0, 0),
            }.get(case, (owner, public_key, 0, None))
            count = 0 if case == 'zero' else 2
            body = {'challenge_id': options['challenge_id'], 'user_id': str(UUID(int=0))}
            if case != 'missing':
                body['assertion'] = json.loads(assertion(private_key, nonce, count=count))
            consumable = case not in ('replay', 'expired', 'wrong_ceremony')
            challenge_row = {
                'replay': None,
                'expired': None,
                'wrong_ceremony': (nonce, 'registration', owner, SESSION.session_id_hash, *params[-2:]),
            }.get(case, challenge)
            rows = [challenge_row]
            if consumable and case != 'missing':
                rows.append(credential)
            cursor.fetchone.side_effect = rows

            request = asyncio.current_task()
            transactions = []
            verify_authentication = PyWebAuthnAdapter.verify_authentication

            async def begin():
                if asyncio.current_task() is request:
                    transactions.append('begin')

            async def commit():
                if asyncio.current_task() is request:
                    transactions.append('commit')

            async def verify_assertion(adapter, response, challenge_value, credential):
                assert transactions == ['begin', 'commit', 'begin']
                (read,) = [call.args[0] for call in cursor.execute.await_args_list if 'FROM `credential`' in call.args[0]]
                assert 'FOR UPDATE' in read
                return await verify_authentication(adapter, response, challenge_value, credential)

            connection.begin.side_effect = begin
            connection.commit.side_effect = commit
            monkeypatch.setattr(PyWebAuthnAdapter, 'verify_authentication', verify_assertion)

            async def execute(query, params):
                if 'DELETE FROM `challenge` WHERE `challenge_id`' in query:
                    assert transactions == ['begin']
                if any(sql in query for sql in ('FROM `credential`', 'UPDATE `credential`', 'INSERT INTO `session`')):
                    assert transactions == ['begin', 'commit', 'begin']
                if case == 'rollback' and 'INSERT INTO `session`' in query:
                    raise RuntimeError('internal')

            cursor.execute.side_effect = execute
            status, headers, data = await post('verify', body)
            cookie = headers[b'set-cookie'].decode()
            assert not data and 'HttpOnly' in cookie and 'Secure' in cookie and 'SameSite=lax' in cookie
            queries = [call.args for call in cursor.execute.await_args_list]
            assert cursor.fetchone.await_count == len(rows)
            (challenge_read,) = [q for q, _ in queries if 'FROM `challenge`' in q and '`challenge_id` = UNHEX(%s)' in q and 'SELECT' in q]
            assert 'FOR UPDATE' in challenge_read
            assert '`created_at` <= %s' in challenge_read
            assert '`expires_at` > %s' in challenge_read
            (challenge_read_params,) = [p for q, p in queries if q == challenge_read]
            lookup_now = params[-1] if case == 'expired' else params[-2]
            assert challenge_read_params == (UUID(options['challenge_id']).hex, lookup_now, lookup_now)
            challenge_deletes = [q for q, _ in queries if 'DELETE FROM `challenge` WHERE `challenge_id`' in q]
            assert len(challenge_deletes) == consumable
            writes = [p for q, p in queries if 'INSERT INTO `session`' in q]
            if case in ('success', 'zero'):
                assert status == 204
                (update,) = [p for q, p in queries if 'UPDATE `credential`' in q]
                assert update[:2] == (True, count) and update[3] == CREDENTIAL_ID.hex()
                (session,) = writes
                token = SessionId.from_encoded(cookie.split(';')[0].split('=')[1])
                assert session[1:3] == (token.hash().hex(), SESSION.user_id.hex)
                assert (session[5], session[10], session[-1]) == ('test', '123', '7f000001')
                cursor.fetchone.side_effect = [None]
                assert (await post('verify', body))[0] == 401
            else:
                assert b'Max-Age=0' in headers[b'set-cookie']
                if case == 'rollback':
                    assert status == 500
                    connection.rollback.assert_awaited_once()
                    cursor.fetchone.side_effect = [None]
                    assert (await post('verify', body))[0] == 401
                else:
                    assert status == 401 and not writes
        assert any('SELECT `session_handle` FROM `session`' in call.args[0] for call in cursor.execute.await_args_list) == (
            case in ('success', 'zero')
        )

    asyncio.run(exercise())


def test_unserializable_assertion_consumes_challenge(endpoint, monkeypatch):
    app, post, cursor, _ = endpoint
    monkeypatch.setattr(challenges, 'time', lambda: 100)
    monkeypatch.setattr(authentication_routes, 'json', SimpleNamespace(dumps=MagicMock(side_effect=RecursionError)))
    cursor.fetchone.return_value = (b'nonce', 'authentication', None, None, 90, 150)
    challenge_id = UUID(int=4)

    async def exercise():
        async with app.router.lifespan_context(app):
            status, headers, data = await post('verify', {'challenge_id': str(challenge_id), 'assertion': {}})
            assert status == 401 and not data and b'Max-Age=0' in headers[b'set-cookie']
            cursor.execute.assert_awaited_with('DELETE FROM `challenge` WHERE `challenge_id` = UNHEX(%s)', (challenge_id.hex,))

    asyncio.run(exercise())


def test_errors_and_origin(endpoint):
    app, post, cursor, connection = endpoint

    async def exercise():
        async with app.router.lifespan_context(app):
            assert (await post('options', origin='https://other.example'))[0] == 403
            assert (await post('verify', {}))[0] == 401
            assert (await post('verify', {'challenge_id': 10**31, 'assertion': {}}))[0] == 401
            cursor.execute.assert_not_awaited()
            cursor.execute.side_effect = RuntimeError('internal')
            assert (await post('options'))[::2] == (500, b'')
            assert 'requestBody' in app.openapi()['paths']['/api/authentication/verify']['post']

    asyncio.run(exercise())
