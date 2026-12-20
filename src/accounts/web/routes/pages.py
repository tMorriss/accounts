from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from accounts.web.dependencies import PageLoginRequired, require_page_session
from accounts.web.security.cookies import clear_auth_cookie

MANAGEMENT_PAGE = Path(__file__).resolve().parents[2] / 'templates' / 'management.html'
PAGE_CSP = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'"


async def redirect_to_login(_request: Request, exc: PageLoginRequired) -> RedirectResponse:
    response = RedirectResponse('/login', status_code=status.HTTP_303_SEE_OTHER, headers={'Cache-Control': 'no-store'})
    clear_auth_cookie(response, cookie_domain=exc.cookie_domain)
    return response


router = APIRouter(
    dependencies=[Depends(require_page_session)],
    responses={303: {'description': 'ログイン画面へ移動'}},
)


@router.get('/', response_class=HTMLResponse)
async def management_page() -> FileResponse:
    return FileResponse(
        MANAGEMENT_PAGE,
        media_type='text/html; charset=utf-8',
        headers={'Cache-Control': 'no-store', 'Content-Security-Policy': PAGE_CSP},
    )
