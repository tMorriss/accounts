from __future__ import annotations

from logging import getLogger
from uuid import UUID

from accounts.application.services.challenges import CHALLENGE_TTL_SECONDS, ChallengeService
from accounts.application.webauthn import CredentialLookup, VerifiedAuthentication, VerifiedRegistration, WebAuthn, WebAuthnOptions
from accounts.domain.models import ChallengeBinding, Session

logger = getLogger(__name__)

TIMEOUT_MS = CHALLENGE_TTL_SECONDS * 1000


class WebAuthnService:
    def __init__(self, challenges: ChallengeService, webauthn: WebAuthn) -> None:
        self._challenges = challenges
        self._webauthn = webauthn

    async def authentication_options(self) -> WebAuthnOptions:
        challenge = await self._challenges.issue(binding=ChallengeBinding.authentication())
        return WebAuthnOptions(challenge.challenge_id, self._webauthn.authentication_options(challenge.challenge_value, TIMEOUT_MS))

    async def registration_options(self, *, session: Session, username: str) -> WebAuthnOptions:
        challenge = await self._challenges.issue(binding=ChallengeBinding.registration(session))
        options = self._webauthn.registration_options(challenge.challenge_value, TIMEOUT_MS, session.user_id, username)
        return WebAuthnOptions(challenge.challenge_id, options)

    async def verify_authentication(
        self, response: str, challenge: bytes, *, lookup_credential: CredentialLookup
    ) -> VerifiedAuthentication | None:
        """消費済みのchallengeと呼び出し側がロックしたcredentialで応答を検証する。"""
        credential_id = await self._webauthn.authentication_credential_id(response)
        if credential_id is None:
            logger.info('認証応答のcredential IDが不正です。')
            return None
        credential = await lookup_credential(credential_id)
        if credential is None:
            logger.info('認証対象のcredentialが見つかりません。')
            return None
        return await self._webauthn.verify_authentication(response, challenge, credential)

    async def verify_registration(self, challenge_id: UUID, response: str | None, *, session: Session) -> VerifiedRegistration | None:
        challenge = await self._challenges.consume(challenge_id, binding=ChallengeBinding.registration(session))
        if challenge is None or response is None:
            logger.info(
                '登録応答を拒否しました。 challenge_available=%s attestation_available=%s', challenge is not None, response is not None
            )
            return None
        return await self._webauthn.verify_registration(response, challenge.challenge_value)
