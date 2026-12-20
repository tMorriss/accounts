from __future__ import annotations

from pathlib import Path
from typing import Annotated

from dishka.integrations.fastapi import FromDishka, inject
from fastapi import APIRouter, Depends, status
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response

from accounts.config import Settings
from accounts.domain.models import Session
from accounts.web.dependencies import resolve_session
from accounts.web.security.cookies import clear_auth_cookie

router = APIRouter()
MANAGEMENT_PAGE = Path(__file__).resolve().parents[2] / 'templates' / 'management.html'
PAGE_CSP = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'"


@router.get('/', response_class=HTMLResponse, response_model=None, responses={303: {'description': 'ログイン画面へ移動'}})
@inject
async def management_page(session: Annotated[Session | None, Depends(resolve_session)], settings: FromDishka[Settings]) -> Response:
    if session is None:
        response = RedirectResponse('/login', status_code=status.HTTP_303_SEE_OTHER, headers={'Cache-Control': 'no-store'})
        clear_auth_cookie(response, cookie_domain=settings.cookie_domain)
        return response

    return FileResponse(
        MANAGEMENT_PAGE,
        media_type='text/html; charset=utf-8',
        headers={'Cache-Control': 'no-store', 'Content-Security-Policy': PAGE_CSP},
    )
