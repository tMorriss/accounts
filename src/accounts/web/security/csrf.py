from __future__ import annotations

from logging import getLogger

from dishka.integrations.fastapi import FromDishka, inject
from fastapi import HTTPException, Request, status

from accounts.config import Settings

logger = getLogger(__name__)


@inject
async def require_allowed_origin(request: Request, settings: FromDishka[Settings]) -> None:
    """状態変更要求の送信元を許可originに照合する。"""
    origins = request.headers.getlist('origin')
    if len(origins) == 1 and origins[0] in settings.webauthn_origins:
        return

    logger.warning('Origin検証で403を返しました。 route=%s origin_header_count=%d', request.scope['route'].path, len(origins))
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail='リクエストを許可できません。', headers={'Cache-Control': 'no-store'})
