import json
from logging import getLogger
from time import time
from uuid import UUID

from dishka.integrations.fastapi import FromDishka, inject
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from accounts.application.services.authentication import AuthenticationService
from accounts.application.services.webauthn import WebAuthnService
from accounts.application.webauthn import WebAuthnOptions
from accounts.config import Settings
from accounts.infrastructure.security.client_metadata import get_client_metadata
from accounts.web.security.cookies import clear_auth_cookie, set_auth_cookie
from accounts.web.security.csrf import require_allowed_origin

logger = getLogger(__name__)

router = APIRouter(
    prefix='/api/authentication',
    dependencies=[Depends(require_allowed_origin)],
    responses={
        403: {'description': '許可されていないOrigin'},
        429: {'description': 'プロキシの試行制限超過'},
        500: {'description': '処理失敗'},
    },
)
HEADERS = {'Cache-Control': 'no-store', 'Accept-CH': 'Sec-CH-UA-Full-Version-List, Sec-CH-UA-Platform-Version'}


@router.post('/options', response_model=WebAuthnOptions)
@inject
async def options(service: FromDishka[WebAuthnService]) -> Response:
    try:
        issued = await service.authentication_options()
        return JSONResponse({'challenge_id': str(issued.challenge_id), 'public_key': issued.public_key}, headers=HEADERS)
    except Exception as error:
        logger.error('認証optionsの発行に失敗しました。 exception_type=%s', type(error).__name__)
        return Response(status_code=500, headers=HEADERS)


VERIFY_BODY = {
    'required': True,
    'content': {
        'application/json': {
            'schema': {
                'type': 'object',
                'required': ['challenge_id', 'assertion'],
                'properties': {'challenge_id': {'type': 'string', 'format': 'uuid'}, 'assertion': {'type': 'object'}},
            }
        }
    },
}


@router.post('/verify', status_code=204, responses={401: {'description': '認証失敗'}}, openapi_extra={'requestBody': VERIFY_BODY})
@inject
async def verify(request: Request, service: FromDishka[AuthenticationService], settings: FromDishka[Settings]) -> Response:
    # 標準の入力エラーにassertionを含めず、照合可能な不正応答も消費する。
    failure = Response(status_code=401, headers=HEADERS)
    clear_auth_cookie(failure, cookie_domain=settings.cookie_domain)
    try:
        body = await request.json()
        challenge_id_value = body['challenge_id']
        if not isinstance(challenge_id_value, str):
            logger.info('認証challenge IDの型が不正です。')
            return failure
        challenge_id = UUID(challenge_id_value)
    except KeyError, TypeError, ValueError, RecursionError:
        logger.info('認証リクエストのJSONまたはchallenge IDが不正です。')
        return failure

    try:
        assertion = body.get('assertion')
        response_json = json.dumps(assertion) if isinstance(assertion, dict) else None
    except RecursionError:
        response_json = None

    metadata = get_client_metadata(request.headers, request.client.host if request.client else None)
    try:
        issued = await service.verify(challenge_id, response_json, metadata)
    except Exception as error:
        logger.error('認証応答の処理に失敗しました。 exception_type=%s', type(error).__name__)
        failure.status_code = 500
        return failure
    if issued is None:
        return failure

    response = Response(status_code=204, headers=HEADERS)
    set_auth_cookie(
        response,
        issued.session_id.encode(),
        max_age_seconds=max(0, issued.session.expires_at - int(time())),
        cookie_domain=settings.cookie_domain,
    )
    return response
