from pathlib import Path

from dishka.integrations.fastapi import FromDishka, inject
from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse, HTMLResponse

from accounts.application.services.sessions import SessionService
from accounts.web.dependencies import require_page_session

TEMPLATES = Path(__file__).resolve().parents[2] / 'templates'
PAGE_CSP = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'"
PAGE_HEADERS = {'Cache-Control': 'no-store', 'Content-Security-Policy': PAGE_CSP}


router = APIRouter()
management_router = APIRouter(
    dependencies=[Depends(require_page_session)],
    responses={303: {'description': 'ログイン画面へ移動'}},
)


@router.get('/login', response_class=HTMLResponse)
async def login_page() -> FileResponse:
    return FileResponse(TEMPLATES / 'login.html', media_type='text/html; charset=utf-8', headers=PAGE_HEADERS)


@management_router.get('/', response_class=HTMLResponse)
async def management_page() -> FileResponse:
    return FileResponse(TEMPLATES / 'management.html', media_type='text/html; charset=utf-8', headers=PAGE_HEADERS)


@management_router.get('/passkeys', response_class=HTMLResponse)
async def passkeys_page() -> FileResponse:
    return FileResponse(TEMPLATES / 'passkeys.html', media_type='text/html; charset=utf-8', headers=PAGE_HEADERS)


@management_router.get('/sessions', response_class=HTMLResponse)
@inject
async def sessions_page(sessions: FromDishka[SessionService]) -> FileResponse:
    sessions.schedule_cleanup()
    return FileResponse(TEMPLATES / 'sessions.html', media_type='text/html; charset=utf-8', headers=PAGE_HEADERS)


router.include_router(management_router)
