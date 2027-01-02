from ipaddress import ip_address
from logging import getLogger
from typing import Annotated, TypedDict
from uuid import UUID

from dishka.integrations.fastapi import FromDishka, inject
from fastapi import APIRouter, Depends, HTTPException, Response

from accounts.application.services.sessions import SessionService
from accounts.config import Settings
from accounts.domain.models import Session, SessionSummary
from accounts.web.dependencies import require_session
from accounts.web.security.cookies import clear_auth_cookie
from accounts.web.security.csrf import require_allowed_origin

logger = getLogger(__name__)

router = APIRouter(
    prefix='/api',
    responses={401: {'description': '有効なセッションが必要'}, 500: {'description': '処理失敗'}},
)
HEADERS = {'Cache-Control': 'no-store'}
ORIGIN_ERROR = {403: {'description': '許可されていないOrigin'}}
AuthenticatedSession = Annotated[Session, Depends(require_session)]


class SessionItem(TypedDict):
    session_handle: str
    created_at: int
    expires_at: int
    ip_address: str | None
    user_agent: str | None
    sec_ch_ua: str | None
    sec_ch_ua_mobile: str | None
    sec_ch_ua_platform: str | None
    sec_ch_ua_full_version_list: str | None
    sec_ch_ua_platform_version: str | None
    sec_ch_ua_full_version: str | None


def _session_item(session: SessionSummary) -> SessionItem:
    metadata = session.metadata
    return {
        'session_handle': str(session.session_handle),
        'created_at': session.created_at,
        'expires_at': session.expires_at,
        'ip_address': str(ip_address(metadata.ip_address)) if metadata.ip_address is not None else None,
        'user_agent': metadata.user_agent,
        'sec_ch_ua': metadata.sec_ch_ua,
        'sec_ch_ua_mobile': metadata.sec_ch_ua_mobile,
        'sec_ch_ua_platform': metadata.sec_ch_ua_platform,
        'sec_ch_ua_full_version_list': metadata.sec_ch_ua_full_version_list,
        'sec_ch_ua_platform_version': metadata.sec_ch_ua_platform_version,
        'sec_ch_ua_full_version': metadata.sec_ch_ua_full_version,
    }


def _session_not_found() -> HTTPException:
    return HTTPException(status_code=404, detail='セッションが見つかりません。', headers=HEADERS)


def _signed_out(settings: Settings) -> Response:
    response = Response(status_code=204, headers=HEADERS)
    clear_auth_cookie(response, cookie_domain=settings.cookie_domain)
    return response


@router.get('/sessions', response_model=list[SessionItem])
@inject
async def list_sessions(
    session: AuthenticatedSession, service: FromDishka[SessionService], response: Response
) -> list[SessionItem] | Response:
    try:
        items = [_session_item(item) for item in await service.list_active(session.user_id)]
    except Exception as error:
        logger.error('セッション一覧の取得に失敗しました。 exception_type=%s', type(error).__name__)
        return Response(status_code=500, headers=HEADERS)
    service.schedule_cleanup()
    response.headers.update(HEADERS)
    return items


@router.delete(
    '/sessions/{session_handle}',
    status_code=204,
    dependencies=[Depends(require_allowed_origin)],
    responses={**ORIGIN_ERROR, 404: {'description': 'セッションが見つからない'}},
)
@inject
async def revoke_session(
    session_handle: str, session: AuthenticatedSession, service: FromDishka[SessionService], settings: FromDishka[Settings]
) -> Response:
    try:
        handle = UUID(session_handle)
    except ValueError:
        raise _session_not_found() from None
    try:
        deleted = await service.revoke(session.user_id, handle)
    except Exception as error:
        logger.error('セッションの個別失効に失敗しました。 exception_type=%s', type(error).__name__)
        return Response(status_code=500, headers=HEADERS)
    if not deleted:
        raise _session_not_found()
    if handle == session.session_handle:
        return _signed_out(settings)
    return Response(status_code=204, headers=HEADERS)


@router.delete('/sessions', status_code=204, dependencies=[Depends(require_allowed_origin)], responses=ORIGIN_ERROR)
@inject
async def revoke_all_sessions(
    session: AuthenticatedSession, service: FromDishka[SessionService], settings: FromDishka[Settings]
) -> Response:
    try:
        await service.revoke_all(session.user_id)
    except Exception as error:
        logger.error('セッションの全件失効に失敗しました。 exception_type=%s', type(error).__name__)
        return Response(status_code=500, headers=HEADERS)
    return _signed_out(settings)


@router.post('/logout', status_code=204, dependencies=[Depends(require_allowed_origin)], responses=ORIGIN_ERROR)
@inject
async def logout(session: AuthenticatedSession, service: FromDishka[SessionService], settings: FromDishka[Settings]) -> Response:
    try:
        await service.revoke(session.user_id, session.session_handle)
    except Exception as error:
        logger.error('ログアウトに失敗しました。 exception_type=%s', type(error).__name__)
        return Response(status_code=500, headers=HEADERS)
    return _signed_out(settings)
