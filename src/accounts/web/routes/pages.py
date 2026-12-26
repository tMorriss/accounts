from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse, HTMLResponse

from accounts.web.dependencies import require_page_session

MANAGEMENT_PAGE = Path(__file__).resolve().parents[2] / 'templates' / 'management.html'
PAGE_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src data:; base-uri 'none'; frame-ancestors 'none'"
)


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
