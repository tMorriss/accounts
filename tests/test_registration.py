import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import pytest
from asyncmy.errors import IntegrityError
from test_main import set_environment
from test_webauthn import CREDENTIAL_ID, ORIGIN, RP_ID, attestation, decode
from test_webauthn import private_key as private_key
from test_webauthn import public_key as public_key

from accounts.application.services import challenges, registration, sessions
from accounts.config import Settings
from accounts.domain.session_id import SessionId
from accounts.infrastructure import database
from accounts.web.routes import registration as registration_routes
from accounts.web.security.cookies import SESSION_COOKIE_NAME

USER_ID = UUID(int=1)
SESSION_ID = SessionId.generate()
SESSION_ROW = (UUID(int=2).bytes, USER_ID.bytes, 90, 400)


@pytest.fixture
def endpoint(monkeypatch):
    set_environment(monkeypatch)
    monkeypatch.setenv('WEBAUTHN_ORIGINS', ORIGIN)
    monkeypatch.setenv('WEBAUTHN_RP_ID', RP_ID)
    from accounts.main import create_app

    for module in (challenges, registration, sessions):
        monkeypatch.setattr(module, 'time', lambda: 100)
    pool = MagicMock(wait_closed=AsyncMock())
    connection = MagicMock(begin=AsyncMock(), commit=AsyncMock(), rollback=AsyncMock())
    cursor = MagicMock(execute=AsyncMock(), fetchone=AsyncMock(), fetchall=AsyncMock(return_value=[]))
    pool.acquire.return_value.__aenter__.return_value = connection
    connection.cursor.return_value.__aenter__.return_value = cursor
    monkeypatch.setattr(database, 'create_pool', AsyncMock(return_value=pool))
    app = create_app(Settings())

    async def post(path, body=None, *, origin=ORIGIN, session_id=SESSION_ID):
        headers = [(b'origin', origin.encode())]
        if session_id is not None:
            headers.append((b'cookie', f'{SESSION_COOKIE_NAME}={session_id.encode()}'.encode()))
        scope = dict(type='http', method='POST', path='/api/credentials/' + path, headers=headers, query_string=b'')
        receive = AsyncMock(return_value={'type': 'http.request', 'body': json.dumps(body).encode()})
        send = AsyncMock()
        await app(scope, receive, send)
        start, end = [call.args[0] for call in send.await_args_list]
        return start['status'], dict(start['headers']), end['body']

    return app, post, cursor, connection


def test_options_require_origin_and_session(endpoint):
    app, post, cursor, _ = endpoint

    async def exercise():
        async with app.router.lifespan_context(app):
            for path in ('options', 'verify'):
                assert (await post(path, origin='https://other.example'))[0] == 403
                status, headers, _ = await post(path, session_id=None)
                assert status == 401 and b'Max-Age=0' in headers[b'set-cookie']
            cursor.execute.assert_not_awaited()
            cursor.fetchone.side_effect = [SESSION_ROW, None]
            assert (await post('options'))[::2] == (500, b'')
            cursor.fetchone.side_effect = [SESSION_ROW]
            cursor.execute.side_effect = [None, RuntimeError('internal')]
            assert (await post('options'))[::2] == (500, b'')
            schema = app.openapi()['paths']['/api/credentials/verify']['post']
            assert schema['requestBody']['content']['application/json']['schema']['required'] == ['challenge_id', 'attestation']

    asyncio.run(exercise())


def test_unserializable_attestation_consumes_challenge(endpoint, monkeypatch):
    app, post, cursor, _ = endpoint
    timed_challenge = (b'nonce', 'registration', USER_ID.bytes, SESSION_ID.hash(), 90, 150)
    cursor.fetchone.side_effect = [SESSION_ROW, timed_challenge]
    monkeypatch.setattr(registration_routes, 'json', SimpleNamespace(dumps=MagicMock(side_effect=RecursionError)))

    async def exercise():
        async with app.router.lifespan_context(app):
            assert (await post('verify', {'challenge_id': str(UUID(int=4)), 'attestation': {}}))[0] == 400
        assert any('DELETE FROM `challenge` WHERE `challenge_id`' in call.args[0] for call in cursor.execute.await_args_list)

    asyncio.run(exercise())


