from __future__ import annotations

import asyncio
import importlib
import logging
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import pytest
from asyncmy.pool import Pool
from dishka.exceptions import NoFactoryError
from dishka.integrations.fastapi import FromDishka, inject

from accounts.application.services.challenges import ChallengeService
from accounts.application.services.sessions import SessionService
from accounts.application.services.webauthn import WebAuthnService
from accounts.application.webauthn import WebAuthn
from accounts.config import Settings
from accounts.domain.models import ChallengeBinding
from accounts.domain.session_id import SessionId
from accounts.infrastructure import database
from accounts.infrastructure.di import ApplicationProvider
from accounts.web.security.cookies import AUTH_COOKIE_NAME


def set_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    values = {
        'DATABASE_HOST': 'localhost',
        'DATABASE_PORT': '3306',
        'DATABASE_NAME': 'accounts',
        'DATABASE_USER': 'accounts',
        'DATABASE_PASSWORD': 'test-only',
        'WEBAUTHN_RP_ID': 'localhost',
        'WEBAUTHN_RP_NAME': 'テスト用アカウント管理',
        'WEBAUTHN_ORIGINS': 'https://localhost',
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)


@pytest.fixture
def main_module(monkeypatch: pytest.MonkeyPatch):
    set_environment(monkeypatch)
    return importlib.import_module('accounts.main')


@pytest.mark.parametrize(('level', 'expected'), [(None, logging.INFO), ('DEBUG', logging.DEBUG), ('ERROR', logging.ERROR)])
def test_application_provider_returns_configured_settings(monkeypatch: pytest.MonkeyPatch, level, expected) -> None:
    set_environment(monkeypatch)
    if level is None:
        monkeypatch.delenv('LOG_LEVEL', raising=False)
    else:
        monkeypatch.setenv('LOG_LEVEL', level)
    monkeypatch.setattr(logging.getLogger('accounts'), 'level', logging.NOTSET)
    settings = Settings()

    provider = ApplicationProvider(settings)

    assert provider.get_settings() is settings
    assert logging.getLogger('accounts').getEffectiveLevel() == expected


def test_create_app_uses_supplied_settings(monkeypatch: pytest.MonkeyPatch, main_module: object) -> None:
    settings = Settings()
    monkeypatch.setattr(main_module, 'load_settings', lambda: pytest.fail('設定を再読込しない'))

    app = main_module.create_app(settings)

    assert app.title == 'Personal Accounts'
    asyncio.run(app.state.dishka_container.close())


def test_create_app_loads_settings_when_none_is_supplied(monkeypatch: pytest.MonkeyPatch, main_module: object) -> None:
    settings = Settings()
    monkeypatch.setattr(main_module, 'load_settings', lambda: settings)

    app = main_module.create_app()

    assert app.title == 'Personal Accounts'
    asyncio.run(app.state.dishka_container.close())


def test_openapi_describes_session_cookie_on_all_protected_routes(main_module) -> None:
    schema = main_module.app.openapi()
    cookie = schema['components']['securitySchemes']['SessionCookie']
    assert cookie == {'type': 'apiKey', 'in': 'cookie', 'name': AUTH_COOKIE_NAME}
    for path, operations in schema['paths'].items():
        for operation in operations.values():
            if path in {'/login', '/api/authentication/options', '/api/authentication/verify'}:
                assert 'security' not in operation
            else:
                assert operation['security'] == [{'SessionCookie': []}]


def test_app_resolves_services_and_keeps_pool_private(monkeypatch: pytest.MonkeyPatch, main_module: object) -> None:
    pool = MagicMock(wait_closed=AsyncMock())
    monkeypatch.setattr(database, 'create_pool', AsyncMock(return_value=pool))
    app = main_module.create_app(Settings())

    async def exercise_lifespan() -> None:
        async with app.router.lifespan_context(app):
            container = app.state.dishka_container
            assert isinstance(await container.get(SessionService), SessionService)
            assert isinstance(await container.get(ChallengeService), ChallengeService)
            assert isinstance(await container.get(WebAuthnService), WebAuthnService)
            webauthn = await container.get(WebAuthn)
            options = webauthn.registration_options(b'nonce', 60_000, UUID(int=1), 'owner')
            assert options['rp'] == {'id': 'localhost', 'name': 'テスト用アカウント管理'}
            assert await container.get(type[SessionId]) is SessionId
            with pytest.raises(NoFactoryError):
                await container.get(Pool)

    asyncio.run(exercise_lifespan())

    pool.acquire.assert_not_called()
    pool.close.assert_called_once()
    pool.wait_closed.assert_awaited_once()


