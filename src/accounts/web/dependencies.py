from __future__ import annotations

from typing import Annotated

from dishka.integrations.fastapi import FromDishka, inject
from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from fastapi.security import APIKeyCookie

from accounts.application.services.sessions import SessionService
from accounts.config import Settings
from accounts.domain.models import Session
from accounts.domain.session_id import SessionId
from accounts.web.security.cookies import SESSION_COOKIE_NAME, clear_auth_cookie

session_cookie = APIKeyCookie(name=SESSION_COOKIE_NAME, scheme_name='SessionCookie', auto_error=False)


class PageLoginRequired(Exception):
    def __init__(self, cookie_domain: str | None) -> None:
        super().__init__()
        self.cookie_domain = cookie_domain


@inject
async def resolve_session(
    encoded_session_id: Annotated[str | None, Depends(session_cookie)],
    sessions: FromDishka[SessionService],
    session_id_type: FromDishka[type[SessionId]],
) -> Session | None:
    try:
        session_id = session_id_type.from_encoded(encoded_session_id or '')
    except ValueError:
        return None
    try:
        return await sessions.authenticate(session_id)
    except Exception:
        # DB障害はログイン失敗と区別し、Cookieを消去しない。
        raise HTTPException(status_code=500, detail='処理に失敗しました。', headers={'Cache-Control': 'no-store'}) from None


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
        headers={'Set-Cookie': response.headers['set-cookie'], 'Cache-Control': 'no-store'},
    )
