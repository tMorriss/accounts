from __future__ import annotations

from time import time
from uuid import UUID

from accounts.application.ports import AuthenticationTransaction
from accounts.application.services.challenges import CHALLENGE_TTL_SECONDS, ChallengeService
from accounts.application.services.sessions import IssuedSession, SessionService
from accounts.application.webauthn import (
    AuthenticationCredential,
    CredentialLookup,
    VerifiedAuthentication,
    VerifiedRegistration,
    WebAuthn,
    WebAuthnOptions,
)
from accounts.domain.models import ChallengeBinding, Session, SessionClientMetadata

TIMEOUT_MS = CHALLENGE_TTL_SECONDS * 1000


class WebAuthnService:
    def __init__(
        self, challenges: ChallengeService, webauthn: WebAuthn, sessions: SessionService, transaction: AuthenticationTransaction
    ) -> None:
        self._challenges = challenges
        self._webauthn = webauthn
        self._sessions = sessions
        self._transaction = transaction

    async def authentication_options(self) -> WebAuthnOptions:
        challenge = await self._challenges.issue(binding=ChallengeBinding.authentication())
        return WebAuthnOptions(challenge.challenge_id, self._webauthn.authentication_options(challenge.challenge_value, TIMEOUT_MS))

    async def registration_options(self, *, session: Session, username: str) -> WebAuthnOptions:
        challenge = await self._challenges.issue(binding=ChallengeBinding.registration(session))
        options = self._webauthn.registration_options(challenge.challenge_value, TIMEOUT_MS, session.user_id, username)
        return WebAuthnOptions(challenge.challenge_id, options)

    async def authenticate(
        self, challenge_id: UUID, response: str, *, metadata: SessionClientMetadata = SessionClientMetadata()
    ) -> IssuedSession | None:
        verified = await self.verify_authentication(challenge_id, response, lookup_credential=self._find_credential)
        if verified is None:
            return None

        async with self._transaction() as repositories:
            binding = ChallengeBinding.authentication()
            challenge = await self._challenges.consume_in_transaction(repositories.challenges, challenge_id, binding=binding)
            if challenge is None:
                return None

            current = await repositories.credentials.find(verified.credential.credential_id, for_update=True)
            if not self._can_finalize(current, verified):
                return None

            await repositories.credentials.update_usage(verified, int(time()))
            issued = await self._sessions.issue_in_transaction(repositories.sessions, verified.credential.user_id, metadata=metadata)

        self._sessions.schedule_expired_cleanup()
        return issued

    async def _find_credential(self, credential_id: bytes) -> AuthenticationCredential | None:
        async with self._transaction() as repositories:
            return await repositories.credentials.find(credential_id)

    @staticmethod
    def _can_finalize(current: AuthenticationCredential | None, verified: VerifiedAuthentication) -> bool:
        if current is None:
            return False
        original = verified.credential
        if current.user_id != original.user_id or current.public_key != original.public_key:
            return False
        if current.backup_eligible is not None and current.backup_eligible != verified.backup_eligible:
            return False
        return current.sign_count == verified.sign_count == 0 or verified.sign_count > current.sign_count

    async def verify_authentication(
        self, challenge_id: UUID, response: str, *, lookup_credential: CredentialLookup
    ) -> VerifiedAuthentication | None:
        """検証成功後は呼び出し側が関連DB更新と同時にchallengeを消費する。"""
        binding = ChallengeBinding.authentication()
        challenge = await self._challenges.find_pending(challenge_id, binding=binding)
        if challenge is None:
            return None
        result = await self._verify_assertion(response, challenge.challenge_value, lookup_credential)
        if result is None:
            await self._challenges.consume(challenge_id, binding=binding)
        return result

    async def _verify_assertion(
        self, response: str, challenge: bytes, lookup_credential: CredentialLookup
    ) -> VerifiedAuthentication | None:
        credential_id = await self._webauthn.authentication_credential_id(response)
        if credential_id is None:
            return None
        credential = await lookup_credential(credential_id)
        if credential is None:
            return None
        return await self._webauthn.verify_authentication(response, challenge, credential)

    async def verify_registration(self, challenge_id: UUID, response: str, *, session: Session) -> VerifiedRegistration | None:
        """検証成功後は呼び出し側がcredential作成と同時にchallengeを消費する。"""
        binding = ChallengeBinding.registration(session)
        challenge = await self._challenges.find_pending(challenge_id, binding=binding)
        if challenge is None:
            return None
        result = await self._webauthn.verify_registration(response, challenge.challenge_value)
        if result is None:
            await self._challenges.consume(challenge_id, binding=binding)
        return result