def test_cleanup_runs_independently_of_http_response(monkeypatch: pytest.MonkeyPatch, main_module: object) -> None:
    pool = MagicMock(wait_closed=AsyncMock())
    connection = MagicMock(begin=AsyncMock(), commit=AsyncMock())
    cursor = MagicMock(execute=AsyncMock(), fetchall=AsyncMock(return_value=[]))
    pool.acquire.return_value.__aenter__.return_value = connection
    connection.cursor.return_value.__aenter__.return_value = cursor
    monkeypatch.setattr(database, 'create_pool', AsyncMock(return_value=pool))
    app = main_module.create_app(Settings())
    cleanup_started = asyncio.Event()
    finish_cleanup = asyncio.Event()

    async def execute(query: str, params: tuple) -> None:
        if 'SELECT `session_handle` FROM `session`' in query:
            cleanup_started.set()
            await finish_cleanup.wait()

    cursor.execute.side_effect = execute

    @app.post('/issue')
    @inject
    async def issue(sessions: FromDishka[SessionService], challenges: FromDishka[ChallengeService]) -> None:
        await sessions.issue(UUID(int=1))
        await sessions.issue(UUID(int=1))
        await challenges.issue(binding=ChallengeBinding.authentication())

    async def receive() -> dict:
        return {'type': 'http.request', 'body': b'', 'more_body': False}

    async def send(message: dict) -> None:
        if message['type'] == 'http.response.start':
            assert message['status'] == 200
        if message['type'] == 'http.response.body':
            await cleanup_started.wait()
            assert connection.commit.await_count == 3

    async def exercise() -> None:
        async with app.router.lifespan_context(app):
            try:
                scope = {'type': 'http', 'method': 'POST', 'path': '/issue', 'headers': [], 'query_string': b''}
                await asyncio.wait_for(app(scope, receive, send), timeout=2)
                assert connection.commit.await_count == 3
                pool.close.assert_not_called()
            finally:
                finish_cleanup.set()

    asyncio.run(exercise())

    operations = [entry.args[0].strip().split()[0] for entry in cursor.execute.await_args_list]
    assert operations == ['INSERT', 'INSERT', 'INSERT', 'SELECT', 'SELECT']
    assert connection.commit.await_count == 5
    pool.close.assert_called_once()


def test_lifespan_closes_container_after_success_and_exception(main_module: object) -> None:
    app = main_module.create_app(Settings())

    class ContainerStub:
        closed = 0

        async def get(self, dependency: object) -> None:
            assert dependency is database.Database

        async def close(self) -> None:
            self.closed += 1

    container = ContainerStub()
    app.state.dishka_container = container

    async def exercise_lifespan() -> None:
        async with app.router.lifespan_context(app):
            pass
        with pytest.raises(RuntimeError, match='request failed'):
            async with app.router.lifespan_context(app):
                raise RuntimeError('request failed')

    asyncio.run(exercise_lifespan())

    assert container.closed == 2


