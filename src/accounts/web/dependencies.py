from __future__ import annotations

from typing import Annotated

from dishka.integrations.fastapi import FromDishka, inject
from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse

from accounts.application.services.sessions import SessionService
from accounts.config import Settings
from accounts.domain.models import Session
from accounts.domain.session_id import SessionId
from accounts.web.security.cookies import SESSION_COOKIE_NAME, clear_auth_cookie


class PageLoginRequired(Exception):
    def __init__(self, cookie_domain: str | None) -> None:
        super().__init__()
        self.cookie_domain = cookie_domain


@inject
async def resolve_session(
    request: Request, sessions: FromDishka[SessionService], session_id_type: FromDishka[type[SessionId]]
) -> Session | None:
    encoded_session_id = request.cookies.get(SESSION_COOKIE_NAME, '')
    try:
        session_id = session_id_type.from_encoded(encoded_session_id)
    except ValueError:
        return None
    return await sessions.authenticate(session_id)


@inject
async def require_page_session(session: Annotated[Session | None, Depends(resolve_session)], settings: FromDishka[Settings]) -> Session:
    if session is None:
        raise PageLoginRequired(settings.cookie_domain)
    return session


async def redirect_to_login(_request: Request, exc: PageLoginRequired) -> RedirectResponse:
    response = RedirectResponse('/login', status_code=status.HTTP_303_SEE_OTHER, headers={'Cache-Control': 'no-store'})
    clear_auth_cookie(response, cookie_domain=exc.cookie_domain)
    return response


@inject
async def require_session(session: Annotated[Session | None, Depends(resolve_session)], settings: FromDishka[Settings]) -> Session:
    if session is not None:
        return session

    response = Response()
    clear_auth_cookie(response, cookie_domain=settings.cookie_domain)
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail='ログインが必要です。',
        headers={'Set-Cookie': response.headers['set-cookie']},
    )
