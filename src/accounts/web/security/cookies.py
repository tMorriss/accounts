from __future__ import annotations

from starlette.responses import Response

SESSION_COOKIE_NAME = '__Secure-auth'


def set_auth_cookie(
    response: Response,
    session_id: str,
    *,
    max_age_seconds: int,
    cookie_domain: str | None,
) -> None:
    """session IDだけを安全属性付きCookieとして発行する。"""
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_id,
        max_age=max_age_seconds,
        path='/',
        domain=cookie_domain,
        secure=True,
        httponly=True,
        samesite='lax',
    )


def clear_auth_cookie(response: Response, *, cookie_domain: str | None) -> None:
    """発行時と同じpath/domain/security属性でsession Cookieを消去する。"""
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value='',
        max_age=0,
        expires=0,
        path='/',
        domain=cookie_domain,
        secure=True,
        httponly=True,
        samesite='lax',
    )