def test_pages_and_static_files(monkeypatch: pytest.MonkeyPatch, main_module: object) -> None:
    pool = MagicMock(wait_closed=AsyncMock())
    connection = MagicMock(begin=AsyncMock(), commit=AsyncMock())
    cursor = MagicMock(execute=AsyncMock(), fetchone=AsyncMock())
    pool.acquire.return_value.__aenter__.return_value = connection
    connection.cursor.return_value.__aenter__.return_value = cursor
    monkeypatch.setattr(database, 'create_pool', AsyncMock(return_value=pool))
    monkeypatch.setenv('COOKIE_DOMAIN', 'example.test')
    app = main_module.create_app(Settings())
    session_id = SessionId.generate()
    valid_cookie = [(b'cookie', f'{AUTH_COOKIE_NAME}={session_id.encode()}'.encode())]

    async def get(path: str, headers: list[tuple[bytes, bytes]]) -> tuple[int, dict[bytes, bytes], bytes]:
        scope = {
            'type': 'http',
            'asgi': {'spec_version': '2.4'},
            'method': 'GET',
            'path': path,
            'headers': headers,
            'scheme': 'https',
            'query_string': b'',
        }
        receive = AsyncMock(return_value={'type': 'http.request', 'body': b''})
        send = AsyncMock()
        await app(scope, receive, send)
        start, *body = [call.args[0] for call in send.await_args_list]
        return start['status'], dict(start['headers']), b''.join(message['body'] for message in body)

    async def exercise() -> None:
        async with app.router.lifespan_context(app):
            status, headers, css = await get('/static/accounts.css', [])
            assert status == 200
            assert headers[b'content-type'].startswith(b'text/css')
            assert b'.page' in css
            assert (await get('/static/aaguid.json', []))[0] == 404
            for template in ('management', 'login', 'passkeys', 'sessions'):
                assert (await get(f'/static/{template}.html', []))[0] == 404

            for script in ('login.js', 'credentials.js', 'sessions.js', 'api.js'):
                status, headers, _ = await get(f'/static/{script}', [])
                assert status == 200
                assert b'javascript' in headers[b'content-type']

            status, headers, body = await get('/login', [])
            assert status == 200
            assert headers[b'accept-ch'] == b'Sec-CH-UA-Full-Version-List, Sec-CH-UA-Platform-Version'
            assert headers[b'content-type'].startswith(b'text/html')
            assert headers[b'cache-control'] == b'no-store'
            assert b"script-src 'self'" in headers[b'content-security-policy']
            assert b"img-src 'self'" in headers[b'content-security-policy'].split(b'; ')
            assert b'set-cookie' not in headers
            assert b'src="/static/login.js"' in body
            assert body.count(b'<button ') == 1
            assert b'<input ' not in body
            cursor.execute.assert_not_awaited()

            pages = {}
            for path in ('/', '/passkeys', '/sessions'):
                cursor.execute.reset_mock()
                cursor.fetchone.return_value = None
                for cookie in ([], [(b'cookie', b'__Secure-auth=invalid')], valid_cookie):
                    status, headers, body = await get(path, cookie)
                    assert status == 303
                    assert headers[b'location'] == b'/login'
                    assert headers[b'cache-control'] == b'no-store'
                    assert b'Max-Age=0' in headers[b'set-cookie']
                    assert b'Domain=example.test' in headers[b'set-cookie']
                    assert not body
                cursor.execute.assert_awaited_once()
                assert cursor.execute.await_args.args[1][0] == session_id.hash().hex()

                cursor.fetchone.return_value = (UUID(int=1).bytes, UUID(int=2).bytes, 1_800_000_000, 1_802_592_000)
                status, headers, body = await get(path, valid_cookie)
                assert status == 200
                assert headers[b'content-type'].startswith(b'text/html')
                assert headers[b'cache-control'] == b'no-store'
                csp = headers[b'content-security-policy']
                assert b"frame-ancestors 'none'" in csp
                image_sources = b"img-src 'self' data:" if path == '/passkeys' else b"img-src 'self'"
                assert [directive for directive in csp.split(b'; ') if directive.startswith(b'img-src ')] == [image_sources]
                assert b'set-cookie' not in headers
                assert b'href="/static/accounts.css"' in body
                assert session_id.encode().encode() not in body
                pages[path] = body.decode()

            assert '<h1 class="title">アカウント管理</h1>' in pages['/']
            assert '<a href="/passkeys">パスキー管理</a>' in pages['/']
            assert '<a href="/sessions">セッション管理</a>' in pages['/']
            assert '<script' not in pages['/']
            assert '<form' not in pages['/']
            assert 'src="/static/credentials.js"' in pages['/passkeys']
            assert 'id="passkey-list"' in pages['/passkeys']
            assert 'src="/static/sessions.js"' in pages['/sessions']
            assert 'id="session-list"' in pages['/sessions']
            assert 'id="logout"' in pages['/sessions']
            assert 'id="revoke-all"' in pages['/sessions']
            assert 'href="/">トップへ戻る</a>' in pages['/passkeys']
            assert 'href="/">トップへ戻る</a>' in pages['/sessions']

    asyncio.run(exercise())
