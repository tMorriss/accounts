from __future__ import annotations

import asyncio
from http.cookies import SimpleCookie
from typing import Annotated
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from dishka import Provider, Scope, make_async_container
from dishka.integrations.fastapi import FastapiProvider, setup_dishka
from fastapi import Depends, FastAPI

from accounts.application.services.sessions import SessionService
from accounts.config import Settings
from accounts.domain.models import Session
from accounts.domain.session_id import SessionId
from accounts.web.dependencies import require_session
from accounts.web.security.cookies import SESSION_COOKIE_NAME
from accounts.web.security.csrf import require_allowed_origin


@pytest.fixture
def web_app():
    settings = Settings(
        DATABASE_HOST='localhost',
        DATABASE_PORT=3306,
        DATABASE_NAME='accounts',
        DATABASE_USER='accounts',
        DATABASE_PASSWORD='test-only',
        WEBAUTHN_RP_ID='example.test',
        WEBAUTHN_RP_NAME='Test Accounts',
        # HTTPとnullが誤って設定に含まれていても拒否することを確認する。
        WEBAUTHN_ORIGINS=['https://accounts.example.test', 'https://other.example.test', 'http://accounts.example.test', 'null'],
        COOKIE_DOMAIN='example.test',
    )
    service = AsyncMock(spec=SessionService)
    provider = Provider(scope=Scope.APP)
    provider.from_context(Settings)
    provider.from_context(SessionService)
    provider.from_context(type[SessionId])
    container = make_async_container(
        provider, FastapiProvider(), context={Settings: settings, SessionService: service, type[SessionId]: SessionId}
    )
    app = FastAPI()
    setup_dishka(container, app)

    @app.get('/private')
    async def private(session: Annotated[Session, Depends(require_session)]) -> UUID:
        return session.user_id

    @app.post('/private', dependencies=[Depends(require_allowed_origin)])
    async def change() -> None:
        return None

    yield app, service
    asyncio.run(container.close())


def request(app: FastAPI, method: str, headers: list[tuple[bytes, bytes]]) -> dict:
    async def receive() -> dict:
        return {'type': 'http.request', 'body': b'', 'more_body': False}

    sent = []

    async def send(message: dict) -> None:
        sent.append(message)

    scope = {
        'type': 'http',
        'method': method,
        'path': '/private',
        'headers': headers,
        'scheme': 'http',
        'query_string': b'',
    }
    asyncio.run(app(scope, receive, send))
    return sent[0]


def test_authentication_dependency_passes_the_decoded_session_id_to_the_service(web_app) -> None:
    app, service = web_app
    session_id = SessionId.generate()
    digest = session_id.hash()
    service.authenticate.return_value = Session(UUID(int=1), UUID(int=2), digest, 1_800_000_000, 1_802_592_000)

    response = request(app, 'GET', [(b'cookie', f'{SESSION_COOKIE_NAME}={session_id.encode()}'.encode())])

    assert response['status'] == 200
    assert b'set-cookie' not in dict(response['headers'])
    service.authenticate.assert_awaited_once_with(session_id)


@pytest.mark.parametrize('cookie', [None, 'invalid', SessionId.generate().encode()])
def test_authentication_dependency_rejects_and_clears_missing_invalid_and_inactive_cookies(web_app, cookie: str | None) -> None:
    app, service = web_app
    service.authenticate.return_value = None
    headers = [(b'cookie', f'{SESSION_COOKIE_NAME}={cookie}'.encode())] if cookie is not None else []

    response = request(app, 'GET', headers)

    assert response['status'] == 401
    cleared = SimpleCookie(dict(response['headers'])[b'set-cookie'].decode())[SESSION_COOKIE_NAME]
    assert cleared.value == ''
    assert cleared['max-age'] == '0'
    assert cleared['path'] == '/'
    assert cleared['domain'] == 'example.test'
    assert cleared['secure'] and cleared['httponly'] and cleared['samesite'] == 'lax'
    if cookie is not None and cookie != 'invalid':
        service.authenticate.assert_awaited_once_with(SessionId.from_encoded(cookie))
    else:
        service.authenticate.assert_not_awaited()


@pytest.mark.parametrize(
    ('origins', 'host', 'expected_status'),
    [
        ([b'https://accounts.example.test'], b'accounts.example.test', 200),
        ([b'https://accounts.example.test'], b'example.test', 200),
        ([b'https://other.example.test'], b'accounts.example.test', 200),
        ([b'https://unlisted.example.test'], b'unlisted.example.test', 403),
        ([b'https://accounts.example.test:8443'], b'example.test', 403),
        ([b'http://accounts.example.test'], b'accounts.example.test', 403),
        ([b'null'], b'accounts.example.test', 403),
        ([], b'accounts.example.test', 403),
        ([b'https://accounts.example.test'] * 2, b'accounts.example.test', 403),
    ],
)
def test_csrf_dependency_requires_one_configured_https_origin(
    web_app, caplog, origins: list[bytes], host: bytes, expected_status: int
) -> None:
    app, _ = web_app
    headers = [(b'origin', origin) for origin in origins]
    headers.append((b'host', host))

    assert request(app, 'POST', headers)['status'] == expected_status
    if expected_status == 403:
        assert caplog.messages == [f'Origin検証で403を返しました。 route=/private origin_header_count={len(origins)}']
    else:
        assert not caplog.messages
