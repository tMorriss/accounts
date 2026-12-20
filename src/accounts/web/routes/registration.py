import json
from typing import Annotated
from uuid import UUID

from dishka.integrations.fastapi import FromDishka, inject
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from accounts.application.services.registration import RegistrationService
from accounts.application.webauthn import WebAuthnOptions
from accounts.domain.models import Session
from accounts.web.dependencies import require_session
from accounts.web.security.csrf import require_allowed_origin

router = APIRouter(
    prefix='/api/credentials',
    dependencies=[Depends(require_allowed_origin)],
    responses={
        401: {'description': '有効なセッションが必要'},
        403: {'description': '許可されていないOrigin'},
        429: {'description': 'プロキシの試行制限超過'},
        500: {'description': '処理失敗'},
    },
)
HEADERS = {'Cache-Control': 'no-store'}
DISPLAY_NAME_SCHEMA = {'type': ['string', 'null'], 'minLength': 1, 'maxLength': 100}
OPTIONS_BODY = {
    'content': {
        'application/json': {
            'schema': {'type': ['object', 'null'], 'properties': {'display_name': DISPLAY_NAME_SCHEMA}},
        }
    },
}


@router.post(
    '/options',
    response_model=WebAuthnOptions,
    responses={400: {'description': '無効な登録オプション要求'}},
    openapi_extra={'requestBody': OPTIONS_BODY},
)
@inject
async def options(
    request: Request, session: Annotated[Session, Depends(require_session)], service: FromDishka[RegistrationService]
) -> Response:
    failure = JSONResponse({'detail': '登録オプションを作成できませんでした。'}, status_code=400, headers=HEADERS)
    try:
        raw = await request.body()
        body = json.loads(raw) if raw else None
    except ValueError, RecursionError:
        return failure
    if body is not None and not isinstance(body, dict):
        return failure
    display_name = body.get('display_name') if body is not None else None
    if not _valid_display_name(display_name):
        return failure

    try:
        issued = await service.options(session, display_name=display_name)
        if issued is not None:
            return JSONResponse({'challenge_id': str(issued.challenge_id), 'public_key': issued.public_key}, headers=HEADERS)
    except Exception:
        pass
    return Response(status_code=500, headers=HEADERS)


VERIFY_BODY = {
    'required': True,
    'content': {
        'application/json': {
            'schema': {
                'type': 'object',
                'required': ['challenge_id', 'attestation'],
                'properties': {
                    'challenge_id': {'type': 'string', 'format': 'uuid'},
                    'attestation': {'type': 'object'},
                    'display_name': DISPLAY_NAME_SCHEMA,
                },
            }
        }
    },
}


def _valid_display_name(value: object) -> bool:
    return value is None or isinstance(value, str) and len(value) <= 100 and bool(value.strip()) and value.isprintable()


@router.post('/verify', status_code=204, responses={400: {'description': 'パスキー登録失敗'}}, openapi_extra={'requestBody': VERIFY_BODY})
@inject
async def verify(
    request: Request, session: Annotated[Session, Depends(require_session)], service: FromDishka[RegistrationService]
) -> Response:
    # 入力の詳細は応答に含めず、照合できるchallengeは不正な登録応答でも消費する。
    failure = JSONResponse({'detail': 'パスキーを登録できませんでした。'}, status_code=400, headers=HEADERS)
    try:
        body = await request.json()
        challenge_id_value = body['challenge_id']
        if not isinstance(challenge_id_value, str):
            return failure
        challenge_id = UUID(challenge_id_value)
    except KeyError, TypeError, ValueError, RecursionError:
        return failure

    try:
        attestation = body.get('attestation')
        display_name = body.get('display_name')
        if not isinstance(attestation, dict) or not _valid_display_name(display_name):
            attestation, display_name = None, None
        response = json.dumps(attestation) if attestation is not None else None
    except RecursionError:
        response, display_name = None, None

    try:
        registered = await service.verify(session, challenge_id, response, display_name)
    except Exception:
        return Response(status_code=500, headers=HEADERS)
    return Response(status_code=204, headers=HEADERS) if registered else failure