def test_challenge_id_must_be_a_json_string(endpoint):
    app, post, cursor, _ = endpoint
    cursor.fetchone.return_value = SESSION_ROW

    async def exercise():
        async with app.router.lifespan_context(app):
            assert (await post('verify', {'challenge_id': 1, 'attestation': {}}))[0] == 400
        cursor.execute.assert_awaited_once()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    'case',
    [
        'first',
        'additional',
        'duplicate',
        'invalid',
        'name_too_long',
        'malformed',
        'wrong_session',
        'expired',
        'revoked',
        'session_expired',
        'session_expired_during_lock',
        'session_clock_rollback',
        'replay',
        'rollback',
    ],
)
def test_registration(endpoint, public_key, case, monkeypatch):
    app, post, cursor, connection = endpoint

    async def exercise():
        async with app.router.lifespan_context(app):
            cursor.fetchone.side_effect = [SESSION_ROW, ('owner',)]
            status, headers, data = await post('options')
            assert status == 200 and headers[b'cache-control'] == b'no-store'
            assert b'set-cookie' not in headers
            options = json.loads(data)
            key = options['public_key']
            assert key['user']['name'] == 'owner' and decode(key['user']['id']) == USER_ID.bytes
            assert key['user']['displayName'] == 'owner'
            assert key['authenticatorSelection']['residentKey'] == 'required'
            assert key['authenticatorSelection']['userVerification'] == 'required'
            challenge_id = UUID(options['challenge_id'])
            nonce = decode(key['challenge'])
            (issued,) = [p for q, p in (c.args for c in cursor.execute.await_args_list) if 'INSERT INTO `challenge`' in q]
            assert issued == (challenge_id.hex, nonce.hex(), 'registration', USER_ID.hex, SESSION_ID.hash().hex(), 100, 160)

            response = attestation(
                public_key,
                nonce,
                transports=['internal'] if case == 'additional' else None,
                origin='https://other.example' if case == 'invalid' else ORIGIN,
            )
            body = {'challenge_id': str(challenge_id), 'attestation': json.loads(response), 'user_id': str(UUID(int=3))}
            if case == 'additional':
                body['display_name'] = '予備キー'
            if case == 'name_too_long':
                body['display_name'] = 'a' * 101
            if case == 'malformed':
                body['challenge_id'] = 'invalid'

            binding = SESSION_ID.hash() if case != 'wrong_session' else bytes(32)
            deadline = 100 if case == 'expired' else 160
            challenge = (nonce, 'registration', USER_ID.bytes, binding, 90, deadline)
            cursor.fetchone.side_effect = [
                SESSION_ROW,
                None if case in ('replay', 'expired') else challenge,
                None if case in ('revoked', 'session_expired') else SESSION_ROW,
            ]

            async def execute(query, params):
                if 'FROM `session`' in query and 'FOR UPDATE' in query:
                    if case == 'session_expired_during_lock':
                        monkeypatch.setattr(registration, 'time', lambda: SESSION_ROW[3])
                    if case == 'session_clock_rollback':
                        monkeypatch.setattr(registration, 'time', lambda: SESSION_ROW[2] - 1)
                if 'INSERT INTO `credential`' in query:
                    if case == 'duplicate':
                        raise IntegrityError(1062, 'internal')
                    if case == 'rollback':
                        raise IntegrityError(1452, 'internal')

            cursor.execute.side_effect = execute
            cursor.execute.reset_mock()
            status, headers, data = await post('verify', body)
            assert headers[b'cache-control'] == b'no-store' and b'set-cookie' not in headers
            calls = [c.args for c in cursor.execute.await_args_list]
            deletes = [q for q, _ in calls if 'DELETE FROM `challenge` WHERE `challenge_id`' in q]
            inserts = [p for q, p in calls if 'INSERT INTO `credential`' in q]
            assert len(deletes) == (0 if case in ('malformed', 'wrong_session', 'expired', 'replay') else 1)
            assert bool(inserts) == (case in ('first', 'additional', 'duplicate', 'rollback'))

            if case in ('first', 'additional'):
                assert status == 204 and data == b''
                (params,) = inserts
                assert params == (
                    CREDENTIAL_ID.hex(),
                    USER_ID.hex,
                    public_key.hex(),
                    0,
                    '["internal"]' if case == 'additional' else None,
                    UUID(int=3).hex,
                    True,
                    True,
                    body.get('display_name'),
                    100,
                )
                challenge_lock, session_lock = [q for q, _ in calls if 'FOR UPDATE' in q]
                assert 'FROM `challenge`' in challenge_lock and 'FROM `session`' in session_lock
                assert '`created_at` <= %s' in challenge_lock
                assert '`expires_at` > %s' in challenge_lock
                assert '`created_at` <= %s' in session_lock
                assert '`expires_at` > %s' in session_lock
                query_params = {query: params for query, params in calls}
                assert query_params[challenge_lock][1:] == (100, 100)
                assert 'AND `created_at` > %s' in session_lock
                assert query_params[session_lock][1:] == (100, 100, 100 - 2_592_000)
            elif case == 'rollback':
                assert status == 500 and data == b''
                connection.rollback.assert_awaited_once()
            else:
                assert status == 400 and json.loads(data) == {'detail': 'パスキーを登録できませんでした。'}
                connection.rollback.assert_not_awaited()

    asyncio.run(exercise())
