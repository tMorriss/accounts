from __future__ import annotations

from dishka.integrations.fastapi import FromDishka, inject
from fastapi import HTTPException, Request, status

from accounts.config import Settings


@inject
async def require_allowed_origin(request: Request, settings: FromDishka[Settings]) -> None:
    """状態変更要求の送信元を許可一覧のHTTPS originに照合する。"""
    origins = request.headers.getlist('origin')
    if len(origins) == 1:
        origin = origins[0]
        if origin.startswith('https://') and origin in settings.webauthn_origins:
            return

    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail='リクエストを許可できません。', headers={'Cache-Control': 'no-store'})
