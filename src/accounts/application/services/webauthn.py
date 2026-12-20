from __future__ import annotations

from uuid import UUID

from accounts.application.services.challenges import CHALLENGE_TTL_SECONDS, ChallengeService
from accounts.application.webauthn import CredentialLookup, VerifiedAuthentication, VerifiedRegistration, WebAuthn, WebAuthnOptions
from accounts.domain.models import ChallengeBinding, Session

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
        self, challenge_id: UUID, response: str, *, lookup_credential: CredentialLookup
    ) -> VerifiedAuthentication | None:
        challenge = await self._challenges.consume(challenge_id, binding=ChallengeBinding.authentication())
        if challenge is None:
            return None
        credential_id = await self._webauthn.authentication_credential_id(response)
        if credential_id is None:
            return None
        credential = await lookup_credential(credential_id)
        if credential is None:
            return None
        return await self._webauthn.verify_authentication(response, challenge.challenge_value, credential)

    async def verify_registration(self, challenge_id: UUID, response: str | None, *, session: Session) -> VerifiedRegistration | None:
        challenge = await self._challenges.consume(challenge_id, binding=ChallengeBinding.registration(session))
        if challenge is None or response is None:
            return None
        return await self._webauthn.verify_registration(response, challenge.challenge_value)
