import base64
import json
from logging import getLogger
from pathlib import Path
from typing import Annotated, TypedDict

from dishka.integrations.fastapi import FromDishka, inject
from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse

from accounts.application.services.credentials import CredentialService
from accounts.domain.models import MAX_CREDENTIAL_ID_BYTES, Session
from accounts.web.dependencies import require_session
from accounts.web.security.csrf import require_allowed_origin

logger = getLogger(__name__)

router = APIRouter(
    prefix='/api/credentials',
    responses={401: {'description': '有効なセッションが必要'}, 500: {'description': '処理失敗'}},
)
HEADERS = {'Cache-Control': 'no-store'}
CREDENTIAL_NOT_FOUND = JSONResponse({'detail': 'パスキーが見つかりません。'}, status_code=404, headers=HEADERS)
MAX_ENCODED_ID_LENGTH = (MAX_CREDENTIAL_ID_BYTES * 4 + 2) // 3

AUTHENTICATORS: dict[str, dict[str, str]] = json.loads(
    Path(__file__).resolve().parents[1].joinpath('aaguid.json').read_text(encoding='utf-8')
)


class CredentialItem(TypedDict):
    credential_id: str
    display_name: str | None
    created_at: int
    last_used_at: int | None
    aaguid: str | None
    authenticator_name: str | None
    authenticator_icon_dark: str | None


def _encode_id(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b'=').decode('ascii')


def _decode_id(value: str) -> bytes | None:
    if not 1 <= len(value) <= MAX_ENCODED_ID_LENGTH:
        return None
    try:
        decoded = base64.b64decode(value + '=' * (-len(value) % 4), altchars=b'-_', validate=True)
    except ValueError:
        return None
    return decoded if _encode_id(decoded) == value else None


@router.get('', response_model=list[CredentialItem])
@inject
async def list_credentials(session: Annotated[Session, Depends(require_session)], service: FromDishka[CredentialService]) -> Response:
    try:
        credentials = await service.list_owned(session.user_id)
    except Exception as error:
        logger.error('パスキー一覧の取得に失敗しました。 exception_type=%s', type(error).__name__)
        return Response(status_code=500, headers=HEADERS)
    items: list[CredentialItem] = []
    for credential in credentials:
        aaguid = None if credential.aaguid is None else str(credential.aaguid)
        authenticator = AUTHENTICATORS.get(aaguid or '', {})
        items.append(
            {
                'credential_id': _encode_id(credential.credential_id),
                'display_name': credential.display_name,
                'created_at': credential.created_at,
                'last_used_at': credential.last_used_at,
                'aaguid': aaguid,
                'authenticator_name': authenticator.get('name'),
                'authenticator_icon_dark': authenticator.get('icon_dark'),
            }
        )
    return JSONResponse(items, headers=HEADERS)


@router.delete(
    '/{credential_id}',
    status_code=204,
    dependencies=[Depends(require_allowed_origin)],
    responses={
        403: {'description': '許可されていないOrigin'},
        404: {'description': 'パスキーが見つからない'},
        409: {'description': '最後のパスキーは削除不可'},
    },
)
@inject
async def delete_credential(
    credential_id: str, session: Annotated[Session, Depends(require_session)], service: FromDishka[CredentialService]
) -> Response:
    decoded = _decode_id(credential_id)
    if decoded is None:
        return CREDENTIAL_NOT_FOUND
    try:
        result = await service.delete_owned(session.user_id, decoded)
    except Exception as error:
        logger.error('パスキーの削除に失敗しました。 exception_type=%s', type(error).__name__)
        return Response(status_code=500, headers=HEADERS)
    if result == 'missing':
        return CREDENTIAL_NOT_FOUND
    if result == 'last':
        return JSONResponse(
            {'detail': '最後のパスキーは削除できません。先に別のパスキーを登録してください。紛失時は管理CLIで復旧できます。'},
            status_code=409,
            headers=HEADERS,
        )
    return Response(status_code=204, headers=HEADERS)
